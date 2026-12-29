"""Local-only roadmap decisions over synthetic classroom histories."""
from copy import deepcopy
import json
import unittest

from classroom import adaptive, study

DAY = "2026-12-29"
TOMORROW = "2026-12-30"


def chapter(key, level="A", requires=(), **fields):
    return dict(dict(id=key, title="章" + key, sourceId=key, first=1, last=1,
                     version=1, course="课程" + key, priority=level, reason="目标所需",
                     task="自己举例", requires=list(requires)), **fields)


def lesson(ch, uid="old", *, first=1, last=1, state="passed", verdict="correct",
           helped=False, seen=False, finished=True, simulated=False, review=False):
    refs = [dict(id=f"P{n}", number=n, kind="paragraph", version=1, text="不应外发的原文")
            for n in range(first, last + 1)]
    unit = dict(goal=f"目标{first}", priority=ch["priority"], source_ids=[refs[0]["id"]],
                task="判断结果", requires=[], reason="后续需要")
    events = [] if not verdict else [dict(kind="原答", text="不应外发的原答", day=DAY,
                                          simulated=simulated, assisted=helped, verdict=verdict)]
    step = dict(events=events, seen=seen, state=state, settled=DAY, mode="review" if review else "")
    return dict(id=uid, course="material", sourceId=ch["sourceId"], sources=refs,
                provider="offline" if simulated else "deepseek", finished=finished,
                units=[unit], steps=[step], route={"chapter": ch["id"]},
                guide=dict(first=first, last=last, more=last < ch["last"], end=ch["last"]))


def decide(chapters, runs=(), today=DAY, points=()):
    before = deepcopy((chapters, runs, points))
    result = adaptive.arrange(chapters, runs, today, points)
    assert (chapters, runs, points) == before
    assert "不应外发" not in json.dumps(result, ensure_ascii=False)
    return result["next"], {r["id"]: r for r in result["rows"]}


class RoadmapTests(unittest.TestCase):
    def test_inherit_priority_across_courses_without_displacing_earlier_core(self):
        courses = [chapter("a", "B"), chapter("b", "B", ["a"]),
                   chapter("c", "B"), chapter("d", "A", ["c"]),
                   chapter("e", "S", ["d"]), chapter("f", "S"), chapter("g", "C")]
        job, rows = decide(courses)
        self.assertEqual((job["chapter"], job["kind"], job["pace"]), ("c", "study", "normal"))
        # c is urgent because e depends on it, but still gets only a brief B-level lesson.
        self.assertEqual((rows["c"]["priority"], rows["c"]["effectivePriority"]), ("B", "B"))
        self.assertEqual(rows["a"]["effectivePriority"], "B")
        self.assertEqual(rows["g"]["state"], "暂时跳过")
        self.assertEqual(rows["e"]["state"], "等待前置")
        self.assertEqual(decide([courses[5], *courses[:5]])[0]["chapter"], "f")
        self.assertIsNone(decide([courses[-1]])[0])

    def test_broken_prerequisite_does_not_block_other_courses(self):
        courses = [chapter("a", requires=["b"]), chapter("b", requires=["a"]),
                   chapter("c", requires=["x"]), chapter("d", issue="缺少插图"), chapter("e")]
        job, rows = decide(courses)
        self.assertEqual(job["chapter"], "e")
        self.assertEqual(rows["a"]["state"], "前置待核对")
        self.assertEqual(rows["c"]["state"], "前置待核对")
        self.assertEqual(rows["d"]["state"], "资料待补")

    def test_finish_chapter_in_order_before_unlocking_advanced_course(self):
        a, b = chapter("队列", "A", last=10), chapter("图", "S", ["队列"])
        one = lesson(a, last=6)
        job, rows = decide([a,b], [one])
        self.assertEqual((job["kind"], job["start"], job["pace"]), ("study", 7, "advance"))
        self.assertEqual(rows["图"]["state"], "等待前置")
        self.assertFalse(rows["队列"]["done"])
        two = lesson(a, "new", first=7, last=10)
        job, rows = decide([a,b], [two,one])
        self.assertEqual((job["chapter"], job["pace"]), ("图", "advance"))
        self.assertTrue(rows["队列"]["done"])
        job, rows = decide([a,b], [two])
        self.assertEqual(job["start"], 1)  # An earlier gap is never filled by the high water mark.

    def test_same_source_manual_evidence_is_scoped_by_paragraph_and_version(self):
        a = chapter("a")
        b = chapter("b", sourceId="a", first=2, last=2)
        run = lesson(b, first=2, last=2)
        run.pop("route")
        run.pop("guide")
        job, rows = decide([a,b], [dict(course="python"), run])
        self.assertEqual(job["chapter"], "a")
        self.assertTrue(rows["b"]["done"])
        wrong = chapter("b", sourceId="a", version=2, first=2, last=2)
        self.assertFalse(decide([wrong], [run])[1]["b"]["done"])
        run["units"][0]["source_ids"].append("P1")
        self.assertFalse(decide([a,b], [run])[1]["b"]["done"])

    def test_pause_beats_practice_and_due_review(self):
        a, b = chapter("a", "S"), chapter("b")
        current = lesson(b, "paused", finished=False, verdict=None, state="open")
        job, rows = decide([a,b], [lesson(a, helped=True), current])
        self.assertEqual((job["kind"], job["runId"]), ("resume", "paused"))
        self.assertEqual(rows["a"]["state"], "优先补练")
        self.assertFalse(rows["b"]["done"])

    def test_once_only_targeted_support_then_progress_and_deferred_review(self):
        a, b = chapter("a", "S"), chapter("b", "A", ["a"])
        original = lesson(a, state="shown", verdict="incorrect")
        key = study.unit_id(original, 0)
        job, rows = decide([a,b], [original])
        self.assertEqual((job["kind"], job["runId"], job["unit"], job["point"], job["pace"]),
                         ("review", "old", 0, key, "support"))
        self.assertIn("未通过", rows["a"]["evidence"])
        review = lesson(a, "variant", review=True, helped=True)
        review.pop("route")
        review.pop("guide")
        job, rows = decide([a,b], [review, original])
        self.assertEqual((job["chapter"], job["pace"]), ("b", "support"))
        self.assertFalse(rows["a"]["done"])
        self.assertIn("受助完成", rows["a"]["evidence"])
        job, rows = decide([a,b], [review, original], TOMORROW)
        self.assertEqual((job["kind"], job["runId"]), ("review", "variant"))
        self.assertEqual(rows["a"]["state"], "到期复测")
        job, rows = decide([a,b], [original], points=[dict(id=key, due=TOMORROW)])
        self.assertEqual(job["chapter"], "b")
        self.assertEqual(rows["a"]["nextReview"], TOMORROW)

    def test_skipped_variant_retains_prior_attempt_but_does_not_pass(self):
        a, b = chapter("a", "S"), chapter("b", "A", ["a"])
        prior = lesson(a, state="shown", verdict="incorrect")
        variant = lesson(a, "variant", review=True, state="skipped", verdict=None)
        job, rows = decide([a,b], [variant, prior])
        self.assertEqual((job["chapter"], job["pace"]), ("b", "support"))
        self.assertFalse(rows["a"]["done"])
        self.assertIsNone(decide([a,b], [variant])[0])

    def test_target_the_weak_unit_even_when_the_first_was_correct(self):
        a = chapter("a", "A", last=2)
        run = lesson(a, last=2)
        second = lesson(a, first=2, last=2, helped=True)
        run["units"].extend(second["units"])
        run["steps"].extend(second["steps"])
        job, rows = decide([a], [run])
        self.assertEqual(job["unit"], 1)
        self.assertEqual(job["point"], study.unit_id(run, 1))
        self.assertIn("目标2", job["why"])
        self.assertFalse(rows["a"]["done"])

    def test_scheduled_review_remains_scoped_to_the_assessed_unit(self):
        a = chapter("a")
        run = lesson(a)
        key = study.unit_id(run, 0)
        frozen = dict(id=key, locked=True, override="S", level="S", nextReview="2027-01-05")
        job, rows = decide([a], [run], points=[frozen])
        self.assertIsNone(job)
        self.assertEqual(rows["a"]["effectivePriority"], "S")
        job, rows = decide([a], [run], "2027-01-05", [frozen])
        self.assertEqual(job["point"], key)
        self.assertEqual(rows["a"]["state"], "到期复测")
        frozen.update(override="C", level="C")
        self.assertIsNone(decide([a], [run], "2027-01-05", [frozen])[0])

    def test_skip_appeal_simulation_and_repetition_are_never_mastery(self):
        a, b, c = chapter("a"), chapter("b", "S", ["a"]), chapter("c", "B")
        for run, state in [
            (lesson(a, state="skipped", verdict=None), "已跳过"),
            (lesson(a, state="pending", finished=False), "待复核"),
            (lesson(a, state="void"), "待巩固"),
        ]:
            job, rows = decide([a,b,c], [run])
            self.assertEqual(job["chapter"], "c")
            self.assertEqual(rows["a"]["state"], state)
            self.assertEqual(rows["b"]["state"], "等待前置")
            self.assertFalse(rows["a"]["done"])
        job, rows = decide([a,b], [lesson(a, simulated=True)])
        self.assertEqual((job["chapter"], job["kind"]), ("a", "study"))
        self.assertIn("离线模拟", rows["a"]["evidence"])
        self.assertFalse(rows["a"]["done"])
        job, rows = decide([a,b], [lesson(a, seen=True)])
        self.assertEqual((job["chapter"], job["pace"]), ("b", "support"))
        self.assertIn("重复练习完成", rows["a"]["evidence"])
        self.assertFalse(rows["a"]["done"])

    def test_all_background_does_not_generate_false_grades_or_loop(self):
        a, b = chapter("a"), chapter("b", requires=["a"])
        empty = lesson(a)
        empty.update(steps=[], units=[], parked=[empty["units"][0] | {"priority": "C"}])
        job, rows = decide([a,b], [empty])
        self.assertEqual(rows["a"]["state"], "背景略读")
        self.assertFalse(rows["a"]["done"])
        self.assertEqual((job["chapter"], job["pace"]), ("b", "support"))
