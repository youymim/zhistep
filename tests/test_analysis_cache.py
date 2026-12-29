"""Full-text analysis, durable recovery and safe reuse without calling a provider."""
from contextlib import closing
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from classroom import analysis_cache, providers, server
from classroom.engine import Invalid


TAIL = "在恢复时必须先重做已经提交的事务。"
BODY = "# 恢复\n" + "\n\n".join(f"教学背景第{i}段。" + "沿革。" * 130 for i in range(97)) + "\n\n" + TAIL


class AnalysisCache(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(server, "DB", folder / "course.db"))
        self.enterContext(patch.object(providers, "configured", return_value=True))
        self.enterContext(patch.object(providers, "HTTPSConnection", side_effect=AssertionError("network")))
        self.enterContext(patch.object(providers.DeepSeekProvider, "complete", side_effect=self.model))
        self.calls = []
        self.bad = False
        self.during = None

    def model(self, action, messages):
        data = json.loads(messages[1]["content"])
        self.calls.append((action, data))
        if self.during:
            handler, self.during = self.during, None
            handler()
        if action == "analyze":
            parts = []
            for p in data["parts"]:
                raw = p["text"]
                evidence = TAIL if TAIL in raw else raw.strip()[-15:]
                parts.append(dict(id=p["id"], concepts="事务恢复" if TAIL in raw else "历史",
                                  skills="确定操作顺序", prerequisites="",
                                  evidence="捏造的句子" if self.bad else evidence))
            reply = dict(parts=parts[::-1])
        else:
            self.assertEqual(action, "roadmap")
            rows = []
            for c in data["chapters"]:
                core = any(n["concepts"] == "事务恢复" for n in c["analysis"])
                rows.append(dict(id=c["id"], priority="S" if core else "C", requires=[],
                                 reason="决定是否丢失数据" if core else "仅背景",
                                 task="演示恢复顺序" if core else "查阅历史时回看"))
            reply = dict(chapters=rows)
        return providers.Reply(json.dumps(reply), "stop", (500, 120))

    def send(self, action, **fields):
        return server.act(server.Command(token=uuid4(), action=action, **fields))["id"]

    def add(self, text=BODY, name="数据库"):
        return self.send("import", text=text, choice=name)

    def start(self, goal="", view=None):
        view = view or server.roadmap_view()
        return self.send("mapStart", choice=view["fingerprint"], text=goal, consent=True)

    def batch(self, job, i):
        self.send("mapBatch", target=job, revision=i, consent=True)

    def finish(self, goal=""):
        view = server.roadmap_view()
        job = self.start(goal, view)
        if job != view["id"]:
            completed = view["completed"] if goal == view["draftGoal"] else 0
            for i in range(view["batches"] - completed):
                self.batch(job, i)
        return server.roadmap_view()

    def texts(self):
        return [p["text"] for action, data in self.calls if action == "analyze" for p in data["parts"]]

    def test_read_every_character_before_planning_from_late_evidence(self):
        self.add()
        preview = server.roadmap_view()
        self.assertGreaterEqual(preview["analysisBatches"], 4)
        self.assertEqual(preview["sendCharacters"], len(BODY))
        self.assertNotIn(TAIL, str(preview))
        self.assertFalse(self.calls)
        result = self.finish("后端开发")
        self.assertEqual("".join(self.texts()), BODY)
        self.assertTrue(all(0 < len(s) <= 12000 for s in self.texts()))
        self.assertEqual([a for a, _ in self.calls], ["analyze"] * preview["analysisBatches"] + ["roadmap"])
        for _, data in self.calls[:-1]:
            self.assertNotIn("后端开发", str(data))
        planning = self.calls[-1][1]
        self.assertNotIn("沿革。" * 20, str(planning))
        notes = planning["chapters"][0]["analysis"]
        self.assertEqual(len(notes), len(self.texts()))
        self.assertEqual(notes[-1]["evidence"], TAIL)
        self.assertEqual(result["rows"][0]["priority"], "S")
        self.assertEqual(result["catalog"][0]["parts"][-1]["analysis"], notes[-1])
        self.assertEqual(result["sendCharacters"], 0)
        self.assertEqual(result["cachedParts"], result["partCount"])
        self.assertEqual(result["analysisBatches"], 0)

    def test_cancel_restart_change_goal_and_reuse_even_without_a_key(self):
        self.add()
        job = self.start("前端")
        self.batch(job, 0)
        self.send("mapCancel", target=job)
        self.assertRaises(Invalid, self.batch, job, 1)
        # Restart from just the database backup, without any transient Python objects.
        backup = server.act(server.Command(token=uuid4(), action="backup"))["backup"]
        with patch.object(server, "DB", server.DB.parent / "backups" / backup):
            preview = server.roadmap_view()
            self.assertEqual(preview["cachedParts"], 1)
            self.assertEqual(preview["sendCharacters"], len(BODY) - len(self.texts()[0]))
            first = self.finish("后端")
            self.assertEqual("".join(self.texts()), BODY)
            self.calls.clear()
            with patch.object(providers, "configured", return_value=False):
                self.assertEqual(self.finish("后端")["id"], first["id"])
            self.assertEqual(self.calls, [])
            self.finish("云计算")
            self.assertEqual([a for a, _ in self.calls], ["roadmap"])
            self.assertEqual(self.calls[0][1]["goal"], "云计算")

    def test_many_long_chapters_are_planned_in_smaller_groups_without_losing_endings(self):
        for i in range(8):
            self.add(BODY.replace("恢复\n", f"恢复方式{i}\n"), f"自写课程{i}")
        before = server.roadmap_view()
        self.assertGreater(before["planBatches"], 1)
        view = self.finish()
        self.assertEqual(len(view["rows"]), 8)
        self.assertEqual(len(self.texts()), before["partCount"])
        calls = [d for a, d in self.calls if a == "roadmap"]
        self.assertEqual(len(calls), before["planBatches"])
        for data in calls:
            self.assertLessEqual(sum(len(c["analysis"]) for c in data["chapters"]), 24)
            for c in data["chapters"]:
                self.assertEqual(c["analysis"][-1]["evidence"], TAIL)
        self.assertTrue(all(a == "analyze" for a, _ in self.calls[:-len(calls)]))

    def test_repair_bad_quotes_does_not_repeat_prior_valid_batches(self):
        self.add()
        job = self.start()
        self.batch(job, 0)
        self.bad = True
        self.assertRaises(Invalid, self.batch, job, 1)
        self.assertEqual(server.roadmap_view()["cachedParts"], 1)
        self.assertEqual(self.texts()[1], self.texts()[2])
        self.assertFalse(server.roadmap_view()["id"])
        self.assertTrue(all(a == "analyze" for a, _ in self.calls))
        self.bad = False
        self.finish()
        self.assertEqual(self.texts().count(self.texts()[0]), 1)
        self.assertEqual("".join([self.texts()[0], *self.texts()[3:]]), BODY)

    def test_edit_reanalyzes_only_changed_part_and_preserves_old_version(self):
        self.add()
        self.finish()
        first = self.texts()
        self.calls.clear()
        replacement = self.add(BODY.replace(TAIL, "新增结尾内容。"))
        view = server.roadmap_view()
        self.assertEqual(view["uniqueMissing"], 1)
        self.assertEqual(view["cachedParts"], len(first) - 1)
        self.assertTrue(view["stale"])
        self.finish()
        self.assertEqual(self.texts(), [first[-1].replace(TAIL, "新增结尾内容。")])
        self.send("deleteSource", target=replacement)
        self.assertEqual(server.roadmap_view()["sendCharacters"], 0)

    def test_shared_content_is_sent_once_and_removed_after_final_source(self):
        one = self.add("一份相同的正文。")
        two = self.add("一份相同的正文。", "相同内容的另一个文件")
        before = server.roadmap_view()
        self.assertEqual((before["partCount"], before["uniqueMissing"]), (2, 1))
        self.finish()
        self.assertEqual(self.texts(), ["一份相同的正文。"])
        self.send("deleteSource", target=one)
        self.assertEqual(server.roadmap_view()["cachedParts"], 1)
        self.send("deleteSource", target=two)
        with closing(server.connect()) as db:
            for table in ("analysis_cache", "analysis_sources", "roadmaps"):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone(), (0,))
        self.add("一份相同的正文。")
        self.assertEqual(server.roadmap_view()["analysisBatches"], 1)

    def test_delete_old_version_before_opening_the_new_one_does_not_waste_analysis(self):
        old = self.add("已分析的共用内容。")
        self.finish()
        self.add("已分析的共用内容。")
        self.send("deleteSource", target=old)
        self.assertEqual(server.roadmap_view()["sendCharacters"], 0)
        self.finish()
        self.assertEqual(len(self.texts()), 1)

    def test_invalid_or_missing_cache_cannot_silently_shorten_the_plan(self):
        self.add()
        uid = self.start()
        n = server.roadmap_view()["analysisBatches"]
        for i in range(n):
            self.batch(uid, i)
        view = server.roadmap_view()
        self.assertEqual(view["analysisBatches"], 0)
        with closing(server.connect()) as db, db:
            db.execute("UPDATE analysis_cache SET data='{}' WHERE rowid=(SELECT MAX(rowid) FROM analysis_cache)")
        self.assertRaises(Invalid, self.batch, uid, n)
        self.assertRaises(Invalid, self.start, view=view)
        self.assertTrue(all(a == "analyze" for a, _ in self.calls))
        self.assertEqual(server.roadmap_view()["uniqueMissing"], 1)
        self.finish()
        self.assertEqual(len(self.texts()), n + 1)

    def test_analysis_version_changes_require_fresh_consent(self):
        self.add("用于协议升级的内容。")
        old = self.finish()
        real = analysis_cache.protocol
        with patch.object(analysis_cache, "protocol", side_effect=lambda a: "v2" if a=="roadmap" else real(a)):
            plan_only = server.roadmap_view()
            self.assertTrue(plan_only["stale"])
            self.assertEqual(plan_only["analysisBatches"], 0)
        with patch.object(analysis_cache, "protocol", return_value="v3"):
            self.assertEqual(server.roadmap_view()["uniqueMissing"], 1)
            self.assertRaises(Invalid, self.start, view=old)

    def test_run_in_another_window_cannot_pay_twice_for_the_same_batch(self):
        self.add("未完成的分析。")
        uid = self.start()
        self.during = lambda: self.assertRaises(Invalid, self.start)
        self.batch(uid, 0)
        self.assertEqual(len(self.calls), 1)

    def test_old_preview_does_not_authorize_full_text_or_reuse_sample_plan(self):
        sid = self.add("新版正文。")
        uid = str(uuid4())
        with closing(server.connect()) as db, db:
            db.execute("INSERT INTO roadmaps VALUES(?,?,?)",
                       (uid, "active", json.dumps(dict(id=uid, goal="", sources=[sid], rows=[]))))
            draft = dict(id=str(uuid4()), stopped=False, revision=0, snapshot=dict(sources=[sid], goal=""))
            db.execute("INSERT INTO roadmaps VALUES(?,?,?)", (draft["id"], "draft", json.dumps(draft)))
        self.assertRaises(Invalid, self.batch, draft["id"], 0)
        preview = server.roadmap_view()
        self.assertTrue(preview["legacy"])
        self.assertIsNone(preview["id"])
        self.assertFalse(self.calls)
        self.assertFalse(self.finish()["legacy"])
        self.assertEqual(self.texts(), ["新版正文。"])
