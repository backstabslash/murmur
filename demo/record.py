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

OUT = Path(__file__).parent
FPS = 30
SAMPLE = ("It was still dark when we reached the fishing harbor. "
          "A ribbon of light stretched across the water.")
REPLY = "I fixed the timetable. The first ferry now leaves at seven. All twelve tests passed."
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
        with patch.object(sys, "argv", ["murmur", "last"]), patch.object(cli, "send") as send:
            cli.main()
            send.assert_called_once_with("toggle", REPLY)
            return send.call_args.args[1]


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
    return np.concatenate(backend.engine.player.chunks)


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
    audio = narrate(backend, text)
    base = frame(title, caption)

    def draw(t):
        backend.engine.player.elapsed = t
        backend._tick()
        image = base.copy()
        with QPainter(image) as p:
            p.drawImage(357, (SIZE[1] - reader.height()) // 2, capture(reader))
        return image

    return audio, draw


def settings_shot(window, choice):
    def find(item):
        if not item.isVisible():
            return
        if choice == "Text size" and item.property("from") == 16 and item.property("to") == 30:
            return item.mapToScene(QPoint(9 + round((item.width() - 18) * 8 / 14), 15)).toPoint()
        if choice != "Text size" and item.property("text") == choice:
            return item.mapToScene(item.boundingRect().center()).toPoint()
        for child in item.childItems():
            point = find(child)
            if point:
                return point

    point = find(window.contentItem())
    if not point:
        raise RuntimeError(f"Missing setting: {choice}")
    QTest.mouseClick(window, Qt.LeftButton, Qt.NoModifier, point)
    samples = []
    for _ in range(10):
        QTest.qWait(1000 // FPS)
        samples.append(capture(window).copy(40, 212, 1296, 1260))
    return samples, point - QPoint(20, 106)


def settings(backend, window, tab, actions):
    shot, _ = settings_shot(window, tab)
    for choice, caption, script in actions:
        audio = narrate(backend, script)
        base = frame("SETTINGS   /   " + tab.upper(), caption)
        after, point = settings_shot(window, choice)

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
                p.drawImage(0, 0, shot[-1] if step < 0 else after[step])
                if 0.15 < t < 1:
                    p.setRenderHint(QPainter.Antialiasing)
                    p.setPen(QPen(QColor("#ffbc80"), 3))
                    r = int(12 + 16 * t)
                    p.drawEllipse(point, r, r)
            return image

        yield audio, draw
        shot = after


def scenes(backend, reader, window, directory):
    yield reading(backend, reader, "META + Y", "Read selected\ntext aloud.", SAMPLE)
    window.show()
    QTest.qWait(300)
    yield from settings(backend, window, "Reader", [
        ("OpenDyslexic", "Choose a\ntypeface.", "Try a different typeface, like Open Dyslexic."),
        ("Text size", "Make the text\nlarger.", "Make the text a little larger."),
        ("Word", "Follow one word\nat a time.", "Switch from phrases to one word at a time."),
    ])
    yield from settings(backend, window, "Display", [
        ("Open", "Give the words\nmore space.", "Add space between the words."),
        ("Strong", "Dim the other\nlines.", "Dim the other lines to keep your place."),
    ])
    if (backend.readerSize, backend.readerFont, backend.highlight, backend.display["spacing"], backend.display["focus"]) != (
            24, "OpenDyslexic", "word", 1, 2):
        raise RuntimeError("The settings walkthrough did not apply all five changes")
    window.hide()
    reply = last_reply(directory)
    hook = frame("AGENT HOOKS", "Save the last\nreply locally.")
    with QPainter(hook) as p:
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor("#17141f"))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(370, 168, 585, 264, 21, 21)
        label(p, 408, 222, "Claude Code or Codex   /   Sample reply", 18, "#ffca94")
        for i, line in enumerate(reply.split(". ")):
            label(p, 408, 275 + 40 * i, line.rstrip(".") + ".", 22, "#f6f2e9", "Literata")
    yield narrate(backend, "Connect Claude Code or Codex with a hook. Press the shortcut to hear the latest reply."), lambda t: hook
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
        for index, (audio, draw) in enumerate(scenes(backend, reader, window, directory)):
            frames = math.ceil(len(audio) / samples) + 10
            captions.append(f"{index+1}\n{timestamp(start)} --> {timestamp(start+frames-4)}\n{backend.text}\n\n")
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
    os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", QT_SCALE_FACTOR="2")
    app = QGuiApplication([])
    QQuickWindow.setTextRenderType(QQuickWindow.TextRenderType.NativeTextRendering)
    for font in (HERE / "fonts").glob("*.[ot]tf"):
        QFontDatabase.addApplicationFont(str(font))
    with tempfile.TemporaryDirectory(dir=OUT) as tmp, patch.object(paths, "CONFIG", Path(tmp) / "settings.json"):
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
            shiboken6.delete(qml)


if __name__ == "__main__":
    main()
