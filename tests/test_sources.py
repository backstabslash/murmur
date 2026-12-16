import json
import tempfile
import unittest
from email.message import Message
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from murmur import cli, sources


def response(data, content_type):
    stream = BytesIO(data)
    stream.headers = Message()
    stream.headers["Content-Type"] = content_type
    return stream


def pdf(*words):
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    for word in words:
        page = writer.add_blank_page(400, 400)
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                 NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        page["/Resources"][NameObject("/Font")] = DictionaryObject({NameObject("/F1"): font})
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 14 Tf 50 350 Td ({word} page.) Tj ET".encode())
        page[NameObject("/Contents")] = stream
    return writer


def parse(html):
    page = sources.Page()
    page.feed(html)
    page.close()
    return page.passage()


class SourceTests(unittest.TestCase):
    def test_open_markdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "my notes.md"
            path.write_text("# Plan\n- Start here.", encoding="utf-8-sig")
            with patch("sys.argv", ["murmur", "open", str(path)]), patch("murmur.cli._exchange") as exchange:
                with self.assertRaises(SystemExit) as result:
                    cli.main()
            self.assertEqual(result.exception.code, 0)
            msg = json.loads(exchange.call_args.args[0])
            self.assertEqual(msg["cmd"], "open")
            self.assertEqual(msg["text"], "Plan\n• Start here.")
            self.assertEqual(msg["styles"], [[0, 4, "title"], [5, 7, "marker"]])

    def test_article(self):
        page = b"""<head><title>News</title></head><main>Other news
            <article><h1>Caf\xe9 &amp; tea</h1><nav>Menu</nav>
            <p>A <b>good</b> day.</p><script>hidden()</script>
            <p>More news.</p></article></main>"""
        with patch("urllib.request.urlopen", return_value=response(page, "text/html; charset=iso-8859-1")):
            passage = sources.load("https://example.org/article")
        self.assertEqual(passage.text, "Café & tea\nA good day.\nMore news.")

    def test_non_ascii_url(self):
        with patch("urllib.request.urlopen", return_value=response(b"Coffee.", "text/plain")) as urlopen:
            passage = sources.load("https://bücher.example/wiki/Café?q=naïve&x=a%20b")
        expected = "https://xn--bcher-kva.example/wiki/Caf%C3%A9?q=na%C3%AFve&x=a%20b"
        self.assertEqual(urlopen.call_args.args[0].full_url, expected)
        self.assertEqual(passage.source, expected)

    def test_html_keeps_literal_markup_characters(self):
        passage = parse("<p>Define __init__ and call handlers[i](event) with <b>care</b>.</p>")
        self.assertEqual(passage.text, "Define __init__ and call handlers[i](event) with care.")
        self.assertEqual([(passage.text[a:b], style) for a, b, style in passage.styles], [("care", "bold")])

    def test_local_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "saved.html"
            path.write_text("<nav>Menu</nav><main>Hello</main><footer>Links</footer>")
            self.assertEqual(sources.load(str(path)).text, "Hello")

    def test_reject_unreadable_documents(self):
        for data, kind in [(b"binary", "application/pdf"), (b"<script>app()</script>", "text/html"),
                           (b"\x00", "text/plain"), (b"a" * (sources.MAX_BYTES + 1), "text/plain")]:
            with self.subTest(kind=kind), patch("urllib.request.urlopen", return_value=response(data, kind)):
                with self.assertRaises(ValueError):
                    sources.load("https://example.org/doc")

    def test_failed_download_does_not_interrupt_playback(self):
        with patch("sys.argv", ["murmur", "open", "https://example.org"]), patch("murmur.cli.send") as send:
            with patch("urllib.request.urlopen", side_effect=TimeoutError("timed out")):
                with self.assertRaisesRegex(SystemExit, "timed out"):
                    cli.main()
            send.assert_not_called()

    def test_partial_download(self):
        stream = response(b"Just the start", "text/plain")
        stream.headers["Content-Length"] = "500"
        with patch("urllib.request.urlopen", return_value=stream):
            with self.assertRaisesRegex(ValueError, "download ended"):
                sources.load("https://example.org/doc")

    def test_story_with_separate_headline_and_body(self):
        page = sources.Page()
        page.feed("""
            <header><a>Blog</a><a>Contact sales</a></header>
            <section><div class="story__metadata">Author / date</div>
            <h1>Review time</h1><p>Introduction.</p></section>
            <section class="layout__mdx-content flex">
            <h2>Results</h2><p>A <strong>shorter</strong> wait.</p>
            <ol><li><p>First item</p></li><li>Second item</li></ol></section>
            <section>Related blogs</section><div>Cookie notice</div>""")
        passage = page.passage()
        self.assertEqual(passage.text, "Review time\nIntroduction.\nResults\nA shorter wait.\n1. First item\n2. Second item")
        self.assertEqual([(passage.text[a:b], style) for a, b, style in passage.styles], [
            ("Review time", "title"), ("Results", "heading"), ("shorter", "bold"),
            ("1. ", "marker"), ("2. ", "marker")])
        self.assertTrue(passage.narration().endswith("   First item\n   Second item"))

    def test_article_keeps_header_but_skips_byline(self):
        page = sources.Page()
        page.feed('<article><header><h1>News</h1><p class="byline">Guest</p></header>'
                  '<p aria-hidden="true">Duplicate</p><p>Story.</p></article>')
        self.assertEqual(page.passage().text, "News\nStory.")

    def test_pdf_download_keeps_bibliography_out_of_speech(self):
        data = BytesIO()
        pdf("Paper").write(data)
        blocks = ["An introduction to the subject. " * 8, "## References", "Doe, J. A study, 2025.",
                  "## Supplementary results, 2026", "Read these results."]
        for url in ("https://example.org/paper.pdf?download=1", "https://example.org/download"):
            stream = response(data.getvalue(), "application/pdf")
            with self.subTest(url=url), patch("urllib.request.urlopen", return_value=stream), \
                    patch.object(sources, "_pdf_blocks", return_value=blocks):
                passage = sources.load(url)
                self.assertEqual(passage.source, url)
                self.assertNotIn("Doe", passage.narration())
                self.assertTrue(passage.narration().endswith("Supplementary results, 2026\nRead these results."))
                with patch("murmur.cli._exchange") as exchange:
                    cli.send("open", passage)
                self.assertTrue(json.loads(exchange.call_args.args[0])["is_pdf"])

    def test_local_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "notes.pdf"
            writer = pdf("First", "Second")
            writer.write(path)
            passage = sources.load(str(path))
            self.assertEqual(passage.text, "First page.\nSecond page.")
            self.assertEqual(passage.source, str(path))
            writer.encrypt("locked")
            writer.write(path)
            with self.assertRaisesRegex(ValueError, "unlocked"):
                sources.load(str(path))

    def test_pdf_layout(self):
        from pypdf import PdfWriter

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "paper.pdf"
            writer = PdfWriter()
            for _ in range(3):
                writer.add_blank_page(400, 400)
            writer.write(path)

            def extract(page, visitor_text):
                number = page.page_number + 1
                lines = [(380, 10, "Review copy")]
                if number == 1:
                    lines.extend([(340, 18, "A study of"), (318, 18, "agents"), (280, 12, "Abstract")])
                lines.extend([(250, 10, "A paragraph with a wrap-"), (238, 10, "ped word."),
                              (220, 10, "Another paragraph."), (20, 10, str(number))])
                for y, size, text in lines:
                    visitor_text(text + "\n", [1, 0, 0, 1, 0, 0], [1, 0, 0, 1, 0, y], None, size)
                return "\n".join(text for _, _, text in lines)

            with patch("pypdf.PageObject.extract_text", extract):
                passage = sources.load(str(path))
            self.assertEqual(passage.text, "A study of agents\nAbstract" +
                             "\nA paragraph with a wrapped word.\nAnother paragraph." * 3)
            self.assertEqual([(passage.text[a:b], style) for a, b, style in passage.styles],
                             [("A study of agents", "title"), ("Abstract", "heading")])

    def test_pdf_keeps_numbers_that_start_a_line(self):
        from pypdf import PdfWriter

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "history.pdf"
            writer = PdfWriter()
            writer.add_blank_page(400, 400)
            writer.write(path)

            def extract(page, visitor_text):
                lines = [(300, "The company was founded in"), (288, "1998. It grew quickly."),
                         (200, "2004. It doubled.")]
                for y, text in lines:
                    visitor_text(text + "\n", [1, 0, 0, 1, 0, 0], [1, 0, 0, 1, 0, y], None, 10)
                return "\n".join(text for _, text in lines)

            with patch("pypdf.PageObject.extract_text", extract):
                passage = sources.load(str(path))
            self.assertEqual(passage.narration(), "The company was founded in 1998. It grew quickly.\n2004. It doubled.")

    def test_pdf_with_unsupported_encryption(self):
        from pypdf.errors import DependencyError

        with patch("pypdf.PdfReader", side_effect=DependencyError("cryptography is required")):
            with self.assertRaisesRegex(ValueError, "encryption"):
                sources._pdf(BytesIO(), "locked.pdf")

    def test_layout_classes_do_not_hide_the_article(self):
        for name in ("container has-sidebar", "layout--with-sidebar", "page no-comments"):
            with self.subTest(name=name):
                passage = parse(f'<div class="{name}"><article><p>The story.</p></article></div><div>Copyright.</div>')
                self.assertEqual(passage.text, "The story.")

    def test_noise_class_on_a_wrapper_does_not_hide_the_article(self):
        for name in ("content-sidebar-wrap", "row sidebar-right", "post type-post category-social"):
            for tag in ("main", "article", 'div class="entry-content"'):
                with self.subTest(name=name, tag=tag):
                    passage = parse(f'<header><p>Tagline.</p></header><div class="{name}">'
                                    f'<{tag}><p>The real story is longer than the tagline.</p></{tag.split()[0]}>'
                                    '<div class="share"><p>Share this.</p></div></div>')
                    self.assertEqual(passage.text, "The real story is longer than the tagline.")

    def test_noise_with_articles_stays_hidden_beside_the_story(self):
        passage = parse('<article><p>The story.</p></article><div class="comments"><article><p>'
                        + "A very long comment. " * 20 + '</p></article></div>')
        self.assertEqual(passage.text, "The story.")

    def test_teaser_with_a_body_class_does_not_replace_the_article(self):
        story = "<p>A paragraph of the actual story.</p>" * 30
        passage = parse(f'<article>{story}</article><div class="latest"><div class="post-content">'
                        '<p>Teaser for another post.</p></div></div>')
        self.assertIn("actual story", passage.text)
        self.assertNotIn("Teaser", passage.text)

    def test_noise_class_on_a_wrapper_without_landmarks(self):
        story = "<p>A paragraph of the actual story.</p>" * 30
        passage = parse('<div class="header"><p>Site tagline.</p></div>'
                        f'<div class="row sidebar-right"><div class="col">{story}</div></div>')
        self.assertIn("actual story", passage.text)

    def test_long_comments_stay_hidden_without_landmarks(self):
        passage = parse('<div><p>' + "The story goes on. " * 10 + '</p></div>'
                        '<div class="comments"><p>' + "A comment. " * 40 + '</p></div>')
        self.assertNotIn("A comment", passage.text)

    def test_numbers_that_open_a_paragraph_are_spoken(self):
        passage = parse("<article><p>1969. A man walked.</p><p>42. The answer.</p>"
                        "<ol start=1969><li>A real item</li></ol></article>")
        self.assertEqual(passage.narration(), "1969. A man walked.\n42. The answer.\n      A real item")
        passage = sources.from_plain("1945. The war ended.\n\n99. Almost.\n100. There.")
        self.assertEqual(passage.narration(), "1945. The war ended.\n    Almost.\n     There.")

    def test_reading_commands_without_a_daemon(self):
        for cmd, reply, spawns, message in [("previous", "empty", True, "no unfinished"), ("previous", "ok", True, None),
                                            ("pause", None, False, "isn't reading"), ("stop", None, False, None)]:
            with self.subTest(cmd=cmd, reply=reply), patch("sys.argv", ["murmur", cmd]), \
                    patch("murmur.cli.send", return_value=reply) as send, patch("murmur.cli.notify") as notify:
                cli.main()
                send.assert_called_once_with(cmd, spawn=spawns)
                if message:
                    self.assertIn(message, notify.call_args.args[0])
                else:
                    notify.assert_not_called()

    def test_plain_text_divider_is_not_a_code_fence(self):
        with tempfile.TemporaryDirectory() as tmp:
            for divider in ("~~~~~~~~~~", "```"):
                with self.subTest(divider=divider):
                    path = Path(tmp) / "novel.txt"
                    path.write_text(f"It began quietly.\n\n{divider}\n\nThe ending matters.")
                    self.assertEqual(sources.load(str(path)).text, "It began quietly.\nThe ending matters.")
            data = b"Before.\n\n~~~~~\n\nAfter."
            with patch("urllib.request.urlopen", return_value=response(data, "text/plain")):
                self.assertEqual(sources.load("https://example.org/book.txt").text, "Before.\nAfter.")
            with patch("urllib.request.urlopen", return_value=response(data, "text/plain")):
                self.assertEqual(sources.load("https://example.org/README.md").text, "Before.\n(code skipped)")

    def test_text_file_keeps_a_year_that_starts_a_wrapped_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("essay.txt", "essay.md"):
                with self.subTest(name=name):
                    path = Path(tmp) / name
                    path.write_text("Founded by two friends in\n1998. It grew quickly.\n\nSteps:\n2. Ship it.")
                    passage = sources.load(str(path))
                    self.assertEqual(passage.narration(),
                                     "Founded by two friends in 1998. It grew quickly.\nSteps:\n   Ship it.")

    def test_pdf_with_lone_surrogate(self):
        from pypdf import PdfWriter

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "math.pdf"
            writer = PdfWriter()
            writer.add_blank_page(400, 400)
            writer.write(path)

            def extract(page, visitor_text):
                text = "Let \ud835 be prime."
                visitor_text(text, [1, 0, 0, 1, 0, 0], [1, 0, 0, 1, 0, 300], None, 10)
                return text

            with patch("pypdf.PageObject.extract_text", extract):
                passage = sources.load(str(path))
            self.assertEqual(passage.text, "Let be prime.")
            self.assertTrue(passage.key)

    def test_head_without_closing_tag(self):
        for start in ("<body><article>", "<article>"):
            with self.subTest(start=start):
                passage = parse("<!doctype html><head><meta charset=utf-8><title>x</title>" + start +
                                "<h1>Story</h1><p>The post.</p></article>")
                self.assertEqual(passage.text, "Story\nThe post.")

    def test_corrupt_pdf(self):
        with patch("pypdf.PdfReader", side_effect=AttributeError("'NumberObject' object has no attribute 'items'")):
            with self.assertRaisesRegex(ValueError, "Could not read this PDF"):
                sources._pdf(BytesIO(), "broken.pdf")

    def test_omitted_end_tags_do_not_hide_what_follows(self):
        for html, hidden, kept in [
            ("<article><h1>Title</h1><p class=byline>By Jane<p>First.<p>Second.</article>", "Jane", ["First.", "Second."]),
            ("<p class=byline>By Jane<div>First.</div>", "Jane", ["First."]),
            ("<ul><li class=share>Share<li>One<li>Two</ul><p>After.</p>", "Share", ["One", "Two", "After."]),
            ("<ul><li>One<ul><li class=share>Share<li>Nested</ul><li>Two</ul>", "Share", ["One", "Nested", "Two"]),
            ("<dl><dt class=share>Share<dd>One<dt>Two</dl>", "Share", ["One", "Two"]),
            ("<table><tr><td class=share>Share<td>One<tr><td>Two</table>", "Share", ["One", "Two"]),
        ]:
            with self.subTest(html=html):
                text = parse(html).text
                self.assertNotIn(hidden, text)
                for part in kept:
                    self.assertIn(part, text)

    def test_empty_pdf(self):
        from pypdf import PdfWriter

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scan.pdf"
            writer = PdfWriter()
            writer.add_blank_page(400, 400)
            writer.write(path)
            with self.assertRaisesRegex(ValueError, "OCR"):
                sources.load(str(path))

    def test_story_in_main_beside_teaser_articles(self):
        passage = parse('<main><h1>Headline</h1><p>' + "The story goes on. " * 20 + '</p>'
                        '<section><article><h3>Other story</h3><p>Teaser.</p></article></section></main>')
        self.assertTrue(passage.text.startswith("Headline\nThe story goes on."))

    def test_emphasis_edges(self):
        passage = parse("<p><strong>Note: </strong>this. wor<b>ld</b> <i><b>both</b> kinds</i></p>"
                        "<strong><p>One</p><p>Two</p></strong>")
        self.assertEqual(passage.text, "Note: this. world both kinds\nOne\nTwo")
        self.assertEqual([(passage.text[a:b], style) for a, b, style in passage.styles],
                         [("Note:", "bold"), ("both kinds", "italic")])

    def test_page_without_landmarks(self):
        passage = parse('<form id="aspnetForm"><div class="cookie-notice">We use cookies.</div>'
                        '<div class="menu"><a>Home</a> <a>About</a></div>'
                        '<div class="wrap"><h1>Post</h1><div><p>' + "First paragraph. " * 5 + '</p>'
                        '<p style="display: none">Hidden.</p><p>Second paragraph.</p>'
                        '<dl><dt>Term</dt><dd>Definition</dd></dl></div></div>'
                        '<label>Email</label><div class="newsletter-box">Sign up</div></form>')
        self.assertEqual(passage.text, "Post\n" + "First paragraph. " * 4 + "First paragraph.\nSecond paragraph.\nTerm\nDefinition")

    def test_legacy_encodings(self):
        page = b'<html><head><meta charset="windows-1252"></head><body><p>It\x92s caf\xe9.</p></body></html>'
        for kind in ("text/html", "text/html; charset=bogus", "text/html; charset=utf-8", None):
            with self.subTest(kind=kind), patch("urllib.request.urlopen", return_value=response(page, kind)):
                self.assertEqual(sources.load("https://example.org/old").text, "It\u2019s caf\u00e9.")
        stream = response(b"Plain words.", "text/plain")
        stream.headers["Content-Length"] = "unknown"
        with patch("urllib.request.urlopen", return_value=stream):
            self.assertEqual(sources.load("https://example.org/doc").text, "Plain words.")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.txt"
            path.write_bytes(b"Caf\xe9 notes.")
            self.assertEqual(sources.load(str(path)).text, "Caf\u00e9 notes.")

    def test_pdf_link(self):
        data = BytesIO()
        pdf("Linked").write(data)
        with patch("urllib.request.urlopen", return_value=response(data.getvalue(), "application/octet-stream")):
            passage = sources.load("https://example.org/paper")
        self.assertEqual((passage.text, passage.source), ("Linked page.", "https://example.org/paper"))

    def test_symlinked_file_has_one_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            real = Path(tmp) / "real"
            real.mkdir()
            (real / "a.md").write_text("Same.")
            (Path(tmp) / "link").symlink_to(real)
            self.assertEqual(sources.load(str(real / "a.md")).key, sources.load(str(Path(tmp) / "link/a.md")).key)

    def test_pdf_paragraph_continues_across_pages(self):
        from pypdf import PdfWriter

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "paper.pdf"
            writer = PdfWriter()
            for _ in range(4):
                writer.add_blank_page(400, 400)
            writer.write(path)
            pages = {1: ["Journal 1", "A sentence that runs onto the next", "Page 1 of 4"],
                     2: ["Journal 2", "page and a word that is hyphen-", "- 2 -"],
                     3: ["Journal 3", "ated here.", "iii"],
                     4: ["Journal 4", "New paragraph.", "4"]}

            def extract(page, visitor_text):
                lines = pages[page.page_number + 1]
                # the footer is drawn first, so only its position marks it
                for y, text in sorted(zip((380, 250, 20), lines), key=lambda line: line[0] != 20):
                    visitor_text(text + "\n", [1, 0, 0, 1, 0, 0], [1, 0, 0, 1, 0, y], None, 10)
                return "\n".join(lines)

            with patch("pypdf.PageObject.extract_text", extract):
                passage = sources.load(str(path))
            self.assertEqual(passage.text, "A sentence that runs onto the next page and a word that is hyphenated here.\n"
                                           "New paragraph.")

    def test_code_blocks_are_skipped_like_markdown(self):
        passage = parse('<h2>Use<a class="headerlink">¶</a></h2><div class="highlight"><pre>x = 1</pre></div>'
                        '<pre><code>print(1)</code></pre><pre>Plain preformatted text.</pre>')
        self.assertEqual(passage.text, "Use\n(code skipped)\n(code skipped)\nPlain preformatted text.")

    def test_theme_classes_on_page_do_not_hide_it(self):
        passage = parse('<body class="has-sidebar modal-open"><div class="sidebar">Links</div><p>The post.</p></body>')
        self.assertEqual(passage.text, "The post.")
