import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QUrl
from PySide6.QtTest import QSignalSpy

from murmur import paths
from murmur.backend import Backend
from murmur.reading import Bookmark
from murmur.text import Passage, from_markdown
from tests.test_reading import SilentEngine, wait_for_source


class LibraryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.enterContext(patch.multiple(paths, LIBRARY=root / "library.db", CONFIG=root / "settings.json"))
        self.enterContext(patch("murmur.backend.shortcuts.current", return_value=[]))
        self.backend = self.start()

    def start(self):
        b = Backend(SilentEngine())

        def close():
            b.ticker.stop()
            b.idle.stop()
            b._autosave.stop()
            if b._library:
                b._library.db.close()

        self.addCleanup(close)
        return b

    def test_deleted_text_is_erased_from_disk(self):
        store = self.backend._store()
        store.sync([Bookmark(Passage("A private letter."), 0, False)], None)
        store.sync([], None)
        self.assertNotIn(b"private letter", paths.LIBRARY.read_bytes())
        entry = Bookmark(Passage("A secret recipe."), 0, False)
        store.save(entry, "Recipe", "grandmother's notes")
        store.remove(entry.passage.key)
        data = paths.LIBRARY.read_bytes()
        self.assertNotIn(b"secret recipe", data)
        self.assertNotIn(b"grandmother's notes", data)

    def test_save_link_and_resume_offline(self):
        b = self.backend
        b.read("Still playing.")
        url = "https://example.org/article"
        article = Passage("First. More.\nSecond paragraph. Last.", ((0, 6, "title"),), url)
        done = QSignalSpy(b.sourceFinished)
        with patch("murmur.sources.load", return_value=article):
            b.openUrl(url, "My article", "First note")
            self.assertTrue(wait_for_source(b))
        self.assertEqual(done.at(0), [""])
        self.assertEqual(b.text, "Still playing.")
        self.assertEqual(b.saved[0]["source"], url)
        b.playSaved(article.key)
        b.toggleSkim()
        b.jump(10)
        pos = b.engine.job.start
        self.assertGreater(pos, 0)
        b.checkpoint()
        restored = self.start()
        self.assertFalse(restored.history)
        self.assertEqual(restored.places[article.key]["position"], article.text.index("Second"))
        self.assertEqual(restored.saved[0]["notes"], "First note")
        self.assertEqual(restored.saveReading(article.key, "New title", "A\nB"), "")
        with patch("murmur.sources.load", side_effect=AssertionError):
            restored.playSaved(article.key)
        self.assertEqual(restored._passage, article)
        self.assertTrue(restored.skimming)
        self.assertEqual(restored.engine.job.start, pos)
        restored.engine.job.synth_done = True
        restored._tick()
        replay = self.start()
        self.assertTrue(replay.places[article.key]["finished"])
        self.assertEqual(replay.saved[0]["title"], "New title")
        self.assertEqual(replay.saved[0]["notes"], "A\nB")
        replay.playSaved(article.key)
        self.assertEqual(replay.engine.job.start, 0)
        self.assertEqual(replay.removeSaved(article.key), "")
        replay.stop()
        self.assertEqual(self.start().saved, [])

    def test_history_is_opt_in_and_separate_from_saved(self):
        b = self.backend
        b.read("Private selection.")
        b.stop()
        self.assertFalse(paths.LIBRARY.exists())
        b.clearHistory()
        b.setKeepHistory(True)
        reading = from_markdown("# Plan\n- First item. Next item.")
        b.read(reading)
        b.jump(reading.text.index("Next"))
        b.stop()
        b.saveReading(reading.key, "", "Note")
        restored = self.start()
        self.assertTrue(restored.canResume)
        restored.resume()
        self.assertEqual(restored.engine.job.start, reading.text.index("Next"))
        self.assertEqual(restored._passage, reading)
        restored.stop()
        restored.clearHistory()
        cleared = self.start()
        self.assertFalse(cleared.history)
        self.assertEqual(cleared.saved[0]["notes"], "Note")
        for i in range(13):
            cleared.read(f"Reading {i}")
        cleared.checkpoint()
        again = self.start()
        self.assertEqual(len(again.history), 10)
        self.assertEqual(again.history[0]["title"], "Reading 12")
        again.setKeepHistory(False)
        self.assertFalse(self.start().history)
        self.assertEqual(self.start().saved[0]["title"], "Plan")

    def test_save_failure_keeps_playback(self):
        b = self.backend
        b.read("Playing.")
        with patch("murmur.backend.Library", side_effect=OSError("Disk full")):
            self.assertEqual(b.saveReading(b.currentKey, "Title", ""), "Disk full")
        self.assertTrue(b.active())
        self.assertEqual(b.saved, [])

    def test_reopening_saved_file_resumes_unchanged_text(self):
        path = paths.LIBRARY.parent / "notes.md"
        path.write_text("First. Second.")
        b = self.backend
        url = QUrl.fromLocalFile(str(path))
        b.openFile(url)
        self.assertTrue(wait_for_source(b))
        b.jump(7)
        b.saveReading(b.currentKey, "Notes", "Review")
        b.stop()
        b.openFile(url)
        self.assertTrue(wait_for_source(b))
        self.assertEqual(b.engine.job.start, 7)
        b.stop()
        path.write_text("A new version.")
        b.openFile(url)
        self.assertTrue(wait_for_source(b))
        self.assertEqual(b.engine.job.start, 0)

    def test_cli_open_resumes_saved_place(self):
        b = self.backend
        doc = Passage("First. Second. Third.", source="/docs/a.md")
        b.read(doc)
        b.jump(7)
        b.saveReading(doc.key, "Doc", "")
        b.stop()
        b.read("Something else.")
        b.openPassage(doc)
        self.assertEqual(b.engine.job.start, 7)
        self.assertEqual(self.start().places[doc.key]["position"], 7)

    def test_reading_saved_text_again_keeps_its_place(self):
        doc = Passage("First. Second. Third.")
        b = self.backend
        b.read(doc)
        b.jump(7)
        b.saveReading(doc.key, "Doc", "")
        b.stop()
        for again in (lambda r: r.toggle(doc, selection=True), lambda r: r.openPassage(doc)):
            restored = self.start()
            self.assertFalse(restored.history)
            again(restored)
            self.assertEqual(restored.engine.job.start, 7)
            self.assertEqual(self.start().places[doc.key]["position"], 7)

    def test_opening_a_known_reading_interrupts_the_current_one(self):
        for saved in (True, False):
            with self.subTest(saved=saved):
                b = self.backend
                b.clearHistory()
                doc = Passage(f"A detour, saved {saved}.", source="/docs/detour.md")
                b.read(doc)
                if saved:
                    b.saveReading(doc.key, "Detour", "")
                b.read("Older reading.")
                b.read("First sentence. Second sentence.")
                b.jump(23)
                b.openPassage(doc)
                b.resume()
                self.assertEqual(b.text, "First sentence. Second sentence.")
                self.assertEqual(b.engine.job.start, 16)
                b.stop()

    def test_opening_the_current_document_keeps_its_place(self):
        b = self.backend
        doc = Passage("First. Second. Third.", source="/docs/a.md")
        b.read(doc)
        b.jump(7)
        b.openPassage(doc)
        self.assertEqual(b.engine.job.start, 7)
        b.togglePause()
        b.openPassage(doc)
        self.assertEqual(b.state != "paused", True)
        b.engine.job.error = "No audio output."
        b._tick()
        b.openPassage(doc)
        self.assertNotEqual(b.state, "error")
        self.assertEqual(b.engine.job.start, 7)

    def test_autosave_keeps_saved_list(self):
        b = self.backend
        doc = Passage("First. Second. Third.", source="/docs/a.md")
        b.read(doc)
        b.saveReading(doc.key, "Doc", "")
        rebuilt, moved = QSignalSpy(b.libraryChanged), QSignalSpy(b.placesChanged)
        b.jump(7)
        b.checkpoint()
        self.assertEqual((rebuilt.count(), moved.count()), (0, 1))
        self.assertEqual(b.places[doc.key]["position"], 7)
        self.assertNotIn("position", b.saved[0])

    def test_skim_places_are_stored_as_full_text_offsets(self):
        b = self.backend
        b.setKeepHistory(True)
        doc = from_markdown("One. Two. Three. Four. Five.\n\nSix. Seven. Eight. Nine. Ten.")
        b.read(doc)
        b.toggleSkim()
        b.jump(b._text.index("Ten"))
        b.stop()
        restored = self.start()
        self.assertEqual(restored.history[0]["position"], doc.text.index("Ten"))
        restored.resume()
        self.assertTrue(restored.skimming)
        self.assertEqual(restored.engine.job.start, restored._text.index("Ten"))

    def test_saving_survives_stop_and_other_readings(self):
        b = self.backend
        b.read("Still playing.")
        article = Passage("Tonight's article.", source="https://example.org/later")
        release = threading.Event()

        def load(source):
            release.wait(5)
            return article

        done = QSignalSpy(b.sourceFinished)
        with patch("murmur.sources.load", side_effect=load):
            b.openUrl(article.source, "Later", "")
            b.stop()
            b.read("Something else.")
            self.assertEqual(done.count(), 0)
            release.set()
            self.assertTrue(wait_for_source(b))
        self.assertEqual(done.at(0), [""])
        self.assertEqual(b.saved[0]["title"], "Later")

    def test_cancelling_a_save_discards_it(self):
        b = self.backend
        with patch("murmur.backend.threading.Thread"):
            b.openUrl("https://example.org/later", "Later", "")
        token = b._pending
        b.cancelOpen()
        b._source_ready(token, Passage("Too late."), "")
        self.assertEqual(b.saved, [])

    def test_recent_progress_uses_full_length(self):
        b = self.backend
        doc = from_markdown("One. Two. Three. Four. Five.\n\nSix. Seven. Eight. Nine. Ten.")
        b.read(doc)
        b.toggleSkim()
        b.read("Next.")
        entry = b.history[0]
        self.assertTrue(entry["skim"])
        self.assertEqual(entry["size"], len(doc.text))
