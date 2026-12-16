"""Per-platform wiring: the app launcher, global shortcuts and, on KDE, a KWin rule for the reader window."""
import json
import os
import plistlib
import shlex
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QIcon, QKeySequence

from . import paths, shortcuts

HOME = Path.home()
BIN = paths.BIN
APPS = HOME / ".local/share/applications"
OLD_AUTOSTART = HOME / ".config/autostart/murmur.desktop"
WIDTH, HEIGHT, MARGIN = 600, 270, 8


def dark() -> bool:
    return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark


def desktop(name: str, exec_args: str, hidden: bool = True) -> str:
    return (f"[Desktop Entry]\nType=Application\nName={name}\nComment=Read text aloud and follow along\n"
            f"Exec={BIN} {exec_args}\nIcon={paths.icon(dark())}\nNoDisplay={'true' if hidden else 'false'}\n")


def save_icon(dest: Path, size: int):
    dest.parent.mkdir(parents=True, exist_ok=True)
    QIcon(str(paths.icon(dark()))).pixmap(size, size).toImage().save(str(dest))


def link_bin():
    """uv tool install already puts murmur here; a checkout's .venv doesn't."""
    BIN.parent.mkdir(parents=True, exist_ok=True)
    if not BIN.exists():
        BIN.symlink_to(Path(sys.argv[0]).absolute())


def kwin_rule(x: int, y: int):
    rc = HOME / ".config/kwinrulesrc"
    read = lambda *a: subprocess.run(["kreadconfig6", "--file", str(rc), *a], capture_output=True, text=True).stdout.strip()
    write = lambda group, key, value: subprocess.run(
        ["kwriteconfig6", "--file", str(rc), "--group", group, "--key", key, value], check=True)
    # current Plasma lists rules under Order, not the older rules and count keys
    rules = [r for r in read("--group", "General", "--key", "Order").split(",") if r]
    rule = next((r for r in rules if read("--group", r, "--key", "Description") == "murmur"), None)
    if rule is None:
        rule = str(uuid.uuid4())
        rules.append(rule)
        write(rule, "position", f"{x},{y}")
    # matched by title too, so the settings window keeps normal focus and stacking
    for key, value in {"Description": "murmur", "wmclass": "murmur", "wmclassmatch": "1",
                       "title": "murmur", "titlematch": "1",
                       "above": "true", "aboverule": "2", "acceptfocus": "false", "acceptfocusrule": "2",
                       "skiptaskbar": "true", "skiptaskbarrule": "2", "skippager": "true", "skippagerrule": "2",
                       "skipswitcher": "true", "skipswitcherrule": "2", "positionrule": "4"}.items():
        write(rule, key, value)
    write("General", "Order", ",".join(rules))
    subprocess.run(["gdbus", "call", "--session", "--dest", "org.kde.KWin", "--object-path", "/KWin",
                    "--method", "org.kde.KWin.reconfigure"], capture_output=True)


def kwin_script():
    """Long articles grow the reader, which KWin would otherwise extend past the screen edge."""
    package = HOME / ".local/share/kwin/scripts/murmur"
    (package / "contents/code").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(Path(__file__).parent / "data/kwin-reader.js", package / "contents/code/main.js")
    (package / "metadata.json").write_text(json.dumps({
        "KPackageStructure": "KWin/Script", "X-Plasma-API": "javascript",
        "KPlugin": {"Id": "murmur", "Name": "murmur reader", "License": "MIT",
                    "Description": "Keeps the murmur reader in its corner as it grows"},
    }, indent=2))
    subprocess.run(["kwriteconfig6", "--file", str(HOME / ".config/kwinrc"), "--group", "Plugins",
                    "--key", "murmurEnabled", "true"], check=True)
    # reload so a reinstall replaces the running copy
    scripting = ["gdbus", "call", "--session", "--dest", "org.kde.KWin", "--object-path", "/Scripting", "--method"]
    subprocess.run([*scripting, "org.kde.kwin.Scripting.unloadScript", "murmur"], capture_output=True)
    subprocess.run([*scripting, "org.kde.kwin.Scripting.start"], capture_output=True)


def keys_text() -> str:
    return "\n".join(f"  {QKeySequence(default).toString(QKeySequence.NativeText) or '(optional)':<16} {BIN} {cmd}"
                     for _, cmd, default in shortcuts.ACTIONS.values())


def linux(app: QGuiApplication):
    link_bin()
    APPS.mkdir(parents=True, exist_ok=True)
    (APPS / "murmur.desktop").write_text(desktop("murmur", "settings", hidden=False))
    OLD_AUTOSTART.unlink(missing_ok=True)

    kind = shortcuts.desktop()
    existing = {s["id"]: s["combo"] for s in shortcuts.current()}
    for name, (label, cmd, default) in shortcuts.ACTIONS.items():
        if kind == "kde":
            # kglobalaccel launches shortcuts through desktop entries
            (APPS / f"{name}.desktop").write_text(desktop(label, cmd))
        if kind and (combo := existing.get(name) or default):
            shortcuts.assign(name, combo)
    if kind == "kde":
        subprocess.run(["kbuildsycoca6"], capture_output=True)
        area = app.primaryScreen().availableGeometry()
        kwin_rule(area.right() - WIDTH - MARGIN, area.bottom() - HEIGHT - MARGIN)
        kwin_script()
    if kind:
        print("murmur is set up. Open murmur from the app launcher for voice, speed and shortcut settings.")
    else:
        print("murmur is in your app launcher. Bind these commands in your desktop's keyboard settings:\n"
              + keys_text())


def workflow(dest: Path, title: str, command: str, takes_text: bool):
    """An Automator Quick Action that runs one shell command, the same bundle Automator saves."""
    contents = dest / "Contents"
    contents.mkdir(parents=True, exist_ok=True)
    service = {"NSMenuItem": {"default": title}, "NSMessage": "runWorkflowAsService"}
    if takes_text:
        service["NSSendTypes"] = ["public.utf8-plain-text"]
    (contents / "Info.plist").write_bytes(plistlib.dumps({"NSServices": [service]}))
    ids = [str(uuid.uuid4()).upper() for _ in range(3)]
    action = {
        "AMAccepts": {"Container": "List", "Optional": True, "Types": ["com.apple.cocoa.string"]},
        "AMActionVersion": "2.0.3",
        "AMApplication": ["Automator"],
        "AMParameterProperties": {k: {} for k in ("COMMAND_STRING", "CheckedForUserDefaultShell",
                                                   "inputMethod", "shell", "source")},
        "AMProvides": {"Container": "List", "Types": ["com.apple.cocoa.string"]},
        "ActionBundlePath": "/System/Library/Automator/Run Shell Script.action",
        "ActionName": "Run Shell Script",
        # inputMethod 0 passes the selection on stdin
        "ActionParameters": {"COMMAND_STRING": command, "CheckedForUserDefaultShell": True, "inputMethod": 0,
                             "shell": "/bin/zsh", "source": ""},
        "BundleIdentifier": "com.apple.RunShellScript",
        "CFBundleVersion": "2.0.3",
        "CanShowSelectedItemsWhenRun": False,
        "CanShowWhenRun": True,
        "Category": ["AMCategoryUtilities"],
        "Class Name": "RunShellScriptAction",
        "InputUUID": ids[0],
        "OutputUUID": ids[1],
        "UUID": ids[2],
        "UnlocalizedApplications": ["Automator"],
        "isViewVisible": True,
    }
    (contents / "document.wflow").write_bytes(plistlib.dumps({
        "AMApplicationBuild": "523",
        "AMApplicationVersion": "2.10",
        "AMDocumentVersion": "2",
        "actions": [{"action": action}],
        "connectors": {},
        "workflowMetaData": {
            "serviceInputTypeIdentifier": "com.apple.Automator.text" if takes_text else "com.apple.Automator.nothing",
            "serviceOutputTypeIdentifier": "com.apple.Automator.nothing",
            "serviceProcessesInput": False,
            "workflowTypeIdentifier": "com.apple.Automator.servicesMenu",
        },
    }))


def macos():
    link_bin()
    services = HOME / "Library/Services"
    workflow(services / "Read with murmur.workflow", "Read with murmur", f"{shlex.quote(str(BIN))} selection", True)
    workflow(services / "Read the last agent reply.workflow", "Read the last agent reply",
             f"{shlex.quote(str(BIN))} last", False)
    subprocess.run(["/System/Library/CoreServices/pbs", "-update"], capture_output=True)

    app = HOME / "Applications/murmur.app"
    shutil.rmtree(app, ignore_errors=True)
    app.parent.mkdir(parents=True, exist_ok=True)
    command = f"{shlex.quote(str(BIN))} settings".replace("\\", "\\\\").replace('"', '\\"')
    subprocess.run(["osacompile", "-o", str(app), "-e", f'do shell script "{command}"'], check=True)
    save_icon(app / "Contents/Resources/applet.icns", 512)
    print("murmur is set up. Give Read with murmur a key under System Settings → Keyboard → Keyboard Shortcuts"
          " → Services → Text, and open murmur from Applications for voice and speed settings.")


def windows():
    from . import windows as win
    programs = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs"
    icon = paths.CONFIG.parent / "murmur.ico"
    save_icon(icon, 256)
    win.link(str(programs / "murmur.lnk"), "-m murmur settings", str(icon))
    win.link(str(programs / "Startup/murmur shortcuts.lnk"), "-m murmur keys", str(icon))
    if not paths.KEYS.exists():
        for name, combo in shortcuts.win_keys().items():
            shortcuts.assign(name, combo)
    win.start_listener()
    print("murmur is set up. Select text and press Win+Y, or open murmur from the Start menu for voice,"
          " speed and shortcut settings.")


def main() -> int:
    app = QGuiApplication(sys.argv)
    if sys.platform == "darwin":
        macos()
    elif sys.platform == "win32":
        windows()
    else:
        linux(app)
    return 0
