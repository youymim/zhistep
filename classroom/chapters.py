"""Build a read-only chapter index over the original numbered source spans."""
from hashlib import sha256
import json
import re


_TITLE = re.compile(
    r"^(?:第\s*[\d〇零一二两三四五六七八九十百千万]+\s*(?:[章节课讲篇卷部]|单元|模块)"
    r"|(?:chapter|section|part|unit|lesson|module|lecture)\s+"
    r"(?:\d+(?:\.\d+)*|[ivxlcdm]+|[a-z]|one|two|three|four|five|six|seven|eight|nine|ten)\b"
    r"|\d+(?:[.．]\d+){1,2}\s+\S|[\d一二三四五六七八九十]+、\s*\S)", re.I
)


def _parts(span, raw, new_page):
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
    start, title, lead, size = 1, "", "", 0
    page = None
    last_body = next((s["number"] for s in reversed(spans) if s["kind"] != "heading"), 0)
    for span in spans:
        n, kind = span["number"], span["kind"]
        # Trailing orphan headings remain in the last range. study.section skips them.
        if lead and n > last_body:
            break
        raw = original[span["start"]:span["end"]]
        issue = ""
        if kind == "unclosed":
            issue = f"第 {n} 段代码围栏未闭合，请补齐后重新导入。"
        elif len(raw) > 12000:
            issue = f"第 {n} 段超过 12000 字，请拆成较短的片段后重新导入。"
        if issue:
            if lead:
                yield start, n - 1, title, lead, ""
                start, title = n, ""
            yield start, n, title, "", issue
            start, title, lead, size = n + 1, "", "", 0
            page = span.get("page")
            continue

        heading, body = _parts(span, raw, span.get("page") != page)
        page = span.get("page")
        # Repeated running headers in a PDF do not start a different chapter.
        boundary = (heading or kind == "heading") and not (
            page and heading == title and _fits_header(spans, n)
        )
        chunk_full = not title and (n - start >= 12 or size + len(raw) > 7200)
        if lead and (boundary or chunk_full):
            yield start, n - 1, title, lead, ""
            start, title, lead, size = n, "", "", 0
        if not lead and n > start:
            # Plain-text titles count as body in the lesson selector.
            plain = any(s["kind"] != "heading" for s in spans[start - 1:n - 1])
            would_split = plain and (kind == "heading" or size + len(raw) > 3600)
            if would_split or size + len(raw) > 12000 or n - start >= 6:
                yield start, n - 1, title, "", "这些标题无法和正文一起上课，请从后面的正文开始。"
                start, size = n, 0
        title = heading or title
        lead = lead or body[:100]
        size += len(raw)
    if start <= len(spans):
        yield start, len(spans), title, lead, "" if lead else "只有标题，请补充正文后重新导入。"


def catalog(db):
    """Return all chapters of the newest version of each exact name, in import order."""
    result = []
    # Rank just the identifiers. Fetch each selected original once, one source at a time.
    rows = db.execute("""
        SELECT id, name, version, original, spans FROM sources
        WHERE rowid IN (
            SELECT rid FROM (
                SELECT rowid AS rid,
                       row_number() OVER (PARTITION BY name ORDER BY version DESC, rowid DESC) AS pos
                FROM sources
            ) WHERE pos = 1
        ) ORDER BY rowid
    """)
    for source_id, course, version, original, encoded in rows:
        spans = json.loads(encoded)
        for first, last, title, lead, issue in _groups(original, spans):
            identity = f"{source_id}:{first}:{last}".encode()
            sample = "\n".join(filter(None, (title[:50], lead)))[:100]
            fallback = f"第 {first} 段" if first == last else f"第 {first}–{last} 段"
            item = dict(id="c" + sha256(identity).hexdigest()[:10], sourceId=source_id,
                        course=course, version=version, first=first, last=last,
                        title=title or fallback, sample=sample)
            if issue:
                item["issue"] = issue
            result.append(item)
    return result
