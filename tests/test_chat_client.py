import json
import unittest
from io import BytesIO
from unittest.mock import patch
from urllib.error import HTTPError

from chat_client import ChatError, ChatResponseFormatError, ChatSession, ChatTimeoutError


class FakeResponse:
    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self) -> bytes:
        return json.dumps(self.payload).encode("utf-8")


class ChatSessionTests(unittest.TestCase):
    @patch("chat_client.urlopen")
    def test_send_posts_chat_request_and_updates_history(self, mock_urlopen) -> None:
        mock_urlopen.return_value = FakeResponse(
            {"choices": [{"message": {"role": "assistant", "content": "Hello"}}]}
        )
        session = ChatSession("AI One", base_url="http://127.0.0.1:8000/#/")

        reply = session.send("Hi")

        self.assertEqual(reply, "Hello")
        self.assertEqual(len(session.messages), 2)
        self.assertEqual(session.messages[0], {"role": "user", "content": "Hi"})
        self.assertEqual(session.messages[1], {"role": "assistant", "content": "Hello"})
        request = mock_urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "http://127.0.0.1:8000/v1/chat/completions")
        payload = json.loads(request.data)
        self.assertEqual(payload["messages"][-1]["content"], "Hi")
        self.assertEqual(payload["max_tokens"], 8_192)
        self.assertEqual(payload["temperature"], 2.0)
        self.assertEqual(payload["reasoning_effort"], "high")

    def test_messages_are_trimmed_to_reserved_input_budget(self) -> None:
        session = ChatSession("AI One", max_context_tokens=200, max_output_tokens=100)
        session.messages = [
            {"role": "user", "content": "old " * 100},
            {"role": "assistant", "content": "older answer " * 100},
        ]

        bounded = session._bounded_messages("new prompt " * 100, 100)

        self.assertLessEqual(session._estimate_messages_tokens(bounded), 100)
        self.assertIn("new prompt", bounded[-1]["content"])

    def test_oversized_system_and_user_messages_are_bounded(self) -> None:
        session = ChatSession(
            "AI One",
            system_prompt="system " * 1_000,
            max_context_tokens=200,
            max_output_tokens=100,
        )

        bounded = session._bounded_messages("prompt " * 1_000, 100)

        self.assertEqual(len(bounded), 2)
        self.assertLessEqual(session._estimate_messages_tokens(bounded), 100)

    def test_sessions_keep_separate_histories(self) -> None:
        first = ChatSession("AI One")
        second = ChatSession("AI Two")

        first.messages.append({"role": "user", "content": "Private to AI One"})

        self.assertEqual(second.messages, [])

    def test_does_not_expose_reasoning_content_when_content_is_empty(self) -> None:
        response = {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "reasoning_content": "Internal chain of thought",
                    }
                }
            ]
        }

        with self.assertRaisesRegex(ChatError, "no final content"):
            ChatSession._extract_assistant_message(response)

    @patch("chat_client.urlopen")
    def test_empty_final_content_retries_once_with_lower_reasoning(self, mock_urlopen) -> None:
        mock_urlopen.side_effect = [
            FakeResponse(
                {"choices": [{"message": {"content": "", "reasoning_content": "hidden"}}]}
            ),
            FakeResponse(
                {"choices": [{"message": {"content": "Final answer"}}]}
            ),
        ]

        reply = ChatSession("AI One", reasoning_effort="high").send("Hello")

        self.assertEqual(reply, "Final answer")
        self.assertEqual(mock_urlopen.call_count, 2)
        first_request = mock_urlopen.call_args_list[0].args[0]
        retry_request = mock_urlopen.call_args_list[1].args[0]
        self.assertEqual(json.loads(first_request.data)["reasoning_effort"], "high")
        retry_payload = json.loads(retry_request.data)
        self.assertEqual(retry_payload["reasoning_effort"], "low")
        self.assertLessEqual(retry_payload["max_tokens"], 2_048)

    @patch("chat_client.urlopen")
    def test_output_format_error_retries_with_conservative_settings(self, mock_urlopen) -> None:
        format_error = HTTPError(
            "http://127.0.0.1:8000/v1/chat/completions",
            500,
            "Internal Server Error",
            {},
            BytesIO(
                b'{"error":{"code":500,"message":"The model produced output that does not match the expected message format"}}'
            ),
        )
        mock_urlopen.side_effect = [
            format_error,
            FakeResponse({"choices": [{"message": {"content": "Recovered answer"}}]}),
        ]

        reply = ChatSession("AI One", temperature=2.0, reasoning_effort="high").send("Hello")

        self.assertEqual(reply, "Recovered answer")
        retry_payload = json.loads(mock_urlopen.call_args_list[1].args[0].data)
        self.assertEqual(retry_payload["temperature"], 0.2)
        self.assertEqual(retry_payload["reasoning_effort"], "low")

    @patch("chat_client.urlopen")
    def test_empty_final_content_retries_only_once(self, mock_urlopen) -> None:
        mock_urlopen.side_effect = [
            FakeResponse({"choices": [{"message": {"content": ""}}]}),
            FakeResponse({"choices": [{"message": {"content": ""}}]}),
        ]

        with self.assertRaisesRegex(ChatError, "no final content"):
            ChatSession("AI One").send("Hello")

        self.assertEqual(mock_urlopen.call_count, 2)

    def test_rejects_empty_message(self) -> None:
        with self.assertRaises(ChatError):
            ChatSession("AI One").send("   ")

    @patch("chat_client.urlopen", side_effect=TimeoutError("timed out"))
    def test_timeout_has_specific_error(self, _mock_urlopen) -> None:
        with self.assertRaisesRegex(ChatTimeoutError, "within 3 seconds"):
            ChatSession("AI One", timeout_seconds=3).send("Hello")

    def test_rejects_invalid_server_url_before_request(self) -> None:
        with self.assertRaisesRegex(ChatError, "http:// or https://"):
            ChatSession("AI One", base_url="localhost:8000").send("Hello")


if __name__ == "__main__":
    unittest.main()
