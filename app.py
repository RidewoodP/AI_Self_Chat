from __future__ import annotations

import queue
import threading
import tkinter as tk
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import Callable

from chat_client import ChatError, ChatSession, ChatTimeoutError
from config import load_config


MIN_CHATTERS = 2
MAX_CHATTERS = 6
CONFIG_PATH = Path(__file__).with_name("config.json")


class ChatPanel(ttk.LabelFrame):
    def __init__(
        self,
        master: tk.Misc,
        title: str,
        default_persona: str,
        default_base_url: str,
        default_model: str,
        session_defaults: dict[str, object],
        on_send: Callable[["ChatPanel"], None],
        on_log: Callable[["ChatPanel", str, str], None],
    ) -> None:
        super().__init__(master, text=title, padding=10)
        self.on_send = on_send
        self.on_log = on_log
        self.session_defaults = session_defaults

        self.name_var = tk.StringVar(value=title)
        self.endpoint_var = tk.StringVar(value=default_base_url)
        self.model_var = tk.StringVar(value=default_model)
        self.persona_var = tk.StringVar(value=default_persona)

        config = ttk.Frame(self)
        config.pack(fill="x")
        config.columnconfigure(1, weight=1)

        ttk.Label(config, text="Name").grid(row=0, column=0, sticky="w", padx=(0, 6), pady=2)
        ttk.Entry(config, textvariable=self.name_var).grid(row=0, column=1, sticky="ew", pady=2)
        ttk.Label(config, text="Server").grid(row=1, column=0, sticky="w", padx=(0, 6), pady=2)
        ttk.Entry(config, textvariable=self.endpoint_var).grid(row=1, column=1, sticky="ew", pady=2)
        ttk.Label(config, text="Model (optional)").grid(row=2, column=0, sticky="w", padx=(0, 6), pady=2)
        ttk.Entry(config, textvariable=self.model_var).grid(row=2, column=1, sticky="ew", pady=2)
        ttk.Label(config, text="Role").grid(row=3, column=0, sticky="nw", padx=(0, 6), pady=2)
        persona = tk.Text(config, height=3, wrap="word")
        persona.insert("1.0", default_persona)
        persona.grid(row=3, column=1, sticky="ew", pady=2)
        self.persona = persona

        # Context token limit per panel – default from the global config.
        self.context_var = tk.IntVar(value=int(self.session_defaults["max_context_tokens"]))
        ttk.Label(config, text="Context (tokens)").grid(
            row=4,
            column=0,
            sticky="w",
            padx=(0, 6),
            pady=2,
        )
        ttk.Spinbox(
            config,
            from_=1000,
            to=200000,
            increment=500,
            textvariable=self.context_var,
        ).grid(row=4, column=1, sticky="ew", pady=2)

        self.transcript = scrolledtext.ScrolledText(
            self,
            height=20,
            wrap="word",
            state="disabled",
            padx=8,
            pady=8,
        )
        self.transcript.pack(fill="both", expand=True, pady=(10, 8))
        self.transcript.tag_configure("speaker", font=("TkDefaultFont", 9, "bold"))
        self.transcript.tag_configure("system", foreground="#666666", font=("TkDefaultFont", 9, "italic"))

        composer = ttk.Frame(self)
        composer.pack(fill="x")
        composer.columnconfigure(0, weight=1)
        self.input = tk.Text(composer, height=3, wrap="word")
        self.input.grid(row=0, column=0, sticky="ew")
        self.input.bind("<Control-Return>", self._send_from_shortcut)
        self.send_button = ttk.Button(composer, text="Send", command=lambda: self.on_send(self))
        self.send_button.grid(row=0, column=1, sticky="ns", padx=(8, 0))

    def build_session(self) -> ChatSession:
        return ChatSession(
            name=self.name_var.get().strip() or self.cget("text"),
            base_url=self.endpoint_var.get().strip(),
            model=self.model_var.get().strip() or None,
            system_prompt=self.persona.get("1.0", "end").strip(),
            timeout_seconds=float(self.session_defaults["timeout_seconds"]),
            max_context_tokens=int(self.context_var.get()),
            max_output_tokens=int(self.session_defaults["max_output_tokens"]),
            temperature=float(self.session_defaults["temperature"]),
            reasoning_effort=str(self.session_defaults["reasoning_effort"]),
        )

    def append_message(
        self,
        speaker: str,
        message: str,
        tag: str | None = None,
        log_output: bool = True,
    ) -> None:
        self.transcript.configure(state="normal")
        self.transcript.insert("end", f"{speaker}: ", "speaker")
        self.transcript.insert("end", f"{message}\n\n", tag)
        self.transcript.see("end")
        self.transcript.configure(state="disabled")
        if log_output:
            self.on_log(self, speaker, message)

    def append_system_message(self, message: str, log_output: bool = True) -> None:
        self.append_message("System", message, "system", log_output)

    def clear(self) -> None:
        self.transcript.configure(state="normal")
        self.transcript.delete("1.0", "end")
        self.transcript.configure(state="disabled")

    def take_input(self) -> str:
        value = self.input.get("1.0", "end").strip()
        if value:
            self.input.delete("1.0", "end")
        return value

    def set_busy(self, busy: bool) -> None:
        self.send_button.configure(state="disabled" if busy else "normal")

    def _send_from_shortcut(self, event: tk.Event[tk.Misc]) -> str:
        self.on_send(self)
        return "break"


class TranscriptView(ttk.LabelFrame):
    def __init__(self, master: tk.Misc, title: str) -> None:
        super().__init__(master, text=title, padding=10)
        self.transcript = scrolledtext.ScrolledText(
            self,
            height=7,
            wrap="word",
            state="disabled",
            padx=8,
            pady=8,
        )
        self.transcript.pack(fill="both", expand=True)
        self.transcript.tag_configure("speaker", font=("TkDefaultFont", 9, "bold"))
        self.transcript.tag_configure("system", foreground="#666666", font=("TkDefaultFont", 9, "italic"))

    def append_message(self, speaker: str, message: str, tag: str | None = None) -> None:
        self.transcript.configure(state="normal")
        self.transcript.insert("end", f"{speaker}: ", "speaker")
        self.transcript.insert("end", f"{message}\n\n", tag)
        self.transcript.see("end")
        self.transcript.configure(state="disabled")

    def clear(self) -> None:
        self.transcript.configure(state="normal")
        self.transcript.delete("1.0", "end")
        self.transcript.configure(state="disabled")


class AIChatApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.config, self.config_warnings = load_config(CONFIG_PATH)
        window_config = self.config["window"]
        self.title(str(window_config["title"]))
        self.geometry(f"{window_config['width']}x{window_config['height']}")
        self.minsize(int(window_config["minimum_width"]), int(window_config["minimum_height"]))

        self.stop_event = threading.Event()
        self.worker: threading.Thread | None = None
        self.group_chat_running = False
        self.user_messages: queue.Queue[str] = queue.Queue()
        self.sessions: dict[ChatPanel, ChatSession] = {}
        self.status_var = tk.StringVar(value="Ready")
        self.log_enabled = tk.BooleanVar(value=bool(self.config["logging"]["enabled"]))
        self.log_path = tk.StringVar(value=str(self.config["logging"]["path"]))
        self.log_lock = threading.Lock()

        heading = ttk.Frame(self, padding=(12, 12, 12, 4))
        heading.pack(fill="x")
        ttk.Label(heading, text="AI Chat Room", font=("TkHeadingFont", 18, "bold")).pack(side="left")
        ttk.Button(heading, text="Open Web Chat", command=self.open_web_chat).pack(side="right")
        self.min_chatters = MIN_CHATTERS
        self.max_chatters = int(self.config["chat"]["max_chatters"])
        self.participant_count = tk.IntVar(value=int(self.config["chat"]["initial_chatters"]))
        self.participant_dropdown = ttk.Combobox(
            heading,
            values=tuple(range(self.min_chatters, self.max_chatters + 1)),
            textvariable=self.participant_count,
            width=4,
            state="readonly",
        )
        self.participant_dropdown.pack(side="right", padx=(0, 6))
        ttk.Label(heading, text="AI participants").pack(side="right", padx=(0, 6))
        self.participant_dropdown.bind("<<ComboboxSelected>>", self.change_participant_count)

        chat_area = ttk.PanedWindow(self, orient="vertical")
        chat_area.pack(fill="both", expand=True, padx=12, pady=8)
        self.global_view = TranscriptView(chat_area, "Global conversation")
        chat_area.add(self.global_view, weight=1)
        user_composer = ttk.Frame(self.global_view)
        user_composer.pack(fill="x", pady=(8, 0))
        user_composer.columnconfigure(0, weight=1)
        self.user_input = tk.Text(user_composer, height=2, wrap="word")
        self.user_input.grid(row=0, column=0, sticky="ew")
        self.user_input.bind("<Control-Return>", self._send_user_message_shortcut)
        self.user_send_button = ttk.Button(user_composer, text="Add to conversation", command=self.send_user_message)
        self.user_send_button.grid(row=0, column=1, sticky="ns", padx=(8, 0))

        self.panes = ttk.PanedWindow(chat_area, orient="horizontal")
        chat_area.add(self.panes, weight=3)
        self.panels: list[ChatPanel] = []
        self.participant_defaults = self.config["participants"]
        self.rebuild_panels(self.participant_count.get())

        controls = ttk.LabelFrame(self, text="Open AI group discussion", padding=10)
        controls.pack(fill="x", padx=12, pady=(0, 10))
        controls.columnconfigure(1, weight=1)

        ttk.Label(controls, text="Starting topic").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.topic_var = tk.StringVar(value=str(self.config["chat"]["starting_topic"]))
        ttk.Entry(controls, textvariable=self.topic_var).grid(row=0, column=1, sticky="ew", padx=(0, 8))

        ttk.Label(controls, text="Rounds (0 = unlimited)").grid(row=0, column=2, padx=(0, 4))
        self.turns_var = tk.StringVar(value=str(self.config["chat"]["rounds"]))
        turns = ttk.Spinbox(controls, from_=0, to=1000, width=7, textvariable=self.turns_var)
        turns.grid(row=0, column=3, padx=(0, 8))

        self.start_button = ttk.Button(controls, text="Start conversation", command=self.start_self_chat)
        self.start_button.grid(row=0, column=4, padx=(0, 6))
        self.stop_button = ttk.Button(controls, text="Stop", command=self.stop_work, state="disabled")
        self.stop_button.grid(row=0, column=5)

        ttk.Checkbutton(controls, text="Log all output", variable=self.log_enabled).grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=(10, 0)
        )
        ttk.Entry(controls, textvariable=self.log_path).grid(
            row=1, column=1, columnspan=3, sticky="ew", padx=(0, 8), pady=(10, 0)
        )
        ttk.Button(controls, text="Choose log...", command=self.choose_log_file).grid(
            row=1, column=4, columnspan=2, sticky="ew", pady=(10, 0)
        )
        ttk.Label(
            controls,
            text=(
                f"Per AI: {self.config['ai']['max_context_tokens']:,} context | "
                f"{self.config['ai']['max_output_tokens']:,} output tokens | "
                f"{self.config['ai']['reasoning_effort']} reasoning | "
                f"temperature {self.config['ai']['temperature']} | "
                f"concurrent requests {self.config['chat']['max_concurrent_requests']}"
            ),
            foreground="#555555",
        ).grid(row=2, column=0, columnspan=6, sticky="w", pady=(8, 0))

        ttk.Label(self, textvariable=self.status_var, anchor="w").pack(fill="x", padx=12, pady=(0, 10))
        self.protocol("WM_DELETE_WINDOW", self.close)
        if self.config_warnings:
            self.after(0, self.show_config_warning)

    def rebuild_panels(self, count: int) -> None:
        count = max(self.min_chatters, min(count, self.max_chatters))
        if count == len(self.panels):
            return

        while len(self.panels) > count:
            panel = self.panels.pop()
            self.panes.forget(panel)
            self.sessions.pop(panel, None)
            panel.destroy()

        while len(self.panels) < count:
            index = len(self.panels)
            participant = (
                self.participant_defaults[index]
                if index < len(self.participant_defaults)
                else {}
            )
            panel = ChatPanel(
                self.panes,
                str(participant.get("name") or f"AI {index + 1}"),
                str(participant.get("persona") or "You are a helpful and thoughtful group participant."),
                str(participant.get("base_url") or self.config["ai"]["base_url"]),
                str(participant.get("model") or self.config["ai"]["model"]),
                self.config["ai"],
                self.send_manually,
                self.log_message,
            )
            self.panels.append(panel)
            self.panes.add(panel, weight=1)

    def show_config_warning(self) -> None:
        messagebox.showwarning("Configuration warning", "\n\n".join(self.config_warnings))

    def change_participant_count(self, event: tk.Event[tk.Misc]) -> None:
        if self.worker and self.worker.is_alive():
            self.participant_dropdown.set(str(len(self.panels)))
            return
        self.rebuild_panels(self.participant_count.get())
        self.status_var.set(f"Ready for {len(self.panels)} AI participants")

    def send_user_message(self) -> None:
        message = self.user_input.get("1.0", "end").strip()
        if not message:
            return
        self.user_input.delete("1.0", "end")

        if self.worker and self.worker.is_alive():
            if self.group_chat_running:
                self.user_messages.put(message)
                self.status_var.set("Your message will be added after the current AI response.")
                return
            messagebox.showinfo("AI request running", "Wait for the current reply, then add your message.")
            self.user_input.insert("1.0", message)
            return

        try:
            self.sessions = {panel: panel.build_session() for panel in self.panels}
        except (ChatError, ValueError) as exc:
            messagebox.showerror("Connection setup failed", str(exc))
            return

        self.global_view.append_message("You", message)
        self.log_event(f"User joined the conversation: {message}")
        self.stop_event.clear()
        self.set_busy(True)
        self.group_chat_running = True
        self.worker = threading.Thread(
            target=self._self_chat_worker,
            args=(f"User says: {message}", 1),
            daemon=True,
        )
        self.worker.start()

    def _send_user_message_shortcut(self, event: tk.Event[tk.Misc]) -> str:
        self.send_user_message()
        return "break"

    def send_manually(self, panel: ChatPanel) -> None:
        if self.worker and self.worker.is_alive():
            messagebox.showinfo("Conversation running", "Stop the AI-to-AI conversation before sending manually.")
            return

        prompt = panel.take_input()
        if not prompt:
            return

        try:
            session = self.get_session(panel, reset=False)
        except ChatError as exc:
            messagebox.showerror("Connection setup failed", str(exc))
            return

        self.display_message(panel, "You", prompt)
        self.set_busy(True)
        self.status_var.set(f"Waiting for {session.name}...")
        self.worker = threading.Thread(
            target=self._manual_worker,
            args=(panel, session, prompt),
            daemon=True,
        )
        self.worker.start()

    def start_self_chat(self) -> None:
        if self.worker and self.worker.is_alive():
            return

        topic = self.topic_var.get().strip()
        try:
            turns = int(self.turns_var.get())
            if turns < 0:
                raise ValueError
        except ValueError:
            messagebox.showerror("Invalid round count", "Rounds must be 0 or a positive whole number.")
            return
        if not topic:
            messagebox.showerror("Missing topic", "Enter a starting topic.")
            return

        try:
            self.sessions = {panel: panel.build_session() for panel in self.panels}
        except (ChatError, ValueError) as exc:
            messagebox.showerror("Connection setup failed", str(exc))
            return

        while not self.user_messages.empty():
            self.user_messages.get_nowait()
        self.global_view.clear()
        start_message = f"Conversation started: {topic}"
        for panel in self.panels:
            panel.clear()
            panel.append_system_message(start_message, log_output=False)
        self.global_view.append_message("System", start_message, "system")
        self.log_event(
            f"Open AI discussion started with participants={len(self.panels)}, rounds={turns}"
        )
        self.stop_event.clear()
        self.set_busy(True)
        self.group_chat_running = True
        self.worker = threading.Thread(
            target=self._self_chat_worker,
            args=(topic, turns),
            daemon=True,
        )
        self.worker.start()

    def stop_work(self) -> None:
        self.stop_event.set()
        self.status_var.set("Stopping after the current response...")
        self.display_event("Stop requested")

    def choose_log_file(self) -> None:
        selected = filedialog.asksaveasfilename(
            title="Choose AI chat log file",
            defaultextension=".log",
            filetypes=[("Log files", "*.log"), ("Text files", "*.txt"), ("All files", "*.*")],
            initialfile=Path(self.log_path.get()).name,
        )
        if selected:
            self.log_path.set(selected)
            self.log_enabled.set(True)

    def display_message(
        self,
        panel: ChatPanel,
        speaker: str,
        message: str,
        tag: str | None = None,
        log_output: bool = True,
    ) -> None:
        panel.append_message(speaker, message, tag, log_output=False)
        self.global_view.append_message(speaker, message, tag)
        if log_output:
            self.log_message(panel, speaker, message)

    def log_message(self, panel: ChatPanel, speaker: str, message: str) -> None:
        panel_name = panel.name_var.get().strip() or panel.cget("text")
        self.write_log(f"[{panel_name}] {speaker}: {message}")

    def display_event(self, message: str) -> None:
        self.global_view.append_message("System", message, "system")
        self.log_event(message)

    def log_event(self, message: str) -> None:
        self.write_log(f"[Event] {message}")

    def write_log(self, message: str) -> None:
        if not self.log_enabled.get():
            return

        configured_path = self.log_path.get().strip()
        if not configured_path:
            self.log_enabled.set(False)
            messagebox.showerror("Logging failed", "Choose a log file before enabling logging.")
            return
        path = Path(configured_path)

        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            timestamp = datetime.now().isoformat(timespec="seconds")
            with self.log_lock, path.open("a", encoding="utf-8") as log_file:
                log_file.write(f"{timestamp} {message}\n")
        except OSError as exc:
            self.log_enabled.set(False)
            messagebox.showerror("Logging failed", f"Could not write to {path}:\n{exc}")

    def get_session(self, panel: ChatPanel, reset: bool) -> ChatSession:
        session = self.sessions.get(panel)
        if reset or session is None:
            session = panel.build_session()
            self.sessions[panel] = session
        return session

    def drain_user_messages(self, conversation: list[str]) -> None:
        while True:
            try:
                message = self.user_messages.get_nowait()
            except queue.Empty:
                return
            conversation.append(f"User: {message}")
            self.after(0, self.global_view.append_message, "You", message)
            self.after(0, self.log_event, f"User joined the conversation: {message}")

    def _manual_worker(self, panel: ChatPanel, session: ChatSession, prompt: str) -> None:
        try:
            response = session.send(prompt)
            self.after(0, self.display_message, panel, session.name, response)
            self.after(0, self.status_var.set, "Ready")
        except ChatError as exc:
            self.after(0, self.show_worker_error, str(exc))
        finally:
            self.after(0, self.finish_work)

    @staticmethod
    def build_group_prompt(
        topic: str,
        conversation: list[str],
        speaker_name: str,
        recent_limit: int = 30,
    ) -> str:
        recent_messages = "\n".join(conversation[-recent_limit:])
        return (
            "You are participating in a live group discussion. Every participant can see the "
            "same recent conversation and may contribute when useful. Add only new information, "
            "constructive questions, or a clear response. Do not repeat another participant. "
            f"Reply with exactly PASS if {speaker_name} has nothing useful to add.\n\n"
            f"Topic: {topic}\n\nRecent conversation:\n{recent_messages or '(no contributions yet)'}"
        )

    @staticmethod
    def is_pass_response(response: str) -> bool:
        normalized = response.strip().upper().rstrip(".! ")
        return normalized in {"PASS", "[PASS]", "NO CONTRIBUTION", "NO RESPONSE"}

    def _self_chat_worker(self, topic: str, rounds: int) -> None:
        panels = tuple(self.panels)
        conversation = [f"Topic: {topic}"]
        concurrency = min(
            int(self.config["chat"]["max_concurrent_requests"]),
            len(panels),
        )
        try:
            round_index = 0
            while rounds == 0 or round_index < rounds:
                if self.stop_event.is_set():
                    break
                self.drain_user_messages(conversation)
                ordered_panels = [
                    panels[(round_index + offset) % len(panels)]
                    for offset in range(len(panels))
                ]

                for batch_start in range(0, len(ordered_panels), concurrency):
                    if self.stop_event.is_set():
                        break
                    self.drain_user_messages(conversation)
                    batch = ordered_panels[batch_start : batch_start + concurrency]
                    batch_conversation = list(conversation)
                    round_label = "unlimited" if rounds == 0 else str(rounds)
                    names = ", ".join(self.sessions[panel].name for panel in batch)
                    self.after(
                        0,
                        self.status_var.set,
                        f"Round {round_index + 1}/{round_label}: waiting for {names}...",
                    )

                    futures = {}
                    with ThreadPoolExecutor(max_workers=len(batch)) as executor:
                        for panel in batch:
                            session = self.sessions[panel]
                            session.reset()
                            group_prompt = self.build_group_prompt(
                                topic,
                                batch_conversation,
                                session.name,
                                int(self.config["chat"]["recent_messages_per_request"]),
                            )
                            futures[executor.submit(session.send, group_prompt)] = panel

                        responses = {}
                        for future in as_completed(futures):
                            panel = futures[future]
                            session = self.sessions[panel]
                            try:
                                responses[panel] = (session, future.result())
                            except ChatTimeoutError as exc:
                                responses[panel] = (session, exc)

                    for panel in batch:
                        session, result = responses[panel]
                        if isinstance(result, ChatTimeoutError):
                            self.after(
                                0,
                                self.display_message,
                                panel,
                                session.name,
                                f"TIMED OUT: {result}",
                                "system",
                                False,
                            )
                            continue
                        if self.is_pass_response(result):
                            self.after(0, self.display_message, panel, session.name, "PASS", "system")
                            continue

                        conversation.append(f"{session.name}: {result}")
                        self.after(0, self.display_message, panel, session.name, result)

                round_index += 1

            status = "Stopped" if self.stop_event.is_set() else "Conversation complete"
            self.after(0, self.status_var.set, status)
            self.after(0, self.display_event, status)
        except ChatError as exc:
            self.after(0, self.show_worker_error, str(exc))
        finally:
            self.after(0, self.finish_work)

    def finish_work(self) -> None:
        self.group_chat_running = False
        self.set_busy(False)

    def set_busy(self, busy: bool) -> None:
        for panel in self.panels:
            panel.set_busy(busy)
        self.participant_dropdown.configure(state="disabled" if busy else "readonly")
        self.start_button.configure(state="disabled" if busy else "normal")
        self.stop_button.configure(state="normal" if busy else "disabled")

    def show_worker_error(self, message: str) -> None:
        self.status_var.set("Request failed")
        self.display_event(f"Request failed: {message}")
        messagebox.showerror("AI request failed", message)

    def open_web_chat(self) -> None:
        base_url = self.panels[0].endpoint_var.get().strip().rstrip("/")
        webbrowser.open(f"{base_url}/#/")

    def close(self) -> None:
        self.stop_event.set()
        self.destroy()


def main() -> None:
    AIChatApp().mainloop()


if __name__ == "__main__":
    main()
