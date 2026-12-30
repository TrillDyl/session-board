# Session Board

A local dashboard for Claude Code and Codex on macOS. See which sessions need a reply, follow agent activity, and read recent responses without switching apps.

![Expandable sessions with fictional projects](sessions.png)

## What you can do

- **Triage conversations** across Claude profiles and Codex projects. Filter by account, project, status or agent activity.
- **Investigate failures** even when the parent session finished successfully. A red badge counts outstanding agent failures. Acknowledge one or all, then use the Acknowledged filter to restore them.
- **Follow progress** through expandable agent prompts, activity, output, token counts and a resizable session preview.
- **Choose your workspace** with expandable sessions, board columns or a compact list. Collapse Filters to save room in a side tab. Press `/` to reopen search.
- **Watch usage** with locally recorded five-hour and weekly limits, reset times where available, and optional alerts.

## Quick start on macOS

You need Python 3.9 or newer, Git, and a modern browser. Claude Desktop or Codex supplies live sessions. You can explore the sample board without either app. No third-party Python packages or API keys are required.

### 1. Download the project

```sh
git clone https://github.com/TrillDyl/session-board.git
cd session-board
python3 --version
```

### 2. Try it without installing

```sh
python3 -m http.server 8080 --bind 127.0.0.1
```

Open [the fictional demo](http://127.0.0.1:8080/?demo). The static preview serves files from this checkout and does not read your sessions. Stop it with Ctrl+C.

### 3. Start the live board

From the project folder, run the installer as your normal macOS user.

```sh
python3 install.py
open "http://127.0.0.1:47615/?project=all"
```

The installer copies the app to `~/.claude/session-board`, adds a Claude skill, and starts a per-user LaunchAgent that runs at login. It leaves unmanaged installations alone. To run once without installing, use `python3 server.py --root /` instead and stop it with Ctrl+C. Use only one instance on port 47615.

Open [all sessions](http://127.0.0.1:47615/?project=all) or try the [fictional demo](http://127.0.0.1:47615/?demo). In Claude, use `/session-board`, `/session-board all` or `/session-board demo`.

The service detects standard Claude Desktop session records, Claude Code projects and Codex state files. Set `CLAUDE_CONFIG_DIR` or `CODEX_HOME` before installation if using custom data directories. No hooks are registered automatically. Terminal-only Claude sessions without a hook are limited to recent chats with agents.

### Update or uninstall

To update a managed installation, run `git pull --ff-only` and then `python3 install.py` from the checkout.

Run `python3 install.py --uninstall` to remove an installation managed by this script. Logs, state files, browser preferences and original transcripts remain.

## Using the board

| Action | Control |
| --- | --- |
| Find commands, projects and sessions | ⌘K or Ctrl K |
| Search the current project | / |
| Switch between expandable sessions, board and list | 1, 2, 3 |
| Close a panel or clear filters | Escape |
| Keep a session at the top | Pin beside the title |
| Read a response and activity timeline | Panel icon next to the pin |
| Resize details on desktop | Drag the left edge or focus it and use the arrow keys |
| Hide finished work | Settings → Focus mode |
| Mask content | Settings → Privacy mode |
| Mark a reply read on the board | Checkmark on a Your turn card |
| Adjust theme, density, alerts and quiet hours | Settings in the upper right |

![Board view with fictional data](board.png)

## Data and privacy

The service listens on 127.0.0.1 port 47615. It reads local app files and serves session data to the browser. Keep the port private. Other processes on this Mac can access it. Session names, paths, prompts and responses can contain sensitive information.

Privacy mode masks project names and titles on screen, hides agents and previews, and suppresses new alerts in the current tab. It does not remove data from the server, browser memory, URL, other tabs or notifications already delivered. Use demo mode for screenshots. Demo mode generates sample records without fetching sessions.

By default the board polls every three seconds. Claude and Codex use different local formats, which can change. Codex support uses non-archived top-level threads from its local SQLite index and recent session events. Codex activity is approximate. A missing turn marker or 30 minutes of inactivity can make a turn appear complete. Codex does not supply Claude-style unread markers or agent trees here. Recent response previews and timelines use the last 2 MiB of the transcript, with up to 16,000 characters per preview. Desktop notifications depend on browser permissions.

## Troubleshooting

If the board looks empty, select All projects, clear the filters, and check Focus mode and Project visibility in Settings.

If the page is unavailable, run `launchctl kickstart -k gui/$(id -u)/local.session-board` for a script-managed installation. Check the service log in the session-board folder under your Claude configuration directory.

## Accounts and project visibility

Use **Settings → Project visibility** to uncheck a folder for All sessions. Select a profile in the dialog to hide folders for that account only. A global exclusion overrides individual account settings. Hidden folders remain in the project picker. New projects are visible by default. Preferences are stored in the current browser, and demo exclusions are independent.

The board groups macOS Claude profile records by account ID across Claude and Claude-Work data directories. The account menu remembers your last choice. Terminal sessions without a profile appear under All Claude. Edit labels in **Settings → Accounts**. Privacy mode uses generic names and disables account and project editing.

The header shows the last recorded five-hour usage for accounts in the current filter. Click for weekly values, recorded time and available reset countdowns. An asterisk means a sample is over 15 minutes old. A dash indicates missing or expired data. Claude desktop history contains percentages and can pause when the usage tray is closed. It does not consistently provide reset times. Codex limits come from token-count events in recent local transcripts. Reloading reads local files and does not request new samples from a provider.

Choose the refresh interval in Settings. Optional alerts for fresh samples crossing 75%, 90% or 100% require alerts to be enabled. Quiet hours apply. Click a token count for the recorded breakdown. Session details combine the main transcript and available agents. Claude cache reads and writes are separate. Codex cached input and reasoning are subsets of reported totals. Counts are not billing estimates or subscription percentages.


## Side tabs and chat links

The sidebar uses shorter timestamps and session metadata on narrow screens. Use Settings to open the command palette or press ⌘K. The checkmark moves a reply into Done for the current browser until new activity arrives. Undo restores the previous state. It does not modify Claude files.

On macOS, Open chat sends the session link to the running Claude process associated with the session account. Start the matching profile first. The local endpoint accepts same-origin POST requests for recognized Claude session IDs only. macOS may request Automation permission. Codex uses its normal app link.


## Contributing

Pull requests are welcome. See [the contribution guide](CONTRIBUTING.md) for setup, testing and privacy checks. Only include fictional examples in public reports.
