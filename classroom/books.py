"""Resumable, local-only imports. WebView supplies bytes, never filesystem paths."""
import atexit
from base64 import b64decode
import codecs
from contextlib import closing
from dataclasses import dataclass, field
from hashlib import file_digest, sha256
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock, Timer
from time import monotonic
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from . import word_text
from .engine import Invalid, require
from .materials import Page, assemble, read_pdf, resolve_fences, split_source

SCHEMA = """
CREATE TABLE IF NOT EXISTS book_imports(
    id TEXT PRIMARY KEY, identity TEXT UNIQUE, data TEXT NOT NULL
);
"""
CHUNK = 640 * 1024
MIB = 1024**2
PDF_BYTES = 1024 * MIB
MAX_CHARS = 2_000_000
MAX_SPANS = 20_000
BLOCK = 160_000
PAGES = 20
FORMATS = {".txt": 8 * MIB, ".md": 8 * MIB, ".markdown": 8 * MIB,
           ".docx": 32 * MIB, ".pdf": PDF_BYTES}


class BookRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    op: Literal["append", "close", "seal", "list", "batch", "pause", "resume", "cancel", "combine"]
    upload: UUID | None = None
    content: str = Field(default="", max_length=4*((CHUNK + 2)//3))
    offset: int = Field(default=0, ge=0, le=PDF_BYTES, strict=True)
    target: UUID | None = None
    cursor: int = Field(default=0, ge=0, le=PDF_BYTES, strict=True)
    name: str = Field(default="", max_length=255)
    first: int = Field(default=1, ge=1, le=100_000, strict=True)
    last: int = Field(default=0, ge=0, le=100_000, strict=True)
    members: list[UUID] = Field(default_factory=list, max_length=8)


@dataclass
class Upload:
    handle: object
    touched: float = field(default_factory=monotonic)


_uploads = {}
_lock = Lock()
_extract = Lock()
_timer = None
_verified = {}


def _cache():
    from .server import DB
    folder = DB.parent / "book-cache"
    folder.mkdir(parents=True, exist_ok=True)
    require(not folder.is_symlink() and not folder.is_junction(), "请检查本机导入目录。")
    return folder


def _stage(key):
    return _cache() / (str(UUID(str(key))) + ".stage")


def _drop(key):
    path = _stage(key)
    _verified.pop(path, None)
    try:
        path.unlink(missing_ok=True)
    except PermissionError:
        # Windows may still be reading the current page. The worker retries after it closes.
        pass


def forget(db, target):
    if db.execute("SELECT 1 FROM book_imports WHERE id=?", (target,)).fetchone():
        db.execute("DELETE FROM book_imports WHERE id=?", (target,))
        _drop(target)


def _cleanup(upload):
    upload.handle.close()
    Path(upload.handle.name).unlink(missing_ok=True)


@atexit.register
def _close_unsealed():
    for item in list(_uploads.values()):
        try:
            _cleanup(item)
        except OSError:
            pass


def _expire():
    global _timer
    with _lock:
        _timer = None
        for key, upload in list(_uploads.items()):
            if monotonic() - upload.touched > 600:
                _cleanup(_uploads.pop(key))
        if _uploads:
            _schedule()


def _schedule():
    global _timer
    if _timer is None:
        _timer = Timer(60, _expire)
        _timer.daemon = True
        _timer.start()


def _append(cmd):
    try:
        raw = b64decode(cmd.content, validate=True)
    except ValueError:
        raise Invalid("文件分块无法解码。") from None
    require(0 < len(raw) <= CHUNK and cmd.offset + len(raw) <= PDF_BYTES, "请缩小文件或分块大小。")
    with _lock:
        key = cmd.upload
        if key is None:
            require(cmd.offset == 0 and len(_uploads) < 2, "请先完成正在读取的文件。")
            key = uuid4()
            _uploads[key] = Upload(NamedTemporaryFile(dir=_cache(), prefix="book-", delete=False))
            _schedule()
        item = _uploads.get(key)
        require(item and item.handle.tell() == cmd.offset, "文件读取已中断，请重新选择原文件。")
        item.handle.write(raw)
        item.touched = monotonic()
        return dict(upload=str(key), offset=item.handle.tell())


def _read(db, target):
    row = db.execute("SELECT data FROM book_imports WHERE id=?", (target,)).fetchone()
    return json.loads(row[0]) if row else None


def _write(db, job):
    db.execute("UPDATE book_imports SET data=? WHERE id=?", (json.dumps(job), job["id"]))


def _public(job):
    return {k: job[k] for k in ("id", "name", "state", "kind", "cursor", "total", "first", "count",
                               "skipped", "warnings", "error", "ready", "batches") if k in job}


def _unique_name(db, name):
    existing = {r[0] for r in db.execute("SELECT name FROM sources")}
    existing.update(json.loads(r[0])["name"] for r in db.execute("SELECT data FROM book_imports"))
    candidate = name[:100]
    i = 1
    while candidate in existing:
        i += 1
        candidate = name[:90] + f" · {i}"
    return candidate


def _combine(db, cmd):
    """Freeze the chosen versions as one separately deletable local course reader."""
    require(len(set(cmd.members)) == len(cmd.members) >= 2, "请选择 2–8 份不同的资料。")
    db.execute("BEGIN IMMEDIATE")
    chunks, labels, refs, spans = [], [], [], []
    pos = 0
    for part, uid in enumerate(cmd.members, 1):
        source = str(uid)
        row = db.execute("SELECT name,version,original,spans FROM sources WHERE id=?", (source,)).fetchone()
        require(row, "资料已变动，请重新选择。")
        status = _read(db, source)
        require(not status or (status["state"] == "done" and status["kind"] != "collection"),
                "请选择已完成导入的原始资料。")
        name, version, text, encoded = row
        records = json.loads(encoded)
        require(pos + len(text) <= MAX_CHARS and len(spans) + len(records) <= MAX_SPANS,
                "合集超过 200 万字或 2 万段，请减少所选资料。")
        for s in records:
            spans.append(s | dict(document=part, documentSpan=s["number"], number=len(spans)+1,
                                  start=s["start"]+pos, end=s["end"]+pos))
        refs.append(source)
        chunks.append(text)
        labels.append(f"资料 {part} · {name} · v{version}")
        pos += len(text)+2
    identity = "collection/" + sha256(json.dumps(refs).encode()).hexdigest()
    row = db.execute("SELECT id FROM book_imports WHERE identity=?", (identity,)).fetchone()
    if row:
        return {"id": row[0]}
    key, name = str(uuid4()), _unique_name(db, cmd.name.strip() or "课程合集")
    data = dict(id=key, name=name, kind="collection", state="done", warnings=labels,
                cursor=len(chunks), total=len(chunks), count=len(spans), skipped=0, ready=True)
    db.execute("INSERT INTO sources VALUES (?,?,?,?,?,?,?)",
               (key, name, 1, "\n\n".join(chunks), json.dumps(spans, ensure_ascii=False), 1, len(spans)))
    db.execute("INSERT INTO book_imports VALUES (?,?,?)", (key, identity, json.dumps(data)))
    return {"id": key}


def _seal(db, cmd, handle):
    name = cmd.name.strip()
    require(name and not any(c in name for c in '/\\:\0\r\n'), "请选择本机教材文件。")
    kind = Path(name).suffix.lower()
    require(kind in FORMATS, "请选择 TXT、Markdown、DOCX 或文字 PDF。")
    require(handle.tell() == cmd.offset <= FORMATS[kind], "资料过大或传输中断，请按章节导入。")
    require((not cmd.last or cmd.last >= cmd.first) and (kind == ".pdf" or (cmd.first, cmd.last) == (1, 0)),
            "仅 PDF 可选页，请核对起止顺序。")
    handle.seek(0)
    digest = file_digest(handle, "sha256").hexdigest()
    identity = f"{digest}/{kind}/{cmd.first}/{cmd.last}"
    headings, warnings = [], []
    handle.seek(0)
    if kind == ".docx":
        body, headings, warnings = word_text.extract(handle, MAX_CHARS)
        handle.seek(0)
        handle.truncate()
        handle.write(body)
        handle.seek(0)
        digest = file_digest(handle, "sha256").hexdigest()
    elif kind == ".pdf":
        require(handle.read(5) == b"%PDF-", "无法识别 PDF 文件。")
    handle.seek(0, 2)
    length = handle.tell()
    handle.close()

    db.execute("BEGIN IMMEDIATE")
    saved = db.execute("SELECT data FROM book_imports WHERE identity=?", (identity,)).fetchone()
    if saved:
        job = json.loads(saved[0])
        if job["state"] in ("done", "pending") and (job["state"] == "done" or _stage(job["id"]).is_file()):
            return job
        require(job["digest"] == digest, "转换结果已变化，请换用新的导入范围。")
        job.update(state="pending", error="")
    else:
        if kind == ".pdf" and (cmd.first != 1 or cmd.last):
            name = f"{name[:70]} · 文件第 {cmd.first}–{cmd.last or '末'} 页"
        job = dict(id=str(uuid4()), name=_unique_name(db, name), kind=kind, state="pending",
                   first=cmd.first, cursor=cmd.first - 1 if kind == ".pdf" else 0,
                   last=cmd.last, total=0 if kind == ".pdf" else length,
                   digest=digest, count=0, chars=0, skipped=0, warnings=warnings,
                   headings=headings, error="", ready=False, batches=0)
        db.execute("INSERT INTO book_imports VALUES(?,?,?)", (job["id"], identity, "{}"))
    stage = _stage(job["id"])
    Path(handle.name).replace(stage)
    # Verify the staged copy on its first read, even when Windows gives two writes
    # the same size and last-write time.
    _verified.pop(stage, None)
    _write(db, job)
    return job


def _signature(path):
    s = path.stat()
    return (s.st_ino, s.st_size, s.st_mtime_ns)


def _open(job):
    path = _stage(job["id"])
    require(path.is_file() and not path.is_symlink(), "本机缓存缺失，请重新选择相同的文件和范围续接。")
    signature = _signature(path)
    if signature[1] <= MIB or _verified.get(path) != (signature, job["digest"]):
        with path.open("rb") as handle:
            require(file_digest(handle, "sha256").hexdigest() == job["digest"],
                    "缓存与原文件不同，请重新选择原文件续接。")
        _verified[path] = (signature, job["digest"])
    return path.open("rb")


def _warn(job, message):
    # Per-page coordinates are kept, page contents never enter a status message.
    if len(job["warnings"]) < 100:
        job["warnings"].append(message)
    elif len(job["warnings"]) == 100:
        job["warnings"].append("仅列前 100 条提醒，请按页校订其余内容。")


def _pdf_batch(job, stream):
    start = job["cursor"] + 1
    count = min(PAGES, job["last"] - start + 1) if job["last"] else PAGES
    data = read_pdf(stream, start, count)
    job["total"] = min(job["last"] or data["total"], data["total"])
    pages = []
    for p in data["pages"]:
        number = p["number"]
        job["cursor"] = number
        unreadable = not p["text"].strip() or any("乱码" in w for w in p["warnings"])
        warnings = [w for w in p["warnings"] if "代码缩进" not in w]
        if warnings:
            suffix = "（已跳过）" if unreadable else ""
            _warn(job, f"文件第 {number} 页{suffix} · " + "、".join(warnings))
        if unreadable:
            job["skipped"] += 1
            continue
        pages.append(Page(number=number, heading=p["heading"], text=p["text"]))
    return assemble(pages, state=job.setdefault("parser", {})) if pages else ("", [])


def _text_batch(job, stream):
    stream.seek(job["cursor"])
    data = stream.read(BLOCK * 4 + 4)
    bom = 3 if not job["cursor"] and data.startswith(codecs.BOM_UTF8) else 0
    try:
        decoded = codecs.getincrementaldecoder("utf-8")().decode(
            data[bom:], final=stream.tell() == job["total"])
    except UnicodeError:
        raise Invalid("文字编码不正确，请另存为 UTF-8 后重试。") from None
    text = decoded[:BLOCK]
    if len(decoded) > len(text):
        boundary = max(text.rfind("\n"), text.rfind("\r"))
        if decoded[boundary:boundary+2] == "\r\n":
            boundary += 1
        if boundary >= 0:
            text = decoded[:boundary+1]
    parser = job.setdefault("parser", {})
    if not text.strip() and not parser.get("fence"):
        spans = []
    else:
        spans = split_source(text, batch=True, state=parser)
        if len(spans) >= 1800:
            text = text[:spans[-1]["end"]]
        # Prefer keeping a short example intact. A block longer than the read
        # window advances as unresolved pieces until its actual closing line.
        if (len(spans) > 1 and spans[-1]["kind"] == "unclosed"
                and job["cursor"] + bom + len(text.encode()) < job["total"]):
            text = text[:spans.pop()["start"]]
            parser.clear()
        if job["headings"]:
            headings = set(job["headings"])
            for span in spans:
                if span["kind"] == "paragraph" and span["start"] + job["chars"] in headings:
                    span["kind"] = "heading"
    parser["midline"] = not text.endswith(("\r", "\n"))
    job["cursor"] += len(text.encode()) + bom
    return text, spans


def _split_code(text, spans):
    for s in spans:
        size = s["end"] - s["start"]
        if (s["kind"] not in ("code", "codePart", "unclosed")
                or size <= (12_000 if s["kind"] == "code" else 6_000)):
            yield s
            continue
        # Preserve every character and fence. Never imply that a fragment runs on its own.
        start = s["start"]
        while start < s["end"]:
            end = min(start + 6_000, s["end"])
            if end < s["end"]:
                cut = text.rfind("\n", start + 3000, end)
                if cut >= 0:
                    end = cut + 1
            kind = "unclosed" if s["kind"] == "unclosed" else "codePart"
            part = s | dict(kind=kind, start=start, end=end)
            if start > s["start"]:
                part["continued"] = True
            yield part
            start = end


def _save_batch(db, job, text, spans):
    key = job["id"]
    row = db.execute("SELECT spans,first,last FROM sources WHERE id=?", (key,)).fetchone()
    previous = json.loads(row[0]) if row else []
    require(len(previous) == job["count"], "资料记录已变动，请重新选择文件。")
    if job["kind"] == ".pdf" and row and text:
        join = "\n\n"
    else:
        join = ""
    shift = job["chars"] + len(join)
    for s in _split_code(text, spans):
        s.update(number=len(previous)+1, start=shift+s["start"], end=shift+s["end"])
        previous.append(s)
        if s["kind"] not in ("unclosed", "heading"):
            job["ready"] = True
    resolve_fences(previous)
    job["chars"] = shift + len(text)
    require(job["chars"] <= MAX_CHARS and len(previous) <= MAX_SPANS,
            "本书达到 200 万字或 2 万段的本地保护上限，请把余下章节分开导入。")
    if not row and not previous:
        job["chars"] = 0
        return
    encoded = json.dumps(previous, ensure_ascii=False, separators=(",", ":"))
    if row:
        # Only extend the default range. A saved narrowing remains scoped to the chosen spans.
        auto = not job.get("manualRange") and row[1] == 1 and row[2] == job["count"]
        last = len(previous) if auto else row[2]
        db.execute("UPDATE sources SET original=original||?,spans=?,last=? WHERE id=?",
                   (join+text, encoded, last, key))
        if text:
            db.execute("DELETE FROM source_hits WHERE id=?", (key,))
            # A stored roadmap cannot authorize appended material. Retain its verified fragment cache.
            for slot, payload in db.execute("SELECT slot,data FROM roadmaps").fetchall():
                record = json.loads(payload)
                if key in record.get("snapshot", record).get("sources", []):
                    db.execute("DELETE FROM roadmaps WHERE slot=?", (slot,))
    else:
        db.execute("INSERT INTO sources VALUES(?,?,?,?,?,?,?)",
                   (key, job["name"], 1, text, encoded, 1, len(previous)))
    job["count"] = len(previous)


def _batch(db, key, cursor):
    # A slow extraction runs outside the write transaction. Pause/delete wins on late replies.
    with _extract:
        job = _read(db, key)
        require(job, "导入任务已删除。")
        if job["state"] != "pending" or cursor != job["cursor"]:
            return job
        try:
            with _open(job) as stream:
                text, spans = (_pdf_batch if job["kind"] == ".pdf" else _text_batch)(job, stream)
            db.execute("BEGIN IMMEDIATE")
            current = _read(db, key)
            if not current or current["state"] == "cancelled":
                _drop(key)
            require(current, "导入任务已删除。")
            if current["state"] != "pending" or current["cursor"] != cursor:
                return current
            # A selection saved while text was being extracted wins, even when
            # it happened to cover every span available at that instant.
            for field in ("manualRange", "previewEnd"):
                if field in current:
                    job[field] = current[field]
            if text:
                _save_batch(db, job, text, spans)
            job["batches"] += 1
            if job["cursor"] >= job["total"]:
                job["state"] = "done"
                if not job["ready"]:
                    job["error"] = "没有可用正文，请按页校订、粘贴文字或换文件。"
            _write(db, job)
            db.commit()
            if job["state"] == "done":
                _drop(key)
            return job
        except (Invalid, OSError) as exc:
            db.rollback()
            db.execute("BEGIN IMMEDIATE")
            job = _read(db, key)
            if not job:
                raise
            if job["state"] == "pending" and job["cursor"] == cursor:
                reason = str(exc) if isinstance(exc, Invalid) else "无法读取导入缓存，请检查本机文件后重试。"
                job.update(state="failed", error=reason)
                _write(db, job)
            return job


def handle(payload: BookRequest):
    from .server import connect
    try:
        cmd = payload
        if cmd.op == "append":
            return _append(cmd)
        with closing(connect()) as db, db:
            if cmd.op == "combine":
                return _combine(db, cmd)
            if cmd.op in ("close", "seal"):
                with _lock:
                    item = _uploads.pop(cmd.upload, None)
                if not item and cmd.op == "close":
                    return {}
                require(item, "请重新选择教材。")
                try:
                    return {} if cmd.op == "close" else _public(_seal(db, cmd, item.handle))
                finally:
                    _cleanup(item)
            if cmd.op == "list":
                rows = db.execute("SELECT data FROM book_imports ORDER BY rowid DESC")
                return {"jobs": [_public(json.loads(row[0])) for row in rows]}
            require(cmd.target)
            key = str(cmd.target)
            if cmd.op == "batch":
                return _public(_batch(db, key, cmd.cursor))
            db.execute("BEGIN IMMEDIATE")
            job = _read(db, key)
            require(job, "导入任务已删除。")
            if cmd.op == "cancel":
                if job["count"] == 0:
                    forget(db, key)
                    return {}
                if job["state"] != "done":
                    job.update(state="cancelled", error="已保留可读段落。重新选择原文件可续接。")
                    _drop(key)
            elif cmd.op == "pause" and job["state"] == "pending":
                job["state"] = "paused"
            elif cmd.op == "resume" and job["state"] in ("paused", "failed"):
                job.update(state="pending", error="")
            _write(db, job)
            return _public(job)
    except OSError:
        raise Invalid("无法读写导入缓存，请检查本机空间后重试。") from None
