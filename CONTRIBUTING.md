# Contributing

Fork this repository, create a branch from main, and open a pull request against TrillDyl/session-board. Describe the problem, your change and how you tested it. The project owner reviews changes before they merge.

## Local preview

Use `py -3` in place of `python3` in Windows PowerShell. Run `python3 -m unittest -v` to exercise synthetic session fixtures. The Windows install test uses temporary configuration and startup directories and requires port 47615 to be free, so run `py -3 install.py --uninstall` first if the board is installed. Pull requests run the same tests on Windows and macOS with Python 3.9 and 3.13.

For UI changes, serve the checkout on a temporary local port and open demo mode.

```sh
python3 -m http.server 8080 --bind 127.0.0.1
```

Visit [the sample board](http://127.0.0.1:8080/?demo) in a browser. Stop the server with Ctrl+C. Use a clean checkout with no private files. This static preview does not start the session reader.

For backend changes, run `python3 server.py --root / --port 47619` and visit [the local test server](http://127.0.0.1:47619/?project=all). This reads real local app data. Use a separate test account or synthetic fixtures for shareable examples.

## Before opening a PR

- Check the three layouts at desktop and narrow sidebar widths. Try both themes, keyboard navigation, collapsed filters and the details panel.
- Keep session data on the computer it came from. Put Windows and macOS differences in `platform_support.py` or `windows_service.py` where you can. Explain any new file access, permissions, or dependencies.
- Use only fictional data in tests, screenshots and reports. Never include real transcripts, session IDs, account details, local paths, logs, credentials or database files.
- Review `git diff --cached` before committing. Changes after approval may need another review.
