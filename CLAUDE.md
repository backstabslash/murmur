# murmur

Local read-aloud app with live word/phrase highlighting. Python 3.12, PySide6/QML, Kokoro TTS on CPU, managed with uv. Runs on Linux, macOS and Windows.

## Commands

- Run: `uv run murmur say "some text"`
- Test: `uv run python -m unittest discover -s tests` (unittest, no pytest)
- Check UI changes: `uv run murmur snapshot <dir>` saves the visible windows as PNGs

## Conventions

- OS-specific code must keep Linux, macOS and Windows working

## Don't

## Gotchas

- The CLI talks to a long-running daemon. Run `uv run murmur quit` after code or QML changes, or you'll test the old code.
- The dev and installed murmur share one socket, settings and library.
- Daemon errors go to `~/.cache/murmur/daemon.log`, not the terminal.
- `data/kwin-reader.js` is copied into KWin by `murmur setup`; edits do nothing until setup reruns.
