"""Synthetic cross-course schedules, persistence, evidence boundaries and time accounting."""
from contextlib import closing
from datetime import date
import json
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from classroom import planner, server
from classroom.engine import Invalid
from classroom.lessons import CASES


def point(key, minutes, course="课程", kind="新课", level="A", deps=(), **fields):
    return dict(id=key, title=key, course=course, kind=kind, level=level, deps=list(deps),
                minutes=minutes, stop="完成独立小任务", why="合成练习", **fields)


def days(*capacities):
    return [dict(day=planner.after("2026-12-29", i), capacity=m, spent=0)
            for i, m in enumerate(capacities)]


def tasks(result):
    return [t for day in result["days"] for t in day["tasks"]]


class Schedule(unittest.TestCase):
    def examples(self):
        # 80, 70, 60 minutes of independently stoppable new tasks.
        return [point(f"{course}-{i}", cost, course)
                for course, costs in [("甲", [10]*8), ("乙", [10]*7), ("丙", [15]*4)]
                for i, cost in enumerate(costs)] + [
                    point("复测", 15, "甲", "复测", due="2026-12-29"), point("项目", 20, "乙", "项目")]

    def test_shared_budget_and_absence(self):
        all_tasks = self.examples()
        plan = planner.schedule(all_tasks, days(45, 0, 45))
        self.assertEqual(plan["capacity"], 90)
        self.assertEqual(plan["totals"], {"复测": 15, "项目": 20, "新课": 55})
        self.assertEqual(len(tasks(plan)), len({t["id"] for t in tasks(plan)}))
        absent = planner.schedule(all_tasks, days(0, 0, 45))
        self.assertEqual(absent["planned"], 45)
        self.assertTrue(absent["deferred"][0]["reason"])
        short = planner.schedule(all_tasks, days(0, 0, 10))
        self.assertEqual([t["minutes"] for t in tasks(short)], [10])
        self.assertFalse(tasks(planner.schedule(all_tasks, days(0, 0, 0))))
        self.assertFalse(tasks(planner.schedule([point("长课",45)], days(10))))

    def test_prerequisite_promotion_and_skip(self):
        items = [point("核心", 7, level="S", deps=["边缘"]), point("边缘", 30, level="C"),
                 point("扩展", 3, level="C")]
        result = planner.schedule(items, days(10))
        self.assertEqual([(t["id"],t["minutes"]) for t in tasks(result)], [("边缘",3),("核心",7)])
        self.assertEqual(items[1]["level"], "C")
        items[1]["skip"] = True
        self.assertFalse(tasks(planner.schedule(items, days(60))))

    def test_unlimited_order_respects_dependencies_and_review_dates(self):
        slots = days(None, None)
        slots[0]["spent"] = 1440
        items = [
            point("当前", 4, current=True), point("到期", 15, kind="复测", due=slots[0]["day"]),
            point("核心", 480, level="S", deps=["基础"]), point("基础", 480),
            point("明天", 3, kind="复测", due=slots[1]["day"]), point("拓展", 5, level="C"),
        ]
        schedule = planner.schedule(items, slots)
        self.assertIsNone(schedule["capacity"])
        self.assertIsNone(schedule["free"])
        self.assertEqual([[p["id"] for p in d["tasks"]] for d in schedule["days"]],
                         [["当前", "到期", "基础", "核心"], ["明天"]])
        self.assertEqual(schedule["planned"], 982)
        self.assertFalse(schedule["deferred"])

    def test_conflicts_and_independent_work(self):
        items = [point("a",1,deps=["b"]), point("b",1,deps=["a"]),
                 point("c",1,deps=["gone"]), point("d",2)]
        result = planner.schedule(items, days(60))
        self.assertEqual([t["id"] for t in tasks(result)], ["d"])
        self.assertEqual(len(result["deferred"]), 3)
        self.assertRaises(Invalid, planner.schedule, items*2, days(60))

    def test_randomized_caps_and_order(self):
        rng = random.Random(771)
        for i in range(100):
            points = [point(str(k), rng.randint(1,35), str(k%3), level=rng.choice("SABC"),
                            deps=[str(k-1)] if k and rng.random()<.4 else [])
                      for k in range(30)]
            caps = days(*(rng.randint(0,60) for _ in range(7)))
            caps[0]["spent"] = rng.randint(0,90)
            result = planner.schedule(points, caps, planner.MODES[i%3])
            seen = set()
            for d in result["days"]:
                self.assertLessEqual(d["planned"], max(0,d["capacity"]-d["spent"]))
                for t in d["tasks"]:
                    self.assertTrue(set(t["deps"]) <= seen)
                    self.assertNotIn(t["id"], seen)
                    seen.add(t["id"])


class Integration(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(server,"DB",Path(tmp)/"test.sqlite3"))
        self.today = date.today().isoformat()

    def send(self, action, **fields):
        return server.act(server.Command(action=action, token=uuid4(), **fields))["id"]

    def change(self, action, key="", **data):
        return self.send(action, revision=server.planner_view()["revision"], choice=key,
                         text=json.dumps(data))

    def get(self, key):
        return next(p for p in server.planner_view()["points"] if p["id"]==key)

    def add(self, title, course="个人目标", **data):
        return self.change("addPoint", title=title, course=course, low=2, high=5,
                           stop="独立完成一个例子", **data)

    def move(self, uid, action, **fields):
        return self.send(action, target=uid, revision=server.classroom(uid)["revision"], **fields)

    def test_position_change_lock_staleness(self):
        self.change("preferences", goal="C++", mode="求职冲刺", jobs="编写 C++ 程序\n\n维护 Python 数据")
        self.assertEqual(self.get("cpp")["level"], "S")
        self.assertEqual(self.get("cpp")["quote"]["sample"], 1)
        self.change("pointRule", "cpp", locked=True, override="B")
        self.change("preferences", goal="Python")
        self.assertEqual(self.get("cpp")["level"], "B")
        self.assertEqual(self.get("cpp")["suggested"], "A")
        self.assertRaises(Invalid,self.send,"today",revision=0,text='{"minutes": 33}')
        self.change("restorePoint", "cpp")
        self.assertEqual(self.get("cpp")["level"], "A")

    def test_merged_skills_are_reversible_and_keep_provenance(self):
        a = self.add("引用", "Python")
        b = self.add("引用", "C++")
        c = self.add("别名", "另一本 Python 教材")
        self.assertFalse(self.get(a)["related"])
        self.change("pointRule", c, share=a)
        self.assertEqual(self.get(a)["related"], [c])
        self.assertFalse(self.get(b)["related"])
        self.assertEqual(len([t for t in tasks(server.planner_view()) if t["id"] in (a,c)]),1)
        self.assertRaises(Invalid,self.change,"pointRule", a, share=c)
        self.change("restorePoint", c)
        self.assertFalse(self.get(a)["related"])

    def test_reading_done_and_missing_dependency(self):
        a = self.add("用途",kind="阅读")
        b = self.add("任务")
        self.change("pointRule", b, deps=[a])
        self.assertEqual(self.get(a)["level"],"B")
        self.change("markPoint", a, done=True)
        self.assertTrue(self.get(a)["done"])
        self.assertEqual(self.get(a)["label"],"尚未验证")
        self.change("removePoint", a)
        self.assertIn(b, [d["id"] for d in server.planner_view()["deferred"]])

    def test_independent_vs_assisted_review_and_reschedule(self):
        uid = self.send("focus", choice="cpp")
        self.move(uid, "submit", text=next(c["answer"] for c in CASES["cpp"] if c["grade"]["verdict"]=="correct"))
        self.move(uid, "next")
        self.assertTrue(self.get("cpp")["done"])
        uid = self.send("focus", choice="append")
        self.move(uid,"hint")
        self.move(uid,"submit",text=CASES["append"][0]["answer"])
        self.move(uid,"next")
        self.assertEqual(self.get("append")["nextReview"],planner.after(self.today,1))
        self.assertFalse(self.get("append")["done"])
        self.change("pointRule", "append", due=planner.after(self.today,4))
        self.assertFalse(any(t["id"]=="append" for d in server.planner_view()["days"][:4] for t in d["tasks"]))

    def test_shared_evidence_and_frozen_grade(self):
        other = self.add("列表别名")
        self.change("pointRule", other, share="append")
        uid = self.send("focus",choice="append")
        self.move(uid,"submit",text=CASES["append"][0]["answer"])
        self.assertEqual(self.get(other)["sharedEvidence"],"append")
        self.assertEqual(self.get("append")["nextReview"],planner.after(self.today,3))
        self.move(uid,"appeal")
        self.assertEqual(self.get(other)["label"],"尚未验证")
        self.move(uid,"void")
        self.assertNotIn("sharedEvidence",self.get(other))

    def test_replan_leaves_draft_and_history_exactly_unchanged(self):
        uid = self.send("start",choice="python")
        self.move(uid,"submit",text="[1,2]")
        self.move(uid,"retry")
        self.move(uid,"draft",text="未提交的想法")
        self.move(uid,"pause")
        before = server.classroom(uid)
        self.change("today", minutes=0)
        self.assertFalse(server.home()["today"]["tasks"])
        self.change("preferences", minutes=[10]*7,goal="C++",mode="求职冲刺")
        self.assertTrue(server.home()["today"]["tasks"][0]["current"])
        after = server.classroom(uid)
        self.assertEqual(after["draft"],"未提交的想法")
        self.assertEqual(before["evidence"],after["evidence"])
        self.assertEqual(before["revision"],after["revision"])

    def test_model_wait_pause_clock_duplicate_and_manual_correction(self):
        self.change("preferences", scheduled=True, minutes=[15]*7)
        uid = self.send("start", choice="python")
        cmd = server.Command(action="clock",target=uid,token=uuid4(),first=5000,last=0)
        server.act(cmd)
        server.act(cmd)
        self.assertEqual(server.planner_view()["times"]["active"],5)
        self.move(uid, "pause")
        self.move(uid, "resume")
        self.change("adjustTime",minutes=12)
        self.assertEqual(server.planner_view()["times"]["active"],720)
        self.assertLessEqual(server.home()["today"]["planned"],3)

    def test_free_study_survives_long_day_and_resumes_the_same_question(self):
        uid = self.send("start", choice="python")
        self.move(uid, "draft", text="先记一半")
        self.move(uid, "pause")
        self.change("adjustTime", minutes=240)
        self.assertFalse(server.planner_view()["prefs"]["scheduled"])
        self.assertIsNone(server.classroom(uid)["remaining"])
        self.change("preferences", goal="Python", deadline=planner.after(self.today, -1))
        self.assertIsNone(server.home()["today"]["capacity"])
        self.assertTrue(server.home()["today"]["tasks"][0]["current"])
        self.move(uid, "resume")
        self.assertEqual(server.classroom(uid)["draft"], "先记一半")
        self.assertEqual(server.planner_view()["times"]["active"], 14400)

    def test_free_study_prefers_unfinished_materials_to_sample_courses(self):
        def first():
            return server.home()["today"]["tasks"][0]

        self.assertEqual(first()["point"], "append")
        self.assertTrue(first()["builtin"])
        source = self.send("import", text="a = 2\na += 1\nprint(a)\n\nb = 9\nb -= 3\nprint(b)")
        reading = self.add("跟踪两个变量", source=source, kind="阅读")
        self.assertEqual(first()["point"], reading)
        uid = self.send("study", target=source, choice="offline", last=2)
        self.move(uid, "plan")
        self.move(uid, "teach", order=[0, 1], goals=["第一段", "第二段"], first=2)
        self.move(uid, "pause")
        self.assertTrue(first()["current"])
        self.assertEqual(first()["title"], "第二段")
        self.move(uid, "resume")
        self.move(uid, "submit", text="6")
        self.move(uid, "next")
        self.assertFalse(first()["builtin"])
        self.assertEqual(first()["title"], "第一段")
        self.change("pointRule", reading, due=self.today)
        self.assertEqual(first()["point"], reading)
        self.assertEqual(first()["kind"], "复测")
        self.change("preferences", scheduled=True)
        self.assertTrue(first()["builtin"])  # Weekly mode still prioritizes by time and level.

    def test_legacy_minutes_and_opt_out(self):
        uid = self.send("start", choice="python")
        for minutes, scheduled in (([15]*7, False), ([10, 10, 20, 20, 30, 45, 0], True)):
            self.change("preferences", minutes=minutes)
            with closing(server.connect()) as db, db:
                data = json.loads(db.execute("SELECT data FROM planning WHERE id=1").fetchone()[0])
                data["prefs"].pop("scheduled")
                db.execute("UPDATE planning SET data=? WHERE id=1", (json.dumps(data),))
            self.assertEqual(server.planner_view()["prefs"]["scheduled"], scheduled)
            self.assertEqual(server.classroom(uid)["remaining"],
                             minutes[date.today().weekday()]*60 if scheduled else None)
        self.change("today", minutes=1)
        self.assertEqual(server.classroom(uid)["remaining"], 60)
        self.change("preferences", scheduled=False, minutes=minutes)
        self.assertIsNone(server.classroom(uid)["remaining"])
        self.assertEqual(server.planner_view()["prefs"]["minutes"], minutes)
        self.change("preferences", scheduled=True, minutes=[15]*7)
        self.assertEqual(server.classroom(uid)["remaining"], 900)

    def test_source_binding_and_delete(self):
        uid = self.send("import", text="# 一章\n正文")
        key = self.add("阅读片段",source=uid,first=2,last=2)
        self.assertIn("P2", self.get(key)["location"])
        self.send("deleteSource",target=uid)
        self.assertNotIn(key, [p["id"] for p in server.planner_view()["points"]])

    def test_short_resume_is_a_checkpoint_not_full_credit(self):
        uid = self.send("focus",choice="append")
        self.move(uid,"draft",text="继续想想")
        self.move(uid,"pause")
        self.change("today",minutes=1)
        today = server.home()["today"]
        self.assertTrue(today["tasks"][0]["checkpoint"])
        self.assertEqual(today["planned"],1)
        self.assertEqual(server.classroom(uid)["draft"],"继续想想")
        self.assertEqual(self.get("append")["label"],"尚未验证")

    def test_legacy_skip_and_guided_answers_only_get_review(self):
        for action in ["skip","solution"]:
            uid = self.send("focus",choice="cpp")
            self.move(uid,action)
            self.move(uid,"next")
            p = self.get("cpp")
            self.assertFalse(p["done"])
            self.assertEqual(p["nextReview"],planner.after(self.today,1))

    def test_deadline_and_same_day_override(self):
        self.change("preferences",deadline=self.today,minutes=[30]*7)
        self.change("today",minutes=7)
        self.assertEqual(server.planner_view()["capacity"],7)
        self.assertEqual(server.planner_view()["prefs"]["minutes"],[30]*7)

    def test_observed_duration_increases_estimate_without_lowering_bound(self):
        for i in range(2):
            with closing(server.connect()) as db, db:
                db.execute("INSERT INTO study_time VALUES (?,?,?,?,?,?,?)",
                           (str(uuid4()),planner.after(self.today,-i-1),"r","append",0,480,"active"))
        self.assertEqual(self.get("append")["estimated"],6)
        self.assertEqual(server.planner_view()["times"]["active"],0)

    def test_pause_and_model_wait_do_not_spend_capacity(self):
        uid = self.send("focus",choice="cpp")
        self.move(uid,"pause")
        self.send("clock",target=uid,first=9000,last=0)
        with closing(server.connect()) as db, db:
            db.execute("""INSERT INTO calls VALUES('fake',1,?,0,'plan','mock-remote','x',0,
                       strftime('%s','now'),31000,'ok',0,0,0)""",(uid,))
            db.execute("INSERT INTO study_time VALUES (?,?,?,?,?,?,?)",
                       (str(uuid4()),self.today,uid,"",0,200,"paused"))
        result = server.planner_view()
        self.assertEqual(result["times"],dict(active=0,wait=31,paused=200))
        self.assertEqual(result["spent"],0)

    def test_material_revisit_preserves_original_and_private_fields(self):
        sid = self.send("import",text="v = 4\nv += 1\nprint(v)")
        uid = self.send("study",target=sid,choice="offline")
        self.move(uid,"plan")
        self.move(uid,"teach",order=[0],goals=["估算变化"])
        self.move(uid,"submit",text="5")
        self.move(uid,"next")
        old = server.classroom(uid)
        key = next(p["id"] for p in server.planner_view()["points"] if p.get("owner")==uid)
        self.change("pointRule",key,due=self.today)
        next_id = self.send("revisit",target=uid,first=0)
        self.assertNotEqual(next_id,uid)
        self.move(next_id,"teach",order=[0],goals=["估算变化"])
        self.assertEqual(server.classroom(uid),old)
        new = server.classroom(next_id)
        self.assertFalse(new["seen"])
        self.assertTrue(new["blind"])
        self.assertIn("提前打印", new["task"]["exercise"])
        self.move(next_id,"submit",text="4")
        self.assertEqual(server.classroom(next_id)["state"],"passed")
        self.assertNotIn('"private"',json.dumps(server.planner_view()))
        self.assertNotIn('"criteria"',json.dumps(server.home()))

    def test_review_only_reuses_the_selected_exercise(self):
        sid = self.send("import",text="a = 8\na -= 3\nprint(a)\n\nb = 6\nb += 1\nprint(b)")
        uid = self.send("study",target=sid,choice="offline",first=1,last=2)
        self.move(uid,"plan")
        self.move(uid,"teach",order=[0,1],goals=["前一题","后一题"])
        self.move(uid,"skip")
        self.move(uid,"next")
        fresh = self.send("revisit",target=uid,first=1)
        with closing(server.connect()) as db:
            saved = server.get_run(db,fresh)
        self.assertEqual([s["id"] for s in saved["sources"]],["P2"])
        self.assertEqual(len(saved["prior"]),1)
        self.assertIn("print(b)",saved["prior"][0])
        self.assertNotIn("print(a)",saved["prior"][0])

    def test_upgrade_from_020_keeps_original_and_draft(self):
        uid = self.send("start",choice="python")
        self.move(uid,"submit",text="[1,2]")
        self.move(uid,"retry")
        self.move(uid,"draft",text="继续推断")
        with closing(server.connect()) as db, db:
            before = db.execute("SELECT data FROM runs WHERE id=?", (uid,)).fetchone()
            db.execute("DROP TABLE planning")
            db.execute("DROP TABLE study_time")
        self.assertTrue(server.planner_view()["days"][0]["tasks"][0]["current"])
        with closing(server.connect()) as db:
            self.assertEqual(before, db.execute("SELECT data FROM runs WHERE id=?", (uid,)).fetchone())

    def test_invalid_settings_do_not_replace_previous(self):
        for data in [dict(minutes=[5000]*7),dict(minutes=[0]*5),dict(mode="x"),dict(deadline="invalid")]:
            self.assertRaises(Invalid,self.change,"preferences",**data)
        self.assertEqual(server.planner_view()["revision"],0)

    def test_diagnosis_hides_content_until_explicit_help(self):
        uid = self.send("focus", choice="append", diagnose=True)
        self.move(uid, "draft", text="我的草稿")
        r = server.classroom(uid)
        self.assertTrue(r["blind"])
        self.assertFalse(r["sources"] or r["options"] or r["task"]["explanation"])
        for action in ("hint", "example", "solution"):
            self.assertRaises(Invalid, self.move, uid, action)
        self.assertRaises(Invalid, self.move, uid, "submit", choice="完整回答")
        self.move(uid, "coach")
        self.assertEqual(server.classroom(uid)["draft"], "我的草稿")
        self.move(uid, "submit", text=CASES["append"][0]["answer"])
        self.assertEqual(self.get("append")["label"], "受助完成")
        self.assertTrue(server.planner_view()["recap"]["helped"])

    def test_variants_and_delayed_success_recalculated_after_deletion(self):
        old = self.send("focus", choice="append")
        self.move(old, "submit", text=CASES["append"][0]["answer"])
        self.move(old, "next")
        with closing(server.connect()) as db, db:
            run = server.get_run(db, old)
            run["steps"][0]["events"][0]["day"] = planner.after(self.today, -1)
            db.execute("UPDATE runs SET data=? WHERE id=?", (json.dumps(run),old))
        uid = self.send("focus", choice="append", retest=True)
        self.assertIn("copy()",server.classroom(uid)["task"]["exercise"])
        self.move(uid, "submit", text="[1]")
        self.assertIn("延后复测通过",server.classroom(uid)["evidence"][0]["tags"])
        self.assertEqual(self.get("append")["nextReview"],planner.after(self.today, 7))
        self.move(old,"delete")
        self.assertNotIn("延后复测通过",server.classroom(uid)["evidence"][0]["tags"])
        another = self.send("focus", choice="append", retest=True)
        self.assertIn("watch", server.classroom(another)["task"]["exercise"])

    def test_recurring_reason_and_weekly_skip(self):
        for i in range(2):
            uid = self.send("focus",choice="append")
            self.move(uid, "submit", text="[1, 2]")
            self.move(uid, "skip")
            self.move(uid, "next")
        plan = server.planner_view()
        self.assertEqual(next(t for t in tasks(plan) if t["point"]=="append")["kind"],"前置")
        row = plan["recap"]["errors"][0]
        self.assertEqual(row["reason"],"理由未说明")
        self.move(uid,"annotate",choice=row["attempt"],text="边界遗漏")
        updated = server.planner_view()["recap"]["errors"][0]
        self.assertEqual((updated["reason"], updated["text"]), ("边界遗漏","[1, 2]"))
        self.change("skipWeek")
        self.assertTrue(server.planner_view()["recap"]["skipped"])
        self.move(uid,"delete")
        self.assertEqual(len(server.planner_view()["recap"]["errors"]),1)

    def test_cart_three_individual_tasks_and_appeal(self):
        uid = self.send("start",choice="cart")
        for i, answer in enumerate(["result = cart.copy()", "[7]", "两个名字共享列表，append 修改原列表"],1):
            self.assertEqual(server.classroom(uid)["number"],i)
            self.move(uid,"submit",text=answer)
            if i == 3:
                self.move(uid,"appeal")
                self.assertEqual(len(server.planner_view()["recap"]["independent"]),2)
                self.move(uid,"retain")
            self.move(uid,"next")
        self.assertTrue(server.classroom(uid)["finished"])
        self.assertEqual(len(server.planner_view()["recap"]["independent"]),3)

    def test_middle_start_keeps_earlier_goals_rules_and_exact_excerpt(self):
        sid = self.send("import", text="每集满7枚印章可兑换一张书签。\n\nx = 9\nx -= 2\nprint(x)\n\n每集满8枚印章可兑换一张书签。")
        uid = self.send("study", target=sid, choice="offline", last=3)
        self.move(uid, "plan")
        keys = {p["location"]:p["id"] for p in server.planner_view()["points"] if p.get("owner")==uid}
        self.change("pointRule", keys["P3"], locked=True, override="S", due=self.today)
        self.move(uid, "teach", order=[2,1,0], goals=["八枚一组","读账单","七枚一组"], first=2)
        first = server.classroom(uid)
        self.assertEqual((first["total"], first["title"]), (2, "读账单"))
        self.assertEqual(first["sources"][0]["id"],"P2")
        self.move(uid, "submit", text="7")
        self.move(uid, "next")
        self.assertEqual(server.classroom(uid)["sources"][0]["id"],"P1")
        self.move(uid, "skip")
        self.move(uid, "next")
        earlier = self.get(keys["P3"])
        self.assertEqual((earlier["title"],earlier["label"],earlier["level"]),("八枚一组","尚未验证","S"))
        self.assertTrue(earlier["locked"])
        self.assertEqual(earlier["nextReview"],self.today)
        self.assertRaises(Invalid,self.send,"revisit",target=uid,first=0,choice=keys["P3"])
        fresh = self.send("revisit",target=uid,first=earlier["unit"],choice=keys["P3"])
        self.move(fresh,"teach",order=[0],goals=["八枚一组"])
        self.assertEqual(server.classroom(fresh)["sources"][0]["id"],"P3")
        self.assertEqual(self.get(keys["P3"])["resume"],fresh)
        self.assertEqual(self.get(keys["P2"])["label"],"模拟通过")
        self.send("deleteSource",target=sid)
        self.assertFalse(set(keys.values()) & {p["id"] for p in server.planner_view()["points"]})

    def test_retest_preserves_goal_and_lock_and_hides_preparation(self):
        sid = self.send("import",text="v = 4\nv += 1\nprint(v)")
        uid = self.send("study",target=sid,choice="offline")
        self.move(uid,"plan")
        self.move(uid,"teach",order=[0],goals=["跟踪更新"])
        self.move(uid,"submit",text="5")
        self.move(uid,"next")
        key = next(p["id"] for p in server.planner_view()["points"] if p.get("owner")==uid)
        self.change("pointRule",key,override="S",locked=True,due=self.today)
        fresh = self.send("revisit",target=uid,first=0,choice=key)
        prepared = server.classroom(fresh)
        self.assertTrue(prepared["reviewReady"])
        self.assertEqual(prepared["sources"],[])
        self.assertRaises(Invalid,self.move,fresh,"teach",order=[0],goals=["换一个目标"])
        self.move(fresh,"teach",order=[0],goals=["跟踪更新"])
        self.assertTrue(server.classroom(fresh)["blind"])
        self.move(fresh,"submit",text="4")
        self.move(fresh,"next")
        self.assertEqual(self.get(key)["nextReview"], planner.after(self.today,1))
        self.assertTrue(self.get(key)["locked"])

    def test_shared_schedule_opens_member_with_earliest_date(self):
        extra = self.add("列表别名",course="另一门课")
        self.change("pointRule","append",override="S",locked=True,due=planner.after(self.today,3))
        self.change("pointRule",extra,override="A",share="append",due=self.today)
        entries = [t for t in tasks(server.planner_view()) if t["id"]=="append"]
        self.assertEqual(len(entries),1)
        self.assertEqual((entries[0]["point"],entries[0]["course"],entries[0]["due"]),
                         (extra,"另一门课",self.today))
        self.change("deferReview",extra)
        self.assertEqual(self.get("append")["due"],planner.after(self.today,3))
        self.assertEqual(self.get(extra)["due"],planner.after(self.today,1))
        self.change("pointRule",extra,override="C",share="append",due=self.today)
        entry = next(t for t in tasks(server.planner_view()) if t["id"]=="append")
        self.assertEqual(entry["point"],"append")
        self.assertEqual(entry["due"],planner.after(self.today,3))
