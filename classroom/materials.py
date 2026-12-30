"""A span indexes Unicode code points in the exact stored text, including line endings."""

import base64
import json
from pathlib import Path
import re
import subprocess
import sys

from pydantic import BaseModel, ConfigDict, Field

from .engine import Invalid, require

OPEN = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
HEADING = re.compile(r" {0,3}#{1,6}(?:[ \t]|$)")


def split_source(text, heading_text="", *, batch=False):
    require(text.strip() and "\x00" not in text, "请使用有正文的 UTF-8 文本。")
    spans = []
    block = offset = 0
    fence = None
    paragraph = None

    def emit(kind, start, end):
        # Preserve offsets and fenced code. A dense chapter may have no blank lines.
        while kind == "paragraph" and end - start > 4000:
            limit = start + 4000
            split = max(text.rfind(mark, start + 2000, limit) for mark in "\n。！？.!?")
            stop = split + 1 if split >= 0 else limit
            if text[stop - 1:stop + 1] == "\r\n":
                stop -= 1
            spans.append(dict(number=len(spans) + 1, kind=kind, start=start, end=stop))
            start = stop
        spans.append(dict(number=len(spans) + 1, kind=kind, start=start, end=end))

    for line in text.splitlines(keepends=True):
        if batch and len(spans) >= 1800 and not fence and paragraph is None:
            return spans
        start = offset
        offset += len(line)
        if fence:
            if re.fullmatch(r" {0,3}" + fence[0] + "{" + str(len(fence)) + r",}\s*", line):
                emit("code", block, offset)
                fence = None
            continue
        match = OPEN.match(line)
        heading = HEADING.match(line) or (start == 0 and heading_text and line.strip() == heading_text)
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


class Page(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    number: int = Field(ge=1, le=100_000)
    printed: str = Field(default="", max_length=30)
    heading: str = Field(default="", max_length=80)
    text: str = Field(max_length=180_000)
    edited: bool = False


def assemble(pages):
    require(pages and sum(len(p.text) for p in pages) <= 180_000, "请分批导入，正文最多 18 万字。")
    parts, spans = [], []
    offset = 0
    last = 0
    for p in pages:
        require(p.number > last, "文件页序应当递增。")
        last = p.number
        require(p.text.strip(), f"文件第 {p.number} 页没有正文。请粘贴文字或取消选中。")
        for span in split_source(p.text, p.heading.strip()):
            span.update(number=len(spans) + 1, start=offset + span["start"], end=offset + span["end"],
                        page=p.number, printed=p.printed.strip(), heading=p.heading.strip(), edited=p.edited)
            spans.append(span)
        parts.append(p.text)
        offset += len(p.text) + 2
    require(len(spans) <= 2000, "段落太多，请分成几次导入。")
    return "\n\n".join(parts), spans


def preview_pdf(encoded):
    require(0 < len(encoded) <= 11_184_812, "请选择 8 MiB 以内的 PDF 章节。")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except ValueError:
        raise Invalid("无法解码 PDF。") from None
    require(raw.startswith(b"%PDF-") and len(raw) <= 8 * 1024**2, "文件不是有效 PDF 或超过 8 MiB。")
    return read_pdf(raw)


def read_pdf(stream, first=1, count=None):
    args = [sys.executable, "-B", "-X", "utf8", "-m", "classroom.pdf_extract"]
    if count is not None:
        args.extend((str(first), str(count)))
    source = {"input": stream} if isinstance(stream, bytes) else {"stdin": stream}
    try:
        result = subprocess.run(
            args, **source, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            cwd=Path(__file__).resolve().parents[1], timeout=25, check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        data = json.loads(result.stdout)
    except (ValueError, OSError, subprocess.SubprocessError):
        raise Invalid("PDF 解析超时或失败，请缩小范围或粘贴正文。") from None
    require("pages" in data, data.get("error", "无法解析 PDF。"))
    return data


def search(source, query, first, last):
    query = query.strip().casefold()
    spans = source["spans"]
    require(query and len(query) <= 80 and 1 <= first <= last <= len(spans), "请核对关键词和选段范围。")
    number = re.fullmatch(r"#?p(\d{1,5})", query)
    hits = []
    for s in spans:
        n = s["number"]
        if number:
            if n != int(number[1]):
                continue
        elif query not in source["original"][s["start"]:s["end"]].casefold() and query not in s.get("heading", "").casefold():
            continue
        hits.append(n)
    hits.sort(key=lambda n: max(first-n, n-last, 0))
    return hits
