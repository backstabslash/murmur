import gzip
import hashlib
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer

from murmur import paths, sync
from murmur.library import Library
from murmur.reading import Bookmark
from murmur.text import Passage
from murmur.backend import Backend
from tests.test_reading import SilentEngine


def wait_for_sync(backend):
    loop = QEventLoop()
    timeout = QTimer(singleShot=True, interval=2000)
    timeout.timeout.connect(loop.quit)
    backend.syncChanged.connect(lambda: backend.syncing or loop.quit())
    timeout.start()
    loop.exec()
    return timeout.isActive()


class FakeBucket:
    def __init__(self):
        self.files = {}
        self.before_put = None

    def list(self):
        return {name: hashlib.md5(data).hexdigest() for name, data in self.files.items()}

    def get(self, name):
        return self.files[name]

    def put(self, name, data, current=sync.ANY):
        if self.before_put:
            hook, self.before_put = self.before_put, None
            hook()
        if current is not sync.ANY and self.list().get(name) != current:
            raise sync.Conflict()
        self.files[name] = data
        return hashlib.md5(data).hexdigest()

    def delete(self, name):
        self.files.pop(name, None)


class SyncTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bucket = FakeBucket()

    def computer(self, name):
        library = Library(self.root / name / "library.db")
        self.addCleanup(library.db.close)
        return library

    def place(self, library, key):
        return library.get(key).position

    def test_saved_reading_and_place_reach_another_computer(self):
        laptop, desktop = self.computer("laptop"), self.computer("desktop")
        article = Passage("First line.\nSecond line.", ((0, 5, "title"),), "https://example.org/a", False)
        laptop.save(Bookmark(article, 0, False), "Article", "a note")
        laptop.sync([], Bookmark(article, 12, True))
        sync.run(laptop, self.bucket)
        sync.run(desktop, self.bucket)
        [row] = desktop.saved()
        self.assertEqual((row["title"], row["notes"], row["position"], row["skim"]), ("Article", "a note", 12, 1))
        self.assertEqual(desktop.get(article.key).passage, article)

    def test_later_change_wins_on_both_sides(self):
        laptop, desktop = self.computer("laptop"), self.computer("desktop")
        book = Passage("A long book. " * 50)
        laptop.save(Bookmark(book, 0, False), "Book", "")
        sync.run(laptop, self.bucket)
        sync.run(desktop, self.bucket)
        desktop.sync([], Bookmark(book, 100, False))
        time.sleep(0.01)
        laptop.sync([], Bookmark(book, 200, False))
        sync.run(desktop, self.bucket)
        sync.run(laptop, self.bucket)
        sync.run(desktop, self.bucket)
        self.assertEqual((self.place(laptop, book.key), self.place(desktop, book.key)), (200, 200))

    def test_rename_and_place_from_different_computers_both_survive(self):
        laptop, desktop = self.computer("laptop"), self.computer("desktop")
        book = Passage("A long book. " * 50)
        laptop.save(Bookmark(book, 0, False), "Book", "")
        sync.run(laptop, self.bucket)
        sync.run(desktop, self.bucket)
        laptop.save(Bookmark(book, 0, False), "Renamed on the laptop", "")
        time.sleep(0.01)
        desktop.sync([], Bookmark(book, 130, False))
        sync.run(laptop, self.bucket)
        sync.run(desktop, self.bucket)
        sync.run(laptop, self.bucket)
        for library in (laptop, desktop):
            [row] = library.saved()
            self.assertEqual((row["title"], row["position"]), ("Renamed on the laptop", 130))

    def test_reading_on_after_a_removal_elsewhere_keeps_it(self):
        laptop, desktop = self.computer("laptop"), self.computer("desktop")
        book = Passage("A long book. " * 50)
        laptop.save(Bookmark(book, 0, False), "Book", "")
        sync.run(laptop, self.bucket)
        sync.run(desktop, self.bucket)
        laptop.remove(book.key)
        sync.run(laptop, self.bucket)
        time.sleep(0.01)
        desktop.sync([], Bookmark(book, 130, False))
        sync.run(desktop, self.bucket)
        sync.run(laptop, self.bucket)
        self.assertEqual([(row["title"], row["position"]) for row in laptop.saved()], [("Book", 130)])

    def test_unchanged_readings_are_not_downloaded_again(self):
        laptop, desktop = self.computer("laptop"), self.computer("desktop")
        laptop.save(Bookmark(Passage("Short."), 0, False), "Short", "")
        sync.run(laptop, self.bucket)
        sync.run(desktop, self.bucket)
        with patch.object(self.bucket, "get", side_effect=AssertionError), \
                patch.object(self.bucket, "put", side_effect=AssertionError):
            sync.run(laptop, self.bucket)
            sync.run(desktop, self.bucket)

    def test_removal_erases_the_reading_everywhere(self):
        laptop, desktop = self.computer("laptop"), self.computer("desktop")
        letter = Passage("A private letter.")
        laptop.save(Bookmark(letter, 0, False), "Letter", "")
        sync.run(laptop, self.bucket)
        sync.run(desktop, self.bucket)
        desktop.remove(letter.key)
        sync.run(desktop, self.bucket)
        sync.run(laptop, self.bucket)
        self.assertEqual(laptop.saved(), [])
        self.assertNotIn(f"readings/{letter.key}/body.json.gz", self.bucket.files)
        self.assertNotIn(b"private letter", (self.root / "laptop" / "library.db").read_bytes())

    def test_saving_again_after_a_removal_wins(self):
        laptop, desktop = self.computer("laptop"), self.computer("desktop")
        poem = Passage("A poem.")
        laptop.save(Bookmark(poem, 0, False), "Poem", "")
        sync.run(laptop, self.bucket)
        sync.run(desktop, self.bucket)
        laptop.remove(poem.key)
        sync.run(laptop, self.bucket)
        time.sleep(0.01)
        desktop.save(Bookmark(poem, 0, False), "Poem again", "")
        sync.run(desktop, self.bucket)
        sync.run(laptop, self.bucket)
        self.assertEqual([row["title"] for row in laptop.saved()], ["Poem again"])

    def test_empty_bucket_gets_the_whole_library(self):
        laptop = self.computer("laptop")
        laptop.save(Bookmark(Passage("Old reading."), 3, False), "Old", "")
        sync.run(laptop, self.bucket)
        self.bucket.files.clear()
        sync.run(laptop, self.bucket)
        fresh = self.computer("fresh")
        sync.run(fresh, self.bucket)
        self.assertEqual([(row["title"], row["position"]) for row in fresh.saved()], [("Old", 3)])

    def test_history_stays_on_its_computer(self):
        laptop = self.computer("laptop")
        laptop.sync([Bookmark(Passage("Something I only listened to."), 0, False)], None)
        sync.run(laptop, self.bucket)
        self.assertEqual(self.bucket.files, {})

    def test_text_that_does_not_match_its_reading_is_ignored(self):
        laptop, desktop = self.computer("laptop"), self.computer("desktop")
        note = Passage("The real text.")
        laptop.save(Bookmark(note, 0, False), "Note", "")
        sync.run(laptop, self.bucket)
        body = {"source": "", "text": "Something else.", "styles": [], "is_pdf": None}
        self.bucket.files[f"readings/{note.key}/body.json.gz"] = gzip.compress(json.dumps(body).encode())
        sync.run(desktop, self.bucket)
        self.assertEqual(desktop.saved(), [])


    def test_edits_after_pulling_from_a_clock_that_runs_ahead_still_upload(self):
        laptop, desktop = self.computer("laptop"), self.computer("desktop")
        book, memo = Passage("A long book. " * 50), Passage("A memo.")
        laptop.save(Bookmark(book, 0, False), "Book", "")
        laptop.save(Bookmark(memo, 0, False), "Memo", "")
        sync.run(laptop, self.bucket)
        for key in (book.key, memo.key):
            name = f"readings/{key}/state.json"
            state = json.loads(self.bucket.files[name])
            self.bucket.files[name] = json.dumps(state | {"updated": state["updated"] + 3600}).encode()
        sync.run(desktop, self.bucket)
        desktop.save(Bookmark(book, 0, False), "Renamed on the desktop", "")
        desktop.remove(memo.key)
        sync.run(desktop, self.bucket)
        sync.run(laptop, self.bucket)
        self.assertEqual([row["title"] for row in laptop.saved()], ["Renamed on the desktop"])

    def test_reading_removed_while_uploading_is_skipped(self):
        laptop = self.computer("laptop")
        first, second = Passage("First."), Passage("Second.")
        laptop.save(Bookmark(first, 0, False), "First", "")
        laptop.save(Bookmark(second, 0, False), "Second", "")
        self.bucket.before_put = lambda: laptop.remove(second.key) or laptop.remove(first.key)
        sync.run(laptop, self.bucket)
        sync.run(laptop, self.bucket)
        self.assertFalse(any(second.key in name for name in self.bucket.files))
        self.assertTrue(json.loads(self.bucket.files[f"readings/{first.key}/state.json"])["deleted"])

    def test_damaged_files_in_the_bucket_are_reported(self):
        laptop = self.computer("laptop")
        for data in (b"not json", b"[]", b'{"updated": null}'):
            self.bucket.files["readings/abc/state.json"] = data
            with self.assertRaisesRegex(sync.SyncError, "damaged"):
                sync.run(laptop, self.bucket)
        self.bucket.files["readings/abc/state.json"] = json.dumps({"updated": 1.0, "title": "T"}).encode()
        self.bucket.files["readings/abc/body.json.gz"] = b"not gzip"
        with self.assertRaisesRegex(sync.SyncError, "damaged"):
            sync.run(laptop, self.bucket)

    def test_computers_syncing_at_once_keep_both_changes(self):
        laptop, desktop = self.computer("laptop"), self.computer("desktop")
        book = Passage("A long book. " * 50)
        laptop.save(Bookmark(book, 0, False), "Book", "")
        sync.run(laptop, self.bucket)
        sync.run(desktop, self.bucket)
        laptop.save(Bookmark(book, 0, False), "Renamed on the laptop", "")
        desktop.sync([], Bookmark(book, 130, False))
        self.bucket.before_put = lambda: sync.run(laptop, self.bucket)
        sync.run(desktop, self.bucket)
        sync.run(laptop, self.bucket)
        for library in (laptop, desktop):
            [row] = library.saved()
            self.assertEqual((row["title"], row["position"]), ("Renamed on the laptop", 130))

    def test_push_uploads_without_overwriting_newer_changes(self):
        laptop, desktop = self.computer("laptop"), self.computer("desktop")
        book, poem = Passage("A long book. " * 50), Passage("A poem.")
        laptop.save(Bookmark(book, 0, False), "Book", "")
        sync.run(laptop, self.bucket)
        sync.run(desktop, self.bucket)
        desktop.save(Bookmark(book, 0, False), "Renamed on the desktop", "")
        sync.run(desktop, self.bucket)
        laptop.sync([], Bookmark(book, 130, False))
        laptop.save(Bookmark(poem, 0, False), "Poem", "")
        sync.push(laptop, self.bucket)
        state = json.loads(self.bucket.files[f"readings/{book.key}/state.json"])
        self.assertEqual((state["title"], state["position"]), ("Renamed on the desktop", 0))
        sync.run(laptop, self.bucket)
        sync.run(desktop, self.bucket)
        self.assertEqual({(row["title"], row["position"]) for row in desktop.saved()},
                         {("Renamed on the desktop", 130), ("Poem", 0)})


    def test_this_computers_older_entry_does_not_undo_a_synced_place(self):
        laptop, desktop = self.computer("laptop"), self.computer("desktop")
        book, other = Passage("A long book. " * 50), Passage("Something else.")
        laptop.save(Bookmark(book, 10, False), "Book", "")
        sync.run(laptop, self.bucket)
        sync.run(desktop, self.bucket)
        desktop.sync([], Bookmark(book, 400, False))
        sync.run(desktop, self.bucket)
        sync.run(laptop, self.bucket)
        stale = Bookmark(book, 10, False)
        laptop.sync([Bookmark(other, 0, False), stale], Bookmark(other, 0, False))
        laptop.save(stale, "Book", "a new note")
        sync.run(laptop, self.bucket)
        sync.run(desktop, self.bucket)
        for library in (laptop, desktop):
            [row] = library.saved()
            self.assertEqual((row["notes"], row["position"]), ("a new note", 400))

    def test_a_retried_upload_keeps_a_place_moved_meanwhile(self):
        laptop, desktop = self.computer("laptop"), self.computer("desktop")
        book = Passage("A long book. " * 50)
        laptop.save(Bookmark(book, 0, False), "Book", "")
        sync.run(laptop, self.bucket)
        sync.run(desktop, self.bucket)
        desktop.sync([], Bookmark(book, 100, False))
        sync.run(desktop, self.bucket)
        time.sleep(0.01)
        laptop.save(Bookmark(book, 0, False), "Novel", "")
        time.sleep(0.01)
        desktop.sync([], Bookmark(book, 300, False))
        self.bucket.before_put = lambda: sync.run(desktop, self.bucket)
        sync.run(laptop, self.bucket)
        sync.run(desktop, self.bucket)
        for library in (laptop, desktop):
            [row] = library.saved()
            self.assertEqual((row["title"], row["position"]), ("Novel", 300))

    def test_a_removed_readings_text_goes_after_a_failed_delete(self):
        laptop, desktop = self.computer("laptop"), self.computer("desktop")
        letter = Passage("A private letter.")
        laptop.save(Bookmark(letter, 0, False), "Letter", "")
        sync.run(laptop, self.bucket)
        sync.run(desktop, self.bucket)
        desktop.remove(letter.key)
        with patch.object(self.bucket, "delete", side_effect=sync.SyncError("offline")), \
                self.assertRaises(sync.SyncError):
            sync.run(desktop, self.bucket)
        sync.run(desktop, self.bucket)
        self.assertNotIn(f"readings/{letter.key}/body.json.gz", self.bucket.files)

    def test_saving_again_after_a_removal_from_a_clock_that_runs_ahead_uploads(self):
        laptop, desktop = self.computer("laptop"), self.computer("desktop")
        memo = Passage("A memo.")
        laptop.save(Bookmark(memo, 0, False), "Memo", "")
        sync.run(laptop, self.bucket)
        sync.run(desktop, self.bucket)
        desktop.remove(memo.key)
        sync.run(desktop, self.bucket)
        name = f"readings/{memo.key}/state.json"
        state = json.loads(self.bucket.files[name])
        self.bucket.files[name] = json.dumps(state | {"updated": state["updated"] + 3600}).encode()
        sync.run(laptop, self.bucket)
        laptop.save(Bookmark(memo, 0, False), "Memo again", "")
        sync.run(laptop, self.bucket)
        sync.run(desktop, self.bucket)
        self.assertEqual([row["title"] for row in desktop.saved()], ["Memo again"])


class BucketTests(unittest.TestCase):
    def bucket(self, *responses):
        from botocore.exceptions import ClientError
        bucket = sync.Bucket("my-bucket", profile="")
        calls = []

        def put_object(**kw):
            calls.append(kw)
            status = responses[len(calls) - 1]
            if status != 200:
                raise ClientError({"Error": {"Code": str(status)}, "ResponseMetadata": {"HTTPStatusCode": status}},
                                  "PutObject")
            return {"ETag": '"new"'}
        bucket.client = type("Client", (), {"put_object": staticmethod(put_object)})()
        return bucket, calls

    def test_a_changed_object_is_a_conflict(self):
        bucket, calls = self.bucket(412)
        with self.assertRaises(sync.Conflict):
            bucket.put("readings/a/state.json", b"{}", current='"old"')
        self.assertEqual(calls[0]["IfMatch"], '"old"')

    def test_providers_without_conditional_uploads_still_sync(self):
        bucket, calls = self.bucket(501, 200, 200)
        self.assertEqual(bucket.put("readings/a/state.json", b"{}", current=None), '"new"')
        bucket.put("readings/b/state.json", b"{}", current=None)
        self.assertEqual([("IfNoneMatch" in call) for call in calls], [True, False, False])


class BackendSyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(paths, LIBRARY=root / "library.db", CONFIG=root / "settings.json"))
        self.enterContext(patch("murmur.backend.shortcuts.current", return_value=[]))
        self.backend = Backend(SilentEngine())
        for timer in (self.backend.ticker, self.backend.idle, self.backend._autosave, self.backend._sync_timer):
            self.addCleanup(timer.stop)
        self.addCleanup(lambda: self.backend._library and self.backend._library.db.close())

    def test_sync_now_shows_readings_from_the_bucket(self):
        bucket = FakeBucket()
        laptop = Library(Path(self.enterContext(tempfile.TemporaryDirectory())) / "laptop.db")
        self.addCleanup(laptop.db.close)
        laptop.save(Bookmark(Passage("From the laptop."), 0, False), "Laptop reading", "")
        sync.run(laptop, bucket)
        self.enterContext(patch("murmur.sync.Bucket", return_value=bucket))
        b = self.backend
        b.setSync("my-bucket", "murmur", "murmur", "")
        b.syncNow()
        self.assertTrue(wait_for_sync(b))
        self.assertEqual(b.syncError, "")
        self.assertEqual([row["title"] for row in b.saved], ["Laptop reading"])
        self.assertEqual(paths.load_settings()["sync"]["bucket"], "my-bucket")

    def test_playing_a_saved_reading_starts_where_another_computer_stopped(self):
        bucket = FakeBucket()
        laptop = Library(Path(self.enterContext(tempfile.TemporaryDirectory())) / "laptop.db")
        self.addCleanup(laptop.db.close)
        book = Passage("A long book. " * 50)
        laptop.save(Bookmark(book, 0, False), "Book", "")
        sync.run(laptop, bucket)
        self.enterContext(patch("murmur.sync.Bucket", return_value=bucket))
        b = self.backend
        b.setSync("my-bucket", "murmur", "murmur", "")
        b.syncNow()
        self.assertTrue(wait_for_sync(b))
        laptop.sync([], Bookmark(book, 130, False))
        sync.run(laptop, bucket)
        b.playSaved(book.key)
        self.assertIsNone(b.engine.job)
        self.assertTrue(wait_for_sync(b))
        self.assertEqual(b.engine.job.start, 130)

    def test_sync_errors_show_in_settings(self):
        self.enterContext(patch("murmur.sync.Bucket", side_effect=sync.SyncError("The config profile (nope) could not be found")))
        b = self.backend
        b.setSync("my-bucket", "", "nope", "")
        b.syncNow()
        self.assertTrue(wait_for_sync(b))
        self.assertIn("could not be found", b.syncError)


    def connect(self):
        bucket = FakeBucket()
        self.enterContext(patch("murmur.sync.Bucket", return_value=bucket))
        self.backend.setSync("my-bucket", "murmur", "murmur", "")
        self.backend.syncNow()
        self.assertTrue(wait_for_sync(self.backend))
        return bucket

    def test_an_unexpected_failure_does_not_leave_sync_busy(self):
        self.connect()
        b = self.backend
        with patch("murmur.sync.run", side_effect=TypeError("'NoneType' object is not subscriptable")):
            b.syncNow()
            self.assertTrue(wait_for_sync(b))
        self.assertFalse(b.syncing)
        self.assertIn("TypeError", b.syncError)

    def test_syncing_while_listening_keeps_one_recent_entry(self):
        self.connect()
        b = self.backend
        b.setKeepHistory(True)
        b.read(Passage("Earlier reading."))
        b.read(Passage("Current reading."))
        b.syncNow()
        self.assertTrue(wait_for_sync(b))
        b.stop()
        self.assertEqual([e.passage.text for e in b._history], ["Current reading.", "Earlier reading."])

    def test_replaying_keeps_a_finish_from_another_computer(self):
        bucket = self.connect()
        b = self.backend
        book = Passage("A long book. " * 50)
        b._store().save(Bookmark(book, 0, False), "Book", "")
        b._refresh()
        b.read(book)
        b.stop()
        b.syncNow()
        self.assertTrue(wait_for_sync(b))
        laptop = Library(Path(self.enterContext(tempfile.TemporaryDirectory())) / "laptop.db")
        self.addCleanup(laptop.db.close)
        sync.run(laptop, bucket)
        laptop.finish(book.key, 1700000000)
        sync.run(laptop, bucket)
        b.playSaved(book.key)
        self.assertTrue(wait_for_sync(b))
        b.stop()
        b.syncNow()
        self.assertTrue(wait_for_sync(b))
        sync.run(laptop, bucket)
        self.assertEqual(laptop.get(book.key).completed, 1700000000)

    def test_starting_something_else_cancels_a_play_waiting_on_sync(self):
        self.connect()
        b = self.backend
        book = Passage("A long book. " * 50)
        b._store().save(Bookmark(book, 0, False), "Book", "")
        b._refresh()
        b.playSaved(book.key)
        self.assertEqual(b.syncWaiting, book.key)
        b.read(Passage("A selection."))
        self.assertEqual(b.syncWaiting, "")
        self.assertTrue(wait_for_sync(b))
        self.assertEqual(b._passage.text, "A selection.")
