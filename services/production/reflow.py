"""Supplementary A4 layout for plain text. Never replace the fixed reference copy."""

from collections import deque

from services.db import sha
from services.production.types import Review


class SkipReflow(Review):
    """The original should still be reviewed when only the optional reflow is unsuitable."""


class Reflow:
    """Observe fixed batches once. Retain only the edges of a potentially large archive.

    A trial page is limited to two original batches, including whitespace. The
    extra retained batch covers the nonblank line that precedes the last 30 pages.
    """

    def __init__(self, size, *, offset=0):
        self.size = size
        self.offset = offset
        self.nonempty = self.lines = 0
        self.first = []
        self.last = deque(maxlen=61)
        self.reason = ""

    def check_text(self, text):
        if "\f" in text:
            self.reason = "原件含分页符，按原始分页人工核对。"

    def observe(self, batch):
        if self.reason:
            return
        if sum(map(len, batch)) > 12000 or any("\x02" in line for line in batch):
            self.reason = "原件含超长文本或控制字符，需人工核对。"
            return
        block = (self.lines, self.nonempty, batch)
        (self.first if len(self.first) < 60 else self.last).append(block)
        self.lines += len(batch)
        self.nonempty += sum(bool(line.strip()) for line in batch)

    def propose(self):
        if self.reason:
            raise SkipReflow(self.reason)
        size, count = self.size, self.nonempty // self.size
        if not count:
            raise SkipReflow(f"全文非空行不足 {size} 行，不填补内容。")
        # A retained position is always the end of a real nonblank line. Blank
        # lines go onto the next sheet, except at EOF where they stay on the last.
        rows, ends = {}, {0: 0}
        for before, position, batch in (*self.first, *self.last):
            for index, row in enumerate(batch, before + 1):
                rows[index] = row
                if row.strip():
                    position += 1
                    ends[position] = index
        pages = []
        numbers = range(1, count + 1) if count <= 60 else (*range(1, 31), *range(count - 29, count + 1))
        for page in numbers:
            low = (page - 1) * self.nonempty // count
            high = page * self.nonempty // count
            before = ends.get(low)
            end = self.lines if page == count else ends.get(high)
            if (
                before is None
                or end is None
                or end - before > 2 * size
                or any(i not in rows for i in range(before + 1, end + 1))
            ):
                raise SkipReflow("空行过多，试排无法保留全部行号。")
            block = [rows[i] for i in range(before + 1, end + 1)]
            text = "\n".join(block)
            if len(text) > 12000:
                raise SkipReflow("试排单页内容过长，需按原件核对。")
            if sum(bool(line.strip()) for line in block) != high - low or high - low < size:
                raise Review("试排原行范围不一致，请核对原件。")
            pages.append(
                {
                    "page": page,
                    "from": before + 1 + self.offset,
                    "to": end + self.offset,
                    "nonempty": high - low,
                    "text": text,
                }
            )
        return count, pages


def page_index(pages):
    return [
        {k: v for k, v in item.items() if k != "text"} | {"digest": sha(item["text"].encode("utf8"))}
        for item in pages
    ]
