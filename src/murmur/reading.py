import re
from bisect import bisect_right
from dataclasses import dataclass

from .text import Passage

# Keep colons and semicolons with the rest of the sentence, even though speech pauses there.
BOUNDARY = re.compile(r"""(?<=[.!?])["'”’)]*[ \t]+|\n+|\Z""")
ABBREVIATION = re.compile(r"\b(?:Mr|Mrs|Ms|Dr|Prof|Rev|Sr|Jr|St|[a-z]\.[a-z])\.$", re.IGNORECASE)
INITIAL = re.compile(r"(?<![\w.])[A-HJ-Z]\.$")
LABEL = re.compile(r"\W*(?:[\d.]+|[IVXLC]+|[A-Za-z])[.!?)]+\W*")


@dataclass
class Bookmark:
    passage: Passage
    position: int
    skim: bool
    finished: bool = False
    interrupted: bool = True


class Skim:
    """Map the shorter narration to the full passage shown in the reader."""

    def __init__(self, source: str):
        self.starts = []
        self.offsets = []
        self.skipped = []
        pieces = []
        start = length = index = 0
        for match in BOUNDARY.finditer(source):
            pos = match.start()
            if match[0].startswith((" ", "\t")) and (
                    ABBREVIATION.search(source, max(start, pos - 6), pos)
                    or INITIAL.search(source, max(start, pos - 3), pos) or LABEL.fullmatch(source, start, pos)):
                continue
            end = match.end()
            if end == start:
                continue
            if not source[start:end].strip():
                start = end
                index = 0
                continue
            if index % 4 == 0:
                self.starts.append(length)
                self.offsets.append(start - length)
                pieces.append(source[start:end].rstrip())
                length += len(pieces[-1]) + 1
            elif self.skipped and self.skipped[-1][1] == start:
                self.skipped[-1] = (self.skipped[-1][0], end)
            else:
                self.skipped.append((start, end))
            index = 0 if match[0].endswith("\n") else index + 1
            start = end
        self.text = "\n".join(pieces)

    def original(self, pos: int) -> int:
        return pos + self.offsets[bisect_right(self.starts, pos) - 1]

    def spoken(self, pos: int) -> int | None:
        for i, (start, offset) in enumerate(zip(self.starts, self.offsets)):
            if start + offset > pos:
                return None
            end = self.starts[i + 1] - 1 if i + 1 < len(self.starts) else len(self.text)
            if pos - offset < end:
                return pos - offset
        return None

    def next_start(self, pos: int) -> int | None:
        return next((s for s, d in zip(self.starts, self.offsets) if s + d > pos), None)
