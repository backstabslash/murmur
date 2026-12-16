import hashlib
import re
import unicodedata
from dataclasses import dataclass
from functools import cached_property

FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
TABLE_ROW = re.compile(r"^\s*\|.*\|\s*$")
# marks a number that came from a real <ol>
ORDINAL = "\ue013"
LIST_MARK = re.compile(r"^(\s*)([-*+•●◦▪]|\d+[.)])\s+")
HEADING = re.compile(r"^\s*#{1,6}\s+")
QUOTE = re.compile(r"^\s*>\s?")
RULE = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")
LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
URL = re.compile(r"https?://[^\s<>`\x1a]*[^\s<>`\x1a.,;:!?'\")\]]", re.IGNORECASE)
INLINE_CODE = re.compile(r"`([^`]+)`")
# only at word edges, so snake_case and 2*3*4 survive
EMPHASIS = re.compile(r"(?<![\w*])(\*\*|__|\*|_)(?=\S)(.+?)(?<=\S)\1(?![\w*])")
# HTML emphasis arrives in private-use marks, so asterisks and underscores in the page stay literal
MARKED = re.compile("([\ue010\ue011])([^\ue010-\ue012]+)\ue012")
ARROW = re.compile(r"(?<=\w)\s*[→⇒⟶➜➔]\s*(?=\w)")
REFERENCES = re.compile(r"(?mi)^(?:\d+\.?[ \t]*)?(?:references|bibliography)[ \t]*$")
CITATION = re.compile(r"^\[\d+\]\s|doi:\s*10\.|doi\.org/10\.|[,(.]\s*(?:19|20)\d{2}\b", re.I)


def _speak_code(code: str) -> str:
    code = code.strip()
    if "/" in code and " " not in code:
        code = code.rstrip("/").rsplit("/", 1)[-1]
        code = re.sub(r":\d+(?::\d+)?$", "", code)
    return code


def _pictograph(ch: str) -> bool:
    o = ord(ch)
    return (o >= 0x2190 and unicodedata.category(ch) in ("So", "Sm") and not 0x2200 <= o <= 0x22FF
            or ch in "\ufe0f\u200d" or 0x1F3FB <= o <= 0x1F3FF)


def _symbols(line: str) -> str:
    """Arrows between words read as "to"; emoji and other pictographs are dropped rather than named."""
    line = ARROW.sub(" to ", line)
    line = "".join(ch for ch in line if not _pictograph(ch))
    return re.sub(r"[ \t]{2,}", " ", line)


@dataclass(frozen=True)
class Passage:
    text: str
    styles: tuple[tuple[int, int, str], ...] = ()
    source: str = ""
    is_pdf: bool | None = None

    @cached_property
    def key(self):
        return hashlib.sha256((self.source + "\0" + self.text).encode()).hexdigest()

    @cached_property
    def unspoken(self) -> tuple[int, int] | None:
        """A paper's bibliography, which is shown but not read aloud."""
        pdf = self.is_pdf
        if pdf is None:
            pdf = self.source.split("?", 1)[0].split("#", 1)[0].lower().endswith(".pdf")
        if not pdf:
            return None
        heads = [m for m in REFERENCES.finditer(self.text) if m.start() > len(self.text) * 0.3]
        if not heads:
            return None
        head = heads[-1]
        headings = {a for a, _, style in self.styles if style in ("heading", "title")}
        end = head.end()
        for line in re.finditer(r"[^\n]+", self.text[head.end():]):
            start = head.end() + line.start()
            if start in headings or not CITATION.search(line[0]):
                break
            end = head.end() + line.end()
        return (head.start(), end) if end > head.end() else None

    def narration(self) -> str:
        # Keep character offsets identical for speech, highlighting and double-clicks.
        parts = []
        last = 0
        for start, end, style in self.styles:
            if style == "marker" and last <= start < end <= len(self.text):
                parts.extend((self.text[last:start], " " * (end - start)))
                last = end
        spoken = "".join(parts) + self.text[last:]
        if self.unspoken:
            start, end = self.unspoken
            spoken = spoken[:start] + re.sub(r"[^\n]", " ", spoken[start:end]) + spoken[end:]
        return spoken


def _inline(line: str, offset: int, styles: list, selection: bool, emphasis: re.Pattern | None) -> str:
    line = line.replace("\x1a", "")
    if not selection:
        line = LINK.sub(r"\1", line)
    codes = (URL.sub("a link", code) for code in INLINE_CODE.findall(line))
    codes = iter([_symbols(code if selection else _speak_code(code)) for code in codes])
    # code spans are masked while matching, so emphasis can enclose them
    masked = _symbols(URL.sub("a link", INLINE_CODE.sub("\x1a", line)))

    def restore(part):
        return re.sub("\x1a", lambda _: next(codes), part)

    out = ""
    last = 0
    for match in emphasis.finditer(masked) if emphasis else ():
        out += restore(masked[last:match.start()])
        start = offset + len(out)
        out += restore(match[2])
        styles.append((start, offset + len(out), "bold" if match[1] in ("**", "__", "\ue010") else "italic"))
        last = match.end()
    out += restore(masked[last:])
    return re.sub("[\ue010-\ue012]", "", out)


def _markdown_lines(source: str, fences: bool):
    fence = ""
    in_table = False
    for raw in source.splitlines():
        m = FENCE.match(raw)
        if m and not fences:
            if not any(ch.isalnum() for ch in m[2]):
                yield ""
                continue
        elif m:
            if not fence:
                fence = m[1]
                yield ""
                yield "(code skipped)"
                in_table = False
            elif m[1][0] == fence[0] and len(m[1]) >= len(fence) and not m[2].strip():
                fence = ""
            continue
        if fence:
            continue
        if TABLE_ROW.match(raw):
            if not in_table:
                yield ""
                yield "(table skipped)"
            in_table = True
            continue
        in_table = False
        yield "" if RULE.match(raw) else QUOTE.sub("", raw)


def _parse(source: str, selection: bool, emphasis: re.Pattern | None, fences: bool = True,
           html: bool = False) -> Passage:
    out = []
    styles = []
    length = 0
    fresh = True
    listing = False
    number = None
    for raw in source.splitlines() if selection else _markdown_lines(source, fences):
        ordinal = html and raw.lstrip().startswith(ORDINAL)
        if html:
            raw = raw.replace(ORDINAL, "")
        heading = HEADING.match(raw)
        bullet = LIST_MARK.match(raw)
        if bullet and bullet[2][0].isdigit():
            value = int(bullet[2][:-1])
            # in plain text "1969. " or "404. " is prose unless it continues a list
            if not (ordinal if html else value < 100 or number == value - 1):
                bullet = None
            else:
                number = value
        if (bullet and not selection and bullet[2][0].isdigit() and int(bullet[2][:-1]) != 1
                and not (fresh or listing or re.search(r"[.!?:]$", out[-1].rstrip()))):
            # a wrapped line can start with "1998. ", which is not a list item
            bullet = None
        prefix = ""
        if heading:
            raw = raw[heading.end():]
        elif bullet:
            marker = bullet[2] if bullet[2][0].isdigit() else "•"
            prefix = " " * min(12, len(bullet[1].expandtabs(2))) + marker + " "
            raw = raw[bullet.end():]
        sep = "" if not out else "\n" if fresh or heading or bullet else " "
        start = length + len(sep)
        content = start + len(prefix)
        line = _inline(raw.strip(), content, styles, selection, emphasis)
        if not line.strip():
            fresh = True
            listing = False
            continue
        listing = bool(bullet) or listing and not (fresh or heading)
        out.extend((sep, prefix, line))
        length = content + len(line)
        if prefix:
            styles.append((start, content, "marker"))
        if heading:
            styles.append((content, length, "title" if heading[0].count("#") == 1 else "heading"))
        fresh = bool(heading or line in ("(code skipped)", "(table skipped)"))
    return Passage("".join(out), tuple(styles))


def from_markdown(md: str) -> Passage:
    return _parse(md, selection=False, emphasis=EMPHASIS)


def from_plain(source: str) -> Passage:
    return _parse(source, selection=False, emphasis=EMPHASIS, fences=False)


def from_selection(sel: str) -> Passage:
    return _parse(sel, selection=True, emphasis=None)


def from_html(content: str) -> Passage:
    return _parse(content, selection=True, emphasis=MARKED, html=True)


def is_english(text: str) -> bool:
    """Mostly Latin letters: Kokoro's English voices spell anything else out as "Chinese letter"."""
    letters = [ch for ch in text if ch.isalpha()]
    return not letters or sum(ord(ch) < 0x250 for ch in letters) >= 0.6 * len(letters)
