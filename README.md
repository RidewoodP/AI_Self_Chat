# AI Chat Room

A compact Python/Tkinter desktop app for 2 to 6 independent AI chat sessions. It can alternate responses among all active participants so the AIs converse with one another.

## Requirements

- Python 3.11 or newer
- A running OpenAI-compatible local model server with `/v1/chat/completions`
- The default server URL is `http://127.0.0.1:8000`

No third-party runtime packages are required.

## Run

From `AI_Chat`:

```powershell
python app.py
```

Or install the project and use its command entry point:

```powershell
python -m pip install -e .
ai-chat
```

## Use

- Use the **AI participants** dropdown to select between 2 and 6 AI panes.
- Configure each AI pane with its own name, server URL, optional model ID, and role/persona.
- Each AI pane shows only that participant's own prompts and replies; the **Global conversation** pane shows all messages and status events.
- Each request uses a 20,000-token total budget, reserving 8,192 tokens for output, with `reasoning_effort: high` and the maximum OpenAI-compatible temperature of `2.0`.
- Context is conservatively estimated and trimmed from oldest history first. Oversized system instructions or prompts are also trimmed so they remain within the reserved input budget.
- Type in any pane and select **Send**, or press `Ctrl+Enter`.
- Use the chat box below **Global conversation** to add your own message. Select **Add to conversation** or press `Ctrl+Enter`.
- If a group discussion is active, your message is queued and shared after the AI currently responding finishes. If the group is idle, one fresh round is started so every AI can respond to you.
- To start an open AI group discussion, enter a starting topic, choose the number of rounds, and select **Start conversation**. In every round, all active participants receive the shared transcript and choose whether to contribute. They can reply with `PASS` when they have nothing useful to add.
- Participant calls are made sequentially to protect a local llama.cpp server from overload. Set rounds to `0` to continue without a limit until you select **Stop**.
- Select **Stop** to stop before the next participant request. A response already in progress completes before stopping.
- Enable **Log all output** to append prompts, responses, system notices, errors, start/stop events, and completion status to the selected file.
- Use **Choose log...** to select a `.log` or `.txt` destination. Logging is off by default and appends to the file rather than replacing it.
- Select **Open Web Chat** to open the server's `/#/` chat interface in the browser.

Each AI pane displays only its own conversation while maintaining independent configuration and session state. The global pane displays the shared conversation in chronological order. Each server URL may point to the same or a different OpenAI-compatible server. Open discussion is polling-based: the app gives each participant regular opportunities to respond, because a local HTTP model server does not independently interrupt the conversation.

## Test

```powershell
python -m unittest discover -s tests -v
```
