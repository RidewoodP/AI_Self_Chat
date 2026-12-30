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

Below is a concise reference of the most common configuration options along with their default values. For a full list, see the `_comments` section in the bundled `config.json`.

| Section | Setting | Default | Description |
|---------|---------|---------|-------------|
| **window** | `title` | *AI Chat Room* | Window title shown in the title bar. |
| | `width` | 1100 | Initial window width in pixels. |
| | `height` | 760 | Initial window height in pixels. |
| | `minimum_width` | 820 | Minimum allowed window width in pixels. |
| | `minimum_height` | 580 | Minimum allowed window height in pixels. |
| **chat** | `max_chatters` | 6 | Maximum selectable AI participants. |
| | `initial_chatters` | 2 | Initial selected participant count, clamped between 2 and `max_chatters`. |
| | `max_concurrent_requests` | 3 | Initial value for the Concurrent requests dropdown. Runtime choices are 1‑6; values above 2 may adversely affect the AI server. |
| | `starting_topic` | *Discuss whether AI is a pro or con for humanity.* | Text initially shown in the Starting topic field. |
| | `rounds` | 8 | Initial round count. Use 0 for unlimited rounds. |
| | `recent_messages_per_request` | 30 | Maximum number of shared group messages supplied to each AI request. |
| | `max_in_memory_messages` | 500 | Maximum shared conversation entries retained in memory during unlimited chats. |
| | `max_visible_messages` | 500 | Maximum messages retained in each visible transcript before older UI entries are removed. |
| | `chatter_log_height` | 14 | Initial chatter log height in text rows. Dragging any chatter log divider updates every chatter log to the same height. |
| **ai** | `base_url` | *http://127.0.0.1:8000* | Default OpenAI‑compatible server URL for every participant. |
| | `model` | *(empty string)* | Optional default model ID sent to the server; use an empty string for server default. |
| | `timeout_seconds` | 30 | Maximum seconds to wait for one AI response. A timed‑out participant is skipped and the group moves to the next participant. |
| | `max_context_tokens` | 20000 | Maximum estimated total context tokens per request. |
| | `max_output_tokens` | 8192 | Tokens reserved for each AI response; must be below `max_context_tokens`. |
| | `temperature` | 2.0 | Sampling temperature from 0.0 to 2.0. |
| | `reasoning_effort` | *low* | Reasoning effort: low, medium, or high where supported by the server. |
| **logging** | `enabled` | false | Start with output logging enabled when true. |
| | `path` | *ai_chat.log* | Log file path. Relative paths are resolved beside config.json. |
| | `max_bytes` | 5000000 | Rotate the log when it reaches this byte size. |
| | `backups` | 3 | Number of rotated log files to retain. Use 0 to restart the log when max_bytes is reached. |
| **participants** | *(array)* | See bundled example | Optional ordered array of participant defaults. Omitted entries use generated names and a neutral persona. Each entry may override any of the `ai.*` settings for that participant. |

The configuration covers window sizing, participant limits and defaults, the starting topic and rounds, AI endpoint/model and generation limits, logging, and per‑participant overrides. `MIN_CHATTERS` remains fixed at 2. To keep local server paths or sensitive settings private, replace or omit values as needed; do not commit credentials to the repository.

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
- Drag the divider above the message composer in any AI pane to resize all chatter log windows together. `chat.chatter_log_height` controls their initial height.
- Each request uses the configured token budget and reasoning/temperature settings. Internal `reasoning_content` is never displayed as a final answer; the app reports an error when the server returns no final content.
- Context is conservatively estimated and trimmed from oldest history first. Structured prompt instructions and the immediately previous message are preserved before recent history is trimmed.
- Type in any pane and select **Send**, or press `Ctrl+Enter`.
- Use the chat box below **Global conversation** to add your own message. Select **Add to conversation** or press `Ctrl+Enter`.
- If a group discussion is active, your message is queued and shared after the AI currently responding finishes. If the group is idle, one fresh round is started so every AI can respond to you.
- To start an open AI group discussion, enter a starting topic, choose the number of rounds, and select **Start conversation**. Every chatter is given the immediately previous shared message and must answer, ask a relevant follow-up, agree with a reason, disagree with a reason, or add relevant information. A chatter may reply with `PASS` only when none of those responses is useful or possible.
- Participant calls run in bounded concurrent batches. Choose `1` through `6` from the **Concurrent requests** dropdown; `chat.max_concurrent_requests` controls its startup value. Values above `2` display a warning and may adversely affect the AI server. Within each batch, chatter requests begin at randomized times bounded to two seconds, based on participant count and concurrency, so they do not all start together. Participants in one batch see the same prior transcript, and completed responses are merged in arrival order before the next batch.
- If one participant exceeds `ai.timeout_seconds`, the app records the timeout in the UI, skips that response, and continues. Timeout notices are not written to log files. Other request failures still stop the group because they may affect the shared server or request format. Set rounds to `0` to continue without a limit until you select **Stop**.
- Select **Pause** to stop new participants from starting while keeping the current round, transcript, queued user messages, and completed responses intact. Active requests may finish; their UI updates are held until **Resume**.
- Select **Resume** to display held responses and continue from the same batch and round.
- Select **Stop** to stop before the next participant request. A response already in progress completes before stopping.
- Enable **Log all output** to append prompts, responses, system notices, errors, start/stop events, and completion status to the selected file. Timeout notices remain UI-only and are not logged.
- Use **Choose log...** to select a `.log` or `.txt` destination. Logging is off by default. Logs rotate at `logging.max_bytes` and retain `logging.backups` older files.

Each AI pane displays only its own conversation while maintaining independent configuration and session state. The global pane displays the shared conversation in completion order. Visible transcripts and in-memory shared history are bounded by `chat.max_visible_messages` and `chat.max_in_memory_messages`, so unlimited rounds do not grow without limit.

Worker threads enqueue UI updates for the Tkinter main thread. Pending requests are cancelled when Stop is selected; an already-running HTTP request is allowed to reach its server timeout. Delayed chatters rebuild their prompt from the latest shared conversation immediately before starting, so newly completed replies are included whenever possible. Each server URL may point to the same or a different OpenAI-compatible server. Open discussion is polling-based because a local HTTP model server does not independently interrupt the conversation.

## Test

```shell
python -m unittest discover -s tests -v
```
