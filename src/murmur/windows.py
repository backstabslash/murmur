"""Windows: a small hotkey listener, the selection through the clipboard, toasts and Start menu shortcuts."""
import ctypes
import os
import subprocess
import sys
import threading
import time
from ctypes import wintypes

from . import cli, shortcuts, text

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WM_HOTKEY, WM_TIMER = 0x0312, 0x0113
MOD_NOREPEAT = 0x4000
CF_UNICODETEXT, GMEM_MOVEABLE = 13, 0x2
INPUT_KEYBOARD, KEYEVENTF_KEYUP = 1, 0x2
VK_CONTROL, VK_C = 0x11, 0x43
HELD = (0x10, 0x11, 0x12, 0x5B, 0x5C)  # Shift, Ctrl, Alt and both Windows keys
ERROR_ALREADY_EXISTS = 183
# Ctrl+C with nothing selected interrupts the program running in these, so they're read from the clipboard
TERMINALS = {"ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "mintty", "PuTTY", "VirtualConsoleClass"}
# GDI handles and owner-drawn data aren't memory blocks; Windows rebuilds bitmaps from the saved DIB
NOT_MEMORY = {2, 3, 9, 14, 0x80, 0x82, 0x83, 0x8E}


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.GetClipboardData.restype = wintypes.HANDLE
user32.EnumClipboardFormats.argtypes = [wintypes.UINT]
user32.EnumClipboardFormats.restype = wintypes.UINT
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalSize.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalSize.restype = ctypes.c_size_t
kernel32.CreateMutexW.restype = wintypes.HANDLE


def _open_clipboard() -> bool:
    # the copying app can hold the clipboard open for a moment
    for _ in range(20):
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.02)
    return False


def clipboard_text() -> str | None:
    if not _open_clipboard():
        return None
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return None
        ptr = kernel32.GlobalLock(handle)
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def _save_clipboard() -> list[tuple[int, bytes]] | None:
    if not _open_clipboard():
        return None
    try:
        saved, fmt = [], 0
        while fmt := user32.EnumClipboardFormats(fmt):
            handle = None if fmt in NOT_MEMORY else user32.GetClipboardData(fmt)
            size = kernel32.GlobalSize(handle) if handle else 0
            ptr = kernel32.GlobalLock(handle) if size else None
            if ptr:
                saved.append((fmt, ctypes.string_at(ptr, size)))
                kernel32.GlobalUnlock(handle)
        return saved
    finally:
        user32.CloseClipboard()


def _restore_clipboard(saved: list[tuple[int, bytes]]):
    if not _open_clipboard():
        return
    try:
        user32.EmptyClipboard()
        for fmt, data in saved:
            handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
            ctypes.memmove(kernel32.GlobalLock(handle), data, len(data))
            kernel32.GlobalUnlock(handle)
            user32.SetClipboardData(fmt, handle)
    finally:
        user32.CloseClipboard()


def _in_terminal() -> bool:
    name = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(user32.GetForegroundWindow(), name, 256)
    return name.value in TERMINALS


def selected_text() -> str:
    """The selection, or in a terminal what was last copied."""
    return (clipboard_text() or "") if _in_terminal() else copy_selection()


def copy_selection() -> str:
    """Presses Ctrl+C in the focused app and reads the copy, then puts back what was on the clipboard."""
    deadline = time.monotonic() + 1
    # Ctrl+C with Win still held would be Win+Ctrl+C, which toggles colour filters
    while any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in HELD) and time.monotonic() < deadline:
        time.sleep(0.01)
    before, seq = _save_clipboard(), user32.GetClipboardSequenceNumber()
    keys = (INPUT * 4)(*(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(wVk=vk, dwFlags=flags))
                         for vk, flags in ((VK_CONTROL, 0), (VK_C, 0), (VK_C, KEYEVENTF_KEYUP),
                                           (VK_CONTROL, KEYEVENTF_KEYUP))))
    user32.SendInput(4, keys, ctypes.sizeof(INPUT))
    deadline = time.monotonic() + 0.8
    while user32.GetClipboardSequenceNumber() == seq:
        if time.monotonic() > deadline:
            return ""
        time.sleep(0.02)
    selection = clipboard_text() or ""
    if before is not None:
        _restore_clipboard(before)
    return selection


def toast(message: str):
    script = ("$m=[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime];"
              "$x=$m::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
              "$t=$x.GetElementsByTagName('text');"
              "$t.Item(0).AppendChild($x.CreateTextNode('murmur'))>$null;"
              "$t.Item(1).AppendChild($x.CreateTextNode($env:MURMUR_MESSAGE))>$null;"
              # PowerShell's own app ID, since an unregistered one shows nothing
              "$m::CreateToastNotifier('{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe')"
              ".Show([Windows.UI.Notifications.ToastNotification]::new($x))")
    subprocess.Popen(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                     env=os.environ | {"MURMUR_MESSAGE": message}, creationflags=subprocess.CREATE_NO_WINDOW,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def pythonw() -> str:
    exe = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return exe if os.path.exists(exe) else sys.executable


def link(path: str, args: str, icon: str):
    script = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK);$s.TargetPath=$env:TARGET;"
              "$s.Arguments=$env:ARGS;$s.IconLocation=$env:ICON;$s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], check=True,
                   env=os.environ | {"LNK": path, "TARGET": pythonw(), "ARGS": args, "ICON": icon})


def start_listener():
    subprocess.Popen([pythonw(), "-m", "murmur", "keys"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL,
                     creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)


def _act(name: str, lock: threading.Lock):
    with lock:
        if name == "murmur-selection":
            cli.read(text.from_selection(selected_text()), selection=True)
        elif name == "murmur-last":
            cli.read(cli.last_reply())
        else:
            cli.send(shortcuts.ACTIONS[name][1], spawn=False)


def listen() -> int:
    """Holds the global shortcuts while signed in; the reader itself still quits when idle."""
    kernel32.CreateMutexW(None, False, "murmur-keys")
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        return 0
    names = list(shortcuts.ACTIONS)
    registered: dict[str, int] = {}
    failed: set[int] = set()
    lock = threading.Lock()

    def refresh():
        keys = {} if shortcuts.win_paused() else shortcuts.win_keys()
        wanted = {n: keys.get(n, 0) for n in names if keys.get(n)}
        if wanted == registered:
            return
        for i, n in enumerate(names):
            if n in registered:
                user32.UnregisterHotKey(None, i + 1)
        registered.clear()
        for n, combo in wanted.items():
            mods, vk = shortcuts.hotkey(combo) or (0, 0)
            if vk and user32.RegisterHotKey(None, names.index(n) + 1, mods | MOD_NOREPEAT, vk):
                failed.discard(combo)
            elif combo not in failed:
                failed.add(combo)
                cli.notify(f"Another app already uses the shortcut for {shortcuts.ACTIONS[n][0].lower()}. "
                           "Pick another key in murmur's settings.")
            registered[n] = combo

    refresh()
    user32.SetTimer(None, 0, 500, None)
    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message == WM_TIMER:
            refresh()
        elif msg.message == WM_HOTKEY and 0 < msg.wParam <= len(names):
            threading.Thread(target=_act, args=(names[msg.wParam - 1], lock), daemon=True).start()
    return 0
