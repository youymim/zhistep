"""Follow the same synthetic answers through the classroom, planner and roadmap."""
from contextlib import closing
from datetime import date
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from classroom import adaptive, planner, providers, server, study
from classroom.engine import Invalid
from tests.test_teaching import BOOK, COPY, CORRECT, DRAFT, SHOP, Teacher


class EvidenceEdges(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(server, "DB", folder / "test.db"))
        self.enterContext(patch.dict(os.environ, AI_PROVIDER="offline", DEEPSEEK_API_KEY=""))
        self.enterContext(patch.object(providers, "HTTPSConnection", side_effect=AssertionError("network")))
        self.teacher = Teacher()
        self.enterContext(patch.object(providers.DeepSeekProvider, "request", side_effect=self.teacher.request))
        self.today = date.today().isoformat()
        self.source = self.send("import", text=BOOK)

    def send(self, action, **fields):
        return server.act(server.Command(action=action, token=uuid4(), **fields))["id"]

    def start(self, end=2):
        self.uid = self.send("study", target=self.source, guided=True, choice="deepseek", consent=True, last=end)
        self.move("plan")
        self.move("beginGuided")

    def view(self):
        return server.classroom(self.uid)

    def move(self, action, text="", **fields):
        return self.send(action, target=self.uid, revision=self.view()["revision"], text=text, **fields)

    def answer(self, text):
        self.move("speak", text)
        self.move("assess")

    def run_data(self):
        with closing(server.connect()) as db:
            return server.get_run(db, self.uid)

    def point(self, index=0):
        key = study.unit_id(self.run_data(), index)
        return next(p for p in server.planner_view()["points"] if p["id"] == key)

    def set_due(self, index, day):
        self.send("pointRule", choice=self.point(index)["id"], revision=server.planner_view()["revision"],
                  text=json.dumps(dict(due=day)))

    def transfer(self):
        self.start()
        self.answer(COPY)
        self.answer(CORRECT)
        self.move("advance")
        self.answer("有一个 8")
        self.move("finish")

    def test_same_day_independent_transfer_updates_plan_and_weekly_practice(self):
        self.transfer()
        self.assertEqual(self.view()["learning"]["verified"][0]["step"], 2)
        p = self.point()
        self.assertEqual((p["label"], p["unit"], p["nextReview"]), ("本次独立完成", 1, ""))
        recap = server.planner_view()["recap"]
        self.assertEqual(recap["practice"][0]["text"], "有一个 8")
        self.assertEqual(recap["errors"][0]["text"], COPY)  # The original mistake remains inspectable.

    def test_same_day_transfer_roadmap_recomputes_after_freeze_and_retain(self):
        self.transfer()
        chapter = dict(id="first", title="列表", sourceId=self.source, first=1, last=2,
                       version=1, priority="A", reason="追踪对象变化")

        def state():
            return adaptive.arrange([chapter], [self.run_data()], self.today, [])["rows"][0]["state"]

        self.assertEqual(state(), "已独立完成")
        self.move("challenge", "请核对这道变式", first=1)
        self.assertEqual(state(), "待复核")
        self.move("resolveReview", first=1, choice="retain")
        self.move("finish")
        self.assertEqual(state(), "已独立完成")

    def test_manual_resolution_of_an_earlier_question_preserves_later_review(self):
        self.start(end=4)
        self.answer(CORRECT)
        self.move("extend")
        self.move("advance")
        self.answer("[4]")
        self.move("finish")
        due = planner.after(self.today, 5)
        self.set_due(1, due)
        self.move("challenge", "核对第一题", first=0)
        self.move("resolveReview", first=0, choice="retain")
        self.assertEqual(self.point(1)["nextReview"], due)

    def test_deferred_dispute_freezes_manual_review_date_until_resolved(self):
        self.start()
        self.answer(COPY)
        self.set_due(0, self.today)
        self.move("challenge", "请核对原题", first=0)
        self.move("defer")
        self.move("finish")
        p = self.point()
        self.assertEqual(p["nextReview"], "")
        self.assertFalse(p["weak"] or p["done"])
        self.assertFalse(any(t["point"] == p["id"] for d in server.planner_view()["days"] for t in d["tasks"]))
        self.move("resolveReview", first=0, choice="retain")
        self.assertEqual(self.point()["nextReview"], self.today)

    def test_answer_and_dispute_survive_revocation_without_sending_anything(self):
        self.start()
        self.move("speak", "换个例子")
        self.move("speak", CORRECT)
        self.teacher.misgrade = True
        for action in ("assess", "verify"):
            count = len(self.teacher.calls)
            self.move("pause")
            self.move("revoke")
            self.move("resume")
            self.assertRaises(Invalid, self.move, action, consent=True)
            self.assertEqual(len(self.teacher.calls), count)
            self.assertEqual(self.view()["followup"], action)
            self.move("grant", consent=True)
            self.move(action)
            if action == "assess":
                self.teacher.misgrade = False
                self.move("draft", DRAFT)
                self.move("challenge", "我觉得你判错了", first=0)
        blind, review, confirm = self.teacher.calls[-3:]
        self.assertEqual(blind, confirm)
        self.assertEqual(set(blind[1]), {"sources", "item", "answer"})
        self.assertNotIn(SHOP, str(blind))
        self.assertNotIn(review[1]["objection"], str(blind))
        self.assertEqual(blind[1]["answer"], CORRECT)
        self.assertEqual(self.point()["label"], "受助完成")
        self.assertFalse(self.view()["learning"]["verified"])
        self.assertFalse(server.planner_view()["recap"]["errors"])
        events = self.view()["evidence"][0]["events"]
        original = next(e for e in events if e["kind"] == "原答")
        self.assertTrue(original["assisted"])
        self.assertEqual(original["verdict"], "incorrect")
        self.assertEqual(events[-1]["attempt"], original["id"])

    def test_failed_confirmation_retries_without_half_applying_a_correction(self):
        self.start()
        self.teacher.misgrade = True
        self.answer(CORRECT)
        self.teacher.misgrade = False
        self.move("challenge", "我觉得你判错了", first=0)
        frozen = self.view()["evidence"]
        respond = self.teacher.respond

        def interrupt(action, data):
            result = respond(action, data)
            if action == "review":
                self.teacher.fail_grade = True
            return result

        with patch.object(self.teacher, "respond", side_effect=interrupt):
            self.assertRaises(Invalid, self.move, "verify")
        self.assertEqual(self.view()["followup"], "verify")
        self.assertEqual(self.view()["evidence"], frozen)
        self.assertFalse(self.view()["learning"]["verified"])
        self.assertFalse(server.planner_view()["recap"]["practice"])
        self.teacher.fail_grade = False
        self.move("verify")
        events = self.view()["evidence"][0]["events"]
        self.assertEqual(sum(e["kind"] == "更正判定" for e in events), 1)
        self.assertEqual(events[0]["verdict"], "incorrect")
        self.assertEqual(self.point()["label"], "本次独立完成")

    def test_conversational_solution_records_the_same_review_date_as_the_button(self):
        self.start()
        self.move("speak", "请给我答案")
        self.assertEqual(self.point()["when"], self.today)
        self.assertEqual(self.point()["nextReview"], planner.after(self.today, 1))

    def test_conversational_pause_starts_the_same_local_timer_as_the_button(self):
        self.start()
        self.move("speak", "暂停")
        self.assertIn("pausedAt", self.run_data())
        self.move("resume")
        self.assertNotIn("pausedAt", self.run_data())
