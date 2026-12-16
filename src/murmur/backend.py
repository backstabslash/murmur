from array import array
from bisect import bisect_left, bisect_right
from dataclasses import replace
from http.client import HTTPException
import re
import sqlite3
import sys
import threading
import time

import numpy as np
from PySide6.QtCore import Property, QObject, QRect, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QFont, QGuiApplication, QKeySequence, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextFormat
from PySide6.QtQuick import QQuickTextDocument
from PySide6.QtWidgets import QFileDialog

from . import paths, shortcuts, sources, sync
from .engine import ENVELOPE_STEP, VOICES, Engine, sentences
from .library import Library
from .reading import Bookmark, Skim
from .text import Passage, is_english

ACCENTS = {"a": "American", "b": "British"}
LETTERS_PER_SECOND = 11
ENVELOPE_BUCKETS = 2048
PLACE = ("position", "skim", "finished", "size", "added", "completed", "skimmed", "listened", "estimated_seconds", "first_skipped")
DISPLAY = {
    "theme": 0, "focus": 0, "spacing": 0, "width": 600, "lines": 5,
    "timing": 0, "motion": 1, "controls": 0, "articles": 1,
}
SYNC = {"bucket": "", "folder": "murmur", "profile": "", "endpoint": ""}
PREVIEW = "Hi, I'm {name}. This is how I sound when I read to you."


def _sigils(engine: Engine) -> dict[str, list[float]]:
    """A closed shape per voice from the dimensions where Kokoro's voices differ most."""
    styles = np.stack([engine.voice_style(v)[40, 0] for v in VOICES])
    z = (styles - styles.mean(0)) / (styles.std(0) + 1e-6)
    dims = np.argsort(styles.std(0))[-22:]
    return {v: (0.62 + 0.38 * np.tanh(z[i, dims] / 1.4)).round(3).tolist() for i, v in enumerate(VOICES)}


class Backend(QObject):
    sourceFinished = Signal(str)
    _sourceLoaded = Signal(object, object, str)
    libraryChanged = Signal()
    placesChanged = Signal()
    historyChanged = Signal()
    skimChanged = Signal()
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
    syncChanged = Signal()
    _synced = Signal(str)

    def __init__(self, engine: Engine):
        super().__init__()
        self.engine = engine
        self._pending = None
        self._sourceLoaded.connect(self._source_ready)
        self.settings = paths.load_settings()
        engine.player.volume = self.settings["volume"]
        self._history: list[Bookmark] = []
        self._library = None
        self._saved = []
        self._places = {}
        self._current: Bookmark | None = None
        self._listening_start = 0.0
        self._remaining = {}
        self._last_checkpoint = None
        self._library_error = ""
        self._save_details = None
        if paths.LIBRARY.exists():
            try:
                self._library = Library(paths.LIBRARY)
                self._saved, self._places = self._split(self._library.saved())
                if self.keepHistory:
                    self._history = self._library.recent()
            except (OSError, sqlite3.Error, ValueError) as error:
                self._library_error = str(error)
        self._passage = Passage("")
        self._source = ""
        self._skim: Skim | None = None
        self._skimming = False
        self._paused_at = None
        self._last_selection = ""
        self._error = ""
        self._sentences = []
        self._letter_ends = array("I")
        self._text = ""
        self._astral = []
        self._word = (-1, -1)
        self._state = "idle"
        self._reader_shown = False
        self._preview: str | None = None
        self._envelope_len = 0
        # the clock and waveform span the whole text: earlier jobs' word starts and loudness before this job
        self._marks: list[tuple[float, int]] = []
        self._prefix = np.empty(0)
        self._offset = 0.0
        self._timeline_speed: float | None = None
        # seconds per letter at 1x, learned from this text as it's synthesized
        self._pace = 1 / LETTERS_PER_SECOND
        self._absorbed = 0
        self._elapsed = self._total = 0.0
        self._level = 0.0
        self._sigils: dict[str, list[float]] = {}
        self._shortcuts = shortcuts.current()
        self.ticker = QTimer(self, interval=33, timeout=self._tick)
        self.idle = QTimer(self, singleShot=True, timeout=self._idle_quit)
        self._arm_idle()
        self._autosave = QTimer(self, interval=10000, timeout=self.checkpoint)
        self._autosave.start()
        self._syncing = self._sync_again = False
        self._sync_error = ""
        self._synced_at = 0.0
        self._synced.connect(self._sync_done)
        self._sync_timer = QTimer(self, singleShot=True, interval=2000, timeout=self.syncNow)
        self._waiting = None
        self._wait = QTimer(self, singleShot=True, interval=2000, timeout=self._play_waiting)
        self._sync_soon()

    # library

    saved = Property(list, lambda s: s._saved, notify=libraryChanged)
    # kept apart from saved so autosaving a place doesn't rebuild the list and lose its scroll and focus
    places = Property("QVariantMap", lambda s: {
        k: p | {"left": s._left(k, p["position"], p["skim"])} for k, p in s._places.items()}, notify=placesChanged)
    libraryError = Property(str, lambda s: s._library_error, notify=libraryChanged)
    keepHistory = Property(bool, lambda s: s.settings.get("keep_history", False), notify=settingsChanged)
    currentKey = Property(str, lambda s: s._passage.key if s.active() else "", notify=historyChanged)
    currentSource = Property(str, lambda s: s._passage.source, notify=textChanged)

    def _store(self):
        if self._library is None:
            self._library = Library(paths.LIBRARY)
        return self._library

    def _saved_entry(self, key):
        """A saved reading as stored, with any progress synced from another computer since this session's entry."""
        try:
            state = self._library and self._library.state(key)
            return self._library.get(key) if state and not state.get("deleted") else None
        except (sqlite3.Error, ValueError):
            return None

    @staticmethod
    def _split(rows):
        return ([{k: v for k, v in row.items() if k not in PLACE} for row in rows],
                {row["id"]: {k: row[k] for k in PLACE} for row in rows})

    def _left(self, key, position, skim):
        cached = self._remaining.get(key)
        if cached and cached[:2] == (position, skim):
            return cached[2]
        entry = self._entry(key) or self._library.get(key)
        passage = entry.passage
        if skim:
            short = self._skim if passage == self._passage else Skim(passage.narration())
            left = len(short.text) - short.resume(position) if short.starts else 0
        else:
            start, end = passage.unspoken or (0, 0)
            left = len(passage.text) - position - max(0, end - max(start, position))
        self._remaining[key] = (position, skim, left)
        return left

    def _refresh(self):
        saved, places = self._split(self._library.saved())
        changed = self._saved != saved or bool(self._library_error)
        moved = self._places != places
        self._saved, self._places = saved, places
        self._library_error = ""
        if changed:
            self.libraryChanged.emit()
        if moved:
            self.placesChanged.emit()

    def _listened(self):
        return self._current.listened + max(0.0, self.engine.player.position() - self._listening_start)

    def _entry(self, key):
        if key == self.currentKey and key:
            return replace(self._current, position=self._place(self._position()), skim=self._skimming,
                           listened=self._listened())
        return next((e for e in self._history if e.passage.key == key), None)

    @Slot(str, str, str, result=str)
    def saveReading(self, key, title, notes):
        try:
            entry = self._entry(key)
            if entry is None and any(item["id"] == key for item in self._saved):
                entry = self._store().get(key)
            if not entry:
                return "This reading is no longer available."
            self._store().save(entry, title, notes)
            self._refresh()
        except (OSError, sqlite3.Error, ValueError) as error:
            return str(error)
        self._sync_soon()
        return ""

    @Slot(str, result=str)
    def removeSaved(self, key):
        try:
            self._store().remove(key)
            self._remaining.pop(key, None)
            self._refresh()
        except (OSError, sqlite3.Error) as error:
            return str(error)
        self._sync_soon()
        return ""

    @Slot(str)
    def markFinished(self, key):
        if key == self.currentKey:
            return
        now = int(time.time())
        try:
            if self._library:
                self._library.finish(key, now)
                self._refresh()
        except (OSError, sqlite3.Error) as error:
            self._library_error = str(error)
            self.libraryChanged.emit()
            return
        self._history = [replace(e, position=0, finished=True, completed=now, skimmed=False, first_skipped=None)
                         if e.passage.key == key else e for e in self._history]
        self.historyChanged.emit()
        self._sync_soon()

    @Slot(str)
    def playSaved(self, key):
        if key == self.currentKey:
            if self.engine.player.paused:
                self.togglePause()
            return
        self._after_sync(key, lambda: self._play_saved(key))

    def _play_saved(self, key):
        try:
            entry = self._store().get(key)
            self.read(entry.passage, entry.position, entry.skim)
        except (OSError, sqlite3.Error, ValueError) as error:
            self._library_error = str(error)
            self.libraryChanged.emit()

    def _after_sync(self, key, play):
        """Another computer may have moved this saved reading on, so pull first, waiting two seconds at most."""
        if key not in self._places or not self.syncConfig["bucket"]:
            play()
            return
        self._waiting = (key, play)
        self._wait.start()
        self.syncNow()
        self.syncChanged.emit()

    def _play_waiting(self):
        waiting = self._waiting
        self._cancel_wait()
        if waiting:
            waiting[1]()

    def _cancel_wait(self):
        self._wait.stop()
        if self._waiting:
            self._waiting = None
            self.syncChanged.emit()

    @Slot(bool)
    def setKeepHistory(self, enabled):
        try:
            if enabled:
                self._store()
            self._save(keep_history=enabled)
        except (OSError, sqlite3.Error) as error:
            self.settings["keep_history"] = not enabled
            self._library_error = str(error)
            self.libraryChanged.emit()
            return
        self._sync(self._entry(self.currentKey))

    @Slot()
    def checkpoint(self):
        if not self.active() or not (self.keepHistory or any(row["id"] == self.currentKey for row in self._saved)):
            return
        entry = self._entry(self.currentKey)
        if entry != self._last_checkpoint:
            self._sync(entry)

    def _sync(self, entry=None):
        if not self.keepHistory and not self._library:
            return
        recent = list(self._history) if self.keepHistory else []
        if self.keepHistory and entry and (not recent or recent[0].passage.key != entry.passage.key):
            recent.insert(0, entry)
        try:
            self._store().sync(recent[:10], entry)
            self._last_checkpoint = entry
            self._refresh()
        except (OSError, sqlite3.Error) as error:
            self._library_error = str(error)
            self.libraryChanged.emit()

    # reading

    @Slot(result=QUrl)
    def chooseFile(self):
        # Qt Quick's fallback picker crashes when changing folders from its sidebar.
        path, _ = QFileDialog.getOpenFileName(
            None, "Open a document", "", "Documents (*.txt *.md *.markdown *.html *.htm *.xhtml *.pdf);;All files (*)"
        )
        return QUrl.fromLocalFile(path)

    @Slot(QUrl)
    @Slot(QUrl, str, str)
    def openFile(self, url, title=None, notes=""):
        if not url.isLocalFile():
            self.sourceFinished.emit("Choose a local file.")
            return
        self._open_source(url.toLocalFile(), title, notes)

    @Slot(str)
    @Slot(str, str, str)
    def openUrl(self, address, title=None, notes=""):
        url = QUrl(address.strip(), QUrl.StrictMode)
        if not url.isValid() or url.scheme() not in ("http", "https") or not url.host():
            self.sourceFinished.emit("Enter a full address starting with https:// or http://.")
            return
        self._open_source(url.toString(QUrl.FullyEncoded), title, notes)

    def _open_source(self, source, title, notes):
        self._save_details = (title, notes) if title is not None else None
        token = self._pending = object()

        def load():
            try:
                passage = sources.load(source)
                if not is_english(passage.text):
                    raise ValueError("murmur only reads English for now.")
            except (OSError, ValueError, LookupError, HTTPException) as error:
                self._sourceLoaded.emit(token, None, str(error) or "Could not open this document.")
            else:
                self._sourceLoaded.emit(token, passage, "")

        threading.Thread(target=load, daemon=True).start()

    @Slot(object, object, str)
    def _source_ready(self, token, passage, error):
        if token is not self._pending:
            return
        self._pending = None
        details, self._save_details = self._save_details, None
        if passage is not None and details:
            title, notes = details
            if any(row["id"] == passage.key for row in self._saved):
                error = "Already saved. Edit the existing reading in Library."
            else:
                try:
                    entry = self._entry(passage.key) or Bookmark(passage, 0, False)
                    self._store().save(entry, title, notes)
                    self._refresh()
                    self._sync_soon()
                except (OSError, sqlite3.Error) as exc:
                    error = str(exc)
        elif passage is not None:
            self.openPassage(passage)
        self.sourceFinished.emit(error)

    def openPassage(self, passage: Passage):
        """A document opened again continues from its saved or recent place."""
        if passage.key == self.currentKey:
            self._cancel_reading_open()
            if self._state == "error":
                self.read(passage, self._place(self._position()), self._skimming)
            elif self.engine.player.paused:
                self.togglePause()
            return
        if passage.key in self._places:

            def play():
                place = self._places.get(passage.key, {})
                self.read(passage, place.get("position", 0), bool(place.get("skim")))
            self._after_sync(passage.key, play)
            return
        for i, entry in enumerate(self._history):
            if entry.passage.key == passage.key and not entry.finished:
                self.read(passage, entry.position, entry.skim)
                return
        self.read(passage)

    def _cancel_reading_open(self):
        # a save for later doesn't touch playback, so only the dialog cancels it
        if self._save_details is None:
            self.cancelOpen()

    @Slot()
    def cancelOpen(self):
        if self._pending is not None:
            self._pending = None
            self._save_details = None
            self.sourceFinished.emit("Opening cancelled.")

    def _remember(self, finished=False, interrupted=True):
        if not self.active():
            return
        pos = 0 if finished else self._position()
        if interrupted and not finished and self._state != "error" and self._sentences:
            pos = self._sentences[max(0, bisect_right(self._sentences, pos) - 1)]
        if not finished:
            pos = self._place(pos)
        entry = self._entry(self.currentKey)
        if finished:
            skimmed = self._skimming or entry.first_skipped is not None
            if entry.completed is None or (entry.skimmed and not skimmed):
                entry = replace(entry, completed=int(time.time()), skimmed=skimmed)
            entry.first_skipped = None
        self._history.insert(0, replace(entry, position=pos, finished=finished, interrupted=interrupted))
        if len(self._history) > 10:
            self._remaining.pop(self._history.pop().passage.key, None)
        self._sync(self._history[0])

    def read(self, passage: Passage | str, start: int = 0, skim: bool = False, returning: bool = False):
        self._cancel_reading_open()
        self._cancel_wait()
        if isinstance(passage, str):
            passage = Passage(passage)
        previous = self._entry(passage.key)
        if passage.key != self.currentKey:
            previous = self._saved_entry(passage.key) or previous
        self._history = [entry for entry in self._history if entry.passage.key != passage.key]
        if self.active() and self._passage.key != passage.key:
            self._remember(interrupted=not returning)
        saved = self._places.get(passage.key, {})
        self._current = Bookmark(passage, start, skim, interrupted=False,
                                 completed=previous.completed if previous else saved.get("completed"),
                                 skimmed=previous.skimmed if previous else bool(saved.get("skimmed")),
                                 listened=previous.listened if previous else saved.get("listened", 0.0),
                                 first_skipped=previous.first_skipped if previous else saved.get("first_skipped"))
        self._begin(passage, start, skim, stored=True)
        self.checkpoint()
        self.historyChanged.emit()

    def _begin(self, passage: Passage, start: int = 0, skim: bool = False, preview: str | None = None,
               stored: bool = False):
        changed = passage != self._passage
        if changed:
            self._passage = passage
            self._source = passage.narration()
            self._skim = Skim(self._source)
            self._astral = [i for i, ch in enumerate(passage.text) if ord(ch) > 0xffff]
        self._skimming = bool(skim and self._skim and self._skim.skipped)
        if stored and self._skimming:
            if self._current.first_skipped is None:
                self._current.first_skipped = self._skim.skipped[0][0]
            start = self._skim.resume(start)
        self._play(start, preview, keep_pause=not changed, new_reading=stored)
        if changed:
            self.textChanged.emit()
        self.skimChanged.emit()

    def _play(self, start: int, preview: str | None = None, keep_pause=True, new_reading=False):
        if self.active() and not new_reading:
            self._current.listened = self._listened()
        self._listening_start = 0.0
        if self._current and not self._skimming:
            gap = self._current.first_skipped
            if gap is not None and start <= gap:
                self._current.first_skipped = None
        paused = keep_pause and preview is None and self._reader_shown and self.engine.player.paused
        self._paused_at = None
        text = self._skim.text if self._skimming else self._source
        self._absorb()
        self._word = (-1, -1)
        if text != self._text:
            self._sentences = [pos for pos, part in sentences(text, 0) if part.strip()]
            self._text = text
            self._letter_ends = array("I", (m.end() for m in re.finditer(r"[^\W_]", text)))
            self._marks, self._prefix, self._timeline_speed = [], np.empty(0), None
            self._pace = 1 / LETTERS_PER_SECOND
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
        if job.words:
            self._pace = self._job_pace(job) * job.speed
        self._marks = [m for m in self._marks if m[1] < job.start]
        self._marks += [(self._offset + w.t0, w.c0) for w in list(job.words)]
        self._prefix = np.concatenate((self._prefix, job.envelope))

    def _job_pace(self, job) -> float:
        """Seconds per letter at the job's speed, measured from the audio so far."""
        ends = self._letter_ends
        synthesized = job.words[-1].c1 if job.words else job.start
        letters = max(0, bisect_right(ends, synthesized) - bisect_right(ends, job.start))
        # the longer the text, the more a few odd sentences would swing the total
        prior = min(20000, max(100, 0.2 * len(ends)))
        return (job.duration + prior * self._pace / job.speed) / (letters + prior)

    def _rebase(self, start: int, speed: float):
        """Places a new job starting at `start` on the timeline, estimating any time never synthesized."""
        if self._timeline_speed and abs(self._timeline_speed - speed) > 1e-6:
            ratio = self._timeline_speed / speed
            self._marks = [(t * ratio, c) for t, c in self._marks]
            if len(self._prefix):
                n = max(1, round(len(self._prefix) * ratio))
                self._prefix = np.interp(np.linspace(0, len(self._prefix) - 1, n),
                                         np.arange(len(self._prefix)), self._prefix).round(3)
        self._timeline_speed = speed
        exact = next((t for t, c in self._marks if c == start), None)
        before = [m for m in self._marks if m[1] < start]
        if exact is not None and start:
            at = exact
        else:
            t0, c0 = before[-1] if before else (0.0, 0)
            at = t0 + (bisect_right(self._letter_ends, start) - bisect_right(self._letter_ends, c0)) * self._pace / speed
        self._marks = before
        steps = round(at / ENVELOPE_STEP)
        self._prefix = np.concatenate((self._prefix[:steps], np.zeros(max(0, steps - len(self._prefix)))))
        self._offset = steps * ENVELOPE_STEP

    def _bucket(self) -> int:
        job = self.engine.job
        return max(1, -(-(len(self._prefix) + (len(job.envelope) if job else 0)) // ENVELOPE_BUCKETS))

    def _envelope(self) -> list[float]:
        """The loudness timeline in a bounded number of buckets, so drawing it costs the same for a book."""
        job = self.engine.job
        values = np.concatenate((self._prefix, job.envelope if job else []))
        size = self._bucket()
        return np.maximum.reduceat(values, np.arange(0, len(values), size)).tolist() if len(values) else []

    def _levels(self) -> list[float]:
        job = self.engine.job
        live = job.envelope if job else []
        first, split = int(self._elapsed / ENVELOPE_STEP) - 11, len(self._prefix)
        return [float(self._prefix[i]) if 0 <= i < split else live[i - split] if 0 <= i - split < len(live) else 0.0
                for i in range(first, first + 22)]

    def active(self) -> bool:
        return self.engine.job is not None and self._preview is None

    def _place(self, pos: int) -> int:
        """Stored positions index the full text, so they survive changes to how skimming works."""
        return self._skim.original(pos) if self._skimming else pos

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
            self._play(self._sentences[max(0, index)])
        else:
            self.stop()

    def toggle(self, passage: Passage | str, selection: bool = False) -> bool:
        """The shortcut: stop, switch, resume or retry. False when there's nothing to do."""
        if isinstance(passage, str):
            passage = Passage(passage)
        text = passage.text
        # A stale Linux primary selection can stop playback. When idle, always honor the selected text.
        repeat = selection and text == self._last_selection
        if selection and text.strip():
            self._last_selection = text
        empty = not text.strip()
        if self.active() and (empty or repeat or (text == self._passage.text and self._state != "error")):
            self.stop()
        elif empty and self.canResume:
            self.resume()
        elif text.strip():
            for i, item in enumerate(self._history):
                if item.passage == passage:
                    self.openReading(i)
                    break
            else:
                self.openPassage(passage)
        else:
            return False
        return True

    @Slot()
    def retry(self):
        job = self.engine.job
        self._play(job.start if job else 0)

    def _previous(self) -> int:
        if not self.active() and self._history and not self._history[0].finished:
            return 0
        for i, entry in enumerate(self._history):
            if entry.interrupted and not entry.finished:
                return i
        return next((i for i, entry in enumerate(self._history) if not entry.finished), -1)

    @Slot(result=bool)
    def resume(self):
        index = self._previous()
        self.openReading(index)
        return index >= 0

    @Slot(int)
    def openReading(self, index):
        if 0 <= index < len(self._history):
            entry = self._history[index]

            def play():
                place = self._places.get(entry.passage.key)
                position, skim = (place["position"], bool(place["skim"])) if place else (entry.position, entry.skim)
                self.read(entry.passage, position, skim, returning=True)
            self._after_sync(entry.passage.key, play)

    @Slot()
    def clearHistory(self):
        for entry in self._history:
            self._remaining.pop(entry.passage.key, None)
        self._history.clear()
        if self.currentKey and self.currentKey not in self._places:
            self._current.completed = None
            self._current.skimmed = False
            self._current.listened = 0.0
            self._listening_start = self.engine.player.position()
        self._sync(self._entry(self.currentKey))
        self.historyChanged.emit()

    @Slot()
    def stop(self):
        self._cancel_reading_open()
        self._cancel_wait()
        self._remember(interrupted=False)
        self._finish()

    @Slot()
    def toggleSkim(self):
        if not self.active() or not self.canSkim:
            return
        pos = self._position()
        if self._skimming:
            pos = self._skim.original(pos)
        else:
            spoken = self._skim.spoken(pos)
            if spoken is None:
                spoken = self._skim.next_start(pos)
            if spoken is None:
                return
            # Keep the earliest gap until full narration resumes at or before it.
            gap = next((max(a, pos) for a, b in self._skim.skipped if b > pos), None)
            if gap is None:
                return
            if self._current.first_skipped is None or gap < self._current.first_skipped:
                self._current.first_skipped = gap
            pos = spoken
        self._begin(self._passage, pos, not self._skimming)

    def _finish(self):
        if self._current is not None:
            self._sync_soon()
        self._absorb()
        self.engine.stop()
        self._current = None
        self.ticker.stop()
        self._preview = None
        self._set_state("idle")
        self._set_shown(False)
        self.historyChanged.emit()
        self._arm_idle()

    @Slot()
    def togglePause(self):
        if not self.engine.job:
            return
        player = self.engine.player
        player.paused = not player.paused
        if player.paused:
            self._paused_at = time.monotonic()
            self.checkpoint()
            self._sync_soon()
        elif self._paused_at is not None and time.monotonic() - self._paused_at >= 30 and self.active():
            self.sentence(0)
        self._tick()

    def _qt_position(self, pos: int) -> int:
        return pos + bisect_left(self._astral, pos)

    @Slot(int)
    def jumpToPosition(self, pos: int):
        for index in self._astral:
            if index >= pos:
                break
            pos -= 1
        gap = self._passage.unspoken
        if gap and gap[0] <= pos < gap[1]:
            # nothing there is spoken, so playing from it would end the reading as finished
            return
        self.jump(pos, full=True)

    def jump(self, pos: int, full: bool = False):
        """Restart at the word holding `pos`; also how a new speed applies mid-read."""
        text = self._source if full else self._text
        start = max(0, min(pos, len(text)))
        while start > 0 and not text[start - 1].isspace():
            start -= 1
        if full and self._skimming:
            self._begin(self._passage, start)
        else:
            self._play(start)

    @Slot(float)
    def seek(self, fraction: float):
        job = self.engine.job
        if not job:
            return
        target = fraction * max(self._total, 0.01)
        anchors = sorted(self._marks + [(0.0, 0), (self._offset, job.start)]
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
        self._begin(Passage(PREVIEW.format(name=voice[3:].title())), preview=voice)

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
        if self._skimming and i >= 0:
            word = (self._skim.original(word[0]), self._skim.original(word[1]))
        if word != self._word and self._preview is None:
            self._word = word
            self.wordChanged.emit()
        pos = e.player.position()
        synthesized = job.words[-1].c1 if job.words else job.start
        remaining = len(self._letter_ends) - bisect_right(self._letter_ends, synthesized)
        estimate = job.duration if job.synth_done else job.duration + remaining * self._job_pace(job)
        self._elapsed, self._total = self._offset + pos, self._offset + max(estimate, pos)
        step = int(pos / 0.08)
        self._level = job.envelope[step] if step < len(job.envelope) else 0.0
        self.progressChanged.emit()
        if len(job.envelope) != self._envelope_len:
            self._envelope_len = len(job.envelope)
            self.envelopeChanged.emit()
        if e.finished():
            self._remember(finished=True)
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
            self._sync_soon()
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

    # cloud sync

    syncConfig = Property("QVariantMap", lambda s: SYNC | s.settings.get("sync", {}), notify=settingsChanged)
    syncing = Property(bool, lambda s: s._syncing, notify=syncChanged)
    syncError = Property(str, lambda s: s._sync_error, notify=syncChanged)
    syncedAt = Property(float, lambda s: s._synced_at, notify=syncChanged)
    syncWaiting = Property(str, lambda s: s._waiting[0] if s._waiting else "", notify=syncChanged)

    def _sync_soon(self):
        if self.settings.get("sync", {}).get("bucket"):
            self._sync_timer.start()

    @Slot(str, str, str, str)
    def setSync(self, bucket, folder, profile, endpoint):
        config = {"bucket": bucket.strip(), "folder": folder.strip(), "profile": profile.strip(),
                  "endpoint": endpoint.strip()}
        if config == self.syncConfig:
            return
        self._save(sync=config)
        self._sync_error = ""
        self._synced_at = 0.0
        self.syncChanged.emit()
        self._sync_soon()

    @Slot()
    def syncNow(self):
        config = self.syncConfig
        if not config["bucket"]:
            return
        if self._syncing:
            self._sync_again = True
            return
        self._sync_timer.stop()
        self._syncing = True
        self.syncChanged.emit()
        threading.Thread(target=lambda: self._synced.emit(self._sync_with(config)), daemon=True).start()

    @staticmethod
    def _sync_with(config, attempts=3) -> str:
        try:
            library = Library(paths.LIBRARY)
            try:
                sync.run(library, sync.Bucket(**config, attempts=attempts))
            finally:
                library.db.close()
        except sync.SyncError as error:
            return str(error)
        # anything escaping the thread would leave sync stuck as busy until restart
        except Exception as error:
            return f"{type(error).__name__}: {error}" if str(error) else type(error).__name__
        return ""

    @Slot(str)
    def _sync_done(self, error):
        self._syncing = False
        self._sync_error = error
        if not error:
            self._synced_at = time.time()
        try:
            self._store()
            if self.keepHistory:
                # the stored list has the playing reading first, which the in-memory one leaves out until it stops
                self._history = [e for e in self._library.recent() if e.passage.key != self.currentKey]
            else:
                self._history = [replace(s, passage=e.passage) if (s := self._saved_entry(e.passage.key)) else e
                                 for e in self._history]
            self.historyChanged.emit()
            self._refresh()
        except (OSError, sqlite3.Error, ValueError) as exc:
            self._library_error = str(exc)
            self.libraryChanged.emit()
        self.syncChanged.emit()
        self._play_waiting()
        if self._sync_again:
            self._sync_again = False
            self.syncNow()

    def sync_before_quit(self):
        """One quick upload, so a reading paused just before quitting still reaches the other computers."""
        config = self.syncConfig
        try:
            if config["bucket"] and self._library and self._library.outgoing():
                sync.push(self._library, sync.Bucket(**config, attempts=1))
        except Exception as error:
            print(f"cloud sync failed: {error}", file=sys.stderr)

    # settings

    def _save(self, **kw):
        self.settings.update(kw)
        paths.save_settings(self.settings)
        self.settingsChanged.emit()

    @Slot(QQuickTextDocument, QColor, QColor, QColor)
    def shadeSkim(self, document, normal, muted, accent):
        cursor = QTextCursor(document.textDocument())
        cursor.beginEditBlock()
        fmt = QTextCharFormat()
        fmt.setForeground(normal)
        fmt.setFontWeight(400)
        bold = QTextCharFormat()
        if self.readerFont == "Bricolage Grotesque":
            font = document.textDocument().defaultFont()
            font.setVariableAxis(QFont.Tag("wght"), 700)
            bold.setFont(font)
        bold.setFontWeight(700)
        fmt.setFontItalic(False)
        fmt.setProperty(QTextFormat.FontPixelSize, self.readerSize)
        cursor.select(QTextCursor.Document)
        cursor.setCharFormat(fmt)
        block = QTextBlockFormat()
        block.setTopMargin(round(self.readerSize * 0.4) if self.article else 0)
        cursor.mergeBlockFormat(block)
        for start, end, style in self._passage.styles:
            emphasis = QTextCharFormat()
            if style == "italic":
                emphasis.setFontItalic(True)
            else:
                emphasis.merge(bold)
            if style in ("title", "heading"):
                emphasis.setForeground(accent)
                scale = 1.32 if style == "title" else 1.16
                emphasis.setProperty(QTextFormat.FontPixelSize, round(self.readerSize * scale))
            cursor.setPosition(self._qt_position(start))
            cursor.setPosition(self._qt_position(end), QTextCursor.KeepAnchor)
            cursor.mergeCharFormat(emphasis)
        unspoken = [self._passage.unspoken] if self._passage.unspoken else []
        if self._skimming or unspoken:
            fmt = QTextCharFormat()
            fmt.setForeground(muted)
            for start, end in unspoken + (self._skim.skipped if self._skimming else []):
                cursor.setPosition(self._qt_position(start))
                cursor.setPosition(self._qt_position(end), QTextCursor.KeepAnchor)
                cursor.mergeCharFormat(fmt)
        cursor.endEditBlock()

    @Slot(QQuickTextDocument, int)
    def spaceLines(self, document, spacing):
        cursor = QTextCursor(document.textDocument())
        cursor.select(QTextCursor.Document)
        fmt = QTextBlockFormat()
        fmt.setLineHeight(spacing, QTextBlockFormat.ProportionalHeight.value)
        cursor.mergeBlockFormat(fmt)

    @Slot(QQuickTextDocument, result=list)
    def lineStarts(self, document):
        block = document.textDocument().begin()
        starts = []
        while block.isValid():
            layout = block.layout()
            base = block.position()
            starts.extend(base + layout.lineAt(i).textStart() for i in range(layout.lineCount()))
            block = block.next()
        return starts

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

    @Property(list, notify=historyChanged)
    def history(self):
        return [{"id": entry.passage.key, "source": entry.passage.source,
                 "title": entry.passage.text[:100].replace("\n", " "), "finished": entry.finished,
                 "skim": entry.skim, "position": entry.position, "size": len(entry.passage.text),
                 "completed": entry.completed, "skimmed": entry.skimmed,
                 "left": self._left(entry.passage.key, entry.position, entry.skim)} for entry in self._history]

    canResume = Property(bool, lambda s: s._previous() >= 0, notify=historyChanged)
    canSkim = Property(bool, lambda s: bool(s._skim and s._skim.skipped), notify=skimChanged)
    skimming = Property(bool, lambda s: s._skimming, notify=skimChanged)
    display = Property("QVariantMap", lambda s: DISPLAY | s.settings.get("display", {}), notify=settingsChanged)
    text = Property(str, lambda s: s._passage.text, notify=textChanged)
    article = Property(bool, lambda s: len(s.text) > 800 and (
        s._passage.source.lower().endswith(".pdf") or any(
            kind in ("title", "heading") for _, _, kind in s._passage.styles)), notify=textChanged)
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
    envelope = Property(list, _envelope, notify=envelopeChanged)
    envelopeStep = Property(float, lambda s: s._bucket() * ENVELOPE_STEP, notify=envelopeChanged)
    levels = Property(list, _levels, notify=progressChanged)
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
