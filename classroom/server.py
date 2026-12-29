"""Loopback-only, single-user service. External generation requires per-request consent."""

import json
import mimetypes
import os
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import generation, planning, providers, reflection, study
from .engine import Invalid, present, public, require, start, transition
from .lessons import CATALOG
from .materials import split_source

# Windows file associations may label .js as text/plain, which blocks ES modules.
mimetypes.add_type("text/javascript", ".js")
STATIC = Path(__file__).parent / "static"
DB = Path(os.getenv("ZHISTEP_DB", STATIC.parents[1] / "data" / "classroom.sqlite3"))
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
        if not length.isdigit() or int(length) > 1_000_000:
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


def connect():
    DB.parent.mkdir(exist_ok=True, parents=True)
    db = sqlite3.connect(DB, timeout=4)
    db.execute("PRAGMA secure_delete=ON")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, data TEXT, touched INTEGER);
        CREATE TABLE IF NOT EXISTS sources(id TEXT PRIMARY KEY, name TEXT, version INTEGER,
            original TEXT, spans TEXT, first INTEGER, last INTEGER);
        CREATE TABLE IF NOT EXISTS requests(token TEXT PRIMARY KEY, target TEXT);
    """ + generation.SCHEMA + planning.SCHEMA)
    return db


def dump(value):
    return json.dumps(value, ensure_ascii=False)


def history(db):
    return [json.loads(row[0]) for row in db.execute("SELECT data FROM runs ORDER BY touched DESC")]


def get_run(db, target):
    row = db.execute("SELECT data FROM runs WHERE id=?", (target,)).fetchone()
    require(row, "课堂已删除，请返回首页。")
    return json.loads(row[0])


def get_source(db, target):
    row = db.execute("SELECT * FROM sources WHERE id=?", (target,)).fetchone()
    require(row, "资料已删除。")
    uid, name, version, original, spans, first, last = row
    return dict(
        id=uid,
        name=name,
        version=version,
        first=first,
        last=last,
        original=original,
        spans=json.loads(spans),
    )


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
        return dict(courses=courses, runs=runs, sources=sources, configured=providers.configured(),
                    today=today, custom=plan["custom"], planRevision=plan["revision"])


@app.get("/api/planner")
def planner_view():
    with closing(connect()) as db:
        runs = history(db)
        plan = planning.view(db, runs)
        _, data = planning.read(db)
        plan["recap"] = reflection.recap(runs, plan["today"], data.get("skipWeek"))
        return plan


@app.get("/api/run/{target}")
def classroom(target: UUID):
    with closing(connect()) as db:
        run = get_run(db, str(target))
        data = public(run, history(db))
        _, preferences = planning.read(db)
        days, times, _ = planning.periods(db, preferences, datetime.now().date().isoformat())
        data["remaining"] = max(0, days[0]["capacity"] * 60 - times["active"])
        if run["course"] == "material":
            data["usage"] = generation.usage(db, run)
        return data


@app.get("/api/source/{target}")
def material(target: UUID):
    with closing(connect()) as db:
        return get_source(db, str(target))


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
    retest: bool = Field(default=False, strict=True)
    consent: bool = Field(default=False, strict=True)
    budget: int = Field(default=0, ge=0, le=100)
    limit: int = Field(default=10, ge=1, le=20)
    order: list[int] = Field(default_factory=list, max_length=3)
    goals: list[str] = Field(default_factory=list, max_length=3)


def source_change(db, target, cmd):
    if cmd.action == "import":
        spans = split_source(cmd.text)
        name = cmd.choice.strip() or "未命名资料"
        version = db.execute(
            "SELECT COALESCE(MAX(version),0)+1 FROM sources WHERE name=?", (name,)
        ).fetchone()[0]
        db.execute(
            "INSERT INTO sources VALUES (?,?,?,?,?,?,?)",
            (target, name, version, cmd.text, dump(spans), 1, len(spans)),
        )
    elif cmd.action == "range":
        item = get_source(db, target)
        require(1 <= cmd.first <= cmd.last <= len(item["spans"]), "请选择有效的段号范围。")
        db.execute("UPDATE sources SET first=?,last=? WHERE id=?", (cmd.first, cmd.last, target))
    else:
        for run in history(db):
            if run.get("sourceId") == target:
                delete_run(db, run["id"])
        db.execute("DELETE FROM sources WHERE id=?", (target,))
        planning.cleanup(db, history(db), target)


def delete_run(db, target):
    for table in ("calls", "requests"):
        db.execute(f"DELETE FROM {table} WHERE target=?", (target,))
    db.execute("DELETE FROM runs WHERE id=?", (target,))
    db.execute("DELETE FROM study_time WHERE owner=?", (target,))


def backup(cmd):
    require(cmd.target is None)
    folder = DB.parent / "backups"
    folder.mkdir(exist_ok=True, parents=True)
    name = f"zhistep-{datetime.now():%Y%m%d-%H%M%S}-{cmd.token}.sqlite3"
    output = folder / name
    if not output.exists():
        temp = folder / (name + ".tmp")
        with closing(connect()) as source, closing(sqlite3.connect(temp)) as snapshot:
            source.backup(snapshot)
            require(snapshot.execute("PRAGMA integrity_check").fetchone() == ("ok",), "备份完整性检查失败。")
        temp.replace(output)
    return {"backup": name}


@app.post("/api/action")
def act(cmd: Command):
    if cmd.action == "backup":
        return backup(cmd)
    if cmd.action == "probe":
        require(cmd.consent and cmd.target is None, "请先确认连接测试。")
        providers.DeepSeekProvider().probe()
        return {"connected": True}
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        saved = db.execute("SELECT target FROM requests WHERE token=?", (str(cmd.token),)).fetchone()
        if saved:
            return {"id": saved[0]}
        if cmd.action == "clock":
            planning.log_time(db, cmd, get_run(db, str(cmd.target)) if cmd.target else None)
            return {"id": str(cmd.token)}
        if cmd.action in ("preferences", "today", "adjustTime", "addPoint", "pointRule",
                          "restorePoint", "markPoint", "removePoint", "skipWeek"):
            key = planning.update(db, history(db), cmd, get_source)
            db.execute("INSERT INTO requests VALUES(?,?)", (str(cmd.token), key))
            return {"id": key}
        creating = cmd.action in ("start", "import", "focus")
        require(creating == (cmd.target is None))
        target = str(uuid4() if creating else cmd.target)
        if cmd.action in ("import", "range", "deleteSource"):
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
                require(old["course"] == "material" and 0 <= cmd.first < len(old["units"]))
                run = study.revisit(old, cmd)
                target = run["id"] = str(uuid4())
            elif cmd.action == "study":
                run = study.prepare(get_source(db, target), cmd)
                target = run["id"] = str(uuid4())
            elif cmd.action == "start":
                run = start(cmd.choice, history(db))
                run["id"] = target
            else:
                run = get_run(db, target)
                if run["revision"] != cmd.revision:
                    return error("另一页面已更新课堂。请先复制草稿，再刷新确认进度。", 409)
                if cmd.action == "annotate":
                    reflection.annotate(run, cmd)
                    run["revision"] += 1
                elif cmd.action == "cancel":
                    require(run["course"] == "material")
                    run["revision"] += 1
                elif run["course"] == "material" and cmd.action not in ("delete", "pause", "resume"):
                    previous = history(db) if cmd.action in ("teach", "next") else ()
                    db.commit()
                    study.change(run, cmd, previous, generation.Generation(db, run, cmd))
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
            if cmd.action == "delete":
                delete_run(db, target)
                planning.cleanup(db, history(db))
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
        return {"id": target}
