import re
import unicodedata

FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
TABLE_ROW = re.compile(r"^\s*\|.*\|\s*$")
LIST_MARK = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
HEADING = re.compile(r"^\s*#{1,6}\s+")
QUOTE = re.compile(r"^\s*>\s?")
RULE = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")
LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
URL = re.compile(r"https?://[^\s<>()\[\]]*[^\s<>()\[\].,;:!?'\"]")
INLINE_CODE = re.compile(r"`([^`]+)`")
# only at word edges, so snake_case and 2*3*4 survive
EMPHASIS = re.compile(r"(?<![\w*])(\*\*|__|\*|_)(?=\S)(.+?)(?<=\S)\1(?![\w*])")
ARROW = re.compile(r"(?<=\w)\s*[→⇒⟶➜➔]\s*(?=\w)")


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


def _inline(line: str) -> str:
    line = LINK.sub(r"\1", line)
    parts = INLINE_CODE.split(line)
    for i, part in enumerate(parts):
        if i % 2:
            parts[i] = _speak_code(part)
        else:
            parts[i] = EMPHASIS.sub(r"\2", URL.sub("a link", part)).replace("**", "")
    return _symbols("".join(parts)).strip()


def from_markdown(md: str) -> str:
    """Agent reply markdown to plain text worth hearing: one paragraph per line."""
    out: list[str] = []
    fence = ""
    in_table = False
    for raw in md.splitlines():
        if m := FENCE.match(raw):
            if not fence:
                out.append("(code skipped)")
                fence = m[1]
                continue
            # only a bare fence of the same kind, at least as long, closes the block
            if m[1][0] == fence[0] and len(m[1]) >= len(fence) and not m[2].strip():
                fence = ""
                continue
        if fence:
            continue
        if TABLE_ROW.match(raw):
            if not in_table:
                out.append("(table skipped)")
            in_table = True
            continue
        in_table = False
        if RULE.match(raw):
            continue
        line = QUOTE.sub("", raw)
        heading = bool(HEADING.match(line))
        is_block_start = heading or bool(LIST_MARK.match(line))
        line = _inline(LIST_MARK.sub("", HEADING.sub("", line)))
        if heading:
            out += [line, ""]
        elif not line:
            out.append("")
        elif is_block_start or not out or not out[-1] or out[-1].startswith("("):
            out.append(line)
        else:
            out[-1] += " " + line
    return "\n".join(p for p in out if p)


def from_selection(sel: str) -> str:
    """Terminal selections carry hard wraps and indentation; rejoin them into paragraphs."""
    out: list[str] = []
    fresh = True
    for raw in sel.replace("\r", "").splitlines():
        line = raw.strip()
        if not line:
            fresh = True
            continue
        bullet = re.match(r"^(?:[-*+•●◦▪]|\d+[.)])\s+", line)
        # selections are already rendered text, so only links and symbols change
        line = _symbols(URL.sub("a link", line[bullet.end():] if bullet else line)).strip()
        if fresh or bullet:
            out.append(line)
        else:
            out[-1] += " " + line
        fresh = False
    return "\n".join(p for p in out if p)


def is_english(text: str) -> bool:
    """Mostly Latin letters: Kokoro's English voices spell anything else out as "Chinese letter"."""
    letters = [ch for ch in text if ch.isalpha()]
    return not letters or sum(ord(ch) < 0x250 for ch in letters) >= 0.6 * len(letters)
