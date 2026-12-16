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

    def test_replaying_keeps_a_reading_finished(self):
        b = self.backend
        doc = Passage("First. Second. Third.", source="/docs/a.md")
        b.read(doc)
        b.saveReading(doc.key, "Doc", "")
        self.assertIsNotNone(b.places[doc.key]["added"])
        self.assertIsNone(b.places[doc.key]["completed"])
        b.engine.job.synth_done = True
        b._tick()
        finished = b.places[doc.key]["completed"]
        self.assertGreater(finished, 0)
        b.playSaved(doc.key)
        b.jump(7)
        b.stop()
        restored = self.start()
        self.assertFalse(restored.places[doc.key]["finished"])
        self.assertEqual(restored.places[doc.key]["completed"], finished)

    def test_skim_credit_upgrades_only_on_full_finish_and_survives_replays(self):
        b = self.backend
        doc = Passage("First. Second. Third. Last.")
        b.read(doc, skim=True)
        b.saveReading(doc.key, "Article", "")

        def finish(when):
            with patch("murmur.backend.time.time", return_value=when):
                b.engine.job.synth_done = True
                b._tick()

        finish(100)
        b = self.start()
        b.playSaved(doc.key)
        b.toggleSkim()
        b.stop()
        self.assertTrue(b.history[0]["skimmed"])
        self.assertEqual(b.places[doc.key]["completed"], 100)
        b.playSaved(doc.key)
        finish(200)
        b.playSaved(doc.key)
        b.toggleSkim()
        finish(300)
        b = self.start()
        self.assertFalse(b.places[doc.key]["skimmed"])
        self.assertEqual(b.places[doc.key]["completed"], 200)

    def test_skipped_sentences_stay_skipped_after_switching_to_full_and_resuming(self):
        doc = Passage("One. Two. Three. Four. Five.")
        b = self.backend
        b.read(doc, skim=True)
        b.jump(b._text.index("Five"))
        b.toggleSkim()
        b.saveReading(doc.key, "Doc", "")
        b.stop()
        b = self.start()
        b.playSaved(doc.key)
        self.assertFalse(b.skimming)
        self.assertEqual(b.engine.job.start, doc.text.index("Five"))
        b.engine.job.synth_done = True
        b._tick()
        self.assertTrue(b.places[doc.key]["skimmed"])
        b.playSaved(doc.key)
        b.engine.job.synth_done = True
        b._tick()
        self.assertFalse(b.places[doc.key]["skimmed"])

    def test_resuming_skim_preserves_the_part_already_read_in_full(self):
        doc = Passage("One. Two. Three. Four. Five. Six. Seven. Eight. Nine.")
        b = self.backend
        b.read(doc)
        b.jump(doc.text.index("Five"))
        b.toggleSkim()
        b.jump(b._text.index("Nine"))
        b.saveReading(doc.key, "Doc", "")
        b.stop()
        b = self.start()
        b.playSaved(doc.key)
        b.jumpToPosition(doc.text.index("Six"))
        b.engine.job.synth_done = True
        b._tick()
        self.assertFalse(b.places[doc.key]["skimmed"])

    def test_returning_to_first_skipped_sentence_allows_full_finish(self):
        b = self.backend
        doc = Passage("One. Two. Three. Four. Five.")
        b.read(doc, skim=True)
        b.jump(b._text.index("Five"))
        b.jumpToPosition(doc.text.index("Two"))
        b.engine.job.synth_done = True
        b._tick()
        self.assertTrue(b.history[0]["completed"])
        self.assertFalse(b.history[0]["skimmed"])

    def test_clearing_during_replay_only_keeps_new_audio_for_unsaved_readings(self):
        b = self.backend
        b.setKeepHistory(True)
        for saved in (False, True):
            with self.subTest(saved=saved):
                doc = Passage(f"First. Saved {saved}.")
                b.read(doc)
                if saved:
                    b.saveReading(doc.key, "Doc", "")
                with patch.object(b.engine.player, "position", return_value=60):
                    b.engine.job.synth_done = True
                    b._tick()
                b.openReading(0)
                with patch.object(b.engine.player, "position", return_value=10):
                    b.clearHistory()
                    b.saveReading(doc.key, "Doc", "")
                place = self.start().places[doc.key]
                self.assertEqual(place["listened"], 70 if saved else 0)
                self.assertEqual(place["completed"] is not None, saved)
                with patch.object(b.engine.player, "position", return_value=13):
                    b.jump(7)
                with patch.object(b.engine.player, "position", return_value=2):
                    b.stop()
                self.assertEqual(b.places[doc.key]["listened"], 75 if saved else 5)

    def test_clear_history_forgets_unsaved_finishes(self):
        b = self.backend
        for saved in (False, True):
            doc = Passage(f"Saved {saved}.")
            b.read(doc)
            if saved:
                b.saveReading(doc.key, "Article", "")
            b.engine.job.synth_done = True
            b._tick()
            b.clearHistory()
            b.read(doc)
            b.stop()
            self.assertEqual(b.history[0]["completed"] is not None, saved)

    def test_listening_time_counts_audio_once_across_seeks_and_replays(self):
        b = self.backend
        doc = Passage("First. Second. Third.")
        b.read(doc)
        b.saveReading(doc.key, "Doc", "")
        with patch.object(b.engine.player, "position", return_value=12):
            b.checkpoint()
            b.checkpoint()
            b.jump(7)
        with patch.object(b.engine.player, "position", return_value=4):
            b.engine.job.synth_done = True
            b._tick()
        b = self.start()
        self.assertEqual(b.places[doc.key]["listened"], 16)
        b.playSaved(doc.key)
        with patch.object(b.engine.player, "position", return_value=3):
            b.stop()
        self.assertEqual(b.places[doc.key]["listened"], 19)

    def test_estimated_time_survives_replay_separately_from_playback(self):
        b = self.backend
        doc = Passage("An older reading.")
        store = b._store()
        store.save(Bookmark(doc, 0, False, finished=True, completed=100), "Doc", "")
        with store.db:
            store.db.execute("UPDATE readings SET estimated_seconds=480 WHERE id=?", (doc.key,))
        b = self.start()
        b.playSaved(doc.key)
        with patch.object(b.engine.player, "position", return_value=15):
            b.stop()
        place = self.start().places[doc.key]
        self.assertEqual((place["estimated_seconds"], place["listened"]), (480, 15))

    def test_skim_remaining_excludes_skipped_text_after_restart(self):
        b = self.backend
        doc = Passage("First. Second. Third. Fourth. Fifth. Last.")
        b.read(doc, skim=True)
        b.saveReading(doc.key, "Doc", "")
        self.assertEqual(b.places[doc.key]["left"], len("First.\nFifth."))
        b.jump(b._text.index("Fifth"))
        b.stop()
        self.assertEqual(b.history[0]["left"], len("Fifth."))
        self.assertEqual(self.start().places[doc.key]["left"], len("Fifth."))

    def test_newest_uses_save_date_even_for_older_history_entries(self):
        b = self.backend
        b.setKeepHistory(True)
        first = Passage("First.")
        b.read(first)
        b.read("Second.")
        with patch("murmur.library.time.time", return_value=100):
            b.saveReading(b.currentKey, "Second", "")
        b.saveReading(first.key, "First", "")
        self.assertEqual([r["title"] for r in b.saved], ["First", "Second"])

    def test_marking_a_reading_finished(self):
        b = self.backend
        doc = Passage("First. Second. Third.", source="/docs/a.md")
        b.read(doc)
        b.jump(7)
        b.saveReading(doc.key, "Doc", "")
        b.stop()
        b.markFinished(doc.key)
        self.assertTrue(b.history[0]["finished"])
        place = self.start().places[doc.key]
        self.assertTrue(place["finished"] and place["completed"] and not place["position"])

    def test_reopening_legacy_download_remembers_pdf_for_offline_playback(self):
        body = "An introduction. Another sentence about the subject.\nReferences\nDoe, J. A study, 2025."
        url = "https://example.org/download"
        doc = Passage(body, source=url)
        store = self.backend._store()
        store.save(Bookmark(doc, 17, False), "Paper", "")
        b = self.start()
        b.openPassage(Passage(body, source=url, is_pdf=True))
        self.assertEqual(b.engine.job.start, 17)
        self.assertNotIn("Doe", b.engine.job.text)
        b.stop()
        restored = self.start()
        restored.playSaved(doc.key)
        self.assertNotIn("Doe", restored.engine.job.text)

    def test_failed_migration_rolls_back_schema(self):
        store = self.backend._store()
        store.save(Bookmark(Passage("Old."), 0, False, finished=True), "Old", "")
        store.db.execute("DROP TRIGGER touched")
        store.db.execute("ALTER TABLE readings DROP COLUMN completed")
        store.db.execute("""
            CREATE TRIGGER interrupt BEFORE UPDATE ON readings
            BEGIN SELECT RAISE(ABORT, 'interrupted migration'); END
        """)
        self.assertIn("interrupted migration", self.start().libraryError)
        columns = {r["name"] for r in store.db.execute("PRAGMA table_info(readings)")}
        self.assertNotIn("completed", columns)
        store.db.execute("DROP TRIGGER interrupt")
        self.assertEqual(self.start().places[Passage("Old.").key]["completed"], 0)

    def test_recover_interrupted_completion_migration(self):
        store = self.backend._store()
        doc = Passage("An old skim.")
        store.save(Bookmark(doc, 0, True, finished=True), "Doc", "")
        store.db.execute("DROP TRIGGER touched")
        store.db.execute("ALTER TABLE readings DROP COLUMN skimmed")
        place = self.start().places[doc.key]
        self.assertEqual(place["completed"], 0)
        self.assertTrue(place["skimmed"])

    def test_skim_after_final_gap_still_counts_as_full(self):
        b = self.backend
        doc = Passage("One. Two. Three. Four. Five.")
        b.read(doc)
        b.jump(doc.text.index("Five"))
        b.toggleSkim()
        b.saveReading(doc.key, "Doc", "")
        b.engine.job.synth_done = True
        b._tick()
        place = self.start().places[doc.key]
        self.assertTrue(place["completed"])
        self.assertFalse(place["skimmed"])

    def test_older_library_gains_dates(self):
        store = self.backend._store()
        store.save(Bookmark(Passage("Old."), 0, False, True), "Old", "")
        skim = Passage("Short. Longer.")
        store.save(Bookmark(skim, 0, True, True), "Skim", "")
        store.db.execute("DROP TRIGGER touched")
        store.db.execute("ALTER TABLE readings DROP COLUMN listened")
        store.db.execute("ALTER TABLE readings DROP COLUMN skimmed")
        store.db.execute("ALTER TABLE readings DROP COLUMN added")
        store.db.execute("ALTER TABLE readings DROP COLUMN completed")
        restored = self.start()
        self.assertTrue(restored.places[skim.key]["skimmed"])
        self.assertEqual(restored.places[skim.key]["listened"], 0)
        key = Passage("Old.").key
        self.assertEqual(restored.saveReading(key, "Old", "A note added later"), "")
        place = restored.places[key]
        self.assertEqual((place["added"], place["completed"]), (None, 0))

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
