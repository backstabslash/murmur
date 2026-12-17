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
# elements that make up lines of text rather than hold a story
TEXTUAL = {"p", "li", "dt", "dd", "blockquote", "pre", "h1", "h2", "h3", "h4", "h5", "h6", "header", "figcaption",
           "summary", "a", "span", "ul", "ol", "dl"}
BREAKS = BLOCKS | {"tr", "td", "th", "ul", "ol", "nav", "aside", "footer", "form", "noscript", "body"}
NEVER = {"head", "script", "style", "svg", "template", "button", "select", "textarea", "label", "dialog", "iframe", "object"}
SKIP = {"noscript", "nav", "footer", "aside"}
BODY = re.compile(r"(?:^|[ _-])(?:mdx-content|article-body|post-content|entry-content|story-body)(?:$|[ _-])")
NOISE = re.compile(r"(?:^|[ _-])(?:byline|metadata|post-meta|share|social|cookie|consent|gdpr|newsletter|subscribe|"
                   r"related|recommended|sidebar|breadcrumbs?|promo|advert|popup|modal|headerlink|sr-only|visually-hidden|"
                   r"footer|masthead|sign-?up)(?:$|[ _-])")
CONSENT = re.compile(r"(?:^|[ _-])(?:cookie|consent|gdpr)(?:$|[ _-])")
COMMENTS = re.compile(r"(?:^|[ _-])(?:comments|comment-?(?:list|form|area|section|respond|thread)|disqus)(?:$|[ _-])")
# has-sidebar or no-comments describes the layout around an element, not the element
MODIFIER = re.compile(r"(?:^|[_-])(?:has|with|no)[_-]")
# themes put classes like sidebar-left or modal-open on the page itself
STRUCTURE = {"html", "body", "main", "article"}
NOISE_ROLES = {"navigation", "banner", "contentinfo", "complementary", "search", "menu", "menubar"}
# React's scripts that move a late part of the page (S:) into its place (B: or P:)
STREAMED = re.compile(r'\$R[CRS]\("([BPS]:\w+)","([BPS]:\w+)"')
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
# their ids are made from the heading's own words, so "cookie-objects" says nothing about the layout
ANCHORED = {"section", "h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "dt", "dd", "span"}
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


class _Node:
    def __init__(self, tag="", parent=None):
        self.tag = tag
        self.classes = ""
        self.parent = parent
        self.children = []
        # why it's skipped: "never", "tag", "class", "consent" or "comments"
        self.hide = ""
        self.region = ""
        self.start = None
        self.paragraph = False
        # on a <pre>, whether it holds code, which isn't read aloud
        self.code = False
        # characters of text, of links that stand on their own, and of both with short lines counted in full
        self.prose = self.links = self.length = 0

    def above(self):
        node = self
        while node := node.parent:
            yield node

    def walk(self, hidden=None):
        """Each piece of text with None, and each visible element with True as it opens and False as it closes."""
        stack = [(self, iter(self.children))]
        yield self, True
        while stack:
            node, rest = stack[-1]
            for child in rest:
                if isinstance(child, str):
                    yield child, None
                elif not child.hide:
                    yield child, True
                    stack.append((child, iter(child.children)))
                    break
                elif hidden is not None:
                    hidden.append(child)
            else:
                yield node, False
                stack.pop()

    def text(self):
        return "".join(item for item, opens in self.walk() if opens is None)


class Page(HTMLParser):
    """Keeps the whole page as a tree, so what to read is decided by how much text each part turns out to hold."""

    def __init__(self):
        super().__init__()
        self.root = self.node = _Node()
        self.headings = []
        self.streamed = {}
        self.moves = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        # </head> is optional
        if self.node.tag == "head" and tag not in HEAD:
            self.node = self.node.parent
        for open_tags, closers, scope in IMPLIED:
            if tag in closers:
                node = self.node
                while node.parent and node.tag not in open_tags and node.tag not in scope:
                    node = node.parent
                if node.tag in open_tags:
                    self.node = node.parent
        node = _Node(tag, self.node)
        classes = " ".join(filter(None, (attrs.get("class"), attrs.get("id")))).lower()
        node.classes = (attrs.get("class") or "").lower()
        node.hide = self._hide(tag, attrs, node.classes if tag in ANCHORED else classes)
        if tag in ("article", "main"):
            node.region = tag
        elif attrs.get("role") == "main":
            node.region = "main"
        if BODY.search(classes) or attrs.get("itemprop") == "articleBody":
            node.region = "body"
        # Mintlify docs write paragraphs as <span data-as="p">
        node.paragraph = tag == "p" or attrs.get("data-as") == "p"
        node.code = self.node.code or bool(CODE.search(classes))
        if tag == "code" and (block := next((above for above in node.above() if above.tag == "pre"), None)):
            block.code = True
        node.start = attrs.get("start")
        if re.match("[BPS]:", attrs.get("id") or ""):
            self.streamed[attrs["id"]] = node
        if tag == "h1":
            self.headings.append(node)
        self.node.children.append(node)
        if tag not in VOID:
            self.node = node

    def _hide(self, tag, attrs, classes):
        role = attrs.get("role")
        names = "" if tag in STRUCTURE else " ".join(name for name in classes.split() if not MODIFIER.search(name))
        if tag in NEVER or attrs.get("rel") == "author" or role in ("dialog", "alertdialog"):
            return "never"
        if CONSENT.search(names):
            return "consent"
        if COMMENTS.search(names):
            # a thread hides as one, so its size can be weighed against the rest of the page
            return "" if any(node.hide == "comments" for node in (self.node, *self.node.above())) else "comments"
        if (tag in SKIP or role in NOISE_ROLES or "hidden" in attrs or attrs.get("aria-hidden") == "true"
                or INVISIBLE.search((attrs.get("style") or "").lower())):
            return "tag"
        return "class" if NOISE.search(names) else ""

    def handle_endtag(self, tag):
        for node in (self.node, *self.node.above()):
            if node.parent and node.tag == tag:
                self.node = node.parent
                return

    def handle_data(self, data):
        if self.node.tag == "script":
            self.moves += STREAMED.findall(data)
        else:
            self.node.children.append(re.sub(r"\s+", " ", data))

    def _place_streamed(self):
        for pair in self.moves:
            name, moved = sorted(pair)
            place, part = self.streamed.get(name), self.streamed.get(moved)
            if not place or not part or part in (place, *place.above()) or place in part.above():
                continue
            part.parent.children.remove(part)
            siblings = place.parent.children
            siblings[siblings.index(place)] = part
            del self.streamed[name]
            part.parent, part.hide = place.parent, ""

    def _measure(self, root):
        """Count the text in each visible element, whatever its tags. Returns those elements and the hidden ones."""
        stack, nodes, hidden = [], [], []
        size = linked = links = code = 0
        for item, opens in root.walk(hidden):
            if opens is None:
                length = 0 if code else len(item.strip())
                size += length
                linked += length if links else 0
                continue
            if size and (item.tag in BREAKS or item.paragraph or item is root):
                stack[-1].length += size
                if 2 * linked > size:
                    stack[-1].links += linked
                else:
                    # a short line is more often a label than a sentence
                    stack[-1].prose += size * min(1, size / 40)
                size = linked = 0
            links += (item.tag == "a") * (1 if opens else -1)
            code += (item.tag == "pre" and item.code) * (1 if opens else -1)
            if opens:
                item.prose = item.links = item.length = 0
                stack.append(item)
            else:
                nodes.append(stack.pop())
                if stack:
                    stack[-1].prose += item.prose
                    stack[-1].links += item.links
                    stack[-1].length += item.length
        return nodes, hidden

    def _reveal(self):
        """Show what a rule hid when it turns out to be the story, like a sidebar class on the wrapper around it."""
        while True:
            nodes, queue = self._measure(self.root)
            visible = self.root.prose
            told = any(node.region in ("article", "body") and node.prose for node in nodes)
            landed = told or any(node.region and node.prose for node in nodes)
            titled = any(node.tag == "h1" and node.length for node in nodes)
            found, collapsed = [], []
            while queue:
                node = queue.pop()
                if node.hide == "never":
                    continue
                inside, deeper = self._measure(node)
                queue += deeper
                kinds = {above.hide for above in (node, *node.above())}
                # a comment thread or a cookie notice doesn't hold the page's own headline
                wrapper = any(part.region == "main" or part.tag == "h1" for part in inside)
                if kinds & {"comments", "consent"} and not wrapper:
                    # on a forum the comments are the story
                    if "consent" not in kinds and not told and visible < 300 and node.prose > max(200, 3 * visible):
                        found.append(node)
                elif landed and not any(part.region for part in (*inside, *node.above())):
                    # beside a landmark with text in it, these are the site's menus, footer and teasers
                    continue
                elif "tag" in kinds:
                    collapsed.append(node)
                elif landed and (node.links > 0.3 * node.prose or titled and node.prose < 4 * visible):
                    # related posts can outweigh a short story, but not by as much as a story outweighs its title
                    continue
                elif node.prose > visible and (node.prose > 200 or any(part.region for part in inside)):
                    found.append(node)
            if found:
                found = [max(found, key=lambda node: node.prose)]
            elif sum(node.prose for node in collapsed) > 2 * max(200, visible):
                found = collapsed
            else:
                return
            for node in found:
                for shown in (node, *node.above()):
                    shown.hide = ""

    def _story(self):
        """The tightest element that still holds most of the text, starting from a landmark where one does."""
        def size(node):
            # links count a little, so a page that is a list of links beats its cookie notice
            return node.prose + node.links / 10

        nodes, _ = self._measure(self.root)
        story = self.root
        for region, share in (("body", 0.35), ("article", 0.5), ("main", 0.5)):
            marked = max((node for node in nodes if node.region == region), key=size, default=None)
            if marked and size(marked) >= share * size(self.root) > 0:
                story = marked
                break
        least = 0.85 * size(story)
        while least:
            inner = next((node for node in story.children if not isinstance(node, str) and not node.hide
                          and node.tag not in TEXTUAL and size(node) >= least), None)
            if not inner or any(node.region for node in (story, *story.above())) and self._has_more(story, inner):
                break
            story = inner
        return story

    def _has_more(self, story, inner):
        """Whether the article goes on beside its largest part, where small boxes are mostly bios and sign-ups."""
        for node in story.children:
            if isinstance(node, str):
                if len(node.strip()) > 20:
                    return True
            elif node is not inner and not node.hide and node.tag not in ("header", "h1") and node.prose > 3 * node.links:
                line = node.paragraph or node.tag in ("h2", "h3", "h4", "h5", "h6")
                # one story is often split over several boxes of the same kind, like the replies in a thread
                alike = inner.classes and (node.tag, node.classes) == (inner.tag, inner.classes)
                if line and node.length > 20 or node.prose > max(60, 0 if alike else 0.1 * inner.prose):
                    return True
        return False

    def _drop_link_lists(self, story):
        nodes, _ = self._measure(story)
        if story.links <= 0.3 * story.prose:
            for node in nodes:
                if (node is not story and node.tag in ("div", "section", "ul", "ol", "table", "dl")
                        and node.links > max(150, 0.8 * node.length)):
                    node.hide = "class"

    def _lead(self, story):
        """Some publishers put the headline and introduction just above the body, among menus and bylines."""
        own, before = False, 0
        for node, opens in story.walk():
            if opens is None:
                before += len(node.strip())
            elif opens and node.tag == "h1":
                # some articles use it for their sections too
                own = True
                if before < 200:
                    return []
                break
        lead = []
        for node, opens in self.root.walk():
            if node is story:
                break
            if opens is False:
                if node.tag == "h1" and node.text().strip():
                    lead = [node]
                elif lead and (node.paragraph or node.tag in ("h2", "h3")):
                    lead.append(node)
        if not lead and not own and story.length:
            # a rule for site headers can catch the story's own
            around = (story, *story.above())
            lead = [node for node in self.headings if node.text().strip()
                    and not any(above.hide in ("never", "consent") for above in (node, *node.above()))
                    and next((above for above in node.above() if above.region), self.root) in around][:1]
        return lead

    def _render(self, root):
        parts, starts, lists = [], [], []
        # only the outermost emphasis is marked
        inline = 0
        for node, opens in root.walk():
            if opens is None:
                parts.append(node)
                continue
            tag = node.tag
            if opens:
                starts.append(len(parts))
                # the text of a list item stays on the line of its number
                if node.paragraph and LIST_MARK.fullmatch(
                        next((part for part in reversed(parts) if part.strip(" ")), "").lstrip(ORDINAL)):
                    continue
                if tag in BLOCKS or tag == "tr" or node.paragraph:
                    parts.append("\n\n")
                if tag in ("ol", "ul"):
                    start = node.start or "1"
                    lists.append(int(start) if tag == "ol" and start.isdecimal() and len(start) < 10 else None)
                elif tag == "li":
                    if lists and lists[-1] is not None:
                        parts.append(f"{ORDINAL}{lists[-1]}. ")
                        lists[-1] += 1
                    else:
                        parts.append("• ")
                elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
                    parts.append("#" * int(tag[1]) + " ")
                elif tag in INLINE:
                    inline += 1
                    if inline == 1:
                        parts.append(INLINE[tag])
                continue
            start = starts.pop()
            if tag == "pre" and node.code:
                # like Markdown fences
                parts[start:] = ["\n\n(code skipped)"]
            if tag == "tr" and parts and parts[-1] == " | ":
                parts.pop()
            if tag in BLOCKS or tag == "tr" or node.paragraph:
                parts.append("\n\n")
            elif tag in ("th", "td") and "".join(parts[start:]).strip():
                parts.append(" | ")
            elif tag in INLINE:
                inline -= 1
                if not inline:
                    parts.append(chr(ord(INLINE[tag]) + 2))
            elif tag in ("ol", "ul"):
                lists.pop()
        return "".join(parts)

    def passage(self) -> Passage:
        self._place_streamed()
        self._reveal()
        story = self._story()
        lead = self._lead(story)
        self._drop_link_lists(story)
        return from_html(_emphasis("\n\n".join(self._render(node) for node in (*lead, story))))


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
