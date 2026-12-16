import json
import os
import sys
import tempfile
from pathlib import Path

# Qt serves a named pipe on Windows; macOS has no XDG_RUNTIME_DIR but a per-user TMPDIR
if sys.platform == "win32":
    SOCKET = rf"\\.\pipe\murmur-{os.environ.get('USERNAME', '')}"
else:
    SOCKET = str(Path(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()) / "murmur.sock")
BIN = Path.home() / ".local/bin" / ("murmur.exe" if sys.platform == "win32" else "murmur")
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "murmur" / "settings.json"
CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "murmur"
LIBRARY = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "murmur" / "library.sqlite3"
LAST_REPLY = CACHE / "last-reply.md"
LOG = CACHE / "daemon.log"
KEYS = CONFIG.parent / "shortcuts.json"

DEFAULTS = {"voice": "af_heart", "speed": 1.0, "volume": 0.5}


def icon(dark: bool) -> Path:
    return Path(__file__).parent / "data" / ("murmur-dark.svg" if dark else "murmur.svg")


def load_settings() -> dict:
    try:
        return DEFAULTS | json.loads(CONFIG.read_text())
    except (OSError, ValueError):
        return dict(DEFAULTS)


def save_settings(settings: dict):
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps(settings, indent=2) + "\n")
