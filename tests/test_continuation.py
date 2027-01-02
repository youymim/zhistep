"""A growing local book may offer another preview, never inherit a network grant."""
from base64 import b64encode
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from classroom import books, providers, server
from classroom.engine import Invalid


class Continuation(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(server, "DB", root / "续学.db"))
        self.enterContext(patch.object(providers, "HTTPSConnection", side_effect=AssertionError("network")))
        self.enterContext(patch.object(providers.DeepSeekProvider, "complete", side_effect=self.plan))
        self.requests = []
        paragraphs = [f"学习材料第 {i:02d} 段。\n\n" for i in range(1, 19)]
        self.enterContext(patch.object(books, "BLOCK", len("".join(paragraphs[:6]))))
        upload = self.book("append", content=b64encode("".join(paragraphs).encode()).decode())
        self.job = self.book("seal", name="合成教材.md", **upload)
        self.sid = self.job["id"]
        self.append()
        self.assertEqual(self.job["count"], 6)

    def book(self, op, **fields):
        return books.handle(books.BookRequest(op=op, **fields))

    def append(self):
        self.job = self.book("batch", target=self.sid, cursor=self.job["cursor"])

    def plan(self, action, messages):
        self.assertEqual(action, "plan")
        data = json.loads(messages[1]["content"])
        self.requests.append([s["id"] for s in data["sources"]])
        unit = dict(priority="C", goal="了解背景", task="阅读", reason="没有必要的练习",
                    requires=[], source_ids=self.requests[-1][:1])
        return providers.Reply(json.dumps(dict(units=[unit])), "stop", (128, 30))

    def send(self, action, **fields):
        return server.act(server.Command(token=uuid4(), action=action, **fields))

    def start(self, first=1, last=6, **fields):
        return self.send("study", target=self.sid, guided=True, choice="deepseek",
                         consent=True, first=first, last=last, **fields)["id"]

    def finish(self, uid):
        self.send("plan", target=uid, revision=0)
        if server.classroom(uid)["followup"] == "extend":
            self.send("extend", target=uid, revision=1)
        self.assertTrue(server.classroom(uid)["finished"])

    def test_preview_is_local_original_scope_stays_frozen_and_next_batch_can_continue(self):
        first = self.start()
        self.append()
        self.assertIsNone(server.home()["continuation"])
        self.assertEqual(server.material(self.sid)["bookmark"]["resume"], first)
        self.finish(first)
        self.assertEqual(self.requests, [[f"P{i}" for i in range(1, 7)]])
        mark = server.home()["continuation"]
        self.assertTrue(mark["appended"])
        self.assertEqual(server.material(self.sid)["bookmark"], mark)
        old = server.classroom(first)
        self.assertFalse(old["guide"]["more"])
        self.assertEqual((old["scope"]["end"], old["guide"]["end"]), (6, 6))
        guide = mark["guide"]
        self.assertEqual((guide["last"], guide["end"], guide["more"]), (6, 12, True))
        fields = dict(first=guide["last"] + 1, last=guide["end"], continueBook=True)
        preview = self.send("previewLesson", target=self.sid, **fields)
        self.assertEqual([s["id"] for s in preview["sources"]], [f"P{i}" for i in range(7, 13)])
        self.assertEqual(len(self.requests), 1)
        self.assertRaises(Invalid, self.send, "study", target=self.sid, guided=True,
                          choice="deepseek", **fields)
        self.append()  # The old preview remains limited to P12, even after P18 arrives.
        second = self.start(**fields)
        self.assertRaises(Invalid, self.start, **fields)
        self.assertEqual(server.material(self.sid)["bookmark"]["resume"], second)
        self.finish(second)
        self.assertEqual(self.requests[-1], [f"P{i}" for i in range(7, 13)])
        self.send("note", target=first, revision=old["revision"], text="课后回看")
        mark = server.home()["continuation"]
        self.assertEqual((mark["guide"]["last"], mark["guide"]["end"]), (12, 18))
        self.finish(self.start(first=13, last=18, continueBook=True))
        self.assertIsNone(server.home()["continuation"])
        self.assertEqual(server.classroom(first)["scope"]["end"], 6)

    def test_range_saved_at_previous_end_is_fixed_even_during_extraction(self):
        uid = self.start()
        self.finish(uid)
        original = books._text_batch

        def save_range(job, stream):
            self.send("range", target=self.sid, first=1, last=6)
            return original(job, stream)

        with patch.object(books, "_text_batch", side_effect=save_range):
            self.append()
        self.assertEqual(self.job["count"], 12)
        self.assertEqual(server.material(self.sid)["last"], 6)
        self.assertIsNone(server.home()["continuation"])
        self.assertRaises(Invalid, self.start, first=7, last=12, continueBook=True)

    def test_first_preview_is_frozen_while_import_keeps_running(self):
        preview = self.send("previewLesson", target=self.sid, first=1, last=6)
        self.assertTrue(preview["bookStart"])
        self.append()
        uid = self.start(bookStart=preview["bookStart"])
        self.finish(uid)
        self.assertEqual(server.classroom(uid)["scope"]["end"], 6)
        self.assertEqual(server.home()["continuation"]["guide"]["end"], 12)

    def test_explicit_subset_source_versions_and_legacy_lesson_do_not_expand(self):
        self.finish(self.start(first=2))
        self.append()
        self.assertIsNone(server.home()["continuation"])
        self.finish(self.start(last=6))
        self.assertIsNone(server.home()["continuation"])
        uid = self.start(last=12)
        self.finish(uid)
        with closing(server.connect()) as db, db:
            original = server.get_run(db, uid)
            legacy = {k: v for k, v in original.items() if k != "bookThrough"}
            db.execute("UPDATE runs SET data=? WHERE id=?", (server.dump(legacy), uid))
        self.append()
        self.assertIsNone(server.home()["continuation"])
        with closing(server.connect()) as db, db:
            route = original | {"route": {"chapter": "test"}}
            db.execute("UPDATE runs SET data=? WHERE id=?", (server.dump(route), uid))
        self.assertFalse(server.material(self.sid)["bookmark"]["appended"])
        with closing(server.connect()) as db, db:
            db.execute("UPDATE runs SET data=? WHERE id=?", (server.dump(original), uid))
            db.execute("UPDATE sources SET version=2 WHERE id=?", (self.sid,))
        self.assertIsNone(server.home()["continuation"])

    def test_stale_or_forged_continuation_cannot_skip_a_page_or_start_after_narrowing(self):
        self.finish(self.start())
        self.append()
        for first, last in [(1, 12), (8, 12), (7, 13)]:
            self.assertRaises(Invalid, self.send, "previewLesson", target=self.sid,
                              first=first, last=last, continueBook=True)
        self.send("range", target=self.sid, first=3, last=8)
        self.assertIsNone(server.home()["continuation"])
        self.assertRaises(Invalid, self.start, first=7, last=12, continueBook=True)
        self.assertEqual(len(self.requests), 1)

    def test_revoke_and_old_note_do_not_override_newer_selection(self):
        old = self.start()
        self.finish(old)
        self.append()
        self.send("revoke", target=old, revision=1)
        self.assertIsNone(server.home()["continuation"])
        self.assertRaises(Invalid, self.start, first=7, last=12, continueBook=True)
        self.send("grant", target=old, revision=2, consent=True)
        self.assertEqual(server.classroom(old)["scope"]["end"], 6)
        new = self.start(first=8, last=12)
        self.send("note", target=old, revision=3, text="回看第一课")
        self.assertEqual(server.material(self.sid)["bookmark"]["resume"], new)
        self.finish(new)
        self.assertIsNone(server.home()["continuation"])

    def test_unresolved_code_and_skipped_chapter_are_not_completed_body(self):
        first = self.start()
        self.finish(first)
        with closing(server.connect()) as db:
            run = server.get_run(db, first)
        self.append()
        source = server.material(self.sid)
        source["spans"][6]["kind"] = "unclosed"
        self.assertIsNone(server.study.appended_guide(run, source))
        source["spans"][6]["kind"] = "paragraph"
        run["guide"]["last"] = 4
        self.assertIsNone(server.study.appended_guide(run, source))
        for span in source["spans"][4:6]:
            span["kind"] = "heading"
        guide = server.study.appended_guide(run, source)
        self.assertEqual((guide["last"], guide["end"]), (4, 12))
