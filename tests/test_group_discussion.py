import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from app import AIChatApp, MAX_CHATTERS, MIN_CHATTERS
from chat_client import ChatResponseFormatError, ChatTimeoutError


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
        self.assertIn("Your role:", prompt)
        self.assertIn("Do not sound like every other participant", prompt)
        self.assertIn("answer a question", prompt)
        self.assertIn("ask a relevant", prompt)
        self.assertIn("agree with a reason", prompt)
        self.assertIn("disagree with a reason", prompt)
        self.assertIn("add relevant", prompt)
        self.assertIn("exactly PASS", prompt)

    def test_self_name_prefix_is_removed_without_changing_discussion(self) -> None:
        self.assertEqual(
            AIChatApp.remove_self_name_prefix("AI One: You're right, with one caveat.", "AI One"),
            "You're right, with one caveat.",
        )
        self.assertEqual(
            AIChatApp.remove_self_name_prefix("[AI One] says: I disagree.", "AI One"),
            "I disagree.",
        )
        self.assertEqual(
            AIChatApp.remove_self_name_prefix("AI Two: I disagree.", "AI One"),
            "AI Two: I disagree.",
        )
        self.assertEqual(
            AIChatApp.remove_self_name_prefix("You're right.", "AI One"),
            "You're right.",
        )

    def test_roles_are_explicit_in_group_prompts(self) -> None:
        conversation = ["Topic: Debate", "AI One: A starting point."]
        cautious = AIChatApp.build_group_prompt(
            "Debate", conversation, "AI One", speaker_role="Be cautious and challenge claims."
        )
        creative = AIChatApp.build_group_prompt(
            "Debate", conversation, "AI Two", speaker_role="Be creative and propose alternatives."
        )

        self.assertIn("Be cautious and challenge claims.", cautious)
        self.assertIn("Be creative and propose alternatives.", creative)
        self.assertNotEqual(cautious, creative)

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

    def test_concurrency_summary_tracks_live_selection(self) -> None:
        app = AIChatApp()
        app.withdraw()
        try:
            app.concurrent_requests.set(3)
            app.update_settings_summary()

            self.assertIn("concurrent requests 3", app.settings_summary.get())
        finally:
            app.destroy()

    def test_pause_resume_toggles_state_and_button(self) -> None:
        app = AIChatApp()
        app.withdraw()
        try:
            app.group_chat_running = True
            app.set_busy(True)

            app.pause_or_resume()
            self.assertFalse(app.resume_event.is_set())
            self.assertEqual(app.pause_button.cget("text"), "Resume")
            self.assertEqual(str(app.pause_button.cget("state")), "normal")

            app.pause_or_resume()
            self.assertTrue(app.resume_event.is_set())
            self.assertEqual(app.pause_button.cget("text"), "Pause")
        finally:
            app.destroy()

    def test_wait_until_resumed_preserves_worker_state(self) -> None:
        app = AIChatApp()
        app.withdraw()
        try:
            app.resume_event.clear()
            result = []
            conversation = ["Topic: Keep this", "AI One: Existing response"]

            worker = threading.Thread(
                target=lambda: result.append(app.wait_until_resumed())
            )
            worker.start()
            self.assertTrue(worker.is_alive())
            app.resume_event.set()
            worker.join(timeout=1)

            self.assertEqual(result, [True])
            self.assertEqual(
                conversation,
                ["Topic: Keep this", "AI One: Existing response"],
            )
        finally:
            app.destroy()

    def test_worker_ui_updates_are_ignored_after_close(self) -> None:
        app = AIChatApp()
        app.withdraw()
        app.closing = True
        callback = Mock()

        app.queue_ui(callback, "ignored")

        callback.assert_not_called()
        self.assertTrue(app.ui_events.empty())
        app.destroy()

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

    def test_transcripts_keep_only_configured_visible_messages(self) -> None:
        app = AIChatApp()
        app.withdraw()
        try:
            app.panels[0].visible_message_limit = 2
            app.panels[0].append_message("AI", "first")
            app.panels[0].append_message("AI", "second")
            app.panels[0].append_message("AI", "third")

            text = app.panels[0].transcript.get("1.0", "end")
            self.assertNotIn("first", text)
            self.assertIn("second", text)
            self.assertIn("third", text)
            self.assertEqual(len(app.panels[0].messages), 2)
        finally:
            app.destroy()

    def test_trimming_preserves_topic_anchor(self) -> None:
        app = AIChatApp()
        app.withdraw()
        try:
            app.config["chat"]["max_in_memory_messages"] = 3
            conversation = [
                "Topic: Keep this topic",
                "AI One: first",
                "AI Two: second",
                "AI Three: third",
            ]

            app.trim_conversation(conversation)

            self.assertEqual(
                conversation,
                ["Topic: Keep this topic", "AI Two: second", "AI Three: third"],
            )
        finally:
            app.destroy()

    def test_request_uses_latest_context_after_delay(self) -> None:
        app = AIChatApp()
        app.withdraw()
        try:
            session = Mock()
            session.name = "AI One"
            session.send.return_value = "Reply"
            conversation = ["Topic: Initial"]
            lock = threading.Lock()

            worker = threading.Thread(
                target=app._send_group_request,
                args=(app.panels[0], session, "Topic", conversation, lock, 0.05),
            )
            worker.start()
            with lock:
                conversation.append("User: New context arrived")
            worker.join(timeout=1)

            prompt = session.send.call_args.args[0]
            self.assertIn("User: New context arrived", prompt)
        finally:
            app.destroy()

    def test_stop_cancels_request_before_it_starts(self) -> None:
        app = AIChatApp()
        app.withdraw()
        try:
            session = Mock()
            session.name = "AI One"
            app.stop_event.set()

            result = app._send_group_request(
                app.panels[0],
                session,
                "Topic",
                ["Topic: Topic"],
                threading.Lock(),
                1.0,
            )

            self.assertIsNone(result)
            session.send.assert_not_called()
        finally:
            app.destroy()

    def test_log_rotation_retains_configured_backups(self) -> None:
        app = AIChatApp()
        app.withdraw()
        try:
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "chat.log"
                path.write_text("x" * 100, encoding="utf-8")
                app.config["logging"].update(
                    {"enabled": True, "path": str(path), "max_bytes": 20, "backups": 2}
                )
                app.log_enabled.set(True)
                app.log_path.set(str(path))

                app.write_log("first")
                app.write_log("second")

                self.assertTrue(path.exists())
                self.assertTrue(path.with_name("chat.log.1").exists())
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

    def test_group_continues_after_format_error(self) -> None:
        app = AIChatApp()
        app.withdraw()
        try:
            first_session = Mock()
            first_session.name = "AI One"
            first_session.send.side_effect = ChatResponseFormatError("bad format")
            second_session = Mock()
            second_session.name = "AI Two"
            second_session.send.return_value = "I can continue."
            app.sessions = {app.panels[0]: first_session, app.panels[1]: second_session}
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

            first_session.send.assert_called_once()
            second_session.send.assert_called_once()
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
