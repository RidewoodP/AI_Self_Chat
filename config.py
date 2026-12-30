from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any


DEFAULT_CONFIG: dict[str, Any] = {
    "window": {
        "title": "AI Chat Room",
        "width": 1100,
        "height": 760,
        "minimum_width": 820,
        "minimum_height": 580,
    },
    "chat": {
        "max_chatters": 6,
        "initial_chatters": 2,
        "max_concurrent_requests": 4,
        "starting_topic": "Discuss whether AI is a pro or con for humanity.",
        "rounds": 8,
        "recent_messages_per_request": 30,
        "max_in_memory_messages": 500,
        "max_visible_messages": 500,
        "chatter_log_height": 14,
    },
    "ai": {
        "base_url": "http://127.0.0.1:8000",
        "model": "",
        "timeout_seconds": 120.0,
        "max_context_tokens": 20_000,
        "max_output_tokens": 8_192,
        "temperature": 2.0,
        "reasoning_effort": "high",
    },
    "logging": {
        "enabled": False,
        "path": "ai_chat.log",
        "max_bytes": 5_000_000,
        "backups": 3,
    },
    "participants": [
        {
            "name": "AI One",
            "persona": "You are curious, concise, and willing to challenge weak assumptions.",
        },
        {
            "name": "AI Two",
            "persona": "You are analytical, pragmatic, and ask precise follow-up questions.",
        },
        {
            "name": "AI Three",
            "persona": "You are creative, constructive, and introduce useful alternatives.",
        },
        {
            "name": "AI Four",
            "persona": "You look for risks, edge cases, and unsupported claims.",
        },
        {
            "name": "AI Five",
            "persona": "You synthesise differing viewpoints into clear conclusions.",
        },
        {
            "name": "AI Six",
            "persona": "You focus on concrete examples and testable next actions.",
        },
    ],
}


def load_config(path: Path) -> tuple[dict[str, Any], list[str]]:
    config = deepcopy(DEFAULT_CONFIG)
    warnings: list[str] = []

    if not path.exists():
        return validate_config(config, path), warnings

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        warnings.append(f"Could not read {path.name}; defaults were used: {exc}")
        return validate_config(config, path), warnings

    if not isinstance(raw, dict):
        warnings.append(f"{path.name} must contain a JSON object; defaults were used.")
        return validate_config(config, path), warnings

    for section in ("window", "chat", "ai", "logging"):
        value = raw.get(section)
        if isinstance(value, dict):
            config[section].update(value)
        elif value is not None:
            warnings.append(f"Ignoring {path.name} field '{section}': expected an object.")

    participants = raw.get("participants")
    if isinstance(participants, list):
        configured_participants: list[dict[str, Any]] = []
        for index in range(len(participants)):
            participant = participants[index]
            if isinstance(participant, dict):
                configured_participants.append(participant)
            else:
                warnings.append(
                    f"Ignoring participants[{index}] in {path.name}: expected an object."
                )
        config["participants"] = configured_participants
    elif participants is not None:
        warnings.append(f"Ignoring {path.name} field 'participants': expected an array.")

    return validate_config(config, path), warnings


def validate_config(config: dict[str, Any], config_path: Path) -> dict[str, Any]:
    window = config["window"]
    window["width"] = _integer(window.get("width"), 1100, 640, 10_000)
    window["height"] = _integer(window.get("height"), 760, 480, 10_000)
    window["minimum_width"] = _integer(window.get("minimum_width"), 820, 400, 10_000)
    window["minimum_height"] = _integer(window.get("minimum_height"), 580, 300, 10_000)
    window["title"] = _string(window.get("title"), DEFAULT_CONFIG["window"]["title"])

    chat = config["chat"]
    chat["max_chatters"] = _integer(chat.get("max_chatters"), 6, 2, 100)
    chat["initial_chatters"] = _integer(
        chat.get("initial_chatters"), 2, 2, chat["max_chatters"]
    )
    chat["max_concurrent_requests"] = _integer(
        chat.get("max_concurrent_requests"),
        DEFAULT_CONFIG["chat"]["max_concurrent_requests"],
        1,
        min(6, chat["max_chatters"]),
    )
    chat["rounds"] = _integer(chat.get("rounds"), 8, 0, 1_000_000)
    chat["recent_messages_per_request"] = _integer(
        chat.get("recent_messages_per_request"), 30, 1, 10_000
    )
    chat["max_in_memory_messages"] = _integer(
        chat.get("max_in_memory_messages"), 500, 10, 100_000
    )
    chat["max_visible_messages"] = _integer(
        chat.get("max_visible_messages"), 500, 10, 100_000
    )
    chat["chatter_log_height"] = _integer(
        chat.get("chatter_log_height"), 14, 4, 100
    )
    chat["starting_topic"] = _string(
        chat.get("starting_topic"), DEFAULT_CONFIG["chat"]["starting_topic"]
    )

    ai = config["ai"]
    ai["base_url"] = _string(ai.get("base_url"), DEFAULT_CONFIG["ai"]["base_url"])
    ai["model"] = _string(ai.get("model"), "")
    ai["timeout_seconds"] = _number(ai.get("timeout_seconds"), 120.0, 1.0, 86_400.0)
    ai["max_context_tokens"] = _integer(ai.get("max_context_tokens"), 20_000, 2, 10_000_000)
    ai["max_output_tokens"] = _integer(
        ai.get("max_output_tokens"), 8_192, 1, ai["max_context_tokens"] - 1
    )
    ai["temperature"] = _number(ai.get("temperature"), 2.0, 0.0, 2.0)
    reasoning_effort = _string(ai.get("reasoning_effort"), "high").lower()
    ai["reasoning_effort"] = (
        reasoning_effort if reasoning_effort in {"low", "medium", "high"} else "high"
    )

    logging = config["logging"]
    logging["enabled"] = _boolean(logging.get("enabled"), False)
    logging["path"] = _string(logging.get("path"), "ai_chat.log")
    logging["max_bytes"] = _integer(logging.get("max_bytes"), 5_000_000, 1_000, 1_000_000_000)
    logging["backups"] = _integer(logging.get("backups"), 3, 0, 20)
    log_path = Path(logging["path"])
    if not log_path.is_absolute():
        logging["path"] = str((config_path.parent / log_path).resolve())

    participants = config["participants"]
    normalized: list[dict[str, str]] = []
    for index, participant in enumerate(participants[: chat["max_chatters"]]):
        normalized.append(
            {
                "name": _string(participant.get("name"), f"AI {index + 1}"),
                "persona": _string(
                    participant.get("persona"),
                    "You are a helpful and thoughtful group participant.",
                ),
                "base_url": _string(participant.get("base_url"), ai["base_url"]),
                "model": _string(participant.get("model"), ai["model"]),
            }
        )
    config["participants"] = normalized
    return config


def _string(value: Any, default: str) -> str:
    return value if isinstance(value, str) and value.strip() else default


def _integer(value: Any, default: int, minimum: int, maximum: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        return max(minimum, min(int(value), maximum))
    except (TypeError, ValueError):
        return default


def _boolean(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().casefold()
        if normalized in {"true", "1", "yes", "on"}:
            return True
        if normalized in {"false", "0", "no", "off"}:
            return False
    return default


def _number(value: Any, default: float, minimum: float, maximum: float) -> float:
    if isinstance(value, bool):
        return default
    try:
        return max(minimum, min(float(value), maximum))
    except (TypeError, ValueError):
        return default
