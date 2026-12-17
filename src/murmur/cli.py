import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time

from . import paths, text


def send(cmd: str, body: str | text.Passage = "", spawn: bool = True, selection: bool = False) -> str | None:
    """The daemon's reply, or None when it isn't running and couldn't be started."""
    passage = body if isinstance(body, text.Passage) else text.Passage(body)
    payload = {"cmd": cmd, "text": passage.text, "styles": passage.styles, "source": passage.source,
               "is_pdf": passage.is_pdf, "selection": selection}
    msg = (json.dumps(payload) + "\n").encode()
    deadline = time.monotonic() + 20
    spawned = False
    while True:
        try:
            return _exchange(msg)
        except OSError:
            if not spawn or time.monotonic() > deadline:
                return None
            if not spawned:
                spawned = True
                _spawn()
            time.sleep(0.1)


def _exchange(msg: bytes) -> str:
    if sys.platform == "win32":
        with open(paths.SOCKET, "r+b", buffering=0) as pipe:
            pipe.write(msg)
            return pipe.read(64).decode().strip()
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(10)
        s.connect(paths.SOCKET)
        s.sendall(msg)
        return s.recv(64).decode().strip()


def _spawn():
    paths.CACHE.mkdir(parents=True, exist_ok=True)
    log = open(paths.LOG, "ab")
    exe, detach = sys.executable, {"start_new_session": True}
    if sys.platform == "win32":
        from .windows import pythonw
        # pythonw has no console window to flash up
        exe, detach = pythonw(), {"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
    subprocess.Popen([exe, "-c", "from murmur.app import main; raise SystemExit(main())"],
                     stdin=subprocess.DEVNULL, stdout=log, stderr=log, **detach)


def notify(message: str):
    """Shortcuts have no terminal, so tell the user through a desktop notification."""
    if sys.stderr is not None and sys.stderr.isatty():
        print(f"murmur: {message}", file=sys.stderr)
    elif sys.platform == "win32":
        from .windows import toast
        toast(message)
    elif sys.platform == "darwin":
        subprocess.run(["osascript", "-e", "on run argv", "-e", 'display notification (item 1 of argv) with title "murmur"',
                        "-e", "end run", message], capture_output=True)
    elif shutil.which("notify-send"):
        subprocess.run(["notify-send", "--app-name=murmur", "murmur", message], capture_output=True)


def claude_reply(transcript: str) -> str:
    """The final answer: assistant text after the last prompt or tool result."""
    parts: list[str] = []
    with open(transcript) as f:
        for line in f:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if entry.get("isSidechain") or entry.get("isMeta"):
                continue
            content = (entry.get("message") or {}).get("content")
            if entry.get("type") == "user":
                parts = []
            elif entry.get("type") == "assistant" and isinstance(content, list):
                parts += [b["text"] for b in content if b.get("type") == "text" and b.get("text", "").strip()]
    return "\n\n".join(parts)


def selection() -> str | None:
    """The selected text, or None after telling the user what's missing."""
    if sys.platform == "darwin":
        # a macOS Quick Action hands over the selection on stdin
        return sys.stdin.read()
    if sys.platform == "win32":
        # the shortcut listener copies the selection; from a terminal, read what was copied
        from .windows import clipboard_text
        return clipboard_text() or ""
    if os.environ.get("WAYLAND_DISPLAY"):
        cmd, need = ["wl-paste", "--primary", "--no-newline"], "wl-paste from wl-clipboard"
    else:
        cmd, need = ["xclip", "-o", "-selection", "primary"], "xclip"
    try:
        return subprocess.run(cmd, capture_output=True, text=True).stdout
    except OSError:
        notify(f"Reading the selection needs {need}.")
        return None


def last_reply() -> text.Passage:
    try:
        return text.from_markdown(paths.LAST_REPLY.read_text())
    except OSError:
        return text.Passage("No agent reply yet.")


def read(body: text.Passage, cmd: str = "toggle", selection: bool = False) -> int:
    if not body.text.strip():
        # an empty selection still stops a reading or resumes the last one
        if selection and send("toggle", spawn=False, selection=True) in (None, "empty"):
            notify("Select some text first.")
        return 0
    if not text.is_english(body.text):
        notify("murmur only reads English for now.")
        return 1
    if send(cmd, body, selection=selection) is None:
        notify(f"murmur didn't start. See {paths.LOG}")
        return 1
    return 0


def save_reply(reply: str):
    if not isinstance(reply, str) or not reply.strip():
        return
    paths.CACHE.mkdir(parents=True, exist_ok=True)
    paths.LAST_REPLY.write_text(reply)


def main():
    ap = argparse.ArgumentParser(prog="murmur", description="Read text aloud with word highlighting.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selection", help="read the highlighted text, or stop if already reading")
    sub.add_parser("last", help="read the last Claude Code or Codex reply, or stop if already reading")
    say = sub.add_parser("say", help="read the given text, or stdin")
    say.add_argument("words", nargs="*")
    document = sub.add_parser("open", help="read a text, Markdown, HTML or PDF file or web page")
    document.add_argument("source", help="file path or HTTP(S) URL")
    sub.add_parser("stop")
    sub.add_parser("pause", help="pause or resume")
    sub.add_parser("back", help="go back a sentence")
    sub.add_parser("next", help="skip to the next sentence")
    sub.add_parser("previous", help="return to the previous unfinished reading")
    sub.add_parser("skim", help="switch between skimming and full reading")
    sub.add_parser("settings", help="open the settings window")
    sub.add_parser("quit", help="quit and free the memory; any read command starts murmur again")
    snap = sub.add_parser("snapshot", help="save murmur's visible windows as PNGs, for development")
    snap.add_argument("dir", nargs="?", default=tempfile.gettempdir())
    sub.add_parser("daemon", help="run the window and voice in the foreground")
    sub.add_parser("hook-claude", help="Claude Code Stop hook: remember the reply")
    codex = sub.add_parser("hook-codex", help="Codex notify program: remember the reply")
    codex.add_argument("payload")
    sub.add_parser("setup", help="add the app launcher and global shortcuts for this desktop")
    sub.add_parser("keys", help="Windows: listen for the global shortcuts, started at sign-in by setup")
    args = ap.parse_args()

    if args.cmd == "daemon":
        from .app import main as run
        sys.exit(run())
    if args.cmd == "setup":
        from .setup import main as run
        sys.exit(run())
    if args.cmd == "hook-claude":
        try:
            payload = json.load(sys.stdin)
            # the transcript is written asynchronously and can miss the final reply at Stop time
            save_reply(payload.get("last_assistant_message") or claude_reply(payload["transcript_path"]))
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return
    if args.cmd == "hook-codex":
        try:
            save_reply(json.loads(args.payload).get("last-assistant-message") or "")
        except (OSError, ValueError, AttributeError):
            pass
        return

    if args.cmd == "selection":
        sel = selection()
        if sel is None:
            sys.exit(1)
        sys.exit(read(text.from_selection(sel), selection=True))
    if args.cmd == "last":
        sys.exit(read(last_reply()))
    if args.cmd == "say":
        sys.exit(read(text.from_markdown(" ".join(args.words) or sys.stdin.read()), "say"))
    if args.cmd == "open":
        from http.client import HTTPException
        import truststore
        from .sources import load
        truststore.inject_into_ssl()
        try:
            passage = load(args.source)
        except (OSError, ValueError, LookupError, HTTPException) as error:
            sys.exit(f"murmur: {error}")
        sys.exit(read(passage, "open"))
    if args.cmd == "keys":
        if sys.platform != "win32":
            print("murmur: keys is only for Windows. Bind shortcuts with murmur setup.", file=sys.stderr)
            sys.exit(1)
        from .windows import listen
        sys.exit(listen())
    if args.cmd == "snapshot":
        send("snapshot", args.dir, spawn=False)
    else:
        spawn = args.cmd in ("settings", "previous")
        reply = send(args.cmd, spawn=spawn)
        if reply is None and spawn:
            notify(f"murmur didn't start. See {paths.LOG}")
            sys.exit(1)
        if args.cmd == "previous" and reply == "empty":
            notify("There's no unfinished reading to return to.")
        elif reply is None and args.cmd in ("pause", "back", "next", "skim"):
            notify("murmur isn't reading anything.")
