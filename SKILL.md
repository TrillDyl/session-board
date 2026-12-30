---
name: session-board
description: Open the local Session Board for Claude and Codex chats, project activity, agent prompts and responses.
argument-hint: "[project name | all | demo]"
---

# Session Board

Open the board in the built-in browser with preview_start if available, otherwise use the available browser.

- No argument opens http://127.0.0.1:47615/?project=<URL-encoded absolute main repository folder>
- All opens http://127.0.0.1:47615/?project=all
- Demo opens http://127.0.0.1:47615/?demo
- For a named project, use its URL-encoded name as the project parameter.

Reply with one short line. The login service reads sessions automatically. On Windows, encode the full drive path including the colon and backslashes. If the board is offline, check the user Startup shortcut or run the installed Windows launcher using Python from the session-board folder under the Claude configuration directory. On macOS, if the page fails to load, run `launchctl kickstart gui/$(id -u)/local.session-board` and try again. Avoid printing transcript data.
