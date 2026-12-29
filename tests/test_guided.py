"""Guided lessons use a small source window, explicit consent and frozen priorities."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from classroom import server
from classroom.engine import Invalid
from classroom.providers import DeepSeekProvider, FakeProvider, Reply

MATERIAL = """# 变量更新
stock = 24
stock -= 7
print(stock)

items = 18
items += 5
print(items)

命名沿革

# 下一章
未授权的下一章内容"""


class Guided(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(server, "DB", Path(tmp) / "study.db"))
        self.enterContext(patch("classroom.providers.HTTPSConnection", side_effect=AssertionError("network")))
        self.sid = self.send("import", text=MATERIAL)["id"]
        self.run = self.send("study", target=self.sid, first=1, last=6, guided=True,
                             choice="deepseek", budget=10)["id"]
        self.units = [
            dict(goal=g, task="预测输出", priority=p, reason=r, requires=[], source_ids=[s])
            for g, p, r, s in [("库存扣减", "S", "排查库存错误的前提", "P2"),
                               ("认识更新", "B", "只需辨认用途", "P3"),
                               ("命名沿革", "C", "不影响实际操作", "P4")]
        ]
        self.calls = []
        self.enterContext(patch.object(DeepSeekProvider, "complete", side_effect=self.respond))

    def send(self, action, **kw):
        return server.act(server.Command(token=uuid4(), action=action, **kw))

    def move(self, action, consent=True, **kw):
        return self.send(action, target=self.run, revision=self.view()["revision"], consent=consent, **kw)

    def view(self):
        return server.classroom(self.run)

    def respond(self, action, prompt):
        self.calls.append((action, json.loads(prompt[1]["content"])))
        if action == "plan":
            return Reply(json.dumps(dict(units=self.units)), "stop", (128, 30))
        return FakeProvider().complete(action, prompt)

    def test_window_and_bounded_consent(self):
        preview = self.send("previewLesson", target=self.sid, first=1, last=6)
        self.assertEqual(preview["guide"], dict(first=1, last=4, end=6, more=True))
        self.assertNotIn("下一章", json.dumps(preview, ensure_ascii=False))
        self.assertEqual(self.view()["sources"], preview["sources"])
        self.assertRaises(Invalid, self.send, "previewLesson", target=self.sid, first=5, last=5)
        self.assertRaises(Invalid, self.move, "plan", consent=False)
        self.assertFalse(self.calls)
        self.move("plan")
        self.assertIn("求职", self.calls[0][1]["objective"])
        self.assertRaises(Invalid, self.move, "beginGuided", consent=False)
        self.move("pause", consent=False)
        self.move("resume", consent=False)
        self.assertEqual(len(self.calls), 1)
        self.move("beginGuided")
        self.assertEqual(self.view()["total"], 2)
        self.assertEqual([s["id"] for s in self.view()["sources"]], ["P2"])
        self.assertNotIn("private", self.view())
        self.assertRaises(Invalid, self.move, "beginGuided")
        self.assertEqual(len(self.calls), 2)

    def test_teaching_depth_review_and_next_section(self):
        self.move("plan")
        self.move("beginGuided")
        self.move("submit", text="输出为17")
        self.move("next")
        self.assertIn("独立完成", self.calls[-1][1]["gap"])
        self.assertNotIn("输出为17", json.dumps(self.calls[-1], ensure_ascii=False))
        self.assertEqual(self.calls[-1][1]["unit"]["priority"], "B")
        self.move("submit", text="23")
        self.move("next", consent=False)
        self.assertEqual(len(self.view()["evidence"]), 2)
        points = {p["title"]:p for p in server.planner_view()["points"] if p.get("source") == self.sid}
        self.assertTrue(points["库存扣减"]["nextReview"])
        self.assertFalse(points["认识更新"]["nextReview"])
        self.assertEqual(points["命名沿革"]["level"], "C")
        self.assertFalse(any(t["point"] == points["命名沿革"]["id"] for t in server.home()["today"]["tasks"]))
        self.assertEqual(server.home()["continuation"]["guide"]["last"], 4)
        self.assertNotIn("下一章", json.dumps(self.calls, ensure_ascii=False))
        self.send("deleteSource", target=self.sid)
        self.assertIsNone(server.home()["continuation"])

    def test_all_background_no_exercise_or_fake_evidence(self):
        self.units = self.units[-1:]
        self.move("plan")
        self.assertTrue(self.view()["finished"])
        self.assertFalse(self.view()["evidence"])
        self.assertEqual(self.view()["outline"][0]["priority"], "C")
        self.assertRaises(Invalid, self.move, "beginGuided")
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(server.home()["continuation"])

    def test_missing_priority_reason_and_duplicate_targets_cannot_advance(self):
        original = self.units
        for invalid in (original[0] | {"priority": "rare"}, original[0] | {"reason": "  "}, original[1]):
            self.units = [invalid, original[1]]
            with self.assertRaisesRegex(Invalid, "两次"):
                self.move("plan")
            self.assertEqual(self.view()["units"], [])
        self.assertEqual(len(self.calls), 6)

    def test_wrong_answer_changes_pacing_and_background_survives_reordering(self):
        self.move("plan")
        self.move("teach", order=[1, 0], goals=["新增数量", "扣除数量"])
        self.move("submit", text="19")
        self.move("retry", consent=False)
        self.move("submit", text="23")
        self.move("next")
        self.assertIn("更小的例子", self.calls[-1][1]["gap"])
        self.assertEqual(self.view()["outline"][-1]["priority"], "C")
        self.assertEqual(self.view()["outline"][0]["goal"], "新增数量")

    def test_tagging_an_old_mistake_does_not_rewind_the_bookmark(self):
        self.units = self.units[:1]
        self.move("plan")
        self.move("beginGuided")
        self.move("submit", text="18")
        attempt = self.view()["evidence"][0]["events"][-1]["id"]
        self.move("skip", consent=False)
        self.move("next", consent=False)
        old = self.run
        self.run = self.send("study", target=self.sid, first=5, last=6, guided=True,
                             choice="deepseek", budget=10)["id"]
        self.assertEqual(server.material(self.sid)["bookmark"]["resume"], self.run)
        self.units = [self.units[0] | {"source_ids": ["P6"], "priority": "C"}]
        self.move("plan")
        self.send("annotate", target=old, revision=server.classroom(old)["revision"],
                  choice=attempt, text="读题疏忽")
        self.assertEqual(server.material(self.sid)["bookmark"]["guide"]["last"], 6)
        self.assertIsNone(server.home()["continuation"])

    def test_direct_question_does_not_inherit_unrelated_priority(self):
        self.units = self.units[:1]
        self.run = self.send("study", target=self.sid, first=2, last=2, guided=True,
                             choice="deepseek", budget=10)["id"]
        self.move("plan")
        self.move("teach", text="给出最终结果")
        self.assertNotIn("emphasis", self.view())
        self.assertEqual(self.view()["outline"][0]["goal"], "库存扣减")
