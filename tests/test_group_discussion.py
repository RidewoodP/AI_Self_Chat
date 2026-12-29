import unittest
from unittest.mock import patch

from app import AIChatApp, MAX_CHATTERS, MIN_CHATTERS


class GroupDiscussionTests(unittest.TestCase):
    def test_group_prompt_includes_shared_conversation(self) -> None:
        prompt = AIChatApp.build_group_prompt(
            "Choose a project name",
            ["Topic: Choose a project name", "AI One: Atlas looks memorable."],
            "AI Two",
        )

        self.assertIn("AI One: Atlas looks memorable.", prompt)
        self.assertIn("AI Two", prompt)
        self.assertIn("PASS", prompt)

    def test_pass_response_variants_are_ignored(self) -> None:
        for response in ("PASS", "[PASS]", "pass.", "No contribution"):
            with self.subTest(response=response):
                self.assertTrue(AIChatApp.is_pass_response(response))

        self.assertFalse(AIChatApp.is_pass_response("I have an additional point."))

    def test_participant_limits_use_constants(self) -> None:
        app = AIChatApp()
        app.withdraw()
        try:
            values = tuple(int(value) for value in app.participant_dropdown.cget("values"))
            self.assertEqual(values[0], MIN_CHATTERS)
            self.assertEqual(values[-1], MAX_CHATTERS)

            app.rebuild_panels(MIN_CHATTERS - 1)
            self.assertEqual(len(app.panels), MIN_CHATTERS)
        finally:
            app.destroy()

    def test_queued_user_messages_join_shared_conversation(self) -> None:
        app = AIChatApp()
        app.withdraw()
        app.log_enabled.set(False)
        try:
            app.user_messages.put("Please compare the risks.")
            conversation = ["Topic: Risk analysis"]
            with patch.object(app, "after"):
                app.drain_user_messages(conversation)

            self.assertEqual(conversation[-1], "User: Please compare the risks.")
            self.assertTrue(app.user_messages.empty())
        finally:
            app.destroy()


if __name__ == "__main__":
    unittest.main()
