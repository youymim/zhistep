"""A span indexes Unicode code points in the exact stored text, including line endings."""

import re

from .engine import require

OPEN = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
HEADING = re.compile(r" {0,3}#{1,6}(?:[ \t]|$)")


def split_source(text):
    require(text.strip() and "\x00" not in text, "请使用有正文的 UTF-8 文本。")
    spans = []
    block = offset = 0
    fence = None
    paragraph = None

    def emit(kind, start, end):
        spans.append(dict(number=len(spans) + 1, kind=kind, start=start, end=end))

    for line in text.splitlines(keepends=True):
        start = offset
        offset += len(line)
        if fence:
            if re.fullmatch(r" {0,3}" + fence[0] + "{" + str(len(fence)) + r",}\s*", line):
                emit("code", block, offset)
                fence = None
            continue
        match = OPEN.match(line)
        heading = HEADING.match(line)
        if not line.strip() or match or heading:
            if paragraph is not None:
                emit("paragraph", paragraph, start)
                paragraph = None
            if match:
                fence = match.group(1)
                block = start
            elif heading:
                emit("heading", start, offset)
        elif paragraph is None:
            paragraph = start
    if fence:
        emit("unclosed", block, offset)
    if paragraph is not None:
        emit("paragraph", paragraph, offset)
    require(len(spans) <= 2000, "段落太多，请分成几次导入。")
    return spans
