import json
import tempfile
import unittest
from pathlib import Path

from config import DEFAULT_CONFIG, load_config


class ConfigTests(unittest.TestCase):
    def test_missing_file_uses_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config, warnings = load_config(Path(directory) / "config.json")

        self.assertEqual(warnings, [])
        self.assertEqual(config["chat"]["max_chatters"], 6)
        self.assertEqual(config["ai"]["temperature"], 2.0)

    def test_partial_file_preserves_missing_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps({"chat": {"max_chatters": 4}}), encoding="utf-8")

            config, warnings = load_config(path)

        self.assertEqual(warnings, [])
        self.assertEqual(config["chat"]["max_chatters"], 4)
        self.assertEqual(
            config["chat"]["starting_topic"], DEFAULT_CONFIG["chat"]["starting_topic"]
        )
        self.assertEqual(config["ai"]["base_url"], DEFAULT_CONFIG["ai"]["base_url"])

    def test_values_are_validated_and_clamped(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "chat": {"max_chatters": 1, "initial_chatters": 9},
                        "ai": {
                            "temperature": 8,
                            "reasoning_effort": "unknown",
                            "max_context_tokens": 100,
                            "max_output_tokens": 200,
                        },
                    }
                ),
                encoding="utf-8",
            )

            config, warnings = load_config(path)

        self.assertEqual(warnings, [])
        self.assertEqual(config["chat"]["max_chatters"], 2)
        self.assertEqual(config["chat"]["initial_chatters"], 2)
        self.assertEqual(config["chat"]["max_concurrent_requests"], 2)
        self.assertEqual(config["ai"]["temperature"], 2.0)
        self.assertEqual(config["ai"]["reasoning_effort"], "high")
        self.assertEqual(config["ai"]["max_output_tokens"], 99)

    def test_logging_boolean_strings_and_history_limits_are_validated(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "chat": {
                            "max_in_memory_messages": 1,
                            "max_visible_messages": 200,
                        },
                        "logging": {"enabled": "false", "max_bytes": 500, "backups": 50},
                    }
                ),
                encoding="utf-8",
            )

            config, warnings = load_config(path)

        self.assertEqual(warnings, [])
        self.assertEqual(config["chat"]["max_in_memory_messages"], 10)
        self.assertEqual(config["chat"]["max_visible_messages"], 200)
        self.assertFalse(config["logging"]["enabled"])
        self.assertEqual(config["logging"]["max_bytes"], 1_000)
        self.assertEqual(config["logging"]["backups"], 20)

    def test_participants_inherit_global_server_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(
                json.dumps(
                    {
                        "ai": {"base_url": "http://localhost:9000", "model": "default"},
                        "participants": [{"name": "Custom AI", "persona": "Be direct."}],
                    }
                ),
                encoding="utf-8",
            )

            config, warnings = load_config(path)

        self.assertEqual(warnings, [])
        self.assertEqual(config["participants"][0]["base_url"], "http://localhost:9000")
        self.assertEqual(config["participants"][0]["model"], "default")

    def test_invalid_json_returns_defaults_and_warning(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text("{invalid", encoding="utf-8")

            config, warnings = load_config(path)

        self.assertTrue(warnings)
        self.assertEqual(config["chat"]["max_chatters"], 6)


if __name__ == "__main__":
    unittest.main()
