"""Synthetic turn routing with real prompt, schema and transaction boundaries."""
from contextlib import closing
import json
import unittest
from unittest.mock import patch

from jsonschema import ValidationError

from classroom import server, turn
from classroom.engine import Invalid
from contracts import example_shape, schema, validate
from tests import test_teaching as lesson


QUESTION = "刚才你说的第二个人是哪个名字？"
MIXED = lesson.CORRECT + "。" + QUESTION
REPLY = "第二个人拿的是标着 b 的链接。"


class DialogueEdges(unittest.TestCase):
    setUp = lesson.Teaching.setUp
    start = lesson.Teaching.start
    action = lesson.Teaching.action
    move = lesson.Teaching.move
    say = lesson.Teaching.say
    answer = lesson.Teaching.answer
    view = lesson.Teaching.view

    def response(self, **fields):
        def reply(action, data):
            self.assertEqual(action, "turn")
            return dict(source_ids=[data["sources"][0]["id"]], **fields)
        return patch.object(self.teacher, "respond", side_effect=reply)

    def test_plan_schema_hides_lecture_when_not_allowed(self):
        for allow in (False, None, True):
            data = dict(sources=[dict(id="P15")])
            if allow is not None:
                data["allow_explanation"] = allow
            spec = schema("plan")
            example = example_shape("plan", data, spec)
            self.assertEqual("explanation" in spec["properties"]["units"]["items"]["properties"], allow is True)
            if not allow:
                self.assertNotIn("explanation", example["units"][0])

    def test_contextual_question_is_not_lost_or_sent_to_blind_grader(self):
        self.say("换个例子")
        with self.response(action="mixed", question=QUESTION, reply=REPLY):
            self.say(MIXED)
        self.assertIn(lesson.SHOP, str(self.teacher.calls[-1][1]["recent"]))
        self.assertEqual(self.view()["pendingAnswer"], MIXED)
        self.assertNotIn(REPLY, str(self.view()))
        self.teacher.fail_grade = True
        self.assertRaises(Invalid, self.move, "assess")
        self.assertEqual(self.view()["pendingAnswer"], MIXED)
        self.assertNotIn(REPLY, str(self.view()))
        self.teacher.fail_grade = False
        self.move("assess")
        action, data = self.teacher.calls[-1]
        self.assertEqual((action, data["answer"]), ("grade", MIXED))
        self.assertNotIn(REPLY, str(data))
        self.assertNotIn(lesson.SHOP, str(data))
        events = self.view()["evidence"][0]["events"]
        self.assertEqual([e["text"] for e in events if "verdict" in e], [MIXED])
        self.assertEqual([e["text"] for e in events if e.get("action") == "mixed"], [REPLY])
        self.assertEqual(events[-1]["source_ids"], ["P2"])

    def test_withdrawing_pending_mixed_turn_drops_unseen_reply(self):
        with self.response(action="mixed", question=QUESTION, reply=REPLY):
            self.say(MIXED)
        self.move("discardAnswer")
        self.assertEqual(self.view()["draft"], MIXED)
        self.answer(lesson.CORRECT)
        self.assertNotIn(REPLY, str(self.view()))
        self.assertIn("本次独立完成", self.view()["evidence"][0]["tags"])

    def test_mixed_requires_both_a_real_question_quote_and_an_attempt(self):
        data = dict(student=MIXED, sources=[dict(id="P2")])
        result = dict(action="mixed", source_ids=["P2"], reply=REPLY, question=QUESTION)
        self.assertEqual(validate("turn", data, json.dumps(result)), result)
        for changes in (dict(question="假问题"), dict(question=MIXED), dict(question=" "), dict(reply=""),
                        dict(action="explain"), dict(action="answer", reply="")):
            with self.subTest(changes=changes), self.assertRaises((ValidationError, ValueError)):
                validate("turn", data, json.dumps(result | changes))
        self.move("draft", lesson.DRAFT)
        self.move("aside")
        with self.response(action="mixed", reply=REPLY, question=QUESTION):
            self.assertRaises(Invalid, self.say, MIXED)
        self.assertFalse(self.view()["pendingAnswer"])
        self.assertEqual(self.view()["draft"], lesson.DRAFT)

    def test_preference_only_does_not_count_as_a_hint(self):
        with self.response(action="preference", preference=lesson.PREFERENCE, reply=""):
            self.say(lesson.PREFERENCE)
        self.assertEqual(self.view()["preference"], lesson.PREFERENCE)
        self.assertFalse(self.view()["assisted"])
        self.answer(lesson.CORRECT)
        self.assertIn("本次独立完成", self.view()["evidence"][0]["tags"])
        self.assertEqual(self.teacher.calls[-2][1]["preference"], lesson.PREFERENCE)

    def test_legacy_acknowledgement_is_neutral_but_a_real_example_counts(self):
        self.say(lesson.PREFERENCE)
        self.assertFalse(self.view()["assisted"])
        with self.response(action="explain", preference=lesson.PREFERENCE, reply=lesson.SHOP):
            self.say(lesson.PREFERENCE + "，现在就换个例子。")
        self.assertTrue(self.view()["assisted"])
        self.assertIn(lesson.SHOP, str(self.view()["evidence"]))

    def test_missing_or_forged_preference_cannot_change_class(self):
        for preference in ("以后用中文", "请讲慢一点"):
            with self.response(action="preference", preference=preference, reply=""):
                self.assertRaises(Invalid, self.say, "请讲慢一点")
        self.assertEqual(self.view()["preference"], "")

    def test_follow_up_dispute_targets_frozen_work_even_after_newer_answer(self):
        self.answer(lesson.CORRECT)
        self.move("extend")
        self.move("advance")
        self.answer(lesson.COPY)
        self.move("challenge", "我觉得你判错了", first=0)
        self.move("verify")
        self.assertTrue(self.view()["canDefer"])
        self.say("我觉得你判错了")
        self.assertEqual(self.view()["reviewIndex"], 0)
        self.assertEqual(self.view()["state"], "feedback")
        self.assertEqual(self.view()["evidence"][0]["events"][-1]["kind"], "异议说明")
        self.assertNotIn("已冻结", str(self.view()["evidence"][1]))

    def test_prior_objection_draft_never_replaces_main_or_aside_draft(self):
        self.answer(lesson.CORRECT)
        self.move("extend")
        self.move("advance")
        self.move("draft", lesson.DRAFT)
        self.move("aside")
        self.move("asideDraft", "重新绑定时要画几条线？")
        self.move("challenge", "我觉得你判错了", first=0)
        self.move("verify")
        view = self.view()
        self.assertEqual(view["reviewingStep"], 1)
        self.assertEqual(view["asideDraft"], "")
        self.move("asideDraft", "我原来就写的是首项")
        self.move("pause")
        self.move("resume")
        self.assertEqual(self.view()["asideDraft"], "我原来就写的是首项")
        self.move("defer")
        self.assertIsNone(self.view()["reviewingStep"])
        self.assertEqual(self.view()["asideDraft"], "重新绑定时要画几条线？")
        self.move("resumeTask")
        self.assertEqual(self.view()["draft"], lesson.DRAFT)
        self.answer("[4]")
        self.assertNotIn("我原来就写的是首项", str(self.teacher.calls))

    def test_reply_about_older_grade_uses_its_original_source_and_waits(self):
        self.answer(lesson.CORRECT)
        self.move("extend")
        self.move("advance")
        self.answer("[4]")
        self.move("finish")
        self.move("challenge", "我觉得你判错了", first=0)
        self.move("verify")
        self.assertEqual(self.view()["followup"], "")
        self.assertTrue(self.view()["aside"])
        self.move("asideDraft", "我觉得你判错了")
        self.say("我觉得你判错了")
        self.assertEqual([s["id"] for s in self.teacher.calls[-1][1]["sources"]], ["P2"])
        self.assertEqual(self.view()["reviewIndex"], 0)
        self.move("defer")
        self.assertEqual(self.view()["followup"], "finish")

    def test_review_reference_must_point_to_an_actual_previous_attempt(self):
        self.answer(lesson.CORRECT)
        self.move("extend")
        self.move("advance")
        self.answer(lesson.COPY)
        for n in (0, 3):
            with self.response(action="dispute", reply="先核对。", review_step=n):
                self.assertRaises(Invalid, self.say, "第一个练习判错了")
        with self.response(action="dispute", reply="先核对。", review_step=1):
            self.say("第一个练习判错了")
        self.assertEqual(self.view()["reviewIndex"], 0)
        self.assertEqual([r["step"] for r in self.teacher.calls[-1][1]["reviewable"]], [1, 2])
        self.assertEqual(self.view()["state"], "feedback")
        before = len(self.teacher.calls)
        self.assertRaises(Invalid, self.say, "换个例子")
        self.assertEqual(len(self.teacher.calls), before)
        self.say("今天到这里")
        self.assertTrue(self.view()["paused"])
        self.move("resume")
        self.assertEqual(self.view()["followup"], "verify")

    def test_short_answer_cannot_leak_in_dialogue(self):
        with closing(server.connect()) as db, db:
            run = server.get_run(db, self.uid)
            run["steps"][0]["lesson"]["item"]["private"]["solution"] = "42"
            db.execute("UPDATE runs SET data=? WHERE id=?", (server.dump(run), self.uid))
        for leaked in ("42", "４２。", "所以是 42"):
            with self.response(action="explain", reply=leaked):
                self.assertRaises(Invalid, self.say, "再讲一遍题意")
        with self.response(action="clarify", reply="你是指题面给定的 42 个位置吗？"):
            self.say("再讲一遍题意")
        self.assertEqual(len(self.view()["evidence"][0]["events"]), 2)

    def test_lecture_analogy_is_still_available_after_multiple_followups(self):
        sid = self.action("import", text=lesson.BOOK)["id"]
        self.uid = self.action("study", choice="deepseek", target=sid, guided=True, consent=True, last=4)["id"]
        unit = dict(goal="共用列表", requires=[], source_ids=["P2"], priority="B", reason="先听讲",
                    task="观察名字与对象", explanation="一个列表可以有两个名字。")
        with patch.object(self.teacher, "respond", return_value=dict(units=[unit])):
            self.move("plan")
        self.say("换个例子")
        for _ in range(5):
            self.say("是那个吗")
        self.move("readDraft", lesson.DRAFT)
        with closing(server.connect()) as db:
            context = turn.teaching_context(server.get_run(db, self.uid))
        self.assertNotIn(lesson.SHOP, str(context["recent"]))
        self.assertIn(lesson.SHOP, str(context["summary"]))
        self.assertNotIn(lesson.DRAFT, str(context))
        self.assertFalse(self.view()["evidence"])
