"""Integration tests from an approved roadmap to a real classroom state machine."""
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from classroom import providers, roadmap, server
from classroom.engine import Invalid


class RouteLessons(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(server, "DB", Path(folder) / "isolated.db"))
        self.enterContext(patch.object(providers, "configured", return_value=True))
        self.enterContext(patch.object(providers, "HTTPSConnection", side_effect=AssertionError("network")))
        self.enterContext(patch.object(providers.DeepSeekProvider, "complete", side_effect=self.reply))
        self.prompts = []
        self.intro = self.send("import", text="# 变量\nstock = 12\nstock -= 2\nprint(stock)")
        self.advanced = self.send("import", text="# 变化\nitems = 10\nitems += 7\nprint(items)")
        self.level = "B"

    def send(self, action, **kwargs):
        return server.act(server.Command(action=action, token=uuid4(), **kwargs))["id"]

    def reply(self, action, messages):
        data = json.loads(messages[1]["content"])
        self.prompts.append((action, data))
        if action == "analyze":
            self.assertEqual(set(data), {"parts"})
            result = dict(parts=[dict(id=p["id"], concepts="变量更新", skills="识别变量和数值",
                                      prerequisites="", evidence=p["text"].strip()[:4])
                                 for p in data["parts"]])
        elif action == "roadmap":
            a, b = data["chapters"]
            self.assertTrue(all(row["analysis"][0]["concepts"] == "变量更新" for row in (a, b)))
            result = dict(chapters=[
                dict(id=a["id"], priority="B", reason="需要识别名称", task="认出变量", requires=[]),
                dict(id=b["id"], priority="S", reason="排查计算错误", task="预测新值", requires=[a["id"]])
            ])
        elif action == "plan":
            result = dict(units=[dict(priority=self.level, reason="识别名称", goal="找出变量",
                                      task="读代码", requires=[], source_ids=["P2"])])
        else:
            return providers.FakeProvider().complete(action, messages)
        return providers.Reply(json.dumps(result), "stop", (130, 50))

    def generate(self, goal=""):
        data = server.roadmap_view()
        job = self.send("mapStart", choice=data["fingerprint"], text=goal, consent=True)
        completed = data["completed"] if goal == data["draftGoal"] else 0
        for revision in range(data["batches"] - completed):
            self.send("mapBatch", target=job, revision=revision, consent=True)
        step = server.home()["roadmap"]["next"]
        return dict(target=self.intro, routeVersion=job, routeChapter=step["chapter"],
                    pace=step["pace"], first=step["start"], last=2)

    def test_anonymous_pastes_and_latest_only_for_named_replacements(self):
        self.send("import", text="# 变量\n新的同标题随笔")
        self.send("import", text="一段普通内容")
        self.send("import", text="另一段普通内容")
        self.send("import", choice="数据结构", text="旧的正文")
        self.send("import", choice="数据结构", text="新版本正文")
        view = server.roadmap_view()
        self.assertEqual(view["count"], 6)
        self.assertEqual(len({c["course"] for c in view["catalog"]}), 6)
        self.assertNotIn("旧的正文", str(view))
        self.assertFalse(self.prompts)

    def test_goal_inheritance_privacy_and_default_no_daily_schedule(self):
        self.send("preferences", revision=0, text=json.dumps(dict(goal="应聘测试开发", jobs="岗位原文",
                                                                 foundation="自述起点")))
        request = self.generate("应聘测试开发")
        self.assertEqual([action for action, _ in self.prompts], ["analyze", "roadmap"])
        self.assertEqual(self.prompts[-1][1]["goal"], "应聘测试开发")
        self.assertNotIn("应聘测试开发", str(self.prompts[0][1]))
        self.assertNotIn("岗位原文", str(self.prompts))
        self.assertNotIn("自述起点", str(self.prompts))
        self.assertIsNone(server.home()["today"]["capacity"])
        self.assertEqual(server.roadmap_view()["goal"], "应聘测试开发")
        preview = server.act(server.Command(token=uuid4(), action="previewLesson", **request))
        self.assertNotIn("items", str(preview))
        self.assertEqual(preview["route"]["priority"], "B")
        self.assertEqual(preview["route"]["goal"], "应聘测试开发")

    def test_wrong_range_role_or_stale_step_is_rejected_before_generation(self):
        request = self.generate()
        self.assertEqual(self.prompts[-1][1]["goal"], roadmap.DEFAULT_GOAL)
        study = dict(guided=True, choice="deepseek", budget=10, **request)
        for fields in (dict(target=self.advanced), dict(last=1), dict(first=2), dict(routeVersion=uuid4()),
                       dict(pace="advance"), dict(guided=False), dict(routeChapter="another")):
            self.assertRaises(Invalid, self.send, "study", **(study | fields))
        self.assertFalse(server.home()["runs"])
        uid = self.send("study", **study)
        self.assertRaises(Invalid, self.send, "study", **study)
        self.assertEqual(server.roadmap_view()["next"]["runId"], uid)
        self.assertEqual([action for action, _ in self.prompts], ["analyze", "roadmap"])
        self.send("delete", target=uid, revision=0)
        self.assertEqual(server.roadmap_view()["next"]["kind"], "study")
        self.generate("新岗位")
        self.assertEqual([action for action, _ in self.prompts], ["analyze", "roadmap", "roadmap"])
        self.assertRaises(Invalid, self.send, "study", **study)

    def test_brief_prerequisite_does_not_turn_into_an_extended_lesson(self):
        uid = self.send("study", guided=True, choice="deepseek", budget=10, **self.generate("后端开发"))
        self.level = "S"
        with self.assertRaisesRegex(Invalid, "两次"):
            self.send("plan", target=uid, revision=0, consent=True)
        self.assertFalse(server.classroom(uid)["units"])
        self.level = "B"
        self.send("plan", target=uid, revision=0, consent=True)
        self.send("beginGuided", target=uid, revision=1, consent=True)
        self.assertEqual(self.prompts[-2][1]["objective"], "后端开发")
        for _, data in self.prompts[-2:]:
            self.assertEqual(data["route"], dict(goal="后端开发", priority="B", task="认出变量", pace="normal"))
        self.send("submit", target=uid, revision=2, consent=True, text="10")
        self.send("next", target=uid, revision=3)
        view = server.home()["roadmap"]
        self.assertEqual(view["recommended"]["sourceId"], self.advanced)
        self.assertEqual(view["next"]["pace"], "advance")
        self.assertNotIn("route", self.prompts[-1][1])
        self.assertNotIn("criteria", str(server.roadmap_view()))
