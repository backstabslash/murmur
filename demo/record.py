"""Run .venv/bin/python demo/record.py with FFmpeg on PATH, then upload demo.mp4 to a GitHub comment
and put its attachment URL in the README, which only plays videos GitHub hosts."""
import json
import math
import os
import sys
import subprocess
import tempfile
import time
import wave
from pathlib import Path
from unittest.mock import patch

import numpy as np
import shiboken6
from PySide6.QtCore import QPoint, QRect, Qt, QUrl
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow
from PySide6.QtTest import QTest

from murmur import cli, engine, paths, shortcuts
from murmur.app import HERE
from murmur.backend import Backend
from murmur.reading import Bookmark
from murmur.text import Passage

OUT = Path(__file__).parent
FPS = 30
SAMPLE = ("It was still dark when we reached the fishing harbor. "
          "A ribbon of light stretched across the water.")
REPLY = "I fixed the timetable. The first ferry now leaves at seven. All twelve tests passed."
LINK = "https://harbor.example/night-ferry"
SIZE = (1000, 600)


class Recording:
    """The renderer advances the playback clock one frame at a time."""
    paused = False
    elapsed = 0.0

    def reset(self, gen=0, paused=False):
        self.chunks = []

    def push(self, audio, gen):
        self.chunks.append(audio)

    def position(self):
        return self.elapsed

    def drained(self):
        return False

    def ahead(self):
        return 0.0


def last_reply(directory):
    payload = json.dumps({"last-assistant-message": REPLY})
    with patch.object(paths, "LAST_REPLY", directory / "reply.md"), patch.object(paths, "CACHE", directory):
        with patch.object(sys, "argv", ["murmur", "hook-codex", payload]):
            cli.main()
        with patch.object(sys, "argv", ["murmur", "last"]), patch.object(cli, "send", return_value="ok") as send:
            try:
                cli.main()
            except SystemExit as done:
                if done.code:
                    raise RuntimeError(f"murmur last exited with {done.code}") from done
            cmd, passage = send.call_args.args
            if cmd != "toggle" or passage.text != REPLY:
                raise RuntimeError(f"murmur last sent {cmd} {passage.text!r}")
            return passage


def narrate(backend, text):
    backend.read(text)
    backend.ticker.stop()
    job = backend.engine.job
    while not job.synth_done:
        if backend.engine.load_error:
            raise RuntimeError(backend.engine.load_error)
        time.sleep(0.02)
    if job.error or not job.words:
        raise RuntimeError(job.error or "No narration")
    backend.engine.player.elapsed = 0
    backend._tick()
    QTest.qWait(300)
    return np.concatenate(backend.engine.player.chunks), job.text


def capture(window):
    QGuiApplication.processEvents()
    image = window.grabWindow()
    if image.isNull():
        raise RuntimeError("Could not capture " + window.title())
    image.setDevicePixelRatio(2)
    return image


def label(painter, x, y, text, size, color, family="Bricolage Grotesque"):
    font = QFont(family)
    font.setPixelSize(size)
    painter.setFont(font)
    painter.setPen(QColor(color))
    painter.drawText(x, y, text)


def frame(title, caption):
    image = QImage(SIZE[0] * 2, SIZE[1] * 2, QImage.Format_RGB32)
    image.setDevicePixelRatio(2)
    paper = QLinearGradient(0, 0, *SIZE)
    paper.setColorAt(0, QColor("#fff9df"))
    paper.setColorAt(1, QColor("#f6c6ab"))
    with QPainter(image) as p:
        p.fillRect(0, 0, *SIZE, paper)
        QIcon(str(paths.icon(True))).paint(p, QRect(45, 37, 46, 46))
        label(p, 103, 70, "murmur", 28, "#282044", "Literata")
        label(p, 46, 222, title, 17, "#922f36")
        for i, line in enumerate(caption.splitlines()):
            label(p, 44, 271 + 40 * i, line, 30, "#282044", "Literata")
    return image


def reading(backend, reader, title, caption, text):
    audio, spoken = narrate(backend, text)
    base = frame(title, caption)

    def draw(t):
        backend.engine.player.elapsed = t
        backend._tick()
        image = base.copy()
        with QPainter(image) as p:
            p.drawImage(357, (SIZE[1] - reader.height()) // 2, capture(reader))
        return image

    return audio, draw, spoken


def find(item, match):
    if not item.isVisible():
        return None
    if match(item):
        return item
    for child in item.childItems():
        if found := find(child, match):
            return found
    return None


def settings_shot(window, root, choice):
    if choice == "Text size":
        slider = find(root, lambda i: i.property("from") == 16 and i.property("to") == 30)
        point = slider and slider.mapToScene(QPoint(9 + round((slider.width() - 18) * 8 / 14), 15)).toPoint()
    else:
        target = find(root, lambda i: i.property("text") == choice)
        point = target and target.mapToScene(target.boundingRect().center()).toPoint()
    if not point:
        raise RuntimeError(f"Missing setting: {choice}")
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point)
    return shots(window), point - QPoint(20, 106)


PANEL = QRect(40, 212, 1296, 1260)


def shots(window, crop=PANEL):
    samples = []
    for _ in range(10):
        QTest.qWait(1000 // FPS)
        samples.append(capture(window).copy(crop))
    return samples


def panel(base, before, after, point=None):
    def draw(t):
        image = base.copy()
        with QPainter(image) as p:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.translate(386, 23)
            p.scale(0.88, 0.88)
            clip = QPainterPath()
            clip.addRoundedRect(0, 0, 648, 630, 21, 21)
            p.setClipPath(clip)
            step = min(len(after) - 1, round((t - 0.4) * FPS))
            p.drawImage(0, 0, before[-1] if step < 0 else after[step])
            if point is not None and 0.15 < t < 1:
                p.setRenderHint(QPainter.Antialiasing)
                p.setPen(QPen(QColor("#ffbc80"), 3))
                r = int(12 + 16 * t)
                p.drawEllipse(point, r, r)
        return image

    return draw


def card(base, before, after):
    def draw(t):
        image = base.copy()
        step = min(len(after) - 1, round((t - 0.4) * FPS))
        shot = before[-1] if step < 0 else after[step]
        scale = 570 / (shot.width() / 2)
        with QPainter(image) as p:
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            p.translate(377, (SIZE[1] - shot.height() / 2 * scale) / 2)
            p.scale(scale, scale)
            clip = QPainterPath()
            clip.addRoundedRect(0, 0, shot.width() / 2, shot.height() / 2, 16, 16)
            p.setClipPath(clip)
            p.drawImage(0, 0, shot)
        return image

    return draw


def tab(window, name):
    return settings_shot(window, find(window.contentItem(), lambda i: i.property("label") == "Settings section"), name)[0]


def settings(backend, window, name, actions):
    shot = tab(window, name)
    root = find(window.contentItem(), lambda i: i.property("displayOptions") is not None)
    for choice, caption, script in actions:
        audio, spoken = narrate(backend, script)
        after, point = settings_shot(window, root, choice)
        yield audio, panel(frame("SETTINGS   /   " + name.upper(), caption), shot, after, point), spoken
        shot = after


def opening(backend, window):
    """The Open dialog with a link pasted."""
    button = find(window.contentItem(), lambda i: i.property("text") == "Open")
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, button.mapToScene(button.boundingRect().center()).toPoint())
    field = find(window.contentItem(), lambda i: i.property("placeholderText") == "Paste a web address")
    if not field:
        raise RuntimeError("The Open dialog did not appear")
    content = field
    while not find(content, lambda i: i.property("text") == "Open a reading"):
        content = content.parentItem()
    # the popup item adds the padding and background around its content
    dialog = content.parentItem()
    QTest.qWait(300)
    bounds = dialog.mapRectToScene(dialog.boundingRect()).toRect()
    crop = QRect(bounds.topLeft() * 2, bounds.size() * 2)
    before = shots(window, crop)
    field.setProperty("text", LINK)
    after = shots(window, crop)
    audio, spoken = narrate(backend, "Open a link, a file or a PDF.")
    QTest.keyClick(window, Qt.Key_Escape)
    return audio, card(frame("OPEN", "Open an article,\nfile or PDF."), before, after), spoken


def library(backend, window):
    for title, source, read, text in [
        ("Tide tables explained", "https://coast.example/tides", 0.2, "Tides follow the moon. " * 30),
        ("Quarterly report", "/home/sam/Documents/q3-report.pdf", 0.45, "Revenue grew in every region. " * 40),
        ("The night ferry", LINK, 0.7, "The last ferry leaves the harbor at midnight. " * 25),
    ]:
        passage = Passage(text, source=source)
        backend._store().save(Bookmark(passage, round(len(text) * read), False), title, "")
    backend._refresh()
    # shows the synced status without a bucket; the timer would otherwise try a real one
    backend.settings["sync"] = {"bucket": "harbor-notes"}
    backend._sync_timer.stop()
    backend._synced_at = time.time()
    backend.settingsChanged.emit()
    backend.syncChanged.emit()
    tab(window, "Library")
    shot = shots(window, QRect(40, 212, 1296, 880))
    del backend.settings["sync"]
    backend._sync_timer.stop()
    backend.settingsChanged.emit()
    audio, spoken = narrate(backend, "Bookmark it, and pick up where you left off, on any of your computers.")
    return audio, card(frame("LIBRARY", "Bookmark it.\nResume anywhere."), shot, shot), spoken


def scenes(backend, reader, window, directory):
    yield reading(backend, reader, "META + Y", "Read selected\ntext aloud.", SAMPLE)
    window.show()
    QTest.qWait(300)
    yield opening(backend, window)
    window.hide()
    QTest.qWait(100)
    window.show()
    QTest.qWait(300)
    yield library(backend, window)
    yield from settings(backend, window, "Reader", [
        ("OpenDyslexic", "Choose a\ntypeface.", "Try a different typeface, like Open Dyslexic."),
        ("Word", "Follow one word\nat a time.", "Switch from phrases to one word at a time."),
    ])
    yield from settings(backend, window, "Display", [
        ("Strong", "Dim the other\nlines.", "Dim the other lines to keep your place."),
    ])
    if (backend.readerFont, backend.highlight, backend.display["focus"]) != ("OpenDyslexic", "word", 2):
        raise RuntimeError("The settings walkthrough did not apply all three changes")
    window.hide()
    reply = last_reply(directory)
    hook = frame("AGENT HOOKS", "Save the last\nreply locally.")
    with QPainter(hook) as p:
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor("#17141f"))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(370, 168, 585, 264, 21, 21)
        label(p, 408, 222, "Claude Code or Codex   /   Sample reply", 18, "#ffca94")
        for i, line in enumerate(reply.text.split(". ")):
            label(p, 408, 275 + 40 * i, line.rstrip(".") + ".", 22, "#f6f2e9", "Literata")
    audio, spoken = narrate(backend, "Connect Claude Code or Codex with a hook. Press the shortcut to hear the latest reply.")
    yield audio, lambda t: hook, spoken
    yield reading(backend, reader, "META + SHIFT + Y", "Hear the last\nagent reply.", reply)


def timestamp(frame):
    seconds, fraction = divmod(frame, FPS)
    return f"00:{seconds // 60:02}:{seconds % 60:02},{fraction * 1000 // FPS:03}"


def render(backend, reader, window, directory):
    command = ["ffmpeg", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra",
               "-s", f"{SIZE[0]*2}x{SIZE[1]*2}", "-r", str(FPS), "-i", "-",
               "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", str(directory / "frames.mp4")]
    samples = engine.RATE // FPS
    captions = []
    start = 0
    with wave.open(str(directory / "voice.wav"), "wb") as track, subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
        track.setparams((1, 2, engine.RATE, 0, "NONE", "NONE"))
        for index, (audio, draw, spoken) in enumerate(scenes(backend, reader, window, directory)):
            frames = math.ceil(len(audio) / samples) + 10
            captions.append(f"{index+1}\n{timestamp(start)} --> {timestamp(start+frames-4)}\n{spoken}\n\n")
            start += frames
            audio = np.pad(audio, (0, frames * samples - len(audio)))
            track.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
            for i in range(frames):
                image = draw(i / FPS)
                encoder.stdin.write(image.constBits())
    if encoder.returncode:
        raise subprocess.CalledProcessError(encoder.returncode, command)
    (directory / "captions.srt").write_text("".join(captions))
    subprocess.run(["ffmpeg", "-loglevel", "error", "-i", "frames.mp4", "-i", "voice.wav",
                    "-i", "captions.srt", "-c:s", "mov_text", "-metadata:s:s:0", "language=eng",
                    "-disposition:s:0", "0", "-c:v", "copy", "-c:a", "aac", "-movflags", "+faststart", "demo.mp4"], cwd=directory, check=True)


def main():
    with tempfile.TemporaryDirectory(dir=OUT) as tmp, \
            patch.multiple(paths, CONFIG=Path(tmp) / "settings.json", LIBRARY=Path(tmp) / "library.sqlite3"):
        # a desktop-sized screen, so settings opens at its full size
        screen = Path(tmp) / "screen.json"
        screen.write_text(json.dumps({"screens": [{"name": "demo", "x": 0, "y": 0, "width": 3840, "height": 2400,
                                                   "logicalDpi": 96, "logicalBaseDpi": 96, "dpr": 1}]}))
        os.environ.update(QT_QPA_PLATFORM=f"offscreen:configfile={screen}", QT_QUICK_BACKEND="software", QT_SCALE_FACTOR="2")
        app = QGuiApplication([])
        QQuickWindow.setTextRenderType(QQuickWindow.TextRenderType.NativeTextRendering)
        for font in (HERE / "fonts").glob("*.[ot]tf"):
            QFontDatabase.addApplicationFont(str(font))
        with patch.object(engine, "Player", Recording), patch.object(shortcuts, "current", list):
            backend = Backend(engine.Engine())
        qml = QQmlApplicationEngine()
        qml.rootContext().setContextProperty("backend", backend)
        for name in ("Reader", "Settings"):
            qml.load(QUrl.fromLocalFile(str(HERE / f"qml/{name}.qml")))
        reader, window = qml.rootObjects()
        try:
            render(backend, reader, window, Path(tmp))
            (Path(tmp) / "demo.mp4").replace(OUT / "demo.mp4")
        finally:
            backend._autosave.stop()
            if backend._library:
                backend._library.db.close()
            shiboken6.delete(qml)


if __name__ == "__main__":
    main()
