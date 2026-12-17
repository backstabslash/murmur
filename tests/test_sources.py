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

    def test_body_without_paragraph_tags_keeps_its_text(self):
        intro = "<main><header><h1>Guide</h1><p>What this guide covers, in one sentence.</p></header>"
        for name, tag, end in (("marked spans", '<span data-as="p">', "</span>"), ("divs", "<div>", "</div>")):
            for classes in ("mdx-content", "page"):
                with self.subTest(name=name, classes=classes):
                    story = "".join(f"{tag}Step {i} <span>explains</span> one more thing.{end}" for i in range(20))
                    text = parse(f'{intro}<div class="{classes}">{story}</div></main>').text
                    self.assertTrue(text.startswith("Guide\nWhat this guide covers, in one sentence.\nStep 0 explains"))
                    self.assertTrue(text.endswith("\nStep 19 explains one more thing."))

    def test_story_is_found_by_its_text_whatever_holds_it(self):
        steps = "".join(f"<div>Step {i} explains one more thing.</div>" for i in range(20))
        comments = "".join(f"<div class='comment'><div>Reply {i} has a lot to say about it.</div></div>" for i in range(20))
        for name, page, first, last in [
            ("no landmarks", f"<div><div><h1>Guide</h1><p>Intro.</p></div><div>{steps}</div></div>", "Guide", "Step 19"),
            ("sidebar class", f'<p>We use cookies.</p><div class="sidebar-right"><main>{steps}</main></div>', "Step 0", "Step 19"),
            ("hidden until scripts run", f"<p>Loading.</p><div hidden>{steps}</div>", "Step 0", "Step 19"),
            ("collapsed sections", "<main><h1>Guide</h1>" + f"<div aria-hidden=true>{steps}</div>" * 2 + "</main>",
             "Guide", "Step 19"),
            ("forum", f'<main><h1>Thread</h1></main><div id="comments">{comments}</div>', "Reply 0", "Reply 19"),
        ]:
            with self.subTest(name=name):
                lines = parse(page).text.split("\n")
                self.assertTrue(any(line.startswith(first) for line in lines[:2]), lines[:2])
                self.assertTrue(lines[-1].startswith(last), lines[-1])

    def test_menus_inside_the_story_are_dropped(self):
        story = "<p>A paragraph of the actual story.</p>" * 80
        menu = "<ul>" + "".join(f'<li><a href="/{i}">Another language</a></li>' for i in range(30)) + "</ul>"
        passage = parse(f"<main><h1>List</h1>{menu}{story}<p>See <a href=/>the source</a> for more.</p></main>")
        self.assertTrue(passage.text.startswith("List\nA paragraph of the actual story."))
        self.assertTrue(passage.text.endswith("See the source for more."))
        self.assertIn("Another language", parse(f"<main><h1>Links</h1>{menu}</main>").text)

    def test_streamed_parts_are_read_in_place(self):
        part = "A part that arrived late and belongs in the middle."
        passage = parse('<main><p>The story starts here.</p><template id="B:0"></template><p>The story ends here.</p></main>'
                        f'<div hidden id="S:1"><p>{part}</p></div><script>$RC("B:0","S:1")</script>')
        self.assertEqual(passage.text, f"The story starts here.\n{part}\nThe story ends here.")

    def test_headline_in_a_hidden_header(self):
        story = "<p>A paragraph of the actual story.</p>" * 3
        passage = parse(f'<article><header class="post-header related"><h1>Headline</h1><a>Share</a></header>{story}</article>')
        self.assertTrue(passage.text.startswith("Headline\nA paragraph"))
        self.assertNotIn("Share", passage.text)

    def test_hidden_code_does_not_reveal_menus(self):
        code = "<div hidden><pre><code>" + "print(1) " * 200 + "</code></pre></div>"
        passage = parse(f"<main><p>Pick a language for the example.</p>{code}<div hidden>All platforms</div></main>")
        self.assertEqual(passage.text, "Pick a language for the example.")

    def test_list_numbers_stay_with_text_on_the_next_line(self):
        for tag, end in (("<p>", "</p>"), ('<span data-as="p">', "</span>")):
            with self.subTest(tag=tag):
                passage = parse(f"<ol>\n<li>\n{tag}Open it.{end}\n</li>\n<li>\n{tag}Close it.{end}\n</li>\n</ol>")
                self.assertEqual(passage.text, "1. Open it.\n2. Close it.")

    def test_text_beside_the_main_block_is_kept(self):
        story = "<p>A paragraph of the actual story.</p>" * 30
        for name, page, line in [
            ("ending", f'<div class="entry-content"><div>{story}</div><p>Throw it away and call us.</p></div>',
             "Throw it away and call us."),
            ("opening", f"<article><p>The council closed the bridge.</p><div>{story}</div></article>",
             "The council closed the bridge."),
            ("heading", f"<article><h3>Council closes the old bridge</h3><div>{story}</div></article>",
             "Council closes the old bridge"),
            ("loose text", f"<article>The council closed the bridge.<div>{story}</div></article>",
             "The council closed the bridge."),
        ]:
            with self.subTest(name=name):
                self.assertIn(line, parse(page).text.split("\n"))

    def test_short_story_does_not_reveal_the_page_around_it(self):
        noise = "<p>A sentence that has nothing to do with the story.</p>" * 20
        for wrapper in ("<footer>{}</footer>", "<div class='related'>{}</div>", "<div style='display:none'>{}</div>"):
            for tag in ("article", "main"):
                with self.subTest(wrapper=wrapper, tag=tag):
                    page = f"<{tag}><h1>Hours</h1><p>Open from nine to five.</p></{tag}>" + wrapper.format(noise)
                    self.assertNotIn("nothing to do", parse(page).text)

    def test_hidden_part_of_the_story_outweighs_its_title_not_related_posts(self):
        line = "<p>A paragraph of the actual story.</p>"
        for name, hidden, found in (("the story", 40, True), ("related posts", 12, False)):
            with self.subTest(name=name):
                part = "<div class='sidebar-content'>" + "<p>What the hidden part has to say about it.</p>" * hidden + "</div>"
                text = parse(f"<main><h1>Guide</h1>{line * 6}{part}</main>").text
                self.assertEqual("hidden part" in text, found)

    def test_small_box_beside_the_story_is_kept_only_if_it_is_the_same_kind(self):
        story = "<p>A paragraph of the actual story.</p>" * 60
        box = "<p>Some more words that sit in a small box.</p>" * 3
        for name, kept in (("post", True), ("bio", False)):
            with self.subTest(name=name):
                text = parse(f'<main><div class="post">{story}</div><div class="{name}">{box}</div></main>').text
                self.assertEqual("small box" in text, kept)

    def test_ids_made_from_headings_do_not_hide_sections(self):
        story = "<p>A paragraph of the actual story.</p>" * 10
        for name in ("comments", "cookie-objects", "footer", "metadata"):
            with self.subTest(name=name):
                section = f'<section id="{name}"><h2 id="{name}">Topic</h2><p>What it does.</p></section>'
                self.assertTrue(parse(f"<main>{story}{section}</main>").text.endswith("Topic\nWhat it does."))
                self.assertNotIn("What it does.", parse(f'<main>{story}<div class="{name}"><p>What it does.</p></div></main>').text)

    def test_consent_or_comments_class_on_the_page_wrapper(self):
        story = "<h1>Privacy rules</h1>" + "<p>A paragraph of the actual story.</p>" * 30
        for name in ("post category-gdpr", "wrap cookie-bar-open", "site comments-open"):
            with self.subTest(name=name):
                text = parse(f'<div class="{name}">{story}</div><div>Powered by a blog.</div>').text
                self.assertTrue(text.startswith("Privacy rules\nA paragraph"))
        notice = '<div class="cookie-notice">' + "<p>We and our partners store cookies.</p>" * 30 + "</div>"
        self.assertEqual(parse(f"<p>Open from nine to five.</p>{notice}").text, "Open from nine to five.")

    def test_table_with_a_linked_column_is_kept(self):
        rows = "".join(f"<tr><td><a href=/>Computer {i}</a></td><td>10 ms</td><td>1981</td></tr>" for i in range(30))
        passage = parse("<article>" + "<p>A paragraph of the actual story.</p>" * 60 + f"<table>{rows}</table></article>")
        self.assertIn("Computer 29 | 10 ms | 1981", passage.text)

    def test_headline_comes_from_the_story(self):
        story = "<p>A paragraph of the actual story.</p>" * 10
        for name, page, first in [
            ("dialog", f"<main><h2>My post</h2>{story}<dialog><h1>Subscribe</h1></dialog></main>", "My post"),
            ("related post", f"<article><h2>My post</h2>{story}</article><div class=related><article><h1>Other</h1>"
                             "</article></div>", "My post"),
            ("masthead", f'<header class="masthead"><h1>My post</h1></header><div>{story}</div>', "My post"),
            ("sections", f"<article><header><h1>My post</h1></header><div>{story}<h1>Part</h1>{story}</div></article>",
             "My post"),
        ]:
            with self.subTest(name=name):
                self.assertEqual(parse(page).text.split("\n")[0], first)
        self.assertEqual(parse('<h1 class="sr-only">App</h1><div id="root"></div>').text, "")

    def test_streamed_part_moved_twice(self):
        passage = parse('<main><p>Start.</p><template id="B:0"></template><p>End.</p></main>'
                        '<div hidden id="S:0"><p>Late.</p></div>' + '<script>$RC("B:0","S:0")</script>' * 2)
        self.assertEqual(passage.text, "Start.\nLate.\nEnd.")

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
