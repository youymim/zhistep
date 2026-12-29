"""Build a read-only chapter index over the original numbered source spans."""
from hashlib import sha256
import json
import re

from contracts import visible


_TITLE = re.compile(
    r"^(?:第\s*[\d〇零一二两三四五六七八九十百千万]+\s*(?:[章节课讲篇卷部]|单元|模块)"
    r"|(?:chapter|section|part|unit|lesson|module|lecture)\s+"
    r"(?:\d+(?:\.\d+)*|[ivxlcdm]+|[a-z]|one|two|three|four|five|six|seven|eight|nine|ten)\b"
    r"|\d+(?:[.．]\d+){1,2}\s+\S|[\d一二三四五六七八九十]+、\s*\S)", re.I
)


def _heading_and_body(span, raw, new_page):
    """PDF labels can be annotations only. Never discard the page's first paragraph."""
    text = raw.strip()
    label = span.get("heading", "") if new_page else ""
    if span["kind"] == "heading":
        return re.sub(r"^#{1,6}\s*", "", text).strip()[:80], ""
    if span["kind"] == "paragraph" and text:
        lines = text.splitlines(keepends=True)
        first = lines[0].strip()
        if len(first) <= 80 and len(lines) > 1 and re.fullmatch(r"=+|-+", lines[1].strip()):
            return label or first, "".join(lines[2:]).strip()
        if len(first) <= 80 and _TITLE.match(first) and not first.endswith(("。", "！", "？", "!", "?")):
            return label or first, text[len(lines[0]):].strip()
    return label, text


def _fits_header(spans, first):
    """A repeated PDF header still starts a new lesson in study.section."""
    size = 0
    for span in spans[first - 1:first + 5]:
        size += span["end"] - span["start"]
        if span["kind"] != "heading":
            return span["kind"] != "unclosed" and size <= 12000
    return False


def _groups(original, spans):
    """One named chapter can span several short lessons. Keep bad spans isolated."""
    start, title, has_body, size = 1, "", False, 0
    page = None
    last_body = next((s["number"] for s in reversed(spans) if s["kind"] != "heading"), 0)
    for span in spans:
        n, kind = span["number"], span["kind"]
        # Trailing orphan headings remain in the last range. study.section skips them.
        if has_body and n > last_body:
            break
        raw = original[span["start"]:span["end"]]
        issue = ""
        if kind == "unclosed":
            issue = f"第 {n} 段代码围栏未闭合，请补齐后重新导入。"
        elif len(raw) > 12000:
            issue = f"第 {n} 段超过 12000 字，请拆成较短的片段后重新导入。"
        if issue:
            if has_body:
                yield start, n - 1, title, ""
                start, title = n, ""
            yield start, n, title, issue
            start, title, has_body, size = n + 1, "", False, 0
            page = span.get("page")
            continue

        heading, body = _heading_and_body(span, raw, span.get("page") != page)
        page = span.get("page")
        # Repeated running headers in a PDF do not start a different chapter.
        boundary = (heading or kind == "heading") and not (
            page and heading == title and _fits_header(spans, n)
        )
        chunk_full = not title and (n - start >= 12 or size + len(raw) > 7200)
        if has_body and (boundary or chunk_full):
            yield start, n - 1, title, ""
            start, title, has_body, size = n, "", False, 0
        if not has_body and n > start:
            # Plain-text titles count as body in the lesson selector.
            plain = any(s["kind"] != "heading" for s in spans[start - 1:n - 1])
            would_split = plain and (kind == "heading" or size + len(raw) > 3600)
            if would_split or size + len(raw) > 12000 or n - start >= 6:
                yield start, n - 1, title, "这些标题无法和正文一起上课，请从后面的正文开始。"
                start, size = n, 0
        title = heading or title
        has_body = has_body or bool(body)
        size += len(raw)
    if start <= len(spans):
        yield start, len(spans), title, "" if has_body else "只有标题，请补充正文后重新导入。"


MAX_CHARS = 12_000
MAX_PARTS = 24
PREFERRED_MIN = 9_000


def _fallback(first, last):
    return f"第 {first} 段" if first == last else f"第 {first}–{last} 段"


def analysis_title(chapter):
    """Synthetic range labels are useful on screen, but are not content."""
    if chapter["title"] == _fallback(chapter["first"], chapter["last"]):
        return "未命名章节"
    return chapter["title"]


def part_key(title, text):
    """Hash the exact two strings sent to the analyzer, preserving all whitespace."""
    serialized = json.dumps([title, text], ensure_ascii=False, separators=(",", ":"))
    return sha256(serialized.encode("utf-8")).hexdigest()


def _cut(text, start, minimum, code):
    limit = start + MAX_CHARS
    lower = max(start + PREFERRED_MIN, minimum)
    # Prefer paragraphs, then lines, then sentence boundaries near the end.
    for marks in (("\n\n", "\r\n\r\n"), ("\n",), ("。", "！", "？", ".", "!", "?")):
        cut = max(text.rfind(mark, lower - len(mark), limit) + len(mark) for mark in marks)
        if cut >= lower:
            break
    else:
        cut = limit
    for left, right in code:
        if left < limit < right and left >= minimum:
            return left
        if left < cut < right <= limit:
            cut = right
    if cut > minimum and text[cut - 1:cut + 1] == "\r\n":
        cut -= 1
    return cut


def _only_title(span, text):
    raw = text[span["start"]:span["end"]]
    # Missing line breaks can attach prose to a heading. Analyze ambiguous long lines.
    if span["kind"] == "heading":
        return len(raw.strip()) <= 80
    if span["kind"] != "paragraph":
        return False
    heading, body = _heading_and_body(span, raw, False)
    return bool(heading and not body)


def _analysis_parts(chapter, text, spans):
    """Reference the entire original range. Do not copy the material into a job."""
    if all(_only_title(s, text) for s in spans):
        return []
    title = analysis_title(chapter)
    code = [(s["start"], s["end"]) for s in spans
            if s["kind"] == "code" and s["end"] - s["start"] <= MAX_CHARS]
    start, stop = spans[0]["start"], spans[-1]["end"]
    parts = []
    while start < stop:
        end = stop
        if stop - start > MAX_CHARS:
            # Keep enough capacity for the suffix, even with many 6–9k code blocks.
            minimum = max(start + 1, stop - (MAX_PARTS - len(parts) - 1) * MAX_CHARS)
            end = _cut(text, start, minimum, code)
        fragment = text[start:end]
        if visible(fragment):
            parts.append(dict(key=part_key(title, fragment), start=start, end=end))
        start = end
    return parts


def indexed(rows):
    for source_id, course, version, original, encoded in rows:
        spans = json.loads(encoded)
        for first, last, title, issue in _groups(original, spans):
            identity = f"{source_id}:{first}:{last}".encode()
            item = dict(id="c" + sha256(identity).hexdigest()[:10], sourceId=source_id,
                        course=course, version=version, first=first, last=last,
                        title=title or _fallback(first, last))
            item["parts"] = _analysis_parts(item, original, spans[first - 1:last])
            if issue or not item["parts"]:
                item["issue"] = issue or "未找到可读的正文，请核对文件编码和提取结果。"
            yield item


def catalog(db):
    """Return all chapters of the newest version of each exact name, in import order."""
    # Rank just the identifiers. Fetch each selected original once, one source at a time.
    return list(indexed(db.execute("""
        SELECT id, name, version, original, spans FROM sources
        WHERE rowid IN (
            SELECT rid FROM (
                SELECT rowid AS rid,
                       row_number() OVER (PARTITION BY name ORDER BY version DESC, rowid DESC) AS pos
                FROM sources
            ) WHERE pos = 1
        ) ORDER BY rowid
    """)))
