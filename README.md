# AI Chat Room

A compact Python/Tkinter desktop app for 2 or more independent AI chat sessions, limited by the configured `max_chatters` value. It can alternate responses among all active participants so the AIs converse with one another.

## Requirements

- Python 3.11 or newer with Tkinter support
- A graphical desktop session (`DISPLAY` or Wayland on Linux)
- A running OpenAI-compatible local model server with `/v1/chat/completions`
- The default server URL is `http://127.0.0.1:8000`

No third-party Python runtime packages are required. Windows Python distributions normally include Tkinter. Some Linux distributions package it separately:

```bash
# Debian/Ubuntu
sudo apt install python3-tk

# Fedora
sudo dnf install python3-tkinter

# Arch Linux
sudo pacman -S tk
```

## Configuration

The app reads `config.json` from the same directory as `app.py`. A missing, partial, or invalid file falls back to the built-in defaults; malformed JSON is reported in a warning dialog. The `_comments` object inside `config.json` documents every supported setting and is ignored by the loader.

The configuration covers window sizing, participant limits and defaults, the starting topic and rounds, AI endpoint/model and generation limits, logging, and per-participant overrides. `MIN_CHATTERS` remains fixed at 2. To keep local server paths or sensitive settings private, replace or omit values as needed; do not commit credentials to the repository.

## Run

From the project directory on Windows, Linux, or macOS:

```shell
python app.py
```

Or install the project and use its cross-platform command entry point:

```shell
python -m pip install -e .
ai-self-chat
```

On Linux, a headless server without a graphical session can run tests and the API client, but cannot display the Tkinter window.

## Use

- Use the **AI participants** dropdown to select between 2 and the configured `chat.max_chatters` limit.
- Configure each AI pane with its own name, server URL, optional model ID, and role/persona.
- Each AI pane shows only that participant's own prompts and replies; the **Global conversation** pane shows all messages and status events.
- Each request uses a 20,000-token total budget, reserving 8,192 tokens for output, with `reasoning_effort: high` and the maximum OpenAI-compatible temperature of `2.0`.
- Context is conservatively estimated and trimmed from oldest history first. Oversized system instructions or prompts are also trimmed so they remain within the reserved input budget.
- Type in any pane and select **Send**, or press `Ctrl+Enter`.
- Use the chat box below **Global conversation** to add your own message. Select **Add to conversation** or press `Ctrl+Enter`.
- If a group discussion is active, your message is queued and shared after the AI currently responding finishes. If the group is idle, one fresh round is started so every AI can respond to you.
- To start an open AI group discussion, enter a starting topic, choose the number of rounds, and select **Start conversation**. Every chatter is given the immediately previous shared message and must answer, ask a relevant follow-up, agree with a reason, disagree with a reason, or add relevant information. A chatter may reply with `PASS` only when none of those responses is useful or possible.
- Participant calls run in bounded concurrent batches. Choose `1` through `6` from the **Concurrent requests** dropdown; `chat.max_concurrent_requests` controls its startup value. Values above `2` display a warning and may adversely affect the AI server. Within each batch, chatter requests begin at randomized times bounded to two seconds, based on participant count and concurrency, so they do not all start together. Participants in one batch see the same prior transcript, and completed responses are merged in arrival order before the next batch.
- If one participant exceeds `ai.timeout_seconds`, the app records the timeout in the UI, skips that response, and continues. Timeout notices are not written to log files. Other request failures still stop the group because they may affect the shared server or request format. Set rounds to `0` to continue without a limit until you select **Stop**.
- Select **Stop** to stop before the next participant request. A response already in progress completes before stopping.
- Enable **Log all output** to append prompts, responses, system notices, errors, start/stop events, and completion status to the selected file.
- Use **Choose log...** to select a `.log` or `.txt` destination. Logging is off by default and appends to the file rather than replacing it.
- Select **Open Web Chat** to open the server's `/#/` chat interface in the browser.

Each AI pane displays only its own conversation while maintaining independent configuration and session state. The global pane displays the shared conversation in chronological order. Each server URL may point to the same or a different OpenAI-compatible server. Open discussion is polling-based: the app gives each participant regular opportunities to respond, because a local HTTP model server does not independently interrupt the conversation.

## Test

```shell
python -m unittest discover -s tests -v
```
