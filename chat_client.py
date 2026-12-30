from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class ChatError(RuntimeError):
    """Raised when the local AI server cannot complete a chat request."""


class ChatTimeoutError(ChatError):
    """Raised when an AI request exceeds its configured timeout."""


class ChatEmptyContentError(ChatError):
    """Raised when the server returns reasoning without final content."""


class ChatResponseFormatError(ChatError):
    """Raised when a model response cannot be parsed by the server's chat format."""


@dataclass
class ChatSession:
    name: str
    base_url: str = "http://127.0.0.1:8000"
    system_prompt: str = "You are a helpful assistant."
    model: str | None = None
    timeout_seconds: float = 120.0
    max_context_tokens: int = 20_000
    max_output_tokens: int = 8_192
    temperature: float = 2.0
    reasoning_effort: str = "high"
    messages: list[dict[str, str]] = field(default_factory=list)

    def reset(self) -> None:
        self.messages.clear()

    def send(self, user_message: str) -> str:
        message = user_message.strip()
        if not message:
            raise ChatError("The message cannot be empty.")

        output_budget = max(1, min(self.max_output_tokens, self.max_context_tokens - 1))
        input_budget = max(1, self.max_context_tokens - output_budget)
        request_messages = self._bounded_messages(message, input_budget)
        payload: dict[str, Any] = {
            "messages": request_messages,
            "stream": False,
            "max_tokens": output_budget,
            "temperature": self.temperature,
            "reasoning_effort": self.reasoning_effort,
        }
        if self.model:
            payload["model"] = self.model

        retry_payload = {
            **payload,
            "max_tokens": max(256, min(output_budget, 1_024)),
            "temperature": min(self.temperature, 0.2),
            "reasoning_effort": "low",
        }
        try:
            response_data = self._post(payload)
            assistant_message = self._extract_assistant_message(response_data)
        except (ChatEmptyContentError, ChatResponseFormatError):
            assistant_message = self._extract_assistant_message(self._post(retry_payload))
        self.messages.extend(
            [
                {"role": "user", "content": message},
                {"role": "assistant", "content": assistant_message},
            ]
        )
        return assistant_message

    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        base_url = self.base_url.split("#", 1)[0].rstrip("/")
        if not base_url.startswith(("http://", "https://")):
            raise ChatError("The server URL must start with http:// or https://.")

        endpoint = f"{base_url}/v1/chat/completions"
        request = Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                data = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            try:
                detail = exc.read().decode("utf-8", errors="replace")
            finally:
                exc.close()
            normalized_detail = detail.casefold()
            if exc.code == 500 and (
                "does not match the expected" in normalized_detail
                or ("format" in normalized_detail and "message" in normalized_detail)
            ):
                raise ChatResponseFormatError(
                    "The model produced output in an invalid chat format."
                ) from exc
            raise ChatError(f"AI server returned {exc.code}: {detail}") from exc
        except URLError as exc:
            if isinstance(exc.reason, TimeoutError):
                raise ChatTimeoutError(
                    f"{self.name} did not respond within {self.timeout_seconds:g} seconds."
                ) from exc
            raise ChatError(
                f"Cannot connect to {self.base_url}. Is the local AI server running?"
            ) from exc
        except TimeoutError as exc:
            raise ChatTimeoutError(
                f"{self.name} did not respond within {self.timeout_seconds:g} seconds."
            ) from exc
        except json.JSONDecodeError as exc:
            raise ChatError(f"Invalid response from {self.base_url}: {exc}") from exc

        if not isinstance(data, dict):
            raise ChatError("The AI server returned an invalid response object.")
        return data

    def _bounded_messages(self, user_message: str, token_budget: int) -> list[dict[str, str]]:
        system_message = {"role": "system", "content": self.system_prompt}
        newest_message = {"role": "user", "content": user_message}
        history = list(self.messages)

        request_messages = [system_message, *history, newest_message]
        while self._estimate_messages_tokens(request_messages) > token_budget and history:
            history.pop(0)
            request_messages = [system_message, *history, newest_message]

        if self._estimate_messages_tokens(request_messages) <= token_budget:
            return request_messages

        text_budget = max(0, token_budget - (2 * self.MESSAGE_OVERHEAD_TOKENS))
        system_budget = min(self._estimate_text_tokens(self.system_prompt), text_budget // 3)
        newest_budget = max(0, text_budget - system_budget)
        system_message["content"] = self._truncate_to_token_budget(
            self.system_prompt, system_budget, preserve_start=True
        )
        newest_message["content"] = self._truncate_to_token_budget(
            user_message, newest_budget, preserve_start=True
        )
        return [system_message, newest_message]

    @staticmethod
    def _estimate_text_tokens(text: str) -> int:
        ascii_characters = sum(character.isascii() for character in text)
        non_ascii_characters = len(text) - ascii_characters
        return (ascii_characters + 3) // 4 + non_ascii_characters

    MESSAGE_OVERHEAD_TOKENS = 8

    @classmethod
    def _estimate_message_tokens(cls, message: dict[str, str]) -> int:
        return cls.MESSAGE_OVERHEAD_TOKENS + cls._estimate_text_tokens(message["content"])

    @classmethod
    def _estimate_messages_tokens(cls, messages: list[dict[str, str]]) -> int:
        return sum(cls._estimate_message_tokens(message) for message in messages)

    @classmethod
    def _truncate_to_token_budget(
        cls,
        text: str,
        token_budget: int,
        preserve_start: bool = False,
    ) -> str:
        if cls._estimate_text_tokens(text) <= token_budget:
            return text

        low, high = 0, len(text)
        while low < high:
            midpoint = (low + high + 1) // 2
            candidate = text[:midpoint] if preserve_start else text[len(text) - midpoint :]
            if cls._estimate_text_tokens(candidate) <= token_budget:
                low = midpoint
            else:
                high = midpoint - 1
        if low == 0:
            return ""
        return text[:low] if preserve_start else text[len(text) - low :]

    @staticmethod
    def _extract_assistant_message(data: dict[str, Any]) -> str:
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ChatError("The AI response did not contain any choices.")

        choice = choices[0]
        if not isinstance(choice, dict):
            raise ChatError("The AI response contained an invalid choice.")

        message = choice.get("message")
        if not isinstance(message, dict):
            raise ChatError("The AI response did not contain a message.")

        content = message.get("content")
        if isinstance(content, str) and content.strip():
            return content.strip()

        raise ChatEmptyContentError(
            "The AI returned no final content. Increase max_tokens or lower the reasoning budget."
        )
