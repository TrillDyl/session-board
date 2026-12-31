# Session Board

A local dashboard for Claude Code and Codex on Windows and macOS. See which sessions need a reply, follow agent activity, and read recent responses without switching apps.

[Windows setup](#quick-start-on-windows) · [macOS setup](#quick-start-on-macos) · [Codex](#inside-codex) · [Claude Code](#inside-claude-code) · [Keyboard shortcuts](#using-the-board)

## Inside Codex

Keep the board beside your conversation. In this example, **Review checkout copy** is waiting for an answer while **Build the project explorer** is still running. Open **Session details** beside **Audit keyboard navigation** to see the reply, the two agents’ token counts and the activity timeline.

| Sessions in the Codex browser pane | Details for the selected session |
| --- | --- |
| ![Five fictional sessions in a 605-pixel-wide Codex browser pane with Filters collapsed](docs/codex-pane.jpg) | ![Session details in Codex showing a response, recorded tokens and the activity timeline](docs/codex-details.jpg) |

After starting the local service on [Windows](#quick-start-on-windows) or [macOS](#quick-start-on-macos), ask Codex to open the demo with this prompt.

> Open http://127.0.0.1:47615/?demo in the in-app browser beside this chat.

Collapse **Filters** to give the cards more space. Select the panel icon next to a pin to open details. Press Escape to return to the list.

## Inside Claude Code

Open **Side panel → Browser** in a Claude Code desktop session and enter `http://127.0.0.1:47615/?demo`. Choose **Expand** to give the board the full window. Select **Show session** to bring the conversation back alongside it.

![Session Board in Claude Code’s expanded Browser tab with the address bar and Show session control visible](docs/claude-browser.jpg)

With the skill installed, you can also use these commands.

| Claude Code command | What opens |
| --- | --- |
| `/session-board demo` | The fictional examples pictured above |
| `/session-board` | Sessions for the current project |
| `/session-board all` | All visible projects |
| `/session-board Atlas` | A project whose name matches Atlas, if present |

Both apps display the same local board. To switch from fictional data to your own sessions, open `http://127.0.0.1:47615/?project=all` in either pane. The captures above show only the browser area, with private conversations and project sidebars out of view.

## What you can do

- **See what needs you**: open questions, chats blocked on you and failures each show the reason on the card.
- **Triage conversations** across Claude profiles and Codex projects. Hide accounts you don't want to see. Filter by account, project, status or agent activity.
- **Investigate failures** even when the parent session finished successfully. A red badge counts outstanding agent failures. Acknowledge one or all, then use the Acknowledged filter to restore them.
- **Follow progress** through expandable agent prompts, activity, output, token counts and a resizable session preview.
- **Choose your workspace** with expandable sessions, board columns or a compact list. Collapse Filters to save room in a side tab. Press `/` to reopen search.
- **Watch usage** with locally recorded five-hour and weekly limits, reset times where available, and optional alerts.

## Quick start on Windows

Use Windows 10 or 11, native Windows Python 3.9 or newer, Git and a modern browser. No administrator access, Python packages or API keys are required. Run these commands in **PowerShell** under the same Windows account as your desktop apps. If your Python installation provides `python` instead of `py`, use `python` in place of `py -3`.

```powershell
git clone https://github.com/TrillDyl/session-board.git
cd session-board
py -3 --version
py -3 install.py
Start-Process "http://127.0.0.1:47615/?project=all"
```

The installer starts the board in the background, installs the Claude skill and creates a **Session Board** shortcut in your user Startup folder. It runs again at sign-in. Run `py -3 install.py --no-startup` to start the board without keeping a sign-in shortcut. Rerun the same command to restart it.

**Try it without installing.** Run `py -3 -m http.server 8080 --bind 127.0.0.1` in a clean checkout and open [the fictional demo](http://127.0.0.1:8080/?demo). For live data in a foreground terminal use `py -3 server.py --root /` instead, then open [all sessions](http://127.0.0.1:47615/?project=all). Stop a foreground server with Ctrl+C. Only run one live board per port.

### Windows data and app links

- Claude Desktop records are discovered under `%APPDATA%\Claude*\claude-code-sessions` and `%LOCALAPPDATA%\Packages\Claude*\LocalCache\Roaming\Claude*\claude-code-sessions`.
- Claude Code transcripts default to `%USERPROFILE%\.claude\projects`. Codex reads from `%USERPROFILE%\.codex`. Set `CLAUDE_CONFIG_DIR` or `CODEX_HOME` before installation to override these defaults. Native Windows and WSL use separate home directories.
- Windows uses the registered `claude://` and `codex://` handlers. The active app profile may differ from the board filter. Targeting a specific running Claude profile is macOS-only.
- To open a project directly, use a URL such as `http://127.0.0.1:47615/?project=C%3A%5CProjects%5CAtlas`. The project picker handles encoding automatically.

### Windows updates and removal

From the checkout, run `git pull --ff-only`, then rerun your install command to update. The installer stops the running copy, replaces it and starts the new one. Run `py -3 install.py --uninstall` to stop the managed process and remove the startup shortcut, skill and installed code. Logs, local state, original transcripts and browser preferences remain.

If the board stops, start it again from its shortcut:

```powershell
Start-Process "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\Session Board.lnk"
```

If you installed with `--no-startup` there is no shortcut, so rerun the install command instead. If startup fails, check `%USERPROFILE%\.claude\session-board\server.log` or the matching folder under your custom Claude configuration directory. Check for an existing server on port 47615 before retrying. Only one live board can use the port. If Startup is disabled by policy, use the foreground command. If the shortcut does not appear with Python from the Microsoft Store, which can redirect writes under AppData, install Python from python.org and rerun the installer.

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

The service detects standard Claude Desktop session records, Claude Code projects and Codex state files. Set `CLAUDE_CONFIG_DIR` or `CODEX_HOME` before installation if using custom data directories. No hooks are registered automatically. Claude Code sessions you run in a terminal appear without one while they are open and for 12 hours after their last activity. Scripted `claude -p` runs are left out.

### Update or uninstall

To update a managed installation, run `git pull --ff-only` and then `python3 install.py` from the checkout.

Run `python3 install.py --uninstall` to remove an installation managed by this script. Logs, state files, browser preferences and original transcripts remain.

## Using the board

![Expandable sessions with fictional projects](sessions.png)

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
| Mark a reply read on the board | Checkmark on a Your turn or Blocked on you card |
| Adjust theme, density, alerts and quiet hours | Settings in the upper right |

![Board view with fictional data](board.png)

## Data and privacy

The service listens on 127.0.0.1 port 47615. It reads local app files and serves session data to the browser. Keep the port private. Other processes on this computer can access it. Session names, paths, prompts and responses can contain sensitive information.

While a page is open, the board also runs your installed Claude Code (`claude auth status` and `claude -p /usage`) about every two minutes to read current plan limits, once for each account you have signed in for live usage. Claude Code contacts Anthropic with its own sign-in. The board sends no session data and the command uses no tokens. Without Claude Code installed and signed in, this step is skipped.

Privacy mode masks project names and titles on screen, hides agents and previews, and suppresses new alerts in the current tab. It does not remove data from the server, browser memory, URL, other tabs or notifications already delivered. Use demo mode for screenshots. Demo mode generates sample records without fetching sessions.

By default the board polls every three seconds. Claude and Codex use different local formats, which can change. Codex support uses non-archived top-level threads from its local SQLite index and recent session events. Codex activity is approximate. A missing turn marker or 30 minutes of inactivity can make a turn appear complete. Codex does not supply Claude-style unread markers or agent trees here. Recent response previews and timelines use the last 2 MiB of the transcript, with up to 16,000 characters per preview. Desktop notifications depend on browser permissions.

## Troubleshooting

If the board looks empty, select All projects, clear the filters, and check Focus mode and Project visibility in Settings.

On macOS, if the page is unavailable, run `launchctl kickstart -k gui/$(id -u)/local.session-board` for a script-managed installation. Check the service log in the session-board folder under your Claude configuration directory.

## Accounts and project visibility

Use **Settings → Project visibility** to uncheck a folder for All sessions. Select a profile in the dialog to hide folders for that account only. A global exclusion overrides individual account settings. Hidden folders remain in the project picker. New projects are visible by default. Preferences are stored in the current browser, and demo exclusions are independent.

**It fits what you have.** One Claude account, only Codex, only Claude Code in a terminal, or several of each all work with no setup. The board finds the accounts on this computer by itself. With a single account it leaves out the account menu and account labels, and they appear when a second account does. To name an account, set its email or take it off the board, open **Settings → Accounts**. Hiding an account removes its sessions, usage and alerts from this browser and deletes nothing.

The board groups Claude Desktop profile records by account ID across detected data directories. The account menu remembers your last choice. Terminal sessions appear under the account Claude Code is signed in to, which the board reads from the account entry in Claude Code's own settings file (`.claude.json`). If that is unknown and there are several Claude accounts, they appear under All Claude. Privacy mode uses generic names and disables account and project editing.

The header shows the last recorded five-hour usage for accounts in the current filter. Click for weekly values, recorded time and available reset countdowns. An asterisk means a sample is over 15 minutes old. **Reset** means the five-hour window has ended and no newer number has been recorded. For Codex, one appears after your next message. A dash means nothing has been recorded. Limits for the account Claude Code is signed in to are read live, with reset times. Other Claude accounts use Claude Desktop's saved history until you turn on live usage for them. That history contains percentages, can pause when the usage tray is closed and does not consistently provide reset times. Codex limits come from token-count events in recent local transcripts. Reloading reads local data again and does not force a new sample.

**Live usage for another Claude account.** Click the account in the header, copy the command under **Turn on live usage** and run it once in Terminal, or PowerShell on Windows. Pick that account in the browser. Its limits appear on the board in a minute or two. This is a separate Claude Code sign-in kept in the board's `logins` folder, so your usual one stays as it is. If you pick a different account, the panel says so and does not show its numbers under the wrong name. Claude Code stores the credentials and may keep them in that folder, so keep it private. Uninstalling the board leaves these sign-ins in place. To remove one, run the same command with `logout` in place of `login` and without `--email`, then delete its folder from `logins`.

Choose the refresh interval in Settings. Optional alerts for fresh samples crossing 75%, 90% or 100% require alerts to be enabled. Quiet hours apply. Click a token count for the recorded breakdown. Session details combine the main transcript and available agents. Claude cache reads and writes are separate. Codex cached input and reasoning are subsets of reported totals. Counts are not billing estimates or subscription percentages.


## Side tabs and chat links

The sidebar uses shorter timestamps and session metadata on narrow screens. Use Settings to open the command palette or press ⌘K (Ctrl K on Windows). The checkmark moves a reply into Done for the current browser until new activity arrives. Undo restores the previous state. It does not modify Claude files.

On macOS, Open chat sends the session link to the running Claude process associated with the session account. Start the matching profile first. The local endpoint accepts same-origin POST requests for recognized Claude session IDs only. macOS may request Automation permission. On Windows, Open chat uses the default app for `claude://` links. Codex uses its normal app link.


## Contributing

Want a feature? Pull requests are welcome. See [the contribution guide](CONTRIBUTING.md) for setup, testing and privacy checks. Only include fictional examples in public reports.

## License

Session Board is open source under the [MIT License](LICENSE).
