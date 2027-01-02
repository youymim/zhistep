"""Loopback-only, single-user service. External generation requires a bounded scope."""

import json
import mimetypes
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import generation, planning, pricing, providers, reflection, roadmap, study
from .credentials import DATABASE
from . import books, migration, snapshots, turn, version
from .engine import Invalid, present, public, require, start, transition
from .lessons import CATALOG
from .materials import Page, assemble, search, split_source
from .pdf_uploads import PDFRequest, handle_pdf

# Windows file associations may label .js as text/plain, which blocks ES modules.
mimetypes.add_type("text/javascript", ".js")
STATIC = Path(__file__).parent / "static"
DB = DATABASE
app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]"])
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def error(message, code):
    return JSONResponse({"error": message}, status_code=code)


@app.middleware("http")
async def protect(request: Request, call_next):
    if request.method == "POST":
        headers = request.headers
        if (
            headers.get("origin", str(request.base_url).rstrip("/")) != str(request.base_url).rstrip("/")
            or headers.get("x-classroom") != "local"
        ):
            return error("请从本机课堂进行操作。", 403)
        length = headers.get("content-length", "")
        limit = 11_200_000 if request.url.path == "/api/pdf" else 1_000_000
        if not length.isdigit() or int(length) > limit:
            return error("内容过大，请分段导入。", 413)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.exception_handler(Invalid)
async def invalid(request, exc):
    return error(str(exc), 400)


@app.exception_handler(sqlite3.Error)
async def db_error(request, exc):
    return error("暂时无法读写本地数据库。请检查磁盘空间并重试。", 503)


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.post("/api/model")
async def model_settings(request: Request):
    # Keep credentials out of validation errors, command history and the study database.
    if len(await request.body()) > 4096:
        return error("模型设置过长。", 413)
    try:
        data = await request.json()
    except (ValueError, RecursionError):
        return error("模型设置格式无效。", 400)
    return await run_in_threadpool(providers.change_model, data, DB.parent)


def connect():
    return migration.connect(DB, """
        CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, data TEXT, touched INTEGER);
        CREATE TABLE IF NOT EXISTS sources(id TEXT PRIMARY KEY, name TEXT, version INTEGER,
            original TEXT, spans TEXT, first INTEGER, last INTEGER);
        CREATE TABLE IF NOT EXISTS source_hits(id TEXT PRIMARY KEY, hits TEXT);
        CREATE TABLE IF NOT EXISTS reading_positions(id TEXT PRIMARY KEY, offset INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS requests(token TEXT PRIMARY KEY, target TEXT);
    """ + generation.SCHEMA + planning.SCHEMA + roadmap.SCHEMA + books.SCHEMA)


@app.post("/api/books")
def book_request(payload: books.BookRequest):
    with snapshots.operation():
        return books.handle(payload)


def dump(value):
    return json.dumps(value, ensure_ascii=False)


def history(db):
    return [json.loads(row[0]) for row in db.execute("SELECT data FROM runs ORDER BY touched DESC")]


def get_run(db, target):
    row = db.execute("SELECT data FROM runs WHERE id=?", (target,)).fetchone()
    require(row, "课堂已删除，请返回首页。")
    return json.loads(row[0])


def position(db, target, fallback=None):
    row = db.execute("SELECT offset FROM reading_positions WHERE id=?", (str(target),)).fetchone()
    return row[0] if row else fallback


def get_source(db, target):
    row = db.execute("SELECT * FROM sources WHERE id=?", (target,)).fetchone()
    require(row, "资料已删除。")
    uid, name, version, original, spans, first, last = row
    hits = db.execute("SELECT hits FROM source_hits WHERE id=?", (uid,)).fetchone()
    return dict(
        id=uid,
        name=name,
        version=version,
        first=first,
        last=last,
        original=original,
        spans=json.loads(spans),
        lastHits=json.loads(hits[0]) if hits else None,
    )


def bookmarks(runs, db=None, source=None):
    """Each material version has its own place, including an unfinished lesson."""
    result = {}
    replaced = {r["continuedFrom"] for r in runs if r.get("continuedFrom")}
    for r in runs:
        guide = r.get("guide")
        if not guide or r["sourceId"] in result or r["id"] in replaced:
            continue
        key = r["sourceId"]
        if source and key != source["id"]:
            continue
        appended = None
        if (db is not None and r["finished"] and not guide["more"] and r.get("bookThrough")
                and not r.get("route") and turn.section_complete(r) and turn.authorized(r)
                and r["scope"]["end"] == guide["end"]):
            job = books._read(db, key)
            if job and not job.get("manualRange") and job["count"] > guide["end"]:
                appended = study.appended_guide(r, source or get_source(db, key))
        result[key] = dict(name=r["name"], sourceId=key, guide=appended or guide,
                           appended=bool(appended), resume=None if r["finished"] else r["id"])
        if appended:
            result[key]["previous"] = r["id"]
    return result


@app.get("/api/home")
def home():
    with closing(connect()) as db:
        courses = [
            dict(key=k, name=n, total=len(keys), duration=t) for k, (n, keys, t) in CATALOG.items()
        ]
        runs = []
        previous = history(db)
        for run in previous:
            data = public(run)
            if run.get("reading"):
                data.update(title=run["talks"][-1]["title"], state="reading")
            runs.append(
                {
                    k: data[k]
                    for k in (
                        "id",
                        "course",
                        "name",
                        "duration",
                        "total",
                        "number",
                        "title",
                        "state",
                        "paused",
                        "finished",
                        "revision",
                    )
                }
            )
        sources = [
            dict(id=uid, name=name, version=v)
            for uid, name, v in db.execute("SELECT id,name,version FROM sources ORDER BY rowid DESC")
        ]
        plan = planning.view(db, previous)
        today = plan["days"][0]
        continuation = next((m for m in bookmarks(previous, db).values()
                             if not m["resume"] and m["guide"]["more"]), None)
        return dict(courses=courses, runs=runs, sources=sources, continuation=continuation,
                    build=dict(version=version.VERSION, commit=version.COMMIT, channel=version.CHANNEL,
                               protocol=turn.PROTOCOL, storage=db.execute("PRAGMA user_version").fetchone()[0]),
                    roadmap=roadmap.summary(db, previous, plan),
                    **providers.model_status(DB.parent), prices=pricing.rates(DB.parent),
                    today=today, custom=plan["custom"], planRevision=plan["revision"])


@app.get("/api/roadmap")
def roadmap_view():
    with closing(connect()) as db:
        db.execute("BEGIN")
        return roadmap.preview(db, history(db), DB.parent)


@app.get("/api/planner")
def planner_view():
    with closing(connect()) as db:
        runs = history(db)
        plan = planning.view(db, runs)
        _, data = planning.read(db)
        plan["prices"] = pricing.rates(DB.parent)
        plan["recap"] = reflection.recap(runs, plan["today"], data.get("skipWeek"))
        return plan


@app.get("/api/run/{target}")
def classroom(target: UUID):
    with closing(connect()) as db:
        run = get_run(db, str(target))
        data = public(run, history(db))
        _, preferences = planning.read(db)
        days, times, _ = planning.periods(db, preferences, datetime.now().date().isoformat())
        capacity = days[0]["capacity"]
        data["remaining"] = None if capacity is None else max(0, capacity * 60 - times["active"])
        if run["course"] == "material":
            data["usage"] = generation.usage(db, run)
            if run.get("provider") == "deepseek":
                data.update(turn.projection(run))
                data["place"] = position(db, target, data["place"])
                if data.get("blind"):
                    data.pop("outline", None)
                if run.get("reading"):
                    data["title"] = run["talks"][-1]["title"]
                    data["state"] = "reading"
            if run.get("route") and not data.get("blind"):
                data["route"] = run["route"]
        return data


@app.get("/api/source/{target}")
def material(target: UUID):
    with closing(connect()) as db:
        source = get_source(db, str(target))
        return source | {"bookmark": bookmarks(history(db), db, source).get(str(target)),
                         "place": position(db, target, 0)}


@app.post("/api/pdf")
def pdf(payload: PDFRequest):
    return handle_pdf(payload)


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: UUID
    action: str = Field(max_length=20)
    target: UUID | None = None
    revision: int = -1
    choice: str = Field(default="", max_length=100)
    text: str = Field(default="", max_length=200_000)
    first: int = 1
    last: int = 1
    diagnose: bool = Field(default=False, strict=True)
    guided: bool = Field(default=False, strict=True)
    continueBook: bool = Field(default=False, strict=True)
    bookStart: bool = Field(default=False, strict=True)
    routeChapter: str = Field(default="", max_length=32)
    routeVersion: UUID | None = None
    pace: str = Field(default="", max_length=12)
    retest: bool = Field(default=False, strict=True)
    consent: bool = Field(default=False, strict=True)
    maxOutput: int = Field(default=providers.MAX_OUTPUT, ge=256, le=4096, strict=True)
    timeout: int = Field(default=providers.TIMEOUT, ge=5, le=60, strict=True)
    pages: list[Page] = Field(default_factory=list, max_length=100)
    order: list[int] = Field(default_factory=list, max_length=3)
    goals: list[str] = Field(default_factory=list, max_length=3)


def book_selection(db, source, cmd):
    """Record local bookmark eligibility separately from consent to send excerpts."""
    if cmd.continueBook:
        require(not cmd.routeChapter and not cmd.routeVersion and not cmd.bookStart)
        mark = bookmarks(history(db), db, source).get(source["id"])
        require(mark and mark["appended"] and cmd.first == mark["guide"]["last"] + 1
                and cmd.first <= cmd.last <= mark["guide"]["end"], "书签或选段已变化，请重新预览新增内容。")
        if cmd.action == "study":
            require(cmd.guided and cmd.choice == "deepseek" and cmd.consent,
                    "请先确认新增教材的发送范围。")
        return dict(bookThrough=cmd.last, continuedFrom=mark["previous"])
    if (cmd.routeChapter or cmd.routeVersion or cmd.first != 1 or source["first"] != 1
            or source["last"] != len(source["spans"])):
        return {}
    job = books._read(db, source["id"])
    if not job or job.get("manualRange") or job["kind"] == "collection":
        return {}
    if cmd.last == job["count"] and job["state"] != "done":
        if cmd.action == "previewLesson":
            # More batches can finish while the student is reading the consent dialog.
            job["previewEnd"] = cmd.last
            books._write(db, job)
        return dict(bookThrough=cmd.last)
    if cmd.bookStart and cmd.action == "study" and job.get("previewEnd") == cmd.last:
        return dict(bookThrough=cmd.last)
    return {}


def source_change(db, target, cmd):
    if cmd.action in ("import", "importPDF"):
        if cmd.action == "importPDF":
            original, spans = assemble(cmd.pages)
        else:
            original, spans = cmd.text, split_source(cmd.text)
        name = cmd.choice.strip()
        if not name:
            # A collection of untitled pastes must not turn into versions of one book.
            # Names appear in scoped lessons. Deriving one from unselected text leaks that text.
            stem = "未命名资料"
            names = {row[0] for row in db.execute("SELECT DISTINCT name FROM sources")}
            name, number = stem, 1
            while name in names:
                number += 1
                name = f"{stem} · {number}"
        version = db.execute(
            "SELECT COALESCE(MAX(version),0)+1 FROM sources WHERE name=?", (name,)
        ).fetchone()[0]
        db.execute(
            "INSERT INTO sources VALUES (?,?,?,?,?,?,?)",
            (target, name, version, original, dump(spans), 1, len(spans)),
        )
    elif cmd.action == "range":
        item = get_source(db, target)
        require(1 <= cmd.first <= cmd.last <= len(item["spans"]), "请选择有效的段号范围。")
        db.execute("UPDATE sources SET first=?,last=? WHERE id=?", (cmd.first, cmd.last, target))
        job = books._read(db, target)
        if job:
            job["manualRange"] = True
            books._write(db, job)
    else:
        for run in history(db):
            if run.get("sourceId") == target:
                delete_run(db, run["id"])
        db.execute("DELETE FROM source_hits WHERE id=?", (target,))
        db.execute("DELETE FROM sources WHERE id=?", (target,))
        books.forget(db, target)
        roadmap.forget(db, target)
        planning.cleanup(db, history(db), target)


def delete_run(db, target):
    generation.interrupt(DB.parent, target)
    for table in ("calls", "requests"):
        db.execute(f"DELETE FROM {table} WHERE target=?", (target,))
    db.execute("DELETE FROM runs WHERE id=?", (target,))
    db.execute("DELETE FROM reading_positions WHERE id=?", (target,))
    db.execute("DELETE FROM study_time WHERE owner=?", (target,))


def backup(cmd):
    require(cmd.target is None)
    folder = snapshots.directory(DB)
    name = f"zhistep-{datetime.now():%Y%m%d-%H%M%S}-{cmd.token}.sqlite3"
    output = folder / name
    with TemporaryDirectory(dir=folder) as stage:
        temp = Path(stage) / "snapshot.sqlite3"
        with closing(sqlite3.connect(DB)) as source, closing(sqlite3.connect(temp)) as snapshot:
            source.backup(snapshot)
            require(snapshot.execute("PRAGMA integrity_check").fetchone() == ("ok",), "备份完整性检查失败。")
        require(not output.exists() and not output.is_symlink(), "同名备份已存在，请重新备份。")
        temp.rename(output)
    return {"backup": name}


@app.post("/api/action")
def act(cmd: Command):
    with snapshots.operation(restore=cmd.action == "restoreBackup"):
        if cmd.action in ("backups", "previewBackup", "restoreBackup"):
            return snapshots.handle(cmd)
        return _act(cmd)


def _act(cmd):
    if cmd.action == "backup":
        connect().close()
        return backup(cmd)
    if cmd.action == "probe":
        require(cmd.consent and cmd.target is None, "请先确认连接测试。")
        providers.DeepSeekProvider(directory=DB.parent).probe()
        return {"connected": True}
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        saved = db.execute("SELECT target FROM requests WHERE token=?", (str(cmd.token),)).fetchone()
        if saved:
            return {"id": saved[0]}
        if cmd.action == "usage":
            target = str(cmd.target) if cmd.target else None
            if not target:
                last = db.execute("SELECT target FROM calls WHERE model!='offline-1' ORDER BY rowid DESC LIMIT 1").fetchone()
                target = last[0] if last else ""
            row = db.execute("SELECT data FROM runs WHERE id=?", (target,)).fetchone()
            return generation.usage(db, json.loads(row[0]) if row else {"id": target})
        if cmd.action in ("mapStart", "mapBatch", "mapCancel"):
            key = roadmap.update(db, cmd, DB.parent)
            db.execute("INSERT INTO requests VALUES(?,?)", (str(cmd.token), key))
            if cmd.action == "mapCancel":
                generation.interrupt(DB.parent, key)
            if cmd.action == "mapBatch":
                return {"id": key, "current": generation.totals(db, "AND target=?", (key,))}
            return {"id": key}
        guidance = None
        if cmd.continueBook or cmd.bookStart:
            require(cmd.action in ("previewLesson", "study"))
        if cmd.routeChapter or cmd.routeVersion:
            require(cmd.action in ("previewLesson", "study", "revisit"))
            guidance = roadmap.guidance(db, history(db), cmd)
        if cmd.action == "clock":
            planning.log_time(db, cmd, get_run(db, str(cmd.target)) if cmd.target else None)
            return {"id": str(cmd.token)}
        if cmd.action == "position":
            # A scroll never advances the lesson, reorders history or invalidates a draft.
            key = str(cmd.target)
            require(0 <= cmd.first <= 50_000_000)
            if cmd.choice == "source":
                require(db.execute("SELECT 1 FROM sources WHERE id=?", (key,)).fetchone())
            else:
                require(cmd.choice == "run")
                if get_run(db, key)["revision"] != cmd.revision:
                    return {"saved": False}
            db.execute("INSERT OR REPLACE INTO reading_positions VALUES(?,?)", (key, cmd.first))
            return {"saved": True}
        if cmd.action in ("preferences", "today", "adjustTime", "addPoint", "pointRule",
                          "restorePoint", "markPoint", "removePoint", "skipWeek", "deferReview"):
            key = planning.update(db, history(db), cmd, get_source)
            db.execute("INSERT INTO requests VALUES(?,?)", (str(cmd.token), key))
            return {"id": key}
        if cmd.action == "chapters":
            run = get_run(db, str(cmd.target))
            require(turn.authorized(run) and run["revision"] == cmd.revision, "课堂已变化，请重新打开。")
            labels = turn.chapters(run, get_source(db, run["sourceId"]))
            return {"chapters": [dict(number=n, title=t) for n, t in labels.items()]}
        if cmd.action == "previewLesson":
            source = get_source(db, str(cmd.target))
            guide = study.section(source, cmd.first, cmd.last)
            selected = book_selection(db, source, cmd)
            return dict(guide=guide, name=source["name"], sourceId=source["id"], route=guidance,
                        bookStart=bool(selected) and not cmd.continueBook, appended=cmd.continueBook,
                        sources=study.excerpts(source, cmd.model_copy(update={"first": guide["first"], "last": guide["last"]})))
        if cmd.action == "search":
            item = get_source(db, str(cmd.target))
            hits = search(item, cmd.text, cmd.first, cmd.last)
            db.execute("INSERT OR REPLACE INTO source_hits VALUES(?,?)", (item["id"], dump(hits)))
            return {"hits": hits}
        creating = cmd.action in ("start", "import", "importPDF", "focus")
        require(creating == (cmd.target is None))
        target = str(uuid4() if creating else cmd.target)
        if cmd.action in ("import", "importPDF", "range", "deleteSource"):
            source_change(db, target, cmd)
        else:
            require(len(cmd.text) <= 4000, "回答请控制在 4000 字内。")
            if cmd.action == "focus":
                require(cmd.choice in planning.DEFAULTS)
                course = planning.DEFAULTS[cmd.choice][0]
                previous = history(db)
                run = start(course, previous)
                run.update(id=target, keys=[cmd.choice], steps=[], duration="约 3–6 分钟")
                run["mode"] = "review" if cmd.retest else "diagnose" if cmd.diagnose else ""
                present(run, previous)
            elif cmd.action == "revisit":
                old = get_run(db, target)
                require(old["course"] == "material")
                run = study.revisit(old, cmd)
                if guidance and guidance["pace"] == "support":
                    run["practiceFocus"] = study.practice_focus(old, cmd.first)
                target = run["id"] = str(uuid4())
            elif cmd.action == "study":
                source = get_source(db, target)
                run = study.prepare(source, cmd)
                if cmd.guided or cmd.continueBook:
                    run.update(book_selection(db, source, cmd))
                target = run["id"] = str(uuid4())
            elif cmd.action == "start":
                run = start(cmd.choice, history(db))
                run["id"] = target
            else:
                run = get_run(db, target)
                if run["revision"] != cmd.revision:
                    return error("另一页面已更新课堂。请先复制草稿，再刷新确认进度。", 409)
                teacher = run.get("provider") == "deepseek"
                if teacher and cmd.action == "chooseChapter":
                    require(cmd.first in turn.chapters(run, get_source(db, run["sourceId"])),
                            "该章节不在本课的可用范围内。")
                    turn.choose_chapter(run, cmd.first)
                    run["revision"] += 1
                elif teacher and cmd.action in turn.LOCAL:
                    turn.local(run, cmd)
                    run["revision"] += 1
                elif teacher and cmd.action == "finish":
                    require(turn.followup(run) == "finish")
                    turn.record_section(run)
                    run["finished"] = True
                    run["revision"] += 1
                elif cmd.action == "supplement":
                    require(run["course"] == "material")
                    if teacher and turn.authorized(run):
                        grant = run["scope"]
                        if not (grant["first"] <= cmd.first <= cmd.last <= grant["end"]) or (
                            grant["selected"] and not set(range(cmd.first, cmd.last+1)) <= set(grant["selected"])):
                            run.pop("scope")
                            run["revoked"] = True
                    study.supplement(run, get_source(db, run["sourceId"]), cmd)
                    run["revision"] += 1
                elif cmd.action == "annotate":
                    reflection.annotate(run, cmd)
                    run["revision"] += 1
                elif cmd.action == "cancel":
                    require(run["course"] == "material")
                    run["revision"] += 1
                elif run["course"] == "material" and cmd.action not in ("delete", "pause", "resume"):
                    if teacher and run.get("pendingAnswer"):
                        require(cmd.action == "assess", "已有待判定的回答，请先核对。")
                    previous = history(db) if cmd.action in ("teach", "beginGuided", "next", "loadUnit", "advance") else ()
                    source = (get_source(db, run["sourceId"]) if cmd.action == "extend" or
                              (teacher and cmd.action == "speak" and run.get("guide") and not run.get("route")) else None)
                    # Legacy explicit authorization remains valid for one action only.
                    if teacher and (turn.authorized(run) or run.get("revoked")):
                        cmd = cmd.model_copy(update={"consent": turn.authorized(run)})
                    db.commit()
                    ask = generation.Generation(db, run, cmd, DB.parent)
                    if teacher and cmd.action in turn.REMOTE:
                        turn.remote(run, cmd, previous, ask, source)
                    else:
                        study.change(run, cmd, previous, ask)
                    if teacher and cmd.action not in ("draft", "later"):
                        run.pop("place", None)
                    db.execute("BEGIN IMMEDIATE")
                    generation.check_revision(db, run)
                    run["revision"] += 1
                elif cmd.action != "delete":
                    transition(
                        run,
                        cmd.action,
                        cmd.text,
                        cmd.choice,
                        history(db) if cmd.action == "next" else (),
                    )
                    run["revision"] += 1
            if cmd.action in ("study", "revisit"):
                pricing.attach(run, cmd, DB.parent)
                if cmd.consent and run["provider"] == "deepseek" and cmd.guided:
                    run["scope"] = turn.scope(run)
                if guidance:
                    run["route"] = guidance
            if cmd.action == "delete":
                delete_run(db, target)
                planning.cleanup(db, history(db))
            elif cmd.action == "annotate" or (run["finished"] and cmd.action in ("note", "preference", "grant", "revoke")):
                # A note or permission change on an old lesson must not rewind the bookmark.
                db.execute("UPDATE runs SET data=? WHERE id=?", (dump(run), target))
            else:
                planning.observe(db, run, cmd)
                db.execute(
                    "INSERT OR REPLACE INTO runs VALUES(?,?,(SELECT COALESCE(MAX(touched),0)+1 FROM runs))",
                    (target, dump(run)),
                )
        if cmd.action in ("delete", "deleteSource"):
            db.execute("DELETE FROM requests WHERE target=?", (target,))
        else:
            db.execute("INSERT INTO requests VALUES(?,?)", (str(cmd.token), target))
        if cmd.action in ("delete", "deleteSource", "savePlace", "advance", "beginGuided", "extend",
                          "chooseChapter", "speak", "assess", "finish", "verify", "continueTalk", "loadUnit"):
            db.execute("DELETE FROM reading_positions WHERE id=?", (target,))
        if cmd.action not in ("delete","deleteSource"):
            generation.persisted(db, cmd)
        if cmd.action in ("cancel", "revoke", "pause"):
            generation.interrupt(DB.parent, target, cmd.revision)
        return {"id": target}
