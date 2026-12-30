from __future__ import annotations

import queue
import random
import re
import shutil
import sys
import threading
import tkinter as tk
from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import Callable

from chat_client import (
    ChatError,
    ChatResponseFormatError,
    ChatSession,
    ChatTimeoutError,
)
from config import load_config


MIN_CHATTERS = 2
MAX_CHATTERS = 6
CHATTER_START_DELAY_MAX_SECONDS = 2.0
CONFIG_PATH = Path(__file__).with_name("config.json")
DEFAULT_CONFIG_PATH = Path(__file__).with_name("config_default.json")


class ChatPanel(ttk.LabelFrame):
    def __init__(
        self,
        master: tk.Misc,
        title: str,
        default_persona: str,
        default_base_url: str,
        default_model: str,
        session_defaults: dict[str, object],
        visible_message_limit: int,
        log_height: int,
        on_send: Callable[["ChatPanel"], None],
        on_log: Callable[["ChatPanel", str, str], None],
        on_log_resize: Callable[["ChatPanel"], None],
    ) -> None:
        super().__init__(master, text=title, padding=10)
        self.on_send = on_send
        self.on_log = on_log
        self.session_defaults = session_defaults
        self.visible_message_limit = visible_message_limit
        self.messages: deque[tuple[str, str, str | None]] = deque()

        self.name_var = tk.StringVar(value=title)
        self.endpoint_var = tk.StringVar(value=default_base_url)
        self.model_var = tk.StringVar(value=default_model)
        self.persona_var = tk.StringVar(value=default_persona)

        status_header = ttk.Frame(self)
        status_header.pack(fill="x", pady=(0, 6))
        self.status_light = tk.Canvas(
            status_header,
            width=14,
            height=14,
            highlightthickness=0,
            background="#d9d9d9",
        )
        self.status_light.pack(side="left", padx=(0, 6))
        self.status_label = ttk.Label(status_header, text="Idle")
        self.status_label.pack(side="left")
        self.set_status("idle")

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

        self.log_pane = ttk.PanedWindow(self, orient="vertical")
        self.log_pane.pack(fill="both", expand=True, pady=(10, 0))
        self.transcript = scrolledtext.ScrolledText(
            self.log_pane,
            height=log_height,
            wrap="word",
            state="disabled",
            padx=8,
            pady=8,
        )
        self.log_pane.add(self.transcript, weight=1)
        self.transcript.tag_configure("speaker", font=("TkDefaultFont", 9, "bold"))
        self.transcript.tag_configure("system", foreground="#666666", font=("TkDefaultFont", 9, "italic"))

        composer = ttk.Frame(self.log_pane)
        composer.columnconfigure(0, weight=1)
        self.log_pane.add(composer, weight=0)
        self.input = tk.Text(composer, height=3, wrap="word")
        self.input.grid(row=0, column=0, sticky="ew")
        self.input.bind("<Control-Return>", self._send_from_shortcut)
        self.send_button = ttk.Button(composer, text="Send", command=lambda: self.on_send(self))
        self.send_button.grid(row=0, column=1, sticky="ns", padx=(8, 0))
        self.on_log_resize = on_log_resize
        self.log_resize_after: str | None = None
        self.log_pane.bind("<B1-Motion>", self.schedule_log_resize, add="+")
        self.log_pane.bind("<ButtonRelease-1>", self.schedule_log_resize, add="+")

    def schedule_log_resize(self, event: tk.Event[tk.Misc]) -> None:
        if self.log_resize_after is not None:
            self.after_cancel(self.log_resize_after)
        self.log_resize_after = self.after_idle(self.apply_log_resize)

    def apply_log_resize(self) -> None:
        self.log_resize_after = None
        self.on_log_resize(self)

    def log_height_pixels(self) -> int:
        return int(self.log_pane.sashpos(0))

    def set_log_height_pixels(self, height: int) -> None:
        self.log_pane.sashpos(0, max(0, height))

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
        removed = None
        self.messages.append((speaker, message, tag))
        if len(self.messages) > self.visible_message_limit:
            removed = self.messages.popleft()

        self.transcript.configure(state="normal")
        if removed is not None:
            removed_text = f"{removed[0]}: {removed[1]}\n\n"
            self.transcript.delete("1.0", f"1.0 + {len(removed_text)} chars")
        self.transcript.insert("end", f"{speaker}: ", "speaker")
        self.transcript.insert("end", f"{message}\n\n", tag)
        self.transcript.see("end")
        self.transcript.configure(state="disabled")
        if log_output:
            self.on_log(self, speaker, message)

    def append_system_message(self, message: str, log_output: bool = True) -> None:
        self.append_message("System", message, "system", log_output)

    def clear(self) -> None:
        self.messages.clear()
        self.transcript.configure(state="normal")
        self.transcript.delete("1.0", "end")
        self.transcript.configure(state="disabled")

    def take_input(self) -> str:
        value = self.input.get("1.0", "end").strip()
        if value:
            self.input.delete("1.0", "end")
        return value

    def set_status(self, status: str) -> None:
        colors = {
            "thinking": ("#22a447", "Thinking"),
            "done": ("#c43d3d", "No more to say"),
            "timeout": ("#d97706", "Timed out"),
            "idle": ("#9a9a9a", "Idle"),
            "ready": ("#6b7280", "Ready"),
        }
        color, label = colors.get(status, colors["idle"])
        self.status_light.delete("all")
        self.status_light.create_oval(2, 2, 12, 12, fill=color, outline=color)
        self.status_label.configure(text=label)

    def set_busy(self, busy: bool) -> None:
        self.send_button.configure(state="disabled" if busy else "normal")

    def _send_from_shortcut(self, event: tk.Event[tk.Misc]) -> str:
        self.on_send(self)
        return "break"


class TranscriptView(ttk.LabelFrame):
    def __init__(self, master: tk.Misc, title: str, visible_message_limit: int) -> None:
        super().__init__(master, text=title, padding=10)
        self.visible_message_limit = visible_message_limit
        self.messages: deque[tuple[str, str, str | None]] = deque()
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
        removed = None
        self.messages.append((speaker, message, tag))
        if len(self.messages) > self.visible_message_limit:
            removed = self.messages.popleft()

        self.transcript.configure(state="normal")
        if removed is not None:
            removed_text = f"{removed[0]}: {removed[1]}\n\n"
            self.transcript.delete("1.0", f"1.0 + {len(removed_text)} chars")
        self.transcript.insert("end", f"{speaker}: ", "speaker")
        self.transcript.insert("end", f"{message}\n\n", tag)
        self.transcript.see("end")
        self.transcript.configure(state="disabled")

    def clear(self) -> None:
        self.messages.clear()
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
        self.resume_event = threading.Event()
        self.resume_event.set()
        self.worker: threading.Thread | None = None
        self.closing = False
        self.group_chat_running = False
        self.user_messages: queue.Queue[str] = queue.Queue()
        self.ui_events: queue.Queue[tuple[Callable[..., object], tuple[object, ...]]] = queue.Queue()
        self.sessions: dict[ChatPanel, ChatSession] = {}
        self.status_var = tk.StringVar(value="Ready")
        self.log_enabled = tk.BooleanVar(value=bool(self.config["logging"]["enabled"]))
        self.log_path = tk.StringVar(value=str(self.config["logging"]["path"]))
        self.log_lock = threading.Lock()

        heading = ttk.Frame(self, padding=(12, 12, 12, 4))
        heading.pack(fill="x")
        ttk.Label(heading, text="AI Chat Room", font=("TkHeadingFont", 18, "bold")).pack(anchor="w")
        heading_controls = ttk.Frame(heading)
        heading_controls.pack(anchor="w", pady=(6, 0))
        self.min_chatters = MIN_CHATTERS
        self.max_chatters = int(self.config["chat"]["max_chatters"])
        self.participant_count = tk.IntVar(value=int(self.config["chat"]["initial_chatters"]))
        self.participant_dropdown = ttk.Combobox(
            heading_controls,
            values=tuple(range(self.min_chatters, self.max_chatters + 1)),
            textvariable=self.participant_count,
            width=4,
            state="readonly",
        )
        self.participant_dropdown.bind("<<ComboboxSelected>>", self.change_participant_count)

        self.concurrent_requests = tk.IntVar(
            value=min(
                int(self.config["chat"]["max_concurrent_requests"]),
                self.participant_count.get(),
            )
        )
        self.concurrent_dropdown = ttk.Combobox(
            heading_controls,
            values=(1, 2, 3, 4, 5, 6),
            textvariable=self.concurrent_requests,
            width=4,
            state="readonly",
        )
        ttk.Label(heading_controls, text="AI participants").pack(side="left", padx=(0, 6))
        self.participant_dropdown.pack(side="left", padx=(0, 14))
        ttk.Label(heading_controls, text="Concurrent requests").pack(side="left", padx=(0, 6))
        self.concurrent_dropdown.pack(side="left")

        self.concurrency_warning = ttk.Label(
            heading_controls,
            text="More than 2 may adversely affect the AI server.",
            foreground="#a33a00",
        )

        self.concurrency_warning.pack(side="left", padx=(14, 0))
        self.concurrent_dropdown.bind("<<ComboboxSelected>>", self.change_concurrency)
        self.update_concurrency_warning()

        chat_area = ttk.PanedWindow(self, orient="vertical")
        chat_area.pack(fill="both", expand=True, padx=12, pady=8)
        self.global_view = TranscriptView(
            chat_area,
            "Global conversation",
            int(self.config["chat"]["max_visible_messages"]),
        )
        chat_area.add(self.global_view, weight=2)
        user_composer = ttk.Frame(self.global_view)
        user_composer.pack(fill="x", pady=(8, 0))
        user_composer.columnconfigure(0, weight=1)
        self.user_input = tk.Text(user_composer, height=2, wrap="word")
        self.user_input.grid(row=0, column=0, sticky="ew")
        self.user_input.bind("<Control-Return>", self._send_user_message_shortcut)
        self.user_send_button = ttk.Button(user_composer, text="Add to conversation", command=self.send_user_message)
        self.user_send_button.grid(row=0, column=1, sticky="ns", padx=(8, 0))

        self.panes = ttk.PanedWindow(chat_area, orient="horizontal")
        chat_area.add(self.panes, weight=2)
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
        self.pause_button = ttk.Button(
            controls,
            text="Pause",
            command=self.pause_or_resume,
            state="disabled",
        )
        self.pause_button.grid(row=0, column=5, padx=(0, 6))
        self.stop_button = ttk.Button(controls, text="Stop", command=self.stop_work, state="disabled")
        self.stop_button.grid(row=0, column=6)

        ttk.Checkbutton(controls, text="Log all output", variable=self.log_enabled).grid(
            row=1, column=0, sticky="w", padx=(0, 8), pady=(10, 0)
        )
        ttk.Entry(controls, textvariable=self.log_path).grid(
            row=1, column=1, columnspan=3, sticky="ew", padx=(0, 8), pady=(10, 0)
        )
        ttk.Button(controls, text="Choose log...", command=self.choose_log_file).grid(
            row=1, column=4, columnspan=2, sticky="ew", pady=(10, 0)
        )
        self.settings_summary = tk.StringVar()
        ttk.Label(
            controls,
            textvariable=self.settings_summary,
            foreground="#555555",
        ).grid(row=2, column=0, columnspan=6, sticky="w", pady=(8, 0))
        self.update_settings_summary()

        ttk.Label(self, textvariable=self.status_var, anchor="w").pack(fill="x", padx=12, pady=(0, 10))
        self.protocol("WM_DELETE_WINDOW", self.close)
        if self.config_warnings:
            self.after(0, self.show_config_warning)
        self.after(25, self.poll_ui_events)

    def queue_ui(self, callback: Callable[..., object], *args: object) -> None:
        if not self.closing:
            self.ui_events.put((callback, args))

    def poll_ui_events(self) -> None:
        if self.closing:
            return
        try:
            while True:
                callback, args = self.ui_events.get_nowait()
                try:
                    callback(*args)
                except Exception as exc:
                    self.status_var.set(f"UI update failed: {exc}")
        except queue.Empty:
            pass
        if not self.closing:
            self.after(25, self.poll_ui_events)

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
                int(self.config["chat"]["max_visible_messages"]),
                int(self.config["chat"]["chatter_log_height"]),
                self.send_manually,
                self.log_message,
                self.sync_chatter_log_heights,
            )
            self.panels.append(panel)
            self.panes.add(panel, weight=1)

    def sync_chatter_log_heights(self, source: ChatPanel) -> None:
        height = source.log_height_pixels()
        for panel in self.panels:
            if panel is not source:
                panel.set_log_height_pixels(height)

    def show_config_warning(self) -> None:
        messagebox.showwarning("Configuration warning", "\n\n".join(self.config_warnings))

    def change_participant_count(self, event: tk.Event[tk.Misc]) -> None:
        if self.worker and self.worker.is_alive():
            self.participant_dropdown.set(str(len(self.panels)))
            return
        self.rebuild_panels(self.participant_count.get())
        selected = min(self.concurrent_requests.get(), len(self.panels))
        self.concurrent_requests.set(max(1, selected))
        self.update_concurrency_warning()
        self.update_settings_summary()
        self.status_var.set(f"Ready for {len(self.panels)} AI participants")

    def change_concurrency(self, event: tk.Event[tk.Misc]) -> None:
        self.concurrent_requests.set(min(self.concurrent_requests.get(), len(self.panels)))
        self.update_concurrency_warning()
        self.update_settings_summary()

    def update_settings_summary(self) -> None:
        if not hasattr(self, "settings_summary"):
            return
        self.settings_summary.set(
            f"Per AI: {self.config['ai']['max_context_tokens']:,} context | "
            f"{self.config['ai']['max_output_tokens']:,} output tokens | "
            f"{self.config['ai']['reasoning_effort']} reasoning | "
            f"temperature {self.config['ai']['temperature']} | "
            f"concurrent requests {self.concurrent_requests.get()}"
        )

    def update_concurrency_warning(self) -> None:
        self.concurrency_warning.pack_forget()
        if self.concurrent_requests.get() > 2:
            self.concurrency_warning.pack(side="right", padx=(0, 6), after=self.concurrent_dropdown)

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
        self.resume_event.set()
        self.pause_button.configure(text="Pause")
        self.group_chat_running = True
        self.set_busy(True)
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
        panel.set_status("thinking")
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
        self.resume_event.set()
        self.pause_button.configure(text="Pause")
        self.group_chat_running = True
        self.set_busy(True)
        self.worker = threading.Thread(
            target=self._self_chat_worker,
            args=(topic, turns),
            daemon=True,
        )
        self.worker.start()

    def pause_or_resume(self) -> None:
        if not self.group_chat_running:
            return
        if self.resume_event.is_set():
            self.resume_event.clear()
            self.pause_button.configure(text="Resume")
            self.status_var.set("Paused. Active requests may finish; no new requests will start.")
        else:
            self.resume_event.set()
            self.pause_button.configure(text="Pause")
            self.status_var.set("Resuming conversation...")

    def stop_work(self) -> None:
        self.stop_event.set()
        self.resume_event.set()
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
            with self.log_lock:
                self.rotate_log_if_needed(path)
                with path.open("a", encoding="utf-8") as log_file:
                    log_file.write(f"{timestamp} {message}\n")
        except OSError as exc:
            self.log_enabled.set(False)
            messagebox.showerror("Logging failed", f"Could not write to {path}:\n{exc}")

    def rotate_log_if_needed(self, path: Path) -> None:
        max_bytes = int(self.config["logging"]["max_bytes"])
        backups = int(self.config["logging"]["backups"])
        if not path.exists() or path.stat().st_size < max_bytes:
            return
        if backups == 0:
            path.unlink()
            return
        for index in range(backups, 0, -1):
            destination = path.with_name(f"{path.name}.{index}")
            source = path.with_name(f"{path.name}.{index - 1}") if index > 1 else path
            if destination.exists():
                destination.unlink()
            if source.exists():
                source.replace(destination)

    def get_session(self, panel: ChatPanel, reset: bool) -> ChatSession:
        session = self.sessions.get(panel)
        if reset or session is None:
            session = panel.build_session()
            self.sessions[panel] = session
        return session

    def trim_conversation(self, conversation: list[str]) -> None:
        limit = int(self.config["chat"]["max_in_memory_messages"])
        if len(conversation) <= limit or not conversation:
            return
        if conversation[0].startswith("Topic: "):
            conversation[:] = [conversation[0], *conversation[-(limit - 1) :]]
        else:
            conversation[:] = conversation[-limit:]

    def drain_user_messages(self, conversation: list[str]) -> None:
        while True:
            try:
                message = self.user_messages.get_nowait()
            except queue.Empty:
                return
            conversation.append(f"User: {message}")
            self.trim_conversation(conversation)
            self.queue_ui(self.global_view.append_message, "You", message)
            self.queue_ui(self.log_event, f"User joined the conversation: {message}")

    def _manual_worker(self, panel: ChatPanel, session: ChatSession, prompt: str) -> None:
        try:
            response = session.send(prompt)
            self.queue_ui(self.display_message, panel, session.name, response)
            self.queue_ui(panel.set_status, "ready")
            self.queue_ui(self.status_var.set, "Ready")
        except ChatTimeoutError:
            self.queue_ui(panel.set_status, "timeout")
            self.queue_ui(self.status_var.set, f"{session.name} timed out.")
        except ChatError as exc:
            self.queue_ui(panel.set_status, "ready")
            self.queue_ui(self.show_worker_error, str(exc))
        finally:
            self.queue_ui(self.finish_work)

    @staticmethod
    def build_group_prompt(
        topic: str,
        conversation: list[str],
        speaker_name: str,
        recent_limit: int = 30,
        speaker_role: str = "",
    ) -> str:
        previous_message = conversation[-1] if conversation else f"Topic: {topic}"
        recent_messages = "\n".join(conversation[-recent_limit:])
        return (
            "You are participating in a live group discussion. Respond directly to the previous "
            "message. Choose exactly one response mode that fits: answer a question, ask a relevant "
            "follow-up question, agree with a reason, disagree with a reason, or add relevant "
            "information. Do not repeat or rephrase the previous message or any recent statement. "
            "Do not merely summarise the conversation. Keep the response brief and state what is "
            "new. If a useful response would repeat existing content, reply with exactly PASS; "
            f"otherwise do not use PASS.\n\n"
            f"Your name: {speaker_name}\n"
            f"Your role: {speaker_role.strip() or 'A helpful, independent group participant.'}\n"
            "Follow your role when choosing what to answer, question, support, challenge, or add. "
            "Do not sound like every other participant.\n\n"
            f"Topic: {topic}\n"
            f"Previous message to address:\n{previous_message}\n\n"
            f"Recent conversation:\n{recent_messages or '(no contributions yet)'}"
        )

    @staticmethod
    def remove_self_name_prefix(response: str, speaker_name: str) -> str:
        name = re.escape(speaker_name.strip())
        if not name:
            return response.strip()
        prefix_pattern = (
            rf"^\s*(?:\[\s*)?{name}(?:\s*\])?\s*"
            r"(?:says\s*:?|:\s*|-\s*)"
        )
        return re.sub(prefix_pattern, "", response, count=1, flags=re.IGNORECASE).strip()

    @staticmethod
    def is_pass_response(response: str) -> bool:
        normalized = response.strip().upper().rstrip(".! ")
        return normalized in {"PASS", "[PASS]", "NO CONTRIBUTION", "NO RESPONSE"}

    @staticmethod
    def is_repeated_response(response: str, conversation: list[str]) -> bool:
        def normalized_words(text: str) -> set[str]:
            return set(re.findall(r"[a-z0-9]+", text.casefold()))

        candidate = response.casefold().strip()
        if not candidate:
            return True

        candidate_words = normalized_words(candidate)
        for prior in conversation[-8:]:
            prior_text = prior.partition(":")[2].strip() or prior
            normalized_prior = prior_text.casefold().strip()
            if candidate == normalized_prior:
                return True
            if SequenceMatcher(None, candidate, normalized_prior).ratio() >= 0.88:
                return True

            prior_words = normalized_words(normalized_prior)
            if candidate_words and prior_words:
                overlap = len(candidate_words & prior_words) / len(candidate_words | prior_words)
                new_words = candidate_words - prior_words
                if overlap >= 0.75 and len(new_words) <= 2:
                    return True
        return False

    def wait_until_resumed(self) -> bool:
        while not self.resume_event.is_set():
            if self.stop_event.wait(0.05):
                return False
        return not self.stop_event.is_set()

    def _send_group_request(
        self,
        panel: ChatPanel,
        session: ChatSession,
        topic: str,
        conversation: list[str],
        conversation_lock: threading.Lock,
        delay_seconds: float,
    ) -> str | None:
        if self.stop_event.wait(delay_seconds) or not self.wait_until_resumed():
            return None
        session.reset()
        with conversation_lock:
            prompt = self.build_group_prompt(
                topic,
                list(conversation),
                session.name,
                int(self.config["chat"]["recent_messages_per_request"]),
                session.system_prompt,
            )
        self.queue_ui(panel.set_status, "thinking")
        return session.send(prompt)

    def _self_chat_worker(self, topic: str, rounds: int) -> None:
        panels = tuple(self.panels)
        conversation = [f"Topic: {topic}"]
        conversation_lock = threading.Lock()
        concurrency = min(
            self.concurrent_requests.get(),
            len(panels),
        )
        start_window = min(
            CHATTER_START_DELAY_MAX_SECONDS,
            max(0.25, len(panels) / concurrency),
        )
        deferred_updates: list[tuple[Callable[..., object], tuple[object, ...]]] = []

        def queue_group_update(callback: Callable[..., object], *args: object) -> None:
            if self.resume_event.is_set():
                self.queue_ui(callback, *args)
            else:
                deferred_updates.append((callback, args))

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
                    if not self.wait_until_resumed():
                        break
                    self.drain_user_messages(conversation)
                    for callback, args in deferred_updates:
                        self.queue_ui(callback, *args)
                    deferred_updates.clear()
                    batch = ordered_panels[batch_start : batch_start + concurrency]
                    round_label = "unlimited" if rounds == 0 else str(rounds)
                    names = ", ".join(self.sessions[panel].name for panel in batch)
                    self.queue_ui(
                        self.status_var.set,
                        f"Round {round_index + 1}/{round_label}: waiting for {names}...",
                    )

                    futures = {}
                    executor = ThreadPoolExecutor(max_workers=len(batch))
                    try:
                        for panel in batch:
                            session = self.sessions[panel]
                            delay = random.uniform(0.0, start_window)
                            futures[
                                executor.submit(
                                    self._send_group_request,
                                    panel,
                                    session,
                                    topic,
                                    conversation,
                                    conversation_lock,
                                    delay,
                                )
                            ] = panel

                        pending = set(futures)
                        while pending and not self.stop_event.is_set():
                            done, pending = wait(
                                pending,
                                timeout=0.1,
                                return_when=FIRST_COMPLETED,
                            )
                            for future in done:
                                panel = futures[future]
                                session = self.sessions[panel]
                                try:
                                    result = future.result()
                                except (ChatTimeoutError, ChatResponseFormatError) as exc:
                                    result = exc
                                except ChatError:
                                    raise
                                except Exception as exc:
                                    raise ChatError(
                                        f"Unexpected error from {session.name}: {exc}"
                                    ) from exc

                                if result is None:
                                    continue
                                if not isinstance(result, (ChatTimeoutError, ChatResponseFormatError)):
                                    result = self.remove_self_name_prefix(result, session.name)
                                if isinstance(result, ChatTimeoutError):
                                    queue_group_update(panel.set_status, "timeout")
                                    continue
                                if isinstance(result, ChatResponseFormatError):
                                    queue_group_update(panel.set_status, "done")
                                    continue
                                with conversation_lock:
                                    repeated = self.is_repeated_response(result, conversation)
                                if self.is_pass_response(result) or repeated:
                                    queue_group_update(
                                        self.display_message,
                                        panel,
                                        session.name,
                                        "PASS",
                                        "system",
                                    )
                                    queue_group_update(panel.set_status, "done")
                                    continue

                                with conversation_lock:
                                    conversation.append(f"{session.name}: {result}")
                                    self.trim_conversation(conversation)
                                queue_group_update(self.display_message, panel, session.name, result)
                                queue_group_update(panel.set_status, "ready")
                    finally:
                        cancel_pending = self.stop_event.is_set()
                        executor.shutdown(wait=False, cancel_futures=cancel_pending)
                    if self.stop_event.is_set():
                        break

                round_index += 1

            if not self.stop_event.is_set() and deferred_updates:
                if not self.wait_until_resumed():
                    raise ChatError("Conversation stopped while paused.")
                for callback, args in deferred_updates:
                    self.queue_ui(callback, *args)
                deferred_updates.clear()

            status = "Stopped" if self.stop_event.is_set() else "Conversation complete"
            self.queue_ui(self.status_var.set, status)
            self.queue_ui(self.display_event, status)
        except ChatError as exc:
            for panel in panels:
                self.queue_ui(panel.set_status, "ready")
            self.queue_ui(self.show_worker_error, str(exc))
        finally:
            self.queue_ui(self.finish_work)

    def finish_work(self) -> None:
        self.group_chat_running = False
        self.resume_event.set()
        self.pause_button.configure(text="Pause")
        self.set_busy(False)

    def set_busy(self, busy: bool) -> None:
        for panel in self.panels:
            panel.set_busy(busy)
        self.participant_dropdown.configure(state="disabled" if busy else "readonly")
        self.concurrent_dropdown.configure(state="disabled" if busy else "readonly")
        self.start_button.configure(state="disabled" if busy else "normal")
        self.pause_button.configure(state="normal" if self.group_chat_running and busy else "disabled")
        self.stop_button.configure(state="normal" if busy else "disabled")

    def show_worker_error(self, message: str) -> None:
        self.status_var.set("Request failed")
        self.display_event(f"Request failed: {message}")
        messagebox.showerror("AI request failed", message)

    def close(self) -> None:
        self.closing = True
        self.stop_event.set()
        while not self.ui_events.empty():
            self.ui_events.get_nowait()
        self.destroy()


def ensure_config_file() -> None:
    if CONFIG_PATH.exists():
        return
    try:
        shutil.copyfile(DEFAULT_CONFIG_PATH, CONFIG_PATH)
    except FileNotFoundError as exc:
        raise RuntimeError(
            f"Unable to create {CONFIG_PATH.name}: {DEFAULT_CONFIG_PATH.name} is missing."
        ) from exc
    except OSError as exc:
        raise RuntimeError(f"Unable to create {CONFIG_PATH.name}: {exc}") from exc


def main() -> None:
    try:
        ensure_config_file()
        app = AIChatApp()
    except RuntimeError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
    except tk.TclError as exc:
        message = str(exc)
        if "no display name" not in message.lower() and "couldn't connect to display" not in message.lower():
            raise
        print(
            "Unable to start AI Self Chat because no graphical display is available.\n"
            "Run it from a desktop session, set DISPLAY with X11 forwarding, or use "
            "`xvfb-run -a python3 ./app.py` for a virtual display.",
            file=sys.stderr,
        )
        raise SystemExit(1) from None
    app.mainloop()


if __name__ == "__main__":
    main()
