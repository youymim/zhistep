"""Native worker request handling, in an isolated study profile."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from classroom import desktop, server


class DesktopTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        override = patch.object(server, "DB", Path(tmp.name) / "学习记录" / "classroom.sqlite3")
        override.start()
        self.addCleanup(override.stop)

    def request(self, path, cmd=None, status=200):
        uid = str(uuid4())
        reply = desktop.response(json.dumps(dict(id=uid, path=path, cmd=cmd)).encode())
        self.assertEqual(reply["id"], uid)
        self.assertEqual(reply["status"], status, reply)
        return reply["data"]

    def action(self, action, **args):
        return dict(action=action, token=str(uuid4()), **args)

    def test_home_and_draft(self):
        self.assertEqual(self.request("home")["runs"], [])
        uid = self.request("action", self.action("start", choice="python"))["id"]
        self.assertNotIn("solution", json.dumps(self.request("run/" + uid)))
        self.request("action", self.action("draft", text="中文🌱\nhello", target=uid, revision=0))
        self.assertEqual(self.request("run/" + uid)["draft"], "中文🌱\nhello")
        self.request("action", self.action("draft", text="旧稿", target=uid, revision=0), 409)

    def test_source(self):
        text = "## 本地课堂\n\n" + "练" * 50000
        uid = self.request("action", self.action("import", choice="题目.md", text=text))["id"]
        self.assertEqual(self.request("source/" + uid)["original"], text)
        self.request("action", self.action("deleteSource", target=uid))
        self.assertEqual(self.request("home")["sources"], [])

    def test_bad_request(self):
        self.assertEqual(desktop.response(b"not-json")["status"], 400)
        self.request("run/not-an-id", status=400)
        self.request("action", {"unknown": True}, status=400)
        self.request("../secrets", status=400)
        self.request("action", self.action("start", choice="unavailable"), 400)
