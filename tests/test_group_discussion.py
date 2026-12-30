import threading
import unittest
from unittest.mock import Mock, patch

from app import AIChatApp, MAX_CHATTERS, MIN_CHATTERS
from chat_client import ChatTimeoutError


class GroupDiscussionTests(unittest.TestCase):
    def test_group_prompt_includes_shared_conversation(self) -> None:
        prompt = AIChatApp.build_group_prompt(
            "Choose a project name",
            ["Topic: Choose a project name", "AI One: Atlas looks memorable."],
            "AI Two",
        )

        self.assertIn("AI One: Atlas looks memorable.", prompt)
        self.assertIn("Previous message to address:\nAI One: Atlas looks memorable.", prompt)
        self.assertIn("Your name: AI Two", prompt)
        self.assertIn("answer a question", prompt)
        self.assertIn("ask a relevant", prompt)
        self.assertIn("agree with a reason", prompt)
        self.assertIn("disagree with a reason", prompt)
        self.assertIn("add relevant", prompt)
        self.assertIn("exactly PASS", prompt)

    def test_repeated_responses_are_detected(self) -> None:
        conversation = [
            "Topic: Project risk",
            "AI One: We should add tests before releasing the project.",
        ]

        self.assertTrue(
            AIChatApp.is_repeated_response(
                "We should add tests before releasing the project.", conversation
            )
        )
        self.assertTrue(
            AIChatApp.is_repeated_response(
                "Before releasing the project, we should add tests.", conversation
            )
        )
        self.assertFalse(
            AIChatApp.is_repeated_response(
                "Tests should also cover rollback failures, not only normal releases.",
                conversation,
            )
        )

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

    def test_group_sends_configured_requests_concurrently(self) -> None:
        app = AIChatApp()
        app.withdraw()
        try:
            barrier = threading.Barrier(2)

            def respond(message: str) -> str:
                barrier.wait(timeout=2)
                return f"Response to {message[:5]}"

            sessions = []
            for index, panel in enumerate(app.panels):
                session = Mock(name=f"session_{index}")
                session.name = f"AI {index + 1}"
                session.send.side_effect = respond
                sessions.append(session)
            app.sessions = dict(zip(app.panels, sessions))
            app.config["chat"]["max_concurrent_requests"] = 2
            app.stop_event.clear()

            with (
                patch.object(
                    app,
                    "after",
                    side_effect=lambda _delay, callback, *args: callback(*args),
                ),
                patch("app.ChatPanel.set_status"),
                patch.object(app, "display_message"),
                patch.object(app, "display_event"),
                patch.object(app, "finish_work"),
            ):
                app._self_chat_worker("Topic", 1)

            for session in sessions:
                session.send.assert_called_once()
        finally:
            app.destroy()

    def test_random_start_delays_stay_within_two_second_window(self) -> None:
        app = AIChatApp()
        app.withdraw()
        try:
            sessions = []
            for index, panel in enumerate(app.panels):
                session = Mock(name=f"session_{index}")
                session.name = f"AI {index + 1}"
                session.send.return_value = "Reply"
                sessions.append(session)
            app.sessions = dict(zip(app.panels, sessions))
            app.config["chat"]["max_concurrent_requests"] = 2
            app.concurrent_requests.set(2)
            app.stop_event.clear()

            delays = []
            with (
                patch("app.random.uniform", side_effect=lambda low, high: delays.append((low, high)) or high),
                patch.object(app, "_send_group_request", return_value="Reply"),
                patch.object(app, "after"),
                patch.object(app, "finish_work"),
            ):
                app._self_chat_worker("Topic", 1)

            self.assertTrue(delays)
            self.assertTrue(all(0.0 <= low <= high <= 2.0 for low, high in delays))
        finally:
            app.destroy()

    def test_group_continues_after_chatter_timeout(self) -> None:
        app = AIChatApp()
        app.withdraw()
        try:
            first_session = Mock(name="first_session")
            first_session.name = "AI One"
            first_session.send.side_effect = ChatTimeoutError("AI One timed out")
            second_session = Mock(name="second_session")
            second_session.name = "AI Two"
            second_session.send.return_value = "I can continue."
            app.sessions = {
                app.panels[0]: first_session,
                app.panels[1]: second_session,
            }
            app.stop_event.clear()

            with (
                patch.object(
                    app,
                    "after",
                    side_effect=lambda _delay, callback, *args: callback(*args),
                ),
                patch("app.ChatPanel.set_status"),
                patch.object(app, "display_message") as display_message,
                patch.object(app, "display_event"),
                patch.object(app, "finish_work"),
            ):
                app._self_chat_worker("Topic", 1)

            first_session.send.assert_called_once()
            second_session.send.assert_called_once()
            timeout_messages = [
                call for call in display_message.call_args_list if "TIMED OUT" in call.args[2]
            ]
            self.assertEqual(len(timeout_messages), 0)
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
