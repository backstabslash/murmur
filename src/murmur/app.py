import json
import os
import sys

import shiboken6
import truststore
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QFont, QFontDatabase, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow
from PySide6.QtWidgets import QApplication

from . import paths
from .backend import Backend
from .engine import Engine
from .text import Passage

HERE = Path(__file__).parent


def _hide_dock_icon():
    """An accessory app on macOS: no Dock icon or menu bar, like a menu extra."""
    import ctypes
    import ctypes.util
    objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
    objc.objc_getClass.restype = objc.sel_registerName.restype = ctypes.c_void_p
    objc.objc_getClass.argtypes = objc.sel_registerName.argtypes = [ctypes.c_char_p]
    shared = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))
    policy = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long)(("objc_msgSend", objc))
    ns_app = shared(objc.objc_getClass(b"NSApplication"), objc.sel_registerName(b"sharedApplication"))
    policy(ns_app, objc.sel_registerName(b"setActivationPolicy:"), 1)


def main() -> int:
    # a company proxy's certificate is in the system store, which Python ignores on macOS
    truststore.inject_into_ssl()
    # GNOME ignores stay-on-top for Wayland windows but honours it for X11 ones
    if ("GNOME" in os.environ.get("XDG_CURRENT_DESKTOP", "") and os.environ.get("WAYLAND_DISPLAY")
            and "QT_QPA_PLATFORM" not in os.environ):
        os.environ["QT_QPA_PLATFORM"] = "xcb;wayland"
    # X11 window rules match the instance name, which would otherwise be "-c"
    os.environ.setdefault("RESOURCE_NAME", "murmur")
    if sys.platform == "linux" and os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        os.environ.setdefault("QT_QPA_PLATFORMTHEME", "xdgdesktopportal")
    app = QApplication(sys.argv)
    if sys.platform == "darwin":
        _hide_dock_icon()
    app.setApplicationName("murmur")
    app.setDesktopFileName("murmur")

    def update_icon(scheme):
        app.setWindowIcon(QIcon(str(paths.icon(scheme == Qt.ColorScheme.Dark))))

    update_icon(app.styleHints().colorScheme())
    app.styleHints().colorSchemeChanged.connect(update_icon)
    app.setQuitOnLastWindowClosed(False)

    probe = QLocalSocket()
    probe.connectToServer(str(paths.SOCKET))
    if probe.waitForConnected(300):
        print("murmur is already running", file=sys.stderr)
        return 1
    QLocalServer.removeServer(str(paths.SOCKET))
    server = QLocalServer()
    if not server.listen(str(paths.SOCKET)):
        print(f"cannot listen on {paths.SOCKET}: {server.errorString()}", file=sys.stderr)
        return 1

    # LCD subpixels leave coloured edges when the translucent window is composited.
    font = app.font()
    font.setStyleStrategy(font.styleStrategy() | QFont.NoSubpixelAntialias)
    app.setFont(font)
    QQuickWindow.setTextRenderType(QQuickWindow.TextRenderType.NativeTextRendering)
    for font in (HERE / "fonts").glob("*.[ot]tf"):
        QFontDatabase.addApplicationFont(str(font))

    backend = Backend(Engine())
    app.aboutToQuit.connect(backend.checkpoint)
    # refuse new commands while the last sync uploads, so the CLI starts a fresh daemon instead of waiting on this one
    app.aboutToQuit.connect(server.close)
    app.aboutToQuit.connect(backend.sync_before_quit)
    qml = QQmlApplicationEngine()
    qml.rootContext().setContextProperty("backend", backend)
    qml.addImportPath(str(HERE / "qml"))
    qml.load(QUrl.fromLocalFile(str(HERE / "qml" / "Main.qml")))
    if not qml.rootObjects():
        return 1

    def handle():
        conn = server.nextPendingConnection()
        data = b""
        while not data.endswith(b"\n") and conn.waitForReadyRead(1000):
            data += bytes(conn.readAll())
        reply = b"ok\n"
        try:
            msg = json.loads(data)
        except ValueError:
            conn.write(b"bad request\n")
        else:
            cmd, text = msg.get("cmd"), msg.get("text", "")
            if cmd in ("toggle", "say", "open"):
                passage = Passage(text, tuple(map(tuple, msg.get("styles", ()))), msg.get("source", ""),
                                  msg.get("is_pdf"))
            if cmd == "toggle":
                if not backend.toggle(passage, bool(msg.get("selection"))):
                    reply = b"empty\n"
            elif cmd == "say" and text.strip():
                backend.openPassage(passage)
            elif cmd == "open" and text.strip():
                backend.openPassage(passage)
            elif cmd == "stop":
                backend.stop()
            elif cmd == "pause":
                backend.togglePause()
            elif cmd in ("back", "next"):
                backend.sentence(-1 if cmd == "back" else 1)
            elif cmd == "previous":
                if not backend.resume():
                    reply = b"empty\n"
            elif cmd == "skim":
                backend.toggleSkim()
            elif cmd == "settings":
                backend.openSettings()
            elif cmd == "quit":
                app.quit()
            elif cmd == "snapshot":
                for w in app.allWindows():
                    if w.isVisible():
                        quick = shiboken6.wrapInstance(shiboken6.getCppPointer(w)[0], QQuickWindow)
                        quick.grabWindow().save(f"{text or '/tmp'}/{w.title().replace(' ', '-')}.png")
            conn.write(reply)
        conn.flush()
        conn.disconnectFromServer()

    server.newConnection.connect(handle)
    code = app.exec()
    # skip interpreter teardown: onnxruntime's worker threads abort the process if destroyed late
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)
