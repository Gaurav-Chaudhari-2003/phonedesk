# Contributing to PhoneDesk

Thanks for helping! Bug reports, tests on Windows and macOS, and pull requests are all welcome.

## Reporting a bug

[Open an issue](https://github.com/Gaurav-Chaudhari-2003/phonedesk/issues/new/choose) and include your PC's system, the
phone's browser, what you did and what happened. Output of `./autostart.sh logs` helps a lot.

**Never post your link, your access key, `.env`, `devices.json` or `.portal_token`.** Security problems go to
[SECURITY.md](SECURITY.md), not to public issues.

## Setting up for development

```
git clone https://github.com/Gaurav-Chaudhari-2003/phonedesk.git
cd phonedesk
./start.sh --here --port 8799     # runs in this terminal, next to an installed copy on port 8765
```

The phone side in [`static/`](static/) is plain HTML, CSS and JavaScript: reload the page to see changes. Restart the
server after changing Python files.

## Tests

```
.venv/bin/python -m unittest discover tests -v
```

GitHub Actions runs them on Linux, Windows and macOS with Python 3.10 and 3.13. Please add a test for new server
behaviour.

## Guidelines

- Keep it light: PhoneDesk must cost close to nothing while nobody uses it. Mention CPU and data use in the pull request
  if your change affects the screen, sound or video path.
- Keep it simple: no build step, no new dependency unless there is no other way.
- Keep it safe: every new way for the phone to act on the PC must respect view-only mode and the list of allowed phones.
- Plain, short texts in the interface; many users read English as a second language.
