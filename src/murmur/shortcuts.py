"""Global shortcuts: KDE's kglobalaccel, GNOME's custom keybindings, or murmur's own listener on Windows."""
import ast
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time

from . import paths

META, SHIFT, ALT, CTRL = 0x10000000, 0x02000000, 0x08000000, 0x04000000
MODS = META | SHIFT | ALT | CTRL
ACTIONS = {
    "murmur-selection": ("Read selected text", "selection", META | 0x59),
    "murmur-last": ("Read the last agent reply", "last", META | SHIFT | 0x59),
    "murmur-pause": ("Pause or resume", "pause", META | ALT | 0x59),
    # unbound until the user picks keys in settings
    "murmur-back": ("Previous sentence", "back", 0),
    "murmur-next": ("Next sentence", "next", 0),
    "murmur-previous": ("Previous reading", "previous", 0),
    "murmur-skim": ("Toggle skim", "skim", 0),
}
# Qt key codes beyond ASCII, with their GTK accelerator names and Windows virtual-key codes
NAMED = {0x01000010: ("Home", 0x24), 0x01000011: ("End", 0x23), 0x01000012: ("Left", 0x25),
         0x01000013: ("Up", 0x26), 0x01000014: ("Right", 0x27), 0x01000015: ("Down", 0x28),
         0x01000016: ("Page_Up", 0x21), 0x01000017: ("Page_Down", 0x22), 0x01000006: ("Insert", 0x2D),
         0x01000007: ("Delete", 0x2E), 0x20: ("space", 0x20)}
GTK_PUNCT = {",": "comma", ".": "period", "/": "slash", ";": "semicolon", "'": "apostrophe", "[": "bracketleft",
             "]": "bracketright", "\\": "backslash", "-": "minus", "=": "equal", "`": "grave"}
KEY_F1 = 0x01000030


def desktop() -> str:
    if sys.platform == "win32":
        return "windows"
    current = os.environ.get("XDG_CURRENT_DESKTOP", "")
    # Plasma 5 lacks the 6 tools setup calls, so it binds keys by hand like other desktops
    if "KDE" in current and shutil.which("gdbus") and shutil.which("kbuildsycoca6"):
        return "kde"
    if "GNOME" in current and shutil.which("gsettings"):
        return "gnome"
    return ""


def available() -> bool:
    return desktop() != ""


def current() -> list[dict]:
    kind = desktop()
    if not kind:
        return []
    read = {"kde": _kde_get, "gnome": _gnome_get, "windows": _win_get}[kind]
    return [{"id": name, "label": label, "combo": read(name)} for name, (label, _, _) in ACTIONS.items()]


def assign(name: str, combo: int) -> bool:
    """False when this desktop can't bind that key."""
    kind = desktop()
    if kind == "kde":
        _kde_set(name, combo)
    elif kind == "gnome":
        return _gnome_set(name, combo)
    elif kind == "windows":
        return _win_set(name, combo)
    return kind != ""


def block(on: bool):
    """Stops global shortcuts firing while the settings window records a new one."""
    kind = desktop()
    if kind == "kde":
        _kde_call("blockGlobalShortcuts", "true" if on else "false")
    elif kind == "gnome":
        _gnome_block(on)
    elif kind == "windows":
        keys = win_keys()
        keys["paused"] = on
        _win_save(keys)


# KDE

def _kde_call(method: str, *args: str) -> str:
    return subprocess.run(["gdbus", "call", "--session", "--dest", "org.kde.kglobalaccel", "--object-path",
                           "/kglobalaccel", "--method", f"org.kde.KGlobalAccel.{method}", *args],
                          capture_output=True, text=True, check=True).stdout


def _kde_action(name: str) -> str:
    label = ACTIONS[name][0]
    return f"['{name}.desktop', '_launch', '{label}', '{label}']"


def _kde_set(name: str, combo: int):
    _kde_call("doRegister", _kde_action(name))
    # flag 6 is SetPresent | NoAutoloading; without SetPresent KDE stores the key but never grabs it
    _kde_call("setShortcutKeys", _kde_action(name), f"[([{combo}],)]" if combo else "@a(ai) []", "6")


def _kde_get(name: str) -> int:
    try:
        keys = ast.literal_eval(_kde_call("shortcutKeys", _kde_action(name)).replace("@a(ai) ", ""))[0]
        return keys[0][0][0] if keys and keys[0] and keys[0][0] else 0
    except (subprocess.CalledProcessError, ValueError, SyntaxError, IndexError):
        return 0


# GNOME

GNOME_LIST = "org.gnome.settings-daemon.plugins.media-keys"
GNOME_PATH = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/{}/"
_held: dict[str, str] = {}


def _gsettings(*args: str) -> str:
    return subprocess.run(["gsettings", *args], capture_output=True, text=True, check=True).stdout.strip()


def _gvariant(s: str) -> str:
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _gnome_key(name: str, key: str, value: str | None = None) -> str:
    schema = f"{GNOME_LIST}.custom-keybinding:{GNOME_PATH.format(name)}"
    if value is None:
        return ast.literal_eval(_gsettings("get", schema, key) or "''")
    _gsettings("set", schema, key, _gvariant(value))
    return value


def _accel(combo: int) -> str | None:
    key = combo & ~MODS
    if KEY_F1 <= key < KEY_F1 + 35:
        name = f"F{key - KEY_F1 + 1}"
    elif key in NAMED:
        name = NAMED[key][0]
    elif 0x21 <= key <= 0x7e:
        name = GTK_PUNCT.get(chr(key), chr(key).lower())
    else:
        return None
    mods = [m for flag, m in ((CTRL, "<Control>"), (ALT, "<Alt>"), (SHIFT, "<Shift>"), (META, "<Super>")) if combo & flag]
    return "".join(mods) + name


def _from_accel(accel: str) -> int:
    mods = {"control": CTRL, "primary": CTRL, "ctrl": CTRL, "alt": ALT, "shift": SHIFT, "super": META}
    combo = sum(mods.get(m.lower(), 0) for m in re.findall(r"<(\w+)>", accel))
    name = re.sub(r"<\w+>", "", accel)
    if re.fullmatch(r"F\d+", name):
        return combo | (KEY_F1 + int(name[1:]) - 1)
    named = next((k for k, (n, _) in NAMED.items() if n.lower() == name.lower()), None)
    if named:
        return combo | named
    punct = next((c for c, n in GTK_PUNCT.items() if n == name), None)
    return combo | ord(punct or name.upper()) if len(punct or name) == 1 else 0


def _gnome_get(name: str) -> int:
    try:
        # while a key is being recorded the bindings are blanked, so report the held ones
        return _from_accel(_held.get(name) or _gnome_key(name, "binding"))
    except (subprocess.CalledProcessError, ValueError, SyntaxError):
        return 0


def _gnome_set(name: str, combo: int) -> bool:
    accel = _accel(combo) if combo else ""
    if accel is None:
        return False
    listed = ast.literal_eval(_gsettings("get", GNOME_LIST, "custom-keybindings").replace("@as ", ""))
    if GNOME_PATH.format(name) not in listed:
        _gsettings("set", GNOME_LIST, "custom-keybindings", repr(listed + [GNOME_PATH.format(name)]))
    _gnome_key(name, "name", f"murmur: {ACTIONS[name][0]}")
    _gnome_key(name, "command", f"{shlex.quote(str(paths.BIN))} {ACTIONS[name][1]}")
    _gnome_key(name, "binding", accel)
    _held.pop(name, None)
    return True


def _gnome_block(on: bool):
    # GNOME has no switch for this, so the bindings are cleared and put back
    if on:
        for name in ACTIONS:
            if (accel := _gnome_key(name, "binding")):
                _held[name] = accel
                _gnome_key(name, "binding", "")
    else:
        for name, accel in _held.items():
            _gnome_key(name, "binding", accel)
        _held.clear()


# Windows

WIN_MODS = {ALT: 0x1, CTRL: 0x2, SHIFT: 0x4, META: 0x8}
PAUSE_LIMIT = 300


def win_keys() -> dict:
    try:
        return json.loads(paths.KEYS.read_text())
    except (OSError, ValueError):
        return {name: default for name, (_, _, default) in ACTIONS.items()}


def _win_save(keys: dict):
    paths.KEYS.parent.mkdir(parents=True, exist_ok=True)
    paths.KEYS.write_text(json.dumps(keys, indent=2) + "\n")


def win_paused() -> bool:
    """A pause left behind by a settings window that died mid-recording runs out after five minutes."""
    try:
        return win_keys().get("paused", False) and time.time() - paths.KEYS.stat().st_mtime < PAUSE_LIMIT
    except OSError:
        return False


def hotkey(combo: int) -> tuple[int, int] | None:
    """RegisterHotKey's modifiers and virtual-key code."""
    key = combo & ~MODS
    if KEY_F1 <= key < KEY_F1 + 24:
        vk = 0x70 + key - KEY_F1
    elif key in NAMED:
        vk = NAMED[key][1]
    elif 0x30 <= key <= 0x39 or 0x41 <= key <= 0x5A:
        vk = key
    else:
        return None
    return sum(bit for flag, bit in WIN_MODS.items() if combo & flag), vk


def _win_get(name: str) -> int:
    return win_keys().get(name, 0)


def _win_set(name: str, combo: int) -> bool:
    if combo and hotkey(combo) is None:
        return False
    keys = win_keys()
    keys[name] = combo
    _win_save(keys)
    return True
