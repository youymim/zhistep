"""Exercise pre-presentation checks and retries through a disposable P15 classroom."""
import json
import unittest
from uuid import uuid4

import test_opening as opening
from classroom.study import structure


def problem(question):
    item = opening.lesson()
    item["public"]["exercise"] = question
    return item


class LessonQuality(unittest.TestCase):
    def setUp(self):
        self.room = opening.Opening()
        self.addCleanup(self.room.doCleanups)
        self.room.setUp()

    def move(self, action, **kwargs):
        return self.room.rpc("action", action=action, token=str(uuid4()), target=self.room.uid,
                             revision=self.room.view()["revision"], **kwargs)

    def prepare_review(self, first):
        self.room.response.read.return_value = opening.envelope(first)
        self.assertEqual(self.room.begin()["status"], 200)
        self.room.uid = self.room.ok("revisit", target=self.room.uid, first=0)
        self.assertEqual(self.move("grant", consent=True)["status"], 200)
        self.room.conn.request.reset_mock()

    def test_changed_numbers_and_names_are_repaired_before_saving(self):
        self.prepare_review(problem("若连有 clients=30 个终端，其中 2 个正在传输，需要多少个专用线程？"))
        renamed = problem("若连有 peers = 40 个终端，其中 5 个正在传输，需要多少个专用线程？")
        new = problem("启动时有 38 个连接，随后关闭 8 个。还要保留几个专用线程？")
        self.room.response.read.side_effect = [opening.envelope(renamed), opening.envelope(new)]
        result = self.move("advance")
        self.assertEqual(result["status"], 200, result)
        view = self.room.view()
        self.assertEqual([s["task"]["exercise"] for s in view["transcript"]], [new["public"]["exercise"]])
        self.assertTrue(view["blind"])
        self.assertEqual(self.room.conn.request.call_count, 2)
        failed, saved = view["usage"]["calls"]
        self.assertEqual((failed["reason"], failed["path"]), ("repeated_exercise", "public.exercise"))
        self.assertEqual(saved["phase"], "persisted")
        prompt = json.loads(self.room.conn.request.call_args.args[2])["messages"]
        self.assertIn("重复", prompt[0]["content"])
        self.assertNotIn("peers", str(prompt))

    def test_failed_repair_keeps_previous_record_and_does_not_generate_a_third_time(self):
        first = problem("连接池最多允许 50 个连接。当前有 30 个未断开，要保留多少个专用线程？")
        original = self.room.uid
        self.prepare_review(first)
        self.room.response.read.return_value = opening.envelope(first)
        self.assertEqual(self.move("advance")["status"], 400)
        self.assertEqual(self.room.conn.request.call_count, 2)
        self.assertFalse(self.room.view()["evidence"])
        self.assertEqual([c["reason"] for c in self.room.view()["usage"]["calls"]],
                         ["repeated_exercise"] * 2)
        self.assertEqual(self.room.rpc("run/" + original)["data"]["task"], first["public"])
        self.room.response.read.return_value = opening.envelope(problem("关闭 7 个连接后仍有 30 个，现需几个线程？"))
        self.assertEqual(self.move("advance")["status"], 200)

    def test_distinct_tasks_may_share_a_long_context(self):
        context = "检查连接是否断开，不按消息数量计数。" * 22
        self.prepare_review(problem(context + "已建立 30 个连接，线程数是多少？"))
        new = problem(context + "若只有 30 个线程，同时接入第 31 个连接还缺几个线程？")
        new["private"]["solution"] = "1"
        self.room.response.read.return_value = opening.envelope(new)
        result = self.move("advance")
        self.assertEqual(result["status"], 200, result)
        self.assertEqual(self.room.conn.request.call_count, 1)

    def test_transfer_checks_the_full_stem_without_sending_all_previous_text(self):
        context = "先核对当前连接的总数，再确认是否有客户端断开。" * 10
        first = problem(context + "原题中有 30 个正常连接，保留几个线程？")
        self.assertEqual(self.move("grant", consent=True)["status"], 200)
        self.room.response.read.return_value = opening.envelope(first)
        self.assertEqual(self.room.begin()["status"], 200)
        self.room.response.read.return_value = opening.envelope(
            dict(action="practice", reply="换个任务。", source_ids=["P15"]))
        self.assertEqual(self.move("speak", text="换题独立试试")["status"], 200)
        self.assertEqual(self.room.view()["followup"], "advance")
        second = problem(context + "从 29 个连接开始，新增两个又关闭一个。目前保留几个线程？")
        self.room.response.read.return_value = opening.envelope(second)
        self.assertEqual(self.move("advance")["status"], 200)
        self.assertEqual(self.room.view()["task"]["exercise"], second["public"]["exercise"])
        prompt = json.loads(self.room.conn.request.call_args.args[2])["messages"]
        context_data = json.loads(prompt[1]["content"])
        self.assertEqual(context_data["mode"], "transfer")
        self.assertEqual(context_data["prior_tasks"], [context[:160]])
        self.assertNotIn("原题中有", str(prompt))

    def test_practice_cannot_reuse_the_completed_example_or_hide_a_rubric(self):
        copied = problem("现有 30 个网络连接，其中 2 个在传输，需要几个线程？")
        copied["public"]["explanation"] = "例子。现有 60 个网络连接，其中 4 个在传输，需要几个线程？要 60 个。"
        hint = opening.lesson()
        hint["private"]["hints"][1] = "本题答案是 30。"
        textual = problem("对每个连接使用专用线程，直到什么时刻才会释放？")
        textual["private"].update(solution="连接关闭时。传输暂停不意味着断开。",
                                  hints=["本题答案是连接关闭时。", "区分暂时空闲和断开。"])
        hidden = problem("有 30 个已建立的连接，要保留几个线程？只写数字。")
        hidden["private"]["criteria"].append(dict(id="R2", requirement="说明原因", accept="说明资源未释放"))
        public = opening.lesson()
        public["private"]["solution"] = "30。所有连接一直保留到断开。"
        public["public"]["explanation"] = "本题最终结果为 30。"
        for item, kind, path in [(copied, "copied_example", "public.exercise"),
                                 (hint, "revealing_hint", "private.hints[1]"),
                                 (textual, "revealing_hint", "private.hints[0]"),
                                 (hidden, "unasked_reason", "private.criteria[1].requirement"),
                                 (public, "solution_leak", "public.explanation")]:
            with self.subTest(kind=kind):
                sid = self.room.ok("import", text=opening.BOOK)
                self.room.uid = self.room.ok("study", target=sid, choice="deepseek",
                                             first=15, last=15, guided=True, consent=True)
                self.room.response.read.return_value = opening.envelope(dict(units=[opening.UNIT]))
                self.room.ok("plan", target=self.room.uid, revision=0)
                self.room.response.read.return_value = opening.envelope(item)
                result = self.room.begin()
                self.assertEqual(result["status"], 400, result)
                failure = self.room.view()["usage"]["calls"][-1]
                self.assertEqual((failure["reason"], failure["path"]), (kind, path))
                self.assertFalse(self.room.view()["evidence"])
                self.assertNotIn(item["private"]["hints"][1], str(failure))

    def test_given_numbers_and_hypotheses_need_no_repair(self):
        item = problem("给定 30 个连接。假设其中 2 个正在传输，要保留几个线程？只写数字。")
        item["private"]["solution"] = "30。按连接数计数。"
        item["private"]["hints"][1] = "回看给定的 30 个连接中，是否有连接已断开？"
        item["public"]["explanation"] = "假设最终结果为 30，应怎样核实条件？先区分关闭连接和暂时没数据。"
        item["private"]["criteria"][0]["requirement"] = "给出线程数，无需说明原因"
        self.room.response.read.return_value = opening.envelope(item)
        self.assertEqual(self.room.begin()["status"], 200)
        self.assertEqual(self.room.conn.request.call_count, 1)

    def test_reference_names_and_operators_survive_normalization(self):
        original = "已知 balance=30，更新 balance+=3，求 balance。"
        self.assertEqual(structure(original), structure("已知 count = 20，更新 count += 4，求 count。"))
        self.assertNotEqual(structure(original), structure("已知 count = 20，更新 count -= 4，求 count。"))
        self.assertNotEqual(structure(original), structure("已知 count = 20，更新 total += 4，求 count。"))

    def test_diagnostic_cannot_turn_into_an_answered_lecture(self):
        sid = self.room.ok("import", text=opening.BOOK)
        self.room.uid = self.room.ok("study", target=sid, choice="deepseek", first=15,
                                     last=15, guided=True, consent=True, diagnose=True)
        taught = opening.UNIT | dict(priority="B", explanation="已经公布的答案内容")
        self.room.response.read.side_effect = [
            opening.envelope(dict(units=[taught])), opening.envelope(dict(units=[opening.UNIT])),
            opening.envelope(opening.lesson())]
        self.assertEqual(self.move("plan")["status"], 200)
        self.assertFalse(self.room.view()["talks"])
        self.assertEqual(self.room.view()["usage"]["calls"][0]["reason"], "unexpected_explanation")
        self.assertEqual(self.room.begin()["status"], 200)
        self.assertTrue(self.room.view()["blind"])
        self.assertNotIn(taught["explanation"], str(self.room.view()))

    def test_only_one_brief_first_explanation_is_accepted(self):
        bad = opening.UNIT | dict(explanation="直接讲完整题的答案。")
        other = opening.UNIT | dict(goal="分辨实际传输", priority="B", explanation="先观察客户端在做什么。")
        for plan in [[bad], [opening.UNIT, other], [other | dict(explanation="   ")]]:
            with self.subTest(plan=plan):
                sid = self.room.ok("import", text=opening.BOOK)
                self.room.uid = self.room.ok("study", target=sid, choice="deepseek", first=15,
                                             last=15, guided=True, consent=True)
                self.room.response.read.return_value = opening.envelope(dict(units=plan))
                self.assertEqual(self.move("plan")["status"], 400)
                self.assertFalse(self.room.view()["talks"])
