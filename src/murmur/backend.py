from bisect import bisect_left, bisect_right
import re
import sys
import threading

import numpy as np
from PySide6.QtCore import Property, QObject, QRect, QTimer, Signal, Slot
from PySide6.QtGui import QGuiApplication, QKeySequence, QTextBlockFormat, QTextCursor
from PySide6.QtQuick import QQuickTextDocument

from . import paths, shortcuts
from .engine import ENVELOPE_STEP, VOICES, Engine, sentences

ACCENTS = {"a": "American", "b": "British"}
WORDS_PER_SECOND = 2.7
DISPLAY = {
    "theme": 0, "focus": 0, "spacing": 0, "width": 600, "lines": 5,
    "timing": 0, "motion": 1, "controls": 0,
}
PREVIEW = "Hi, I'm {name}. This is how I sound when I read to you."


def _sigils(engine: Engine) -> dict[str, list[float]]:
    """A closed shape per voice from the dimensions where Kokoro's voices differ most."""
    styles = np.stack([engine.voice_style(v)[40, 0] for v in VOICES])
    z = (styles - styles.mean(0)) / (styles.std(0) + 1e-6)
    dims = np.argsort(styles.std(0))[-22:]
    return {v: (0.62 + 0.38 * np.tanh(z[i, dims] / 1.4)).round(3).tolist() for i, v in enumerate(VOICES)}


class Backend(QObject):
    resumeChanged = Signal()
    textChanged = Signal()
    wordChanged = Signal()
    stateChanged = Signal()
    progressChanged = Signal()
    envelopeChanged = Signal()
    settingsChanged = Signal()
    voicesChanged = Signal()
    shortcutsChanged = Signal()
    settingsRequested = Signal()
    readerShownChanged = Signal()

    def __init__(self, engine: Engine):
        super().__init__()
        self.engine = engine
        self.settings = paths.load_settings()
        engine.player.volume = self.settings["volume"]
        self._resume = None
        self._last_selection = ""
        self._error = ""
        self._sentences = []
        self._text = ""
        self._astral = []
        self._word = (-1, -1)
        self._state = "idle"
        self._reader_shown = False
        self._preview: str | None = None
        self._envelope_len = 0
        # the clock and waveform span the whole text: earlier jobs' word starts and loudness before this job
        self._marks: list[tuple[float, int]] = []
        self._prefix: list[float] = []
        self._offset = 0.0
        self._timeline_speed: float | None = None
        self._absorbed = 0
        self._elapsed = self._total = 0.0
        self._level = 0.0
        self._sigils: dict[str, list[float]] = {}
        self._shortcuts = shortcuts.current()
        self.ticker = QTimer(self, interval=33, timeout=self._tick)
        self.idle = QTimer(self, singleShot=True, timeout=self._idle_quit)
        self._arm_idle()

    # reading

    def read(self, text: str, start: int = 0, preview: str | None = None):
        # settings changes and jumps within the same reading keep a pause
        paused = preview is None and text == self._text and self._reader_shown and self.engine.player.paused
        self._absorb()
        self._word = (-1, -1)
        if not preview and self._resume:
            self._resume = None
            self.resumeChanged.emit()
        if text != self._text:
            self._sentences = [pos for pos, part in sentences(text, 0) if part.strip()]
            self._text = text
            # Qt indexes UTF-16 units. Each non-BMP character takes two.
            self._astral = [i for i, ch in enumerate(text) if ord(ch) > 0xffff]
            self._marks, self._prefix, self._timeline_speed = [], [], None
            self.textChanged.emit()
        self._rebase(start, self.settings["speed"])
        self.wordChanged.emit()
        self._preview = preview
        self._envelope_len = -1
        self.engine.speak(self._text, preview or self.settings["voice"], self.settings["speed"], start,
                          self.settings.get("pauses", "short"), paused)
        self.ticker.start()
        self._set_shown(preview is None)
        self._tick()

    def _absorb(self):
        """Folds the current job's words and loudness into the whole-text timeline."""
        job = self.engine.job
        if job is None or job.id == self._absorbed or job.text != self._text:
            return
        self._absorbed = job.id
        self._marks = [m for m in self._marks if m[1] < job.start]
        self._marks += [(self._offset + w.t0, w.c0) for w in list(job.words)]
        self._prefix = self._prefix + list(job.envelope)

    def _rebase(self, start: int, speed: float):
        """Places a new job starting at `start` on the timeline, estimating any time never synthesized."""
        if self._timeline_speed and abs(self._timeline_speed - speed) > 1e-6:
            ratio = self._timeline_speed / speed
            self._marks = [(t * ratio, c) for t, c in self._marks]
            if self._prefix:
                n = max(1, round(len(self._prefix) * ratio))
                self._prefix = np.interp(np.linspace(0, len(self._prefix) - 1, n),
                                         np.arange(len(self._prefix)), self._prefix).round(3).tolist()
        self._timeline_speed = speed
        later = next((t for t, c in self._marks if c >= start), None)
        before = [m for m in self._marks if m[1] < start]
        if later is not None:
            at = later
        else:
            t0, c0 = before[-1] if before else (0.0, 0)
            at = t0 + len(re.findall(r"\w+", self._text[c0:start])) / (WORDS_PER_SECOND * speed)
        self._marks = before
        steps = round(at / ENVELOPE_STEP)
        self._prefix = (self._prefix + [0.0] * steps)[:steps]
        self._offset = steps * ENVELOPE_STEP

    def active(self) -> bool:
        return self.engine.job is not None and self._preview is None

    def _position(self) -> int:
        i = self.engine.current_index()
        job = self.engine.job
        return job.words[i].c0 if i >= 0 else job.start

    @Slot(int)
    def sentence(self, step: int):
        if not self.active() or not self._sentences:
            return
        index = max(0, bisect_right(self._sentences, self._position()) - 1) + step
        if index < len(self._sentences):
            self.read(self._text, self._sentences[max(0, index)])
        else:
            self.stop()

    def toggle(self, text: str, selection: bool = False) -> bool:
        """The shortcut: stop, switch, resume or retry. False when there's nothing to do."""
        # most Linux apps keep the primary selection after you click away, so a repeat means nothing selected
        repeat = selection and text == self._last_selection
        if selection and text.strip():
            self._last_selection = text
        empty = not text.strip() or repeat
        if self.active() and (empty or (text == self._text and self._state != "error")):
            self.stop()
        elif self._resume and (empty or text == self._resume[0]):
            self.resume()
        elif text.strip():
            self.read(text)
        else:
            return False
        return True

    @Slot()
    def retry(self):
        job = self.engine.job
        self.read(self._text, job.start if job else 0)

    @Slot()
    def resume(self):
        if self._resume:
            self.read(*self._resume)

    @Slot()
    def stop(self):
        if self.active() and self._state != "error":
            self._resume = (self._text, self._position())
            self.resumeChanged.emit()
        self._finish()

    def _finish(self):
        self._absorb()
        self.engine.stop()
        self.ticker.stop()
        self._preview = None
        self._set_state("idle")
        self._set_shown(False)
        self._arm_idle()

    @Slot()
    def togglePause(self):
        if self.engine.job:
            self.engine.player.paused = not self.engine.player.paused
            self._tick()

    def _qt_position(self, pos: int) -> int:
        return pos + bisect_left(self._astral, pos)

    @Slot(int)
    def jumpToPosition(self, pos: int):
        for index in self._astral:
            if index >= pos:
                break
            pos -= 1
        self.jump(pos)

    def jump(self, pos: int):
        """Restart at the word holding `pos`; also how a new speed applies mid-read."""
        start = max(0, min(pos, len(self._text)))
        while start > 0 and not self._text[start - 1].isspace():
            start -= 1
        self.read(self._text, start)

    @Slot(float)
    def seek(self, fraction: float):
        job = self.engine.job
        if not job:
            return
        target = fraction * max(self._total, 0.01)
        anchors = sorted(self._marks + [(self._offset, job.start)]
                         + [(self._offset + w.t0, w.c0) for w in list(job.words)]
                         + [(self._total, len(self._text))])
        i = max(1, min(len(anchors) - 1, bisect_left(anchors, (target, -1))))
        (t0, c0), (t1, c1) = anchors[i - 1], anchors[i]
        if t1 - t0 < 1.5:
            # synthesized words: take the nearest
            self.jump(c0 if target - t0 < t1 - target else c1)
        else:
            # time only estimated: move through the text in proportion
            self.jump(round(c0 + (c1 - c0) * (target - t0) / (t1 - t0)))

    @Slot(str)
    def preview(self, voice: str):
        if self.active():
            # the reading itself switches voice instead
            return
        self.read(PREVIEW.format(name=voice[3:].title()), preview=voice)

    def _tick(self):
        e = self.engine
        job = e.job
        if error := e.load_error or (job.error if job else None):
            self._error = error
            preview = self._preview is not None
            if preview:
                # settings shows the error; nothing is left to play
                self._preview = None
                self.engine.stop()
                self.ticker.stop()
                self._arm_idle()
            if preview or self._state != "error":
                self._state = "error"
                self.stateChanged.emit()
            return
        if job is None:
            return
        if not e.ready:
            self._set_state("downloading" if e.download is not None else "loading")
        elif e.player.paused:
            self._set_state("paused")
        else:
            self._set_state("speaking" if job.words else "thinking")
        i = e.current_index(self.display["timing"] / 1000)
        word = (job.words[i].c0, job.words[i].c1) if i >= 0 else (-1, -1)
        if word != self._word and self._preview is None:
            self._word = word
            self.wordChanged.emit()
        pos = e.player.position()
        rest = self._text[job.words[-1].c1:] if job.words else self._text[job.start:]
        remaining = len(re.findall(r"\w+", rest))
        estimate = job.duration if job.synth_done else job.duration + remaining / (WORDS_PER_SECOND * job.speed)
        self._elapsed, self._total = self._offset + pos, self._offset + max(estimate, pos)
        step = int(pos / 0.08)
        self._level = job.envelope[step] if step < len(job.envelope) else 0.0
        self.progressChanged.emit()
        if len(job.envelope) != self._envelope_len:
            self._envelope_len = len(job.envelope)
            self.envelopeChanged.emit()
        if e.finished():
            self._finish()

    def _set_state(self, state: str):
        if state != self._state:
            self._state = state
            self.stateChanged.emit()

    def _set_shown(self, shown: bool):
        if shown != self._reader_shown:
            self._reader_shown = shown
            self.readerShownChanged.emit()

    # idle quit

    def _arm_idle(self):
        minutes = self.settings.get("idle_minutes", 10)
        if minutes:
            self.idle.start(minutes * 60_000)
        else:
            self.idle.stop()

    def _idle_quit(self):
        if self.engine.job is None and not self.settingsOpen:
            QGuiApplication.quit()
        else:
            self._arm_idle()

    settingsOpen = False

    @Slot(bool)
    def setSettingsOpen(self, open_: bool):
        self.settingsOpen = open_
        if open_:
            threading.Thread(target=self._load_sigils, daemon=True).start()
        self._arm_idle()

    def _load_sigils(self):
        if not self._sigils:
            try:
                self._sigils = _sigils(self.engine)
            except OSError:
                return
            QTimer.singleShot(0, self, self.voicesChanged.emit)

    @Slot()
    def openSettings(self):
        self.settingsRequested.emit()

    @Slot()
    def quit(self):
        QGuiApplication.quit()

    # settings

    def _save(self, **kw):
        self.settings.update(kw)
        paths.save_settings(self.settings)
        self.settingsChanged.emit()

    @Slot(QQuickTextDocument, int)
    def spaceLines(self, document, spacing):
        cursor = QTextCursor(document.textDocument())
        cursor.select(QTextCursor.Document)
        fmt = QTextBlockFormat()
        fmt.setLineHeight(spacing, QTextBlockFormat.ProportionalHeight.value)
        cursor.mergeBlockFormat(fmt)

    @Slot(str, int)
    def setDisplay(self, key: str, value: int):
        if key in DISPLAY:
            self._save(display=self.display | {key: value})

    @Slot(int)
    def setReaderSize(self, size: int):
        self._save(reader_size=max(16, min(30, size)))

    @Slot(str)
    def setReaderFont(self, font: str):
        if font in ("Literata", "Bricolage Grotesque", "OpenDyslexic"):
            self._save(reader_font=font)

    @Slot(str)
    def setHighlight(self, mode: str):
        if mode in ("word", "phrase", "line"):
            self._save(highlight=mode)

    @Slot(str)
    def setVoice(self, voice: str):
        self._save(voice=voice)
        if self.active():
            self.jump(self._position())

    @Slot(float)
    def setSpeed(self, speed: float):
        self._save(speed=round(speed, 2))
        if self.active():
            self.jump(self._position())

    @Slot(float)
    def setVolume(self, volume: float):
        self.engine.player.volume = volume
        self._save(volume=round(volume, 2))

    @Slot(str)
    def setPauses(self, pauses: str):
        self._save(pauses=pauses)
        if self.active():
            self.jump(self._position())

    @Slot(int)
    def setIdleMinutes(self, minutes: int):
        self._save(idle_minutes=minutes)
        self._arm_idle()

    # shortcuts, on KDE, GNOME and Windows

    @Slot(str, int, result=bool)
    def setShortcut(self, name: str, combo: int) -> bool:
        if not shortcuts.assign(name, combo):
            return False
        self._shortcuts = shortcuts.current()
        self.shortcutsChanged.emit()
        return True

    @Slot(bool)
    def blockShortcuts(self, block: bool):
        shortcuts.block(block)

    @Slot(result=QRect)
    def screenArea(self) -> QRect:
        return QGuiApplication.primaryScreen().availableGeometry()

    @Slot(int, result=str)
    def keyText(self, combo: int) -> str:
        text = QKeySequence(combo).toString(QKeySequence.NativeText)
        return text.replace("Meta", "Win") if sys.platform == "win32" else text

    # properties

    canResume = Property(bool, lambda s: s._resume is not None, notify=resumeChanged)
    display = Property("QVariantMap", lambda s: DISPLAY | s.settings.get("display", {}), notify=settingsChanged)
    text = Property(str, lambda s: s._text, notify=textChanged)
    wordStart = Property(int, lambda s: s._qt_position(s._word[0]), notify=wordChanged)
    wordEnd = Property(int, lambda s: s._qt_position(s._word[1]), notify=wordChanged)
    state = Property(str, lambda s: s._state, notify=stateChanged)
    readerShown = Property(bool, lambda s: s._reader_shown, notify=readerShownChanged)
    previewing = Property(str, lambda s: s._preview or "", notify=stateChanged)
    download = Property(float, lambda s: s.engine.download or 0.0, notify=progressChanged)
    elapsed = Property(float, lambda s: s._elapsed, notify=progressChanged)
    total = Property(float, lambda s: s._total, notify=progressChanged)
    level = Property(float, lambda s: s._level, notify=progressChanged)
    error = Property(str, lambda s: s._error, notify=stateChanged)
    envelope = Property(list, lambda s: s._prefix + (s.engine.job.envelope if s.engine.job else []),
                        notify=envelopeChanged)
    readerSize = Property(int, lambda s: s.settings.get("reader_size", 20), notify=settingsChanged)
    readerFont = Property(str, lambda s: s.settings.get("reader_font", "Literata"), notify=settingsChanged)
    highlight = Property(str, lambda s: s.settings.get("highlight", "phrase"), notify=settingsChanged)
    voice = Property(str, lambda s: s.settings["voice"], notify=settingsChanged)
    speed = Property(float, lambda s: s.settings["speed"], notify=settingsChanged)
    volume = Property(float, lambda s: s.settings["volume"], notify=settingsChanged)
    pauses = Property(str, lambda s: s.settings.get("pauses", "short"), notify=settingsChanged)
    idleMinutes = Property(int, lambda s: s.settings.get("idle_minutes", 10), notify=settingsChanged)
    hasShortcuts = Property(bool, lambda s: shortcuts.available(), constant=True)
    shortcutList = Property(list, lambda s: s._shortcuts, notify=shortcutsChanged)

    @Property(list, notify=voicesChanged)
    def voices(self):
        return [{"id": v, "name": v[3:].title(), "accent": ACCENTS[v[0]],
                 "gender": "Female" if v[1] == "f" else "Male", "sigil": self._sigils.get(v, [])}
                for v in VOICES]
