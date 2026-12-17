import json
import ssl
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer, QUrl
from PySide6.QtTest import QSignalSpy

from murmur import cli, paths, text
from murmur.backend import Backend
from murmur.engine import NO_NETWORK, UNTRUSTED, Engine, Job, Player, Word, network_error
from murmur.paths import DEFAULTS
from murmur.reading import Skim


def wait_for_source(reader):
    loop = QEventLoop()
    timeout = QTimer(singleShot=True, interval=2000)
    timeout.timeout.connect(loop.quit)
    reader.sourceFinished.connect(loop.quit)
    timeout.start()
    loop.exec()
    return timeout.isActive()


class SilentEngine(Engine):
    def __init__(self):
        self.player = Player()
        self.player._open = lambda: None
        self.job = self.load_error = None
        self.ready = True
        self.serial = 0

    def speak(self, text, voice, speed, start, pauses, paused):
        self.serial += 1
        self.job = Job(self.serial, text, start, voice, speed, pauses)
        self.player.reset(self.serial, paused)

    def finished(self):
        return self.job.synth_done


class ReadingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.enterContext(patch.multiple(paths, LIBRARY=root / "library.sqlite3", CONFIG=root / "settings.json"))
        self.engine = SilentEngine()
        with patch("murmur.backend.shortcuts.current", return_value=[]), \
                patch("murmur.backend.paths.load_settings", return_value=DEFAULTS.copy()):
            self.reader = Backend(self.engine)

    def tearDown(self):
        self.reader.stop()
        self.reader.idle.stop()

    def test_download_error_tells_a_bad_certificate_from_no_network(self):
        self.assertEqual(network_error(URLError(ssl.SSLCertVerificationError("self-signed"))), UNTRUSTED)
        self.assertEqual(network_error(URLError(ConnectionRefusedError())), NO_NETWORK)
        self.assertEqual(network_error(TimeoutError()), NO_NETWORK)

    def test_markdown_layout_and_narration(self):
        passage = text.from_markdown("# Plan\n- **Start** here.\n  + _Next_ task.\n12. Done.")
        self.assertEqual(passage.text, "Plan\n• Start here.\n  • Next task.\n12. Done.")
        self.assertEqual(passage.narration(), "Plan\n  Start here.\n    Next task.\n    Done.")
        with patch("murmur.cli._exchange", return_value="ok") as exchange:
            cli.read(passage, "say")
        payload = json.loads(exchange.call_args.args[0])
        spans = [(payload["text"][a:b], style) for a, b, style in payload["styles"] if style != "marker"]
        self.assertEqual(spans, [("Plan", "title"), ("Start", "bold"), ("Next", "italic")])

    def test_formatted_skim_history_and_jump(self):
        b = self.reader
        passage = text.from_selection("• First 𝕏. Skip.\n2) Second item. Last.")
        b.toggle(passage, selection=True)
        b.toggleSkim()
        b.read("Interruption.")
        b.resume()
        self.assertEqual(b.text, "• First 𝕏. Skip.\n2) Second item. Last.")
        job = self.engine.job
        start = job.text.index("Second")
        job.words = [Word(0, 1, start, start + 6)]
        b._tick()
        self.assertEqual(b.wordStart, b.text.index("Second") + 1)
        b.jumpToPosition(b.wordStart + 2)
        self.assertEqual(self.engine.job.start, b.text.index("Second"))
        self.assertEqual(self.engine.job.text, passage.narration())

    def test_wrapped_selection_and_skipped_markdown_blocks(self):
        passage = text.from_selection("First\nwrapped line.\n\n- Item\n  continued")
        self.assertEqual(passage.text, "First wrapped line.\n• Item continued")
        md = "Intro\n```py\nhidden()\n```\n| a |\n| b |\n[Read](https://example.com) `src/file.py:4`"
        self.assertEqual(text.from_markdown(md).text, "Intro\n(code skipped)\n(table skipped)\nRead file.py")

    def test_selection_keeps_link_and_emphasis_syntax(self):
        source = "Call handlers[i](event), then __init__ and **kwargs**."
        self.assertEqual(text.from_selection(source), text.Passage(source))

    def test_emphasis_around_inline_code(self):
        passage = text.from_markdown("I fixed **the `open` path** and _`a_b`_ in `c`.")
        self.assertEqual(passage.text, "I fixed the open path and a_b in c.")
        spans = [(passage.text[a:b], style) for a, b, style in passage.styles]
        self.assertEqual(spans, [("the open path", "bold"), ("a_b", "italic")])

    def test_skim_offsets(self):
        source = 'Heading\nOne: two. Three? Four! Five. “Six.” Seven.\n\nLast part.'
        skim = Skim(source)
        self.assertEqual(skim.text, 'Heading\nOne: two.\n“Six.”\nLast part.')
        for i, ch in enumerate(skim.text):
            if ch != "\n":
                self.assertEqual(source[skim.original(i)], ch)
                self.assertEqual(skim.spoken(skim.original(i)), i)
        self.assertIsNone(skim.spoken(source.index("Five")))

    def test_nested_interruptions(self):
        b = self.reader
        b.read("One. Two.\nThree and four. Five.")
        b.toggleSkim()
        b.jump(12)
        b.read("Second reading.")
        b.read("Third reading.")
        b.resume()
        self.assertEqual(b.text, "Second reading.")
        b.resume()
        self.assertTrue(b.skimming)
        self.assertEqual(self.engine.job.text, "One.\nThree and four.")
        self.assertEqual(self.engine.job.start, 5)
        b.toggleSkim()
        self.assertEqual(self.engine.job.start, b.text.index("Three"))

    def test_total_time_follows_the_measured_pace(self):
        b = self.reader
        b.read("word " * 400)
        job = self.engine.job
        job.words = [Word(199, 200, 995, 999)]
        job.duration = 200
        b._tick()
        self.assertAlmostEqual(b.total, 400, delta=50)
        b.jump(1000)
        self.assertAlmostEqual(b._offset, 200, delta=45)

    def test_pdf_references_stop_before_later_content(self):
        body = "An introduction to the subject. " * 8 + "\nReferences\nDoe, J. A study, 2025.\n"
        for title in ("Chapter 2", "Supplementary Material", "3. Results", "More findings."):
            with self.subTest(title=title):
                tail = title + "\nThese results should be read."
                paper = text.Passage(body + tail, source="paper.pdf")
                self.assertNotIn("Doe", paper.narration())
                self.assertTrue(paper.narration().endswith(tail))
        prose = body.split("Doe")[0] + "References are names for objects."
        self.assertEqual(text.Passage(prose, source="manual.pdf").narration(), prose)

    def test_pdf_bibliography_is_not_narrated(self):
        body = "A long introduction to the topic.\n" * 20
        refs = "References\nJane Doe, John Roe. A paper, 2024.\nAda Poe. Another one, 2025.\n"
        tail = "A Glossary of Terms\nAPI is an interface."
        paper = text.Passage(body + refs + tail, source="/docs/paper.PDF")
        spoken = paper.narration()
        self.assertEqual(len(spoken), len(paper.text))
        self.assertNotIn("Jane", spoken)
        self.assertTrue(spoken.startswith(body) and spoken.endswith(tail))
        note = text.Passage(paper.text, source="/docs/notes.md")
        self.assertEqual(note.narration(), note.text)

    def test_double_click_in_bibliography_keeps_reading(self):
        b = self.reader
        body = "A long introduction to the topic.\n" * 20
        b.read(text.Passage(body + "References\nJane Doe. A paper, 2024.\n", source="paper.pdf"))
        b.jumpToPosition(b.text.index("Jane") + 2)
        self.assertEqual(self.engine.job.start, 0)
        b.jumpToPosition(b.text.index("introduction") + 2)
        self.assertEqual(self.engine.job.start, b.text.index("introduction"))

    def test_stopped_reading_and_preview(self):
        b = self.reader
        b.read("First")
        b.read("Second passage")
        b.jump(8)
        b.stop()
        b.preview("af_heart")
        b.stop()
        self.assertEqual(len(b.history), 2)
        b.toggle("", selection=True)
        self.assertEqual(self.engine.job.start, 7)
        b.resume()
        self.assertEqual(b.text, "First")

    def test_failed_resume_survives_stop_and_switch(self):
        b = self.reader
        b.read("One. Two.\nThree and four.")
        b.toggleSkim()
        position = self.engine.job.text.index("and")
        b.jump(position)
        b.stop()
        for switch in (False, True):
            b.resume()
            self.engine.job.error = "No audio output."
            b._tick()
            self.assertEqual(b.state, "error")
            if switch:
                b.read("Another reading.")
            else:
                b.stop()
            self.assertTrue(b.canResume)
        b.resume()
        self.assertTrue(b.skimming)
        self.assertEqual(self.engine.job.start, position)

    def test_repeat_finished_selection_does_not_resume_other_text(self):
        b = self.reader
        b.toggle("Private letter.", selection=True)
        b.stop()
        b.toggle("Public notice.", selection=True)
        self.engine.job.synth_done = True
        b._tick()
        b.toggle("Public notice.", selection=True)
        self.assertEqual(self.engine.job.text, "Public notice.")

    def test_title_reply_replaces_previous_answer(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)
            with patch.multiple(cli.paths, CACHE=cache, LAST_REPLY=cache / "reply.md"):
                cli.save_reply("Old answer")
                cli.save_reply('{"title":"Quarterly results"}')
                self.assertEqual(cli.last_reply().text, '{"title":"Quarterly results"}')

    def test_seek_before_restored_position(self):
        b = self.reader
        b.read("This is the first sentence. One more.")
        b.jump(28)
        b.read("Interruption.")
        b.resume()
        self.assertEqual(self.engine.job.start, 28)
        self.engine.job.words = [Word(0, 0.3, 28, 31)]
        b._tick()
        self.assertGreater(b.elapsed, 0)
        b.seek(0)
        self.assertEqual(self.engine.job.start, 0)
        self.assertEqual(b.elapsed, 0)
        self.assertEqual(b.envelope, [])

    def test_double_click_narrated_word_exits_skim(self):
        b = self.reader
        b.read("One. Two.\nThree. Four.")
        b.toggleSkim()
        b.jumpToPosition(b.text.index("Three") + 2)
        self.assertFalse(b.skimming)
        self.assertEqual(self.engine.job.text, b.text)
        self.assertEqual(self.engine.job.start, b.text.index("Three"))

    def test_finished_readings(self):
        b = self.reader
        b.read("Interrupted")
        b.read("Complete")
        self.engine.job.synth_done = True
        b._tick()
        self.assertTrue(b.history[0]["finished"])
        b.resume()
        self.assertEqual(b.text, "Interrupted")
        self.assertFalse(b.canResume)
        b.openReading(0)
        self.assertEqual(b.text, "Complete")
        self.assertEqual(self.engine.job.start, 0)

    def test_history_limit_and_clear(self):
        b = self.reader
        for i in range(13):
            b.read(str(i))
        self.assertEqual(len(b.history), 10)
        self.assertEqual(b.history[-1]["title"], "2")
        b.clearHistory()
        self.assertFalse(b.canResume)
        self.assertEqual(b.text, "12")
        self.assertTrue(b.active())

    def test_long_pause_restarts_sentence_unless_user_seeks(self):
        b = self.reader
        b.read("One. Two and three.")
        b.jump(10)
        with patch("murmur.backend.time.monotonic", side_effect=[0, 31]):
            b.togglePause()
            b.togglePause()
        self.assertEqual(self.engine.job.start, 5)
        b.togglePause()
        b.jump(14)
        b.togglePause()
        self.assertEqual(self.engine.job.start, 13)

    def test_pause_highlight_and_jump(self):
        b = self.reader
        b.read("A 𝕏 mark. Extra text.\nAnother opening. More.")
        b.togglePause()
        b.toggleSkim()
        self.assertEqual(b.state, "paused")
        start = self.engine.job.text.index("Another")
        self.engine.job.words = [Word(0, 1, start, start + 7)]
        b._tick()
        self.assertEqual(b.wordStart, b.text.index("Another") + 1)
        self.assertEqual(b.wordEnd, b.wordStart + 7)
        b.jumpToPosition(b.text.index("Extra") + 3)
        self.assertFalse(b.skimming)
        self.assertEqual(self.engine.job.start, b.text.index("Extra"))
        self.assertEqual(b.state, "paused")
        b.toggleSkim()
        self.assertEqual(self.engine.job.start, start)
        b.read("New reading.")
        self.assertFalse(self.engine.player.paused)
        self.assertFalse(b.canSkim)

    def test_inline_urls_never_reach_speech_or_history(self):
        for parse in (text.from_selection, text.from_markdown):
            passage = parse("See `https://example.com/recover?token=secret` now.")
            self.reader.read(passage)
            self.assertEqual(self.engine.job.text, "See a link now.")
            self.reader.stop()
            self.assertEqual(self.reader.history[0]["title"], "See a link now.")

    def test_skim_abbreviations_preserve_counts_and_offsets(self):
        source = "Dr. Kim submitted a report. Two. Three. Four. Prof. Jones agreed.\nDr.\nNext."
        skim = Skim(source)
        self.assertEqual(skim.text, "Dr. Kim submitted a report.\nProf. Jones agreed.\nDr.\nNext.")
        self.assertEqual(skim.original(skim.text.index("Jones")), source.index("Jones"))
        self.assertEqual(Skim("Use e.g. apples. Skip.").text, "Use e.g. apples.")

    def test_skim_labels_and_initials_are_not_sentences(self):
        skim = Skim("1. Introduction\nJ. Smith said John F. Kennedy wrote it. More text.\nIV. Methods\nYes. We measured.")
        self.assertEqual(skim.text, "1. Introduction\nJ. Smith said John F. Kennedy wrote it.\nIV. Methods\nYes.")

    def test_waveform_size_is_bounded(self):
        b = self.reader
        b._source = ""
        b.read(text.Passage("word " * 200000), 990000)
        self.assertGreater(len(b._prefix), 100000)
        self.assertLessEqual(len(b.envelope), 2048)
        self.assertGreaterEqual(b.envelopeStep * len(b.envelope), len(b._prefix) * 0.08 - 1e-6)
        self.assertEqual(len(b.levels), 22)

    def test_open_document(self):
        b = self.reader
        b.read("Original.")
        done = QSignalSpy(b.sourceFinished)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "notes #1.md"
            path.write_text("# First\n- Second.")
            b.openFile(QUrl.fromLocalFile(str(path)))
            self.assertTrue(wait_for_source(b))
        self.assertEqual(done.at(0), [""])
        self.assertEqual(b.text, "First\n• Second.")
        self.assertEqual(b.history[0]["title"], "Original.")
        with patch("murmur.sources.load", return_value=text.Passage("A web page.")) as load:
            b.openUrl(" https://example.org/a%20page ")
            self.assertTrue(wait_for_source(b))
            load.assert_called_once_with("https://example.org/a%20page")
        self.assertEqual(b.text, "A web page.")

    def test_failed_open_keeps_reading(self):
        b = self.reader
        b.read("Keep playing.")
        done = QSignalSpy(b.sourceFinished)
        b.openUrl("file:///private.txt")
        self.assertIn("https", done.at(0)[0])
        with patch("murmur.sources.load", side_effect=TimeoutError("Timed out")):
            b.openUrl("https://example.org")
            self.assertTrue(wait_for_source(b))
        self.assertEqual(done.at(1), ["Timed out"])
        self.assertEqual(b.text, "Keep playing.")
        self.assertTrue(b.active())

    def test_late_document_cannot_replace_newer_reading(self):
        b = self.reader
        with patch("murmur.backend.threading.Thread"):
            b.openUrl("https://example.org")
            first = b._pending
            b.cancelOpen()
            b.openUrl("https://example.org/next")
            second = b._pending
            b._source_ready(first, text.Passage("Cancelled."), "")
            self.assertFalse(b.active())
            b.read("New selection.")
            b._source_ready(second, text.Passage("Too late."), "")
            self.assertEqual(b.text, "New selection.")
