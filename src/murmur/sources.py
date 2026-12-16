import codecs
import re
import string
import urllib.request
from collections import Counter
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote, urlsplit, urlunsplit

from .text import LIST_MARK, ORDINAL, Passage, from_html, from_markdown, from_plain, from_selection

MAX_BYTES = 2 * 1024 * 1024
MAX_PDF = 64 * 1024 * 1024
BLOCKS = {"p", "div", "br", "section", "li", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6", "main", "article",
          "header", "dl", "dt", "dd", "figcaption", "pre", "table", "details", "summary", "address"}
SKIP = {"head", "script", "style", "noscript", "nav", "footer", "aside", "svg", "template", "button", "select",
        "textarea", "label", "dialog", "iframe", "object"}
BODY = re.compile(r"(?:^|[ _-])(?:mdx-content|article-body|post-content|entry-content|story-body)(?:$|[ _-])")
NOISE = re.compile(r"(?:^|[ _-])(?:byline|metadata|post-meta|share|social|cookie|consent|gdpr|newsletter|subscribe|"
                   r"related|recommended|comments|sidebar|breadcrumbs?|promo|advert|popup|modal|headerlink|sr-only|visually-hidden)"
                   r"(?:$|[ _-])")
# has-sidebar or no-comments describes the layout around an element, not the element
MODIFIER = re.compile(r"(?:^|[_-])(?:has|with|no)[_-]")
# themes put classes like sidebar-left or modal-open on the page itself
STRUCTURE = {"html", "body", "main", "article"}
NOISE_ROLES = {"navigation", "banner", "dialog", "alertdialog", "contentinfo", "complementary", "search", "menu", "menubar"}
CODE = re.compile(r"(?:^|[ _-])(?:highlight|code|sourcecode|syntax|language|lang|hljs|prism)(?:$|[ _-])")
INVISIBLE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden")
HEAD = {"title", "meta", "link", "style", "script", "base", "noscript", "template"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
# end tags that HTML lets a page omit: what closes them, and the parent that stops the search
IMPLIED = (
    ({"p"}, {"address", "article", "aside", "blockquote", "details", "dialog", "div", "dl", "dt", "dd", "fieldset",
             "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hgroup", "hr", "li",
             "main", "menu", "nav", "ol", "p", "pre", "search", "section", "summary", "table", "ul"},
     {"button", "caption", "object", "table", "td", "template", "th"}),
    ({"li"}, {"li"}, {"menu", "ol", "table", "ul"}),
    ({"dt", "dd"}, {"dt", "dd"}, {"dl", "table"}),
    ({"td", "th"}, {"td", "th", "tr"}, {"table", "tr"}),
    ({"tr"}, {"tr"}, {"table"}),
)
OPTIONAL = {"p", "li", "dt", "dd", "td", "th", "tr"}
# private-use marks stand in for emphasis until the whole span is known
INLINE = {"strong": "\ue000", "b": "\ue000", "em": "\ue001", "i": "\ue001"}
SPAN = re.compile("([\ue000\ue001])([^\ue000-\ue003]*)([\ue002\ue003])")
HTML_TYPES = ("text/html", "application/xhtml+xml")
TEXT_TYPES = ("text/plain", "text/markdown", "text/x-markdown")
MARKDOWN_SUFFIXES = (".md", ".markdown")
META_CHARSET = re.compile(rb"""<meta[^>]+charset\s*=\s*["']?\s*([\w.:-]+)""", re.I)
PAGE_NUMBER = re.compile(r"(?:page\s+)?(?:\d{1,4}|[ivxlc]{1,7})(?:\s*(?:of|/)\s*\d{1,4})?|[-–—]\s*\d{1,4}\s*[-–—]", re.I)
SNIFF_HTML = re.compile(rb"\s*(?:<!--.*?-->\s*)*<(?:!doctype\s+html|html|head|body)[\s>]", re.I | re.S)


def _emphasis(content: str) -> str:
    def mark(m):
        inner, before, after = m[2], m.string[m.start() - 1:m.start()], m.string[m.end():m.end() + 1]
        core = inner.strip()
        lead, trail = inner[:len(inner) - len(inner.lstrip())], inner[len(inner.rstrip()):]
        if (ord(m[3]) - ord(m[1]) != 2 or not core or "\n" in core
                or not lead and re.match(r"\w", before) or not trail and re.match(r"\w", after)):
            return inner
        marker = "\ue010" if m[1] == "\ue000" else "\ue011"
        return lead + marker + core + "\ue012" + trail

    return re.sub("[\ue000-\ue003]", "", SPAN.sub(mark, content))


class Page(HTMLParser):
    def __init__(self, keep=frozenset()):
        super().__init__()
        self.keep = keep
        self.source = []
        self.tags = 0
        # elements hidden only by their class name: paragraph text inside, and whether they hold a landmark
        self.noisy = {}
        self.prose = self.landed = 0
        self.stack = []
        self.parts = []
        self.regions = {"body": [], "article": [], "main": []}
        self.blocks = []
        self.paragraphs = 0
        self.titles = []
        self.paras = []
        self.lists = []

    def feed(self, data):
        self.source.append(data)
        super().feed(data)

    def handle_starttag(self, tag, attrs):
        self.tags += 1
        attrs = dict(attrs)
        classes = " ".join(filter(None, (attrs.get("class"), attrs.get("id")))).lower()
        named = " ".join(name for name in classes.split() if not MODIFIER.search(name))
        # </head> is optional
        if self.stack and self.stack[-1][0] == "head" and tag not in HEAD:
            self.stack.pop()
        for open_tags, closers, scope in IMPLIED:
            if tag in closers:
                for entry in reversed(self.stack):
                    if entry[0] in open_tags:
                        self.handle_endtag(entry[0])
                        break
                    if entry[0] in scope:
                        break
        hard = (self.stack and self.stack[-1][7]) or tag in SKIP or "hidden" in attrs or (
            attrs.get("aria-hidden") == "true" or attrs.get("role") in NOISE_ROLES
            or attrs.get("rel") == "author" or INVISIBLE.search((attrs.get("style") or "").lower()))
        noisy = tag not in STRUCTURE and NOISE.search(named)
        if noisy:
            self.noisy[self.tags] = [0, False]
        hidden = hard or (self.stack and self.stack[-1][1]) or noisy and self.tags not in self.keep
        region = tag if tag in ("article", "main") else None
        if BODY.search(classes) or attrs.get("itemprop") == "articleBody":
            region = "body"
        if region:
            for entry in self.stack:
                if entry[6] in self.noisy:
                    self.noisy[entry[6]][1] = True
        if tag == "code":
            for entry in reversed(self.stack):
                if entry[0] == "pre":
                    entry[5] = True
                    break
        if tag not in VOID:
            # the paragraph text inside, to find the story on pages without landmarks, and whether it holds code
            self.stack.append([tag, bool(hidden), region, len(self.parts), 0,
                               bool(CODE.search(classes)) or bool(self.stack and self.stack[-1][5]),
                               self.tags if noisy else None, bool(hard)])
        if hidden:
            return
        if tag == "p" and self.parts and LIST_MARK.fullmatch(self.parts[-1].lstrip(ORDINAL)):
            return
        if tag in BLOCKS or tag == "tr":
            self.parts.append("\n\n")
        if tag in ("ol", "ul"):
            start = attrs.get("start") or "1"
            self.lists.append(int(start) if tag == "ol" and start.isdecimal() and len(start) < 10 else None)
        elif tag == "li":
            if self.lists and self.lists[-1] is not None:
                self.parts.append(f"{ORDINAL}{self.lists[-1]}. ")
                self.lists[-1] += 1
            else:
                self.parts.append("• ")
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.parts.append("#" * int(tag[1]) + " ")
        elif tag in INLINE and not any(entry[0] in INLINE for entry in self.stack[:-1]):
            self.parts.append(INLINE[tag])

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                break
        else:
            return
        for name in reversed([entry[0] for entry in self.stack[i + 1:] if entry[0] in OPTIONAL]):
            self.handle_endtag(name)
        _, hidden, region, start, inside, code = self.stack[i][:6]
        del self.stack[i:]
        if hidden:
            return
        if tag == "pre" and code:
            # like Markdown fences
            self.parts[start:] = ["\n\n(code skipped)"]
        if tag == "tr" and self.parts and self.parts[-1] == " | ":
            self.parts.pop()
        if tag in BLOCKS or tag == "tr":
            self.parts.append("\n\n")
        elif tag in ("th", "td") and self._content((start, len(self.parts))).strip():
            self.parts.append(" | ")
        elif tag in INLINE and not any(entry[0] in INLINE for entry in self.stack):
            self.parts.append(chr(ord(INLINE[tag]) + 2))
        elif tag in ("ol", "ul") and self.lists:
            self.lists.pop()
        if region and not any(entry[2] == region for entry in self.stack):
            self.regions[region].append((start, len(self.parts)))
        if tag == "h1":
            self.titles.append((start, len(self.parts)))
        if tag == "p":
            self.paras.append((start, len(self.parts)))
            length = len(self._content((start, len(self.parts))).strip())
            self.paragraphs += length
            for entry in self.stack:
                entry[4] += length
        elif inside:
            self.blocks.append((start, len(self.parts), inside))

    def handle_data(self, data):
        if self.stack and not self.stack[-1][7] and any(entry[0] == "p" for entry in self.stack):
            length = len(data.strip())
            self.prose += length
            if not self.stack[-1][1] and any(entry[2] for entry in self.stack):
                self.landed += length
            for entry in self.stack:
                if entry[6] in self.noisy:
                    self.noisy[entry[6]][0] += length
        if not self.stack or not self.stack[-1][1]:
            self.parts.append(re.sub(r"\s+", " ", data))

    def _content(self, span):
        return "".join(self.parts[span[0]:span[1]]) if span else ""

    def _prose(self, span):
        return sum(len(self._content(p).strip()) for p in self.paras if span[0] <= p[0] and p[1] <= span[1])

    def passage(self):
        if not self.keep and not self.landed:
            # a layout class like content-sidebar-wrap can sit on the wrapper around the whole story
            visible = self.paragraphs
            wrappers = {tag for tag, (length, landmark) in self.noisy.items()
                        if 2 * length > self.prose and (landmark or length > 500 and 5 * visible < length)}
            if wrappers:
                page = Page(frozenset(wrappers))
                page.feed("".join(self.source))
                page.close()
                return page.passage()
        best = {kind: max(spans, key=lambda span: len(self._content(span))) for kind, spans in self.regions.items() if spans}
        article, main = best.get("article"), best.get("main")
        # the tightest block with most of the paragraphs leaves out menus and tools, even inside main
        dense = min((block[:2] for block in self.blocks if 4 * block[2] >= 3 * self.paragraphs),
                    key=lambda span: len(self._content(span)), default=None)
        # a teaser card is an article too; the story is the longer main or block of paragraphs around it
        if article and 2 * len(self._content(article)) < max(len(self._content(main)), len(self._content(dense))):
            article = None
        # a "latest posts" card can carry a body class too
        body = best.get("body")
        rivals = [span for span in (article, dense) if span and body and not span[0] <= body[0] < body[1] <= span[1]]
        if any(2 * self._prose(body) < self._prose(span) for span in rivals):
            body = None
        for span, titled in ((body, True), (article, False), (dense, True), (main, False)):
            if not span:
                continue
            start, end = span
            content = self._content(span)
            title = next((t for t in reversed(self.titles) if t[1] <= start), None)
            if titled and title and not any(start <= t[0] < end for t in self.titles):
                # Some publishers put the headline and introduction just above the body, among menus and bylines.
                content = "".join(self._content(part) + "\n\n" for part in [title] + [
                    p for p in self.paras if title[1] <= p[0] and p[1] <= start]) + content
            content = _emphasis(content)
            if content.strip():
                return from_html(content)
        return from_html(_emphasis("".join(self.parts)))


class _Line(NamedTuple):
    text: str
    y: float
    size: float


def _pdf_lines(page):
    lines = []
    parts = []
    y = size = 0

    def visit(text, matrix, position, font, points):
        nonlocal y, size
        for i, part in enumerate(text.split("\n")):
            if i:
                lines.append(_Line("".join(parts).strip(), y, size))
                parts.clear()
                size = 0
            if part.strip() and not size:
                y = position[4] * matrix[1] + position[5] * matrix[3] + matrix[5]
                size = points * abs(position[3] * matrix[3])
            if part:
                parts.append(part.replace("\t", " "))

    content = page.extract_text(visitor_text=visit)
    if parts:
        lines.append(_Line("".join(parts).strip(), y, size))
    return content, lines


def _pdf_block(lines):
    text = re.sub(r"(?<=\w)-\n(?=[a-z])", "", "\n".join(lines))
    # a wrapped line can start with "1998. ", which would otherwise parse as a list item
    text = re.sub(r"(?<![.!?:\n])\n(?=\d+[.)]\s)", " ", text)
    return text.replace("\n", " ") if text.startswith("#") else text


def _shape(line):
    return re.sub(r"\d+", "#", line.text)


def _edges(lines):
    # rotated figure labels have no size and can sit below the page number
    upright = [line for line in lines if line.text and line.size] or lines
    return max(upright, key=lambda l: l.y), min(upright, key=lambda l: l.y)


def _pdf_blocks(pages):
    sizes = Counter()
    edges = Counter()
    for lines in pages:
        for line in lines:
            if line.size:
                sizes[round(line.size, 1)] += len(line.text)
        if len(lines) >= 3:
            top, bottom = _edges(lines)
            edges.update({("top", _shape(top)), ("bottom", _shape(bottom))})
    body = max(sizes, key=sizes.get, default=0)
    repeated = max(3, len(pages) / 2)
    for number, lines in enumerate(pages, 1):
        if len(lines) > 1:
            # running headers, footers and page numbers sit at the top and bottom edges, wherever the stream draws them
            top, bottom = _edges(lines)
            drop = {id(line) for line, edge in ((top, "top"), (bottom, "bottom"))
                    if edges[(edge, _shape(line))] >= repeated or PAGE_NUMBER.fullmatch(line.text)}
            lines = [line for line in lines if id(line) not in drop]
        previous = None
        block = []
        for line in lines:
            if not line.text:
                previous = None
                continue
            large = body > 0 and line.size > body * 1.1
            if previous is None or (
                abs(previous.y - line.y) > 1.55 * max(previous.size, line.size)
                or large != (body > 0 and previous.size > body * 1.1)
            ):
                if block:
                    yield _pdf_block(block)
                prefix = ""
                if large:
                    prefix = "# " if number == 1 and line.size > body * 1.4 else "## "
                block = [prefix + line.text]
            else:
                block.append(line.text)
            previous = line
        if block:
            yield _pdf_block(block)


def _pdf_paragraphs(blocks):
    """Rejoin paragraphs that a column or page break split mid-sentence."""
    paragraphs = []
    for block in blocks:
        last = paragraphs[-1] if paragraphs else "#"
        if not last.startswith("#") and block[:1].islower():
            if re.search(r"\w-$", last):
                paragraphs[-1] = last[:-1] + block
                continue
            if not re.search(r"[.!?:;\"”’)\]]$", last):
                paragraphs[-1] = last + "\n" + block
                continue
        paragraphs.append(block)
    return paragraphs


def _pdf(file, source: str) -> Passage:
    from pypdf import PdfReader
    from pypdf.errors import DependencyError, PyPdfError

    pages = []
    length = 0
    try:
        reader = PdfReader(file)
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError("Open an unlocked copy of this PDF.")
        for page in reader.pages:
            content, lines = _pdf_lines(page)
            length += len(content)
            if length > MAX_BYTES:
                raise ValueError("The PDF contains too much text. Open a shorter section.")
            if content.strip() and lines:
                pages.append(lines)
    except DependencyError as error:
        raise ValueError("This PDF uses encryption murmur can't read. Open an unencrypted copy.") from error
    except ValueError:
        raise
    # pypdf raises almost any type on a corrupt file
    except Exception as error:
        raise ValueError("Could not read this PDF. Try an unlocked, text-based copy.") from error
    content = "\n\n".join(_pdf_paragraphs(_pdf_blocks(pages)))
    # broken character maps yield lone surrogates, which can't be encoded as UTF-8
    content = content.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
    passage = from_selection(content)
    if not passage.text.strip():
        raise ValueError("No readable text in this PDF. Scanned pages need OCR first.")
    # a year or section number must be spoken, so only bullets are silent in PDFs
    styles = tuple(s for s in passage.styles if s[2] != "marker" or not passage.text[s[0]:s[1]].lstrip()[:1].isdigit())
    return Passage(passage.text, styles, source, is_pdf=True)


def _decode(data: bytes, charset: str | None, html: bool) -> str:
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16", errors="replace")
    declared = [charset]
    if html and (meta := META_CHARSET.search(data[:4096])):
        declared.append(meta[1].decode("ascii"))
    names = ["utf-8-sig"] + declared if data.startswith(codecs.BOM_UTF8) else declared + ["utf-8"]
    for name in filter(None, names):
        try:
            # browsers read Latin-1 and ASCII labels as Windows-1252
            if codecs.lookup(name).name in ("iso8859-1", "ascii"):
                name = "cp1252"
            return data.decode(name)
        except (LookupError, UnicodeDecodeError):
            continue
    return data.decode("cp1252", errors="replace")


def _ascii_url(url: str) -> str:
    if url.isascii():
        return url
    parts = urlsplit(url)
    userinfo, at, host = parts.netloc.rpartition("@")
    if not host.isascii():
        name, colon, port = host.partition(":")
        host = name.encode("idna").decode() + colon + port
    return quote(urlunsplit(parts._replace(netloc=userinfo + at + host)), safe=string.punctuation)


def load(source: str) -> Passage:
    charset = None
    if re.match(r"^https?://", source, re.I):
        source = _ascii_url(source)
        request = urllib.request.Request(source, headers={"User-Agent": "murmur/0.1"})
        with urllib.request.urlopen(request, timeout=15) as response:
            declared = response.headers.get("Content-Type")
            kind = response.headers.get_content_type() if declared else ""
            # servers often send PDFs as generic binary, so look at the bytes
            unsupported = f"Unsupported content type {kind}. Open text, Markdown, HTML or PDF."
            if kind and kind not in HTML_TYPES + TEXT_TYPES + ("application/pdf", "application/octet-stream"):
                raise ValueError(unsupported)
            limit = MAX_BYTES if kind in HTML_TYPES + TEXT_TYPES else MAX_PDF
            charset = response.headers.get_content_charset()
            data = response.read(limit + 1)
            size = response.headers.get("Content-Length", "")
            if size.isdecimal() and len(data) <= limit and len(data) < int(size):
                raise ValueError("The download ended before the document was complete.")
        if data.startswith(b"%PDF-"):
            if len(data) > MAX_PDF:
                raise ValueError("The PDF exceeds 64 MiB.")
            return _pdf(BytesIO(data), source)
        if kind in ("application/pdf", "application/octet-stream"):
            raise ValueError("This download isn't a readable PDF." if kind == "application/pdf" else unsupported)
        html = kind in HTML_TYPES or not kind and bool(SNIFF_HTML.match(data[:1024]))
        markdown = kind in ("text/markdown", "text/x-markdown") or urlsplit(source).path.lower().endswith(MARKDOWN_SUFFIXES)
    else:
        if "://" in source:
            raise ValueError("Only HTTP and HTTPS URLs are supported.")
        path = Path(source).expanduser().resolve()
        source = str(path)
        if not path.is_file():
            raise ValueError(f"No file at {path}.")
        with path.open("rb") as file:
            if path.suffix.lower() == ".pdf" or file.read(5) == b"%PDF-":
                if path.stat().st_size > MAX_PDF:
                    raise ValueError("The PDF exceeds 64 MiB.")
                file.seek(0)
                return _pdf(file, source)
            file.seek(0)
            data = file.read(MAX_BYTES + 1)
        html = path.suffix.lower() in (".html", ".htm", ".xhtml")
        markdown = path.suffix.lower() in MARKDOWN_SUFFIXES
    if len(data) > MAX_BYTES:
        raise ValueError("The document exceeds 2 MiB.")
    content = _decode(data, charset, html)
    if "\0" in content:
        raise ValueError("Open a text, Markdown, HTML or PDF document.")
    if html:
        page = Page()
        page.feed(content)
        page.close()
        passage = page.passage()
    else:
        passage = from_markdown(content) if markdown else from_plain(content)
    if not passage.text.strip():
        raise ValueError("No readable text found.")
    return Passage(passage.text, passage.styles, source, is_pdf=False)
