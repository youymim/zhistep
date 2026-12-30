"""Disposable legacy SQLite fixtures, including the WAL path and recovery."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import shutil
import sqlite3
import tempfile
from threading import Barrier
import unittest
from unittest.mock import patch

from classroom import migration, server


SCHEMA = """
CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, data TEXT, touched INTEGER);
CREATE TABLE IF NOT EXISTS new_table(id INTEGER PRIMARY KEY);
"""
RECORD = ("class-1", '{"draft":"保留草稿","version":"old","score":"订正完成"}', 1)


class Migration(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory())) / "本地课堂"
        directory.mkdir()
        self.db = directory / "classroom.sqlite3"
        self.folder = directory / "backups"

    def legacy(self, wal=False):
        with closing(sqlite3.connect(self.db)) as db, db:
            if wal:
                db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE runs(id TEXT PRIMARY KEY, data TEXT, touched INTEGER)")
            db.execute("INSERT INTO runs VALUES (?,?,?)", RECORD)

    def snapshots(self):
        return list(self.folder.glob("zhistep-before-v1-*.sqlite3"))

    def check_original(self, path):
        self.assertTrue(path.is_file())
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (0,))
            self.assertEqual(db.execute("SELECT * FROM runs").fetchall(), [RECORD])
            tables = db.execute("SELECT name FROM sqlite_schema WHERE type='table'").fetchall()
            self.assertEqual(tables, [("runs",)])

    def test_new_database_and_reopen_need_no_backup(self):
        with patch.object(server, "DB", self.db):
            for _ in range(2):
                with closing(server.connect()) as db:
                    self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (migration.VERSION,))
                    self.assertEqual(db.execute("PRAGMA secure_delete").fetchone(), (1,))
                    self.assertFalse(db.in_transaction)
                    self.assertEqual(db.autocommit, sqlite3.LEGACY_TRANSACTION_CONTROL)
        self.assertFalse(self.folder.exists())

    def test_legacy_reopens_and_restore_use_verified_pre_upgrade_database(self):
        self.legacy()
        with patch.object(server, "DB", self.db):
            for _ in range(2):
                with closing(server.connect()) as db:
                    self.assertEqual(db.execute("SELECT * FROM runs").fetchall(), [RECORD])
                    self.assertEqual(db.execute("SELECT * FROM call_details").fetchall(), [])
        original, = self.snapshots()
        self.check_original(original)
        restored = self.db.parent / "恢复.sqlite3"
        shutil.copyfile(original, restored)
        with closing(migration.connect(restored, SCHEMA)) as db:
            self.assertEqual(db.execute("SELECT * FROM runs").fetchall(), [RECORD])
            self.assertEqual(db.execute("SELECT * FROM new_table").fetchall(), [])
        self.check_original(original)
        self.assertEqual(self.snapshots(), [original])

    def test_concurrent_first_open_creates_one_snapshot_including_wal(self):
        self.legacy(wal=True)
        barrier = Barrier(6, timeout=10)

        def open_database(_):
            barrier.wait()
            with closing(migration.connect(self.db, SCHEMA)) as db:
                return db.execute("SELECT count(*) FROM runs").fetchone()

        with closing(sqlite3.connect(self.db)) as writer:
            writer.execute("INSERT INTO runs VALUES ('class-2', '{}', 2)")
            writer.commit()
            with ThreadPoolExecutor(max_workers=6) as pool:
                self.assertEqual(list(pool.map(open_database, range(6))), [(2,)] * 6)
        snapshot, = self.snapshots()
        with closing(sqlite3.connect(snapshot)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM runs").fetchone(), (2,))
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (0,))

    def test_backup_failure_stops_upgrade_without_changing_records(self):
        self.legacy()
        self.folder.write_text("阻止创建备份目录", encoding="utf-8")
        with self.assertRaises(sqlite3.OperationalError):
            migration.connect(self.db, SCHEMA)
        self.check_original(self.db)

    def test_ddl_failure_rolls_back_and_retry_reuses_snapshot(self):
        self.legacy()
        with self.assertRaises(sqlite3.OperationalError):
            migration.connect(self.db, SCHEMA + "INVALID SQL;")
        self.check_original(self.db)
        snapshot, = self.snapshots()
        self.check_original(snapshot)
        with closing(migration.connect(self.db, SCHEMA)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (migration.VERSION,))
        self.assertEqual(self.snapshots(), [snapshot])

    def test_never_downgrade_an_unknown_future_database(self):
        self.legacy()
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("PRAGMA user_version=99")
        with self.assertRaises(sqlite3.OperationalError):
            migration.connect(self.db, SCHEMA)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (99,))
            self.assertEqual(db.execute("SELECT * FROM runs").fetchall(), [RECORD])
