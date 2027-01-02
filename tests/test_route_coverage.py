"""Reading, an independent attempt and a frozen judgment have different effects."""
import json
import unittest
from uuid import uuid4

from classroom import server, study, turn
from classroom.materials import split_source
from tests.test_adaptive import DAY, TOMORROW, chapter, decide, lesson


BOOK = "# 第一节\n第一段说明。\n\n同节的延伸阅读。\n\n# 第二节\n换个角度。\n\n# 第三节\n再进一步。"


def unit(ref, priority="B"):
    item = dict(goal="了解" + ref, priority=priority, source_ids=[ref], task="解释关系", requires=[], reason="导入")
    if priority == "B":
        item["explanation"] = "只讲一个关系。"
    return item


class Reading(unittest.TestCase):
    def setUp(self):
        self.source = dict(id="a", version=1, original=BOOK, spans=split_source(BOOK), name="合成读本")
        self.cmd = server.Command(token=uuid4(), action="study", guided=True, choice="deepseek", last=7)
        self.run = study.prepare(self.source, self.cmd)
        self.run.update(id="first", scope=turn.scope(self.run))
        self.a = chapter("a", last=7)
        self.b = chapter("b", requires=["a"])

    def plan(self, ref, priority="B"):
        cmd = self.cmd.model_copy(update={"action": "plan", "choice": ""})
        study.change(self.run, cmd, [], lambda action, data: dict(units=[unit(ref, priority)]))

    def extend(self, ref, priority="B"):
        cmd = self.cmd.model_copy(update={"action": "extend", "choice": ""})
        turn.extend(self.run, self.source, cmd, lambda action, data: dict(units=[unit(ref, priority)]))

    def inspect(self):
        # Force the same round trip as a saved classroom.
        self.run = json.loads(json.dumps(self.run))
        return decide([self.a, self.b], [self.run])

    def test_reading_multiple_sections_covers_unquoted_paragraphs_without_grades(self):
        self.plan("P2")
        self.assertEqual(self.inspect()[0]["kind"], "resume")
        turn.finish_talk(self.run)
        self.extend("P5")
        turn.finish_talk(self.run)
        self.extend("P7")
        turn.finish_talk(self.run)
        job, rows = self.inspect()
        self.assertEqual(rows["a"]["state"], "背景略读")
        self.assertFalse(rows["a"]["done"])
        self.assertEqual((job["chapter"], job["pace"]), ("b", "support"))
        self.assertEqual(self.run["steps"], [])

    def test_jump_while_listening_never_finishes_abandoned_section(self):
        self.plan("P2")
        turn.choose_chapter(self.run, 6)
        self.extend("P7")
        turn.finish_talk(self.run)
        job, rows = self.inspect()
        self.assertEqual((job["chapter"], job["start"]), ("a", 2))
        self.assertEqual(rows["b"]["state"], "等待前置")
        self.assertEqual(self.run["readSections"], [[6, 7]])

    def test_jump_from_a_question_keeps_completed_ranges_but_not_the_skipped_one(self):
        self.plan("P2")
        turn.finish_talk(self.run)
        self.extend("P5", "A")
        self.run["steps"].append(dict(state="open", events=[], draft="未交草稿", mode="", seen=False,
                                      lesson=dict(title="提问", key="q")))
        turn.choose_chapter(self.run, 6)
        self.extend("P7")
        turn.finish_talk(self.run)
        job, rows = self.inspect()
        self.assertEqual((job["chapter"], job["start"]), ("a", 5))
        self.assertEqual(rows["b"]["state"], "等待前置")
        self.assertEqual(self.run["readSections"], [[1, 3], [6, 7]])
        self.assertIn("未交草稿", str(self.run["steps"]))

    def test_all_background_and_repeated_checkpoints_are_idempotent(self):
        self.plan("P2", "C")
        self.extend("P5", "C")
        self.extend("P7", "C")
        turn.record_section(self.run)
        self.assertEqual(self.run["readSections"], [[1, 3], [4, 5], [6, 7]])
        self.assertEqual(self.inspect()[1]["a"]["state"], "背景略读")

    def test_legacy_lecture_is_read_but_a_parked_task_does_not_count(self):
        a = chapter("a", last=2)
        old = lesson(a, last=2)
        old["sources"][0]["kind"] = "heading"
        old.update(steps=[], units=[], parked=[unit("P2")], talks=[
            dict(title="了解P2", sources=old["sources"][1:], text="旧库说明", before=0, events=[])])
        self.assertEqual(decide([a], [old])[1]["a"]["state"], "背景略读")
        old.pop("talks")
        self.assertEqual(decide([a], [old])[0]["start"], 2)


class Deferred(unittest.TestCase):
    def setUp(self):
        self.a = chapter("a", last=3)
        self.b = chapter("b", requires=["a"])
        self.run = lesson(self.a, last=2, state="pending")
        self.run["steps"][0]["deferred"] = True
        second = lesson(self.a, first=2, last=2)
        self.run["steps"].extend(second["steps"])
        self.run["units"].extend(second["units"])

    def test_only_non_disputed_work_can_continue(self):
        job, rows = decide([self.a, self.b], [self.run])
        self.assertIsNotNone(job)
        self.assertEqual((job["kind"], job["start"]), ("study", 3))
        self.assertIn("待复核", rows["a"]["evidence"])
        self.assertFalse(rows["a"]["done"])
        self.assertEqual(rows["b"]["state"], "等待前置")
        self.a["last"] = 2
        job, rows = decide([self.a, self.b], [self.run])
        self.assertIsNone(job)
        self.assertEqual(rows["a"]["state"], "待复核")
        self.assertEqual(rows["b"]["state"], "等待前置")

    def test_deferred_judgment_does_not_suppress_another_units_scheduled_review(self):
        key = study.unit_id(self.run, 1)
        job, _ = decide([self.a, self.b], [self.run], TOMORROW, [dict(id=key, due=DAY)])
        self.assertIsNotNone(job)
        self.assertEqual((job["kind"], job["unit"]), ("review", 1))
        self.run["steps"][0].pop("deferred")
        self.assertIsNone(decide([self.a, self.b], [self.run])[0])
