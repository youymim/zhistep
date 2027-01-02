"""Local, reversible restore. Copy only data into the application's own schema."""
from contextlib import closing, contextmanager
from datetime import datetime
from hashlib import file_digest
import json
import re
import sqlite3
from threading import Lock
from time import monotonic, time_ns
from uuid import UUID, uuid4

from . import migration, planning
from .engine import Invalid, public, require

NAME = re.compile(r"zhistep-(?:[0-9]{8}-[0-9]{6}-[a-f0-9-]{36}|before-v1-[a-f0-9]{64})\.sqlite3")
TABLES = ("runs", "sources", "requests", "source_hits", "reading_positions", "calls", "call_details",
          "planning", "study_time", "analysis_cache", "analysis_sources", "roadmaps", "book_imports")
BAD = "备份已损坏或与此版本不兼容。请另选备份。"
_guard = Lock()
_active = 0
_restoring = False
_previews = {}


@contextmanager
def operation(restore=False):
    """Disallow restore during a mutating request without serializing cancellation and I/O."""
    global _active, _restoring
    with _guard:
        require(not _restoring, "正在恢复，请稍后重新打开课堂。")
        if restore:
            require(not _active, "请等本机操作完成，或先暂停正在进行的任务。")
            _restoring = True
        _active += 1
    try:
        yield
    finally:
        with _guard:
            _active -= 1
            if restore:
                _restoring = False


def directory(db_path):
    folder = db_path.parent / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    require(not folder.is_symlink() and not folder.is_junction(), "请检查本机备份目录。")
    return folder.absolute()


def regular(path):
    return (NAME.fullmatch(path.name) and not path.is_symlink() and not path.is_junction()
            and path.is_file() and path.stat().st_nlink == 1)


def listing(folder):
    items = []
    for path in folder.iterdir():
        if regular(path):
            info = path.stat()
            items.append(dict(name=path.name, size=info.st_size, automatic="-before-" in path.name,
                              date=datetime.fromtimestamp(info.st_mtime).strftime("%Y-%m-%d %H:%M:%S")))
    return {"items": sorted(items, key=lambda row: row["date"], reverse=True)}


def digest(path):
    require(regular(path), "未找到可用的本机备份。")
    for suffix in ("-wal", "-journal"):
        sidecar = path.with_name(path.name + suffix)
        require(not sidecar.exists() or sidecar.stat().st_size == 0, "该备份仍有未合并的变更，请先关闭使用它的程序。")
    with path.open("rb") as f:
        value = file_digest(f, "sha256").hexdigest()
    if "-before-" in path.name:
        require(path.stem.endswith(value), BAD)
    return value


def columns(db, table):
    return [row[1] for row in db.execute(f"PRAGMA table_info({table})")]


def validate(old, live):
    old.execute("PRAGMA trusted_schema=OFF")
    old.execute("PRAGMA query_only=ON")
    require(old.execute("PRAGMA user_version").fetchone()[0] in (0, migration.VERSION), BAD)
    present = {name for schema, name, kind, *_ in old.execute("PRAGMA table_list")
               if schema == "main" and not name.startswith("sqlite_") and kind == "table"}
    require({"runs", "sources", "requests"} <= present <= set(TABLES), BAD)
    for table in TABLES:
        if table in present:
            require(columns(old, table) == columns(live, table), BAD)
    require(old.execute("PRAGMA integrity_check(1)").fetchone() == ("ok",), BAD)
    return present


def replace(db, old, tables):
    # The caller has a write reservation, and a verified recovery copy already exists.
    for name in TABLES:
        db.execute(f"DELETE FROM {name}")
        if name in tables:
            marks = ",".join("?" for _ in columns(db, name))
            rows = old.execute(f"SELECT * FROM {name} ORDER BY rowid")
            db.executemany(f"INSERT INTO {name} VALUES({marks})", rows)
    stamp = time_ns() // 1_000_000
    for uid, raw in db.execute("SELECT id,data FROM runs"):
        run = json.loads(raw)
        require(run["id"] == uid and str(UUID(uid)) == uid, BAD)
        run["revision"] = max(stamp, run["revision"] + 1)
        if run.get("provider") == "deepseek":
            run.pop("scope", None)
            run["revoked"] = True
        run.pop("pausedAt", None)
        public(run)  # An unusable classroom rolls back the entire restore.
        db.execute("UPDATE runs SET data=? WHERE id=?", (json.dumps(run, ensure_ascii=False), uid))
    revision, prefs = planning.read(db)
    planning.save(db, max(stamp, revision), prefs)
    db.execute("UPDATE roadmaps SET data=json_set(data,'$.stopped',json('true')) WHERE slot='draft'")
    db.execute("""UPDATE book_imports SET data=json_set(data,'$.state','paused',
        '$.error','恢复后已暂停。若缓存过期，请重新选择原文件。')
        WHERE json_extract(data,'$.state')='pending'""")
    db.execute("UPDATE calls SET status='interrupted' WHERE status='waiting'")
    require(db.execute("PRAGMA integrity_check(1)").fetchone() == ("ok",), BAD)


def handle(cmd):
    from . import server
    try:
        folder = directory(server.DB)
        if cmd.action == "backups":
            return listing(folder)
        if cmd.action == "previewBackup":
            require(NAME.fullmatch(cmd.choice), "请从列表中选择备份。")
            name = cmd.choice
        else:
            require(cmd.action == "restoreBackup" and cmd.consent and cmd.target, "请先核对备份并确认恢复。")
            with _guard:
                grant = _previews.pop(cmd.target, None)
            require(grant and grant[0] == server.DB and grant[3] > monotonic(), "请重新预览备份。")
            _, name, expected, _ = grant
        path = folder / name
        fingerprint = digest(path)
        if cmd.action == "restoreBackup":
            require(expected == fingerprint, "所选备份已经变化，请重新预览。")
        with (closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as old,
              closing(server.connect()) as db, db):
            old.execute("BEGIN")
            tables = validate(old, db)
            if cmd.action == "previewBackup":
                key = uuid4()
                with _guard:
                    for token, grant in list(_previews.items()):
                        if grant[3] <= monotonic() or len(_previews) >= 16:
                            del _previews[token]
                    _previews[key] = (server.DB, name, fingerprint, monotonic() + 300)
                return dict(key=str(key), runs=old.execute("SELECT count(*) FROM runs").fetchone()[0],
                            sources=old.execute("SELECT count(*) FROM sources").fetchone()[0])
            db.execute("BEGIN IMMEDIATE")
            safety = server.backup(server.Command(action="backup", token=uuid4()))
            replace(db, old, tables)
            require(digest(path) == fingerprint, "所选备份已经变化，已取消恢复。")
            # Confirm that the restored state can actually be opened from the home screen.
            runs = server.history(db)
            plan = planning.view(db, runs)
            server.roadmap.summary(db, runs, plan)
            server.bookmarks(runs, db)
            with _guard:
                _previews.clear()
            return safety
    except Invalid:
        raise
    except (OSError, sqlite3.Error, KeyError, IndexError, TypeError, ValueError, AttributeError, OverflowError):
        raise Invalid("无法安全地读取或保存备份，原记录未替换。请检查备份、可用空间和目录权限。") from None
