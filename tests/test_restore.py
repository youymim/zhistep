"""Restore only disposable snapshots created by the local service."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from classroom import server, providers
from classroom.engine import Invalid


class Restore(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())) / "合成资料"
        self.enterContext(patch.object(server, "DB", self.base / "classroom.sqlite3"))
        self.enterContext(patch.object(providers, "HTTPSConnection", side_effect=AssertionError("network")))
        self.sid = self.act("import", choice="样本", text="本机教材原文不能进入预览。")["id"]
        self.uid = self.act("study", target=self.sid, guided=True, choice="deepseek", consent=True)["id"]
        self.other = self.act("start", choice="python")["id"]
        self.act("draft", target=self.other, revision=server.classroom(self.other)["revision"], text="旧草稿")
        self.name = self.act("backup")["backup"]
        self.path = self.base / "backups" / self.name
        self.act("draft", target=self.other, revision=server.classroom(self.other)["revision"], text="新草稿")

    def act(self, action, **args):
        return server.act(server.Command(token=uuid4(), action=action, **args))

    def preview(self):
        return self.act("previewBackup", choice=self.name)

    def restore(self, key):
        return self.act("restoreBackup", target=key, consent=True)

    def test_restore_preserves_current_copy_drafts_and_invalidates_old_grants_and_tabs(self):
        items = self.act("backups")["items"]
        self.assertEqual([r["name"] for r in items], [self.name])
        self.assertNotIn(str(self.base), str(items))
        info = self.preview()
        self.assertEqual((info["runs"], info["sources"]), (2, 1))
        self.assertNotIn("旧草稿", str(info))
        self.assertNotIn("本机教材", str(info))
        rev = server.classroom(self.other)["revision"]
        self.assertRaises(Invalid, self.act, "restoreBackup", target=info["key"])
        self.assertTrue(server.classroom(self.uid)["authorized"])
        result = self.restore(info["key"])
        self.assertEqual(server.classroom(self.other)["draft"], "旧草稿")
        self.assertFalse(server.classroom(self.uid)["authorized"])
        self.assertGreater(server.classroom(self.other)["revision"], rev)
        self.assertEqual(self.act("draft", target=self.other, revision=rev, text="过期").status_code, 409)
        self.assertRaises(Invalid, self.restore, info["key"])
        undo = self.act("previewBackup", choice=result["backup"])
        self.restore(undo["key"])
        self.assertEqual(server.classroom(self.other)["draft"], "新草稿")

    def test_rejects_modified_snapshot_unknown_paths_and_invalid_schema(self):
        self.assertRaises(Invalid, self.act, "previewBackup", choice="../" + self.name)
        self.assertRaises(Invalid, self.act, "previewBackup", choice="C:/" + self.name)
        self.assertRaises(Invalid, self.restore, uuid4())
        key = self.preview()["key"]
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE runs SET touched=900")
        self.assertRaises(Invalid, self.restore, key)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("DROP TABLE sources")
        self.assertRaises(Invalid, self.preview)
        self.assertEqual(server.classroom(self.other)["draft"], "新草稿")

    def test_invalid_rows_and_backup_failure_do_not_replace_records(self):
        key = self.preview()["key"]
        with patch.object(server, "backup", side_effect=OSError("full")):
            self.assertRaises(Invalid, self.restore, key)
        self.assertEqual(server.classroom(self.other)["draft"], "新草稿")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE runs SET data='{}' WHERE id=?", (self.other,))
        with self.assertRaises(Invalid):
            self.restore(self.preview()["key"])
        self.assertEqual(server.classroom(self.other)["draft"], "新草稿")

    def test_restore_pauses_unfinished_imports_and_analysis(self):
        with closing(server.connect()) as db, db:
            job = json.dumps(dict(id=self.sid, state="pending", count=1))
            db.execute("INSERT INTO book_imports VALUES(?,?,?)", (self.sid, "local", job))
            db.execute("INSERT INTO roadmaps VALUES(?,?,?)", ("route", "draft", '{"stopped":false}'))
        self.name = self.act("backup")["backup"]
        self.restore(self.preview()["key"])
        with closing(server.connect()) as db:
            self.assertEqual(json.loads(db.execute("SELECT data FROM book_imports").fetchone()[0])["state"], "paused")
            self.assertTrue(json.loads(db.execute("SELECT data FROM roadmaps").fetchone()[0])["stopped"])

    def test_inflight_work_blocks_restore_without_consuming_preview(self):
        from classroom.snapshots import operation
        key = self.preview()["key"]
        with operation():
            self.assertRaises(Invalid, self.restore, key)
        self.restore(key)
        self.assertEqual(server.classroom(self.other)["draft"], "旧草稿")

    def test_before_upgrade_snapshot_hash_and_row_migration(self):
        from hashlib import sha256
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("DROP TABLE reading_positions")
            db.execute("PRAGMA user_version=0")
        self.name = "zhistep-before-v1-" + sha256(self.path.read_bytes()).hexdigest() + ".sqlite3"
        self.path = self.path.rename(self.path.with_name(self.name))
        self.restore(self.preview()["key"])
        self.assertEqual(server.classroom(self.other)["draft"], "旧草稿")
        with self.path.open("ab") as f:
            f.write(b"altered")
        self.assertRaises(Invalid, self.preview)
