"""Upgrade the classroom database before any service reads or modifies old records."""
from contextlib import closing
from hashlib import file_digest
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile


VERSION = 1


def _digest(path):
    with path.open("rb") as file:
        return file_digest(file, "sha256").hexdigest()


def _snapshot(path):
    folder = path.parent / "backups"
    folder.mkdir(exist_ok=True)
    if folder.is_symlink() or folder.is_junction():
        raise sqlite3.OperationalError("升级备份目录不可用。")
    # The caller holds the writer reservation. Read through a *different*
    # connection so backup() never waits for its own transaction to finish.
    with NamedTemporaryFile(dir=folder, suffix=".tmp", delete=False) as temp:
        pending = Path(temp.name)
    try:
        with closing(sqlite3.connect(path)) as reader, closing(sqlite3.connect(pending)) as backup:
            reader.backup(backup)
            if backup.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise sqlite3.DatabaseError("升级备份校验未通过。")
        # Retrying a failed upgrade or restoring the same old snapshot should
        # neither overwrite a different backup nor keep copying the same data.
        checksum = _digest(pending)
        target = folder / f"zhistep-before-v{VERSION}-{checksum}.sqlite3"
        if target.exists():
            if target.is_symlink() or _digest(target) != checksum:
                raise sqlite3.DatabaseError("已有升级备份与校验值不符。")
        else:
            pending.rename(target)
    finally:
        pending.unlink(missing_ok=True)


def connect(path: Path, schema: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    # Under Python 3.12's legacy mode executescript() implicitly commits an
    # existing transaction, which would release the reservation before DDL.
    db = sqlite3.connect(path, timeout=4, autocommit=True)
    try:
        db.execute("PRAGMA secure_delete=ON")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0 and db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='runs'").fetchone():
                try:
                    _snapshot(path)
                except OSError:
                    raise sqlite3.OperationalError("无法创建升级备份，请检查目录与磁盘空间。") from None
        if version not in (0, VERSION):
            raise sqlite3.OperationalError("数据库版本与应用不匹配。")
        db.executescript(schema)
        if version == 0:
            db.execute(f"PRAGMA user_version={VERSION}")
        if db.in_transaction:
            db.execute("COMMIT")
        # Preserve existing server semantics for context managers and DML.
        db.autocommit = sqlite3.LEGACY_TRANSACTION_CONTROL
        return db
    except BaseException:
        db.close()  # Rolls back all uncommitted schema changes.
        raise
