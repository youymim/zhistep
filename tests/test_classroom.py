"""Deterministic domain and storage tests. Every test uses synthetic data."""

import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from classroom import server
from classroom.engine import (
    Invalid,
    attempts,
    evidence,
    helped,
    start,
    status,
    submit,
    transition,
)
from classroom.lessons import CASES, CPP, snapshot
from classroom.materials import split_source


class Classroom(unittest.TestCase):
    def setUp(self):
        self.run_data = start("python", [])
        self.step = self.run_data["steps"][0]

    def do(self, action, text="", choice=""):
        transition(self.run_data, action, text, choice)

    def test_all_offline_presets_use_verified_quotes(self):
        for key, cases in CASES.items():
            for case in cases:
                with self.subTest(key=key, answer=case["answer"]):
                    step = {"lesson": snapshot(key), "events": []}
                    submit(step, case["answer"], "")
                    entry = attempts(step)[0]
                    self.assertEqual(entry["verdict"], case["grade"]["verdict"])
                    for check in entry["checks"]:
                        self.assertIn(check["quote"], entry["text"])

    def test_help_and_neutral(self):
        self.do("draft", "[1,2]")
        self.do("format")
        self.assertFalse(helped(self.step))
        self.do("hint")
        self.do("hint")
        self.assertRaises(Invalid, self.do, "hint")
        self.assertEqual(self.step["draft"], "[1,2]")
        self.do("submit", CASES["append"][0]["answer"])
        self.assertEqual(status(self.step), "受助完成")

    def test_dont_know(self):
        self.do("submit", "没听懂")
        self.do("example")
        self.assertTrue(helped(self.step))
        self.assertEqual(attempts(self.step), [])

    def test_independent_repeat(self):
        self.do("submit", "[1,2]，a和b指向同一个列表，append原地修改了它")
        self.assertEqual(status(self.step), "本次独立完成")
        again = start("python", [self.run_data])
        transition(again, "submit", CASES["append"][0]["answer"])
        self.assertEqual(status(again["steps"][0]), "重复练习完成")

    def test_simulation_is_not_evidence(self):
        self.do("submit", choice="完整回答")
        self.assertEqual(status(self.step), "模拟通过")
        self.assertRaises(Invalid, self.do, "submit", choice="完整回答")

    def test_correction_keeps_original(self):
        self.do("submit", " [1,2] ")
        self.do("retry")
        self.do("submit", CASES["append"][0]["answer"])
        self.assertEqual(status(self.step), "订正完成")
        original, correction = attempts(self.step)
        self.assertEqual(original["text"], " [1,2] ")
        self.assertEqual(correction["kind"], "补充作答")

    def test_help_after_two_misses(self):
        self.do("submit", choice="误以为复制")
        self.do("retry")
        self.do("submit", choice="只答结果")
        self.assertEqual(self.step["state"], "feedback")
        self.assertFalse(any(e["kind"] == "教师例解" for e in self.step["events"]))
        self.do("retry")
        self.do("submit", choice="完整回答")
        self.assertEqual(len(attempts(self.step)), 3)

    def test_solution_and_skip(self):
        self.do("submit", "[1,2]")
        self.do("solution")
        self.assertFalse(attempts(self.step)[0]["assisted"])
        self.assertRaises(Invalid, self.do, "retry")
        self.do("next")
        self.do("skip")
        self.assertTrue(all(r["review"] for r in evidence(self.run_data)))
        self.assertFalse(attempts(self.run_data["steps"][-1]))

    def test_dispute_freeze_and_void(self):
        run = start("cpp", [])
        step = run["steps"][0]
        transition(run, "submit", CPP["answer"])
        transition(run, "appeal", CPP["objection"])
        transition(run, "clarify", "我补充一下")
        for action in ["next", "solution", "submit", "skip", "retry"]:
            self.assertRaises(Invalid, transition, run, action)
        transition(run, "pause")
        transition(run, "resume")
        self.assertIn("冻结", status(step))
        transition(run, "retain")
        self.assertEqual(status(step), "待复查")
        transition(run, "appeal")
        transition(run, "void")
        self.assertIn("撤销", status(step))
        self.assertEqual(len(attempts(step)), 1)
        self.assertEqual(attempts(step)[0]["checks"], CPP["prior_grade"]["checks"])

    def test_delayed_transfer_needs_prior_day_and_valid_attempt(self):
        for key in ["append", "bind", "repair"]:
            if key != "append":
                self.do("next")
            self.do("submit", CASES[key][0]["answer"])
        past = [self.run_data]
        review = start("review", past)
        transition(review, "submit", CASES["review"][0]["answer"])
        self.assertNotIn("延后复测通过", evidence(review, past)[0]["tags"])
        attempts(self.run_data["steps"][-1])[0]["day"] = (date.today() - timedelta(days=1)).isoformat()
        self.assertIn("延后复测通过", evidence(review, past)[0]["tags"])
        self.do("appeal")
        self.assertNotIn("延后复测通过", evidence(review, past)[0]["tags"])


class Storage(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        patcher = patch.object(server, "DB", Path(directory.name) / "isolated.sqlite3")
        patcher.start()
        self.addCleanup(patcher.stop)

    def command(self, action, **params):
        return server.Command(action=action, token=uuid4(), **params)

    def test_duplicate_stale_failure_delete(self):
        cmd = self.command("start", choice="python")
        target = server.act(cmd)["id"]
        self.assertEqual(server.act(cmd)["id"], target)
        self.assertEqual(len(server.home()["runs"]), 1)
        server.act(self.command("draft", target=target, revision=0, text="原稿"))
        self.assertRaises(
            Invalid, server.act, self.command("submit", target=target, revision=1, text="其他")
        )
        self.assertEqual(server.classroom(target)["draft"], "原稿")
        submit_cmd = self.command("submit", target=target, revision=1, text="[1,2]")
        server.act(submit_cmd)
        server.act(submit_cmd)
        self.assertEqual(len(server.classroom(target)["evidence"][0]["events"]), 1)
        stale = server.act(self.command("skip", target=target, revision=1))
        self.assertEqual(stale.status_code, 409)
        server.act(self.command("delete", target=target, revision=2))
        self.assertRaises(Invalid, server.classroom, target)
        with server.connect() as db:
            self.assertFalse(db.execute("SELECT * FROM requests").fetchall())
        db.close()

    def test_public_projection(self):
        for key in ["python", "cpp", "review"]:
            uid = server.act(self.command("start", choice=key))["id"]
            body = json.dumps(server.classroom(uid), ensure_ascii=False)
            for private in [
                '"private"',
                '"cases"',
                '"criteria"',
                '"solution"',
                '"checks"',
                '"trap"',
                CPP["answer"],
            ]:
                self.assertNotIn(private, body)

    def test_source_ranges_versions_and_deletion(self):
        original = "# 标题\r\n正文🌟\r\n\r\n~~~~py\r\n# 保留\r\n\r\n~~~\r\n~~~~\r\n末段"
        for version in (1, 2):
            uid = server.act(self.command("import", text=original, choice="笔记"))["id"]
            data = server.material(uid)
            self.assertEqual(data["version"], version)
            self.assertEqual(data["original"], original)
            self.assertEqual(
                [s["kind"] for s in data["spans"]], ["heading", "paragraph", "code", "paragraph"]
            )
            code = data["spans"][2]
            self.assertEqual(
                original[code["start"] : code["end"]], "~~~~py\r\n# 保留\r\n\r\n~~~\r\n~~~~\r\n"
            )
        self.assertRaises(Invalid, server.act, self.command("range", target=uid, first=4, last=1))
        server.act(self.command("range", target=uid, first=2, last=3))
        self.assertEqual(server.material(uid)["first"], 2)
        server.act(self.command("deleteSource", target=uid))
        self.assertRaises(Invalid, server.material, uid)
        self.assertEqual(len(server.home()["sources"]), 1)
        self.assertEqual(split_source("```\nx\n\n# t")[0]["kind"], "unclosed")
