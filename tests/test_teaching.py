"""End-to-end classroom decisions at the HTTP boundary, using authored examples only."""
from contextlib import closing
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from classroom import providers, server
from classroom.engine import Invalid


BOOK = """# 共用列表
Python 3 中，b = a 把已有对象再绑定给 b。列表下标从 0 开始。按下标替换元素和 append 追加元素都会改变原列表，其他指向它的名字也能读到改变。

# 重新绑定
给一个名字重新赋值只会改变该名字的绑定。新建列表不会修改旧列表。"""

COPY = "赋值复制了列表，所以还是 [1, 2]"
INDEX = "它们共用列表，但下标 0 是第二个位置，得到 [1, 9]"
CORRECT = "[9, 2]，两个名字指向同一列表，0 是首项"
DRAFT = "我先画两条箭头\n    a →"
SHOP = "把 a 和 b 想成两个人手里的购物单链接。两人打开的其实是同一份购物单。"
PRIVATE = "原列表的第一个元素被替换，结果是 [9, 2]。"
PREFERENCE = "以后尽量用 Java 举例"


class Teacher:
    """Script distinct decisions from the context actually sent, not from test-side run IDs."""
    def __init__(self):
        self.calls = []
        self.fail_grade = self.misgrade = False

    def request(self, payload):
        system, user = payload["messages"]
        action = system["content"].split("动作 ")[1].split("。")[0]
        data = json.loads(user["content"])
        self.calls.append((action, data))
        assert payload["model"] == providers.MODEL
        assert payload["response_format"] == {"type": "json_object"}
        assert payload["thinking"] == {"type": "disabled"}
        assert DRAFT not in str(data)
        if action not in {"grade", "review"}:
            assert "private" not in data and PRIVATE not in str(data)
        out = self.respond(action, data)
        return dict(choices=[dict(message=dict(content=json.dumps(out)), finish_reason="stop")],
                    usage=dict(prompt_tokens=315, completion_tokens=110, prompt_cache_hit_tokens=42))

    def respond(self, action, data):
        ids = [s["id"] for s in data["sources"]]
        second = "P4" in ids
        if action == "plan":
            assert ids == (["P3", "P4"] if second else ["P1", "P2"])
            return dict(units=[dict(goal="重新绑定" if second else "共用列表", requires=[],
                                    source_ids=ids[-1:], priority="A", reason="解释列表的变化", task="预测结果")])
        assert ids == (["P4"] if second else ["P2"])
        if action == "lesson":
            if data["mode"] == "transfer":
                question = "共享队列 tasks 初值为空，alias 指向它。执行 alias.append(8)，tasks 中有什么？"
                solution = "追加修改同一份队列，因此 tasks 中有一个 8。"
            elif second:
                question = "a 指向 [4]，执行 b = a，再执行 b = []，此时 a 的值是什么？"
                solution = "b 获得了新的列表，a 仍指向 [4]。"
            else:
                question = "Python 3 打印什么？说明理由。\n```python\na = [1, 2]\nb = a\nb[0] = 9\nprint(a)\n```"
                solution = PRIVATE
            return dict(public=dict(explanation="先区分名字和对象，再观察每行改变了什么。",
                                    exercise=question, source_ids=ids),
                        private=dict(solution=solution, hints=["画出两条箭头。", "给每个格子编上序号。"],
                                     trap="把赋值误认为复制数据",
                                     criteria=[dict(id="R1", requirement="准确判断对象的状态", accept="同义表达")]))
        if action == "turn":
            text = data["student"]
            if text == "换个例子":
                return dict(action="explain", reply=SHOP, source_ids=ids)
            if text == "刚才谁是 b":
                assert SHOP in str(data["recent"])
                return dict(action="explain", reply="b 对应拿到同一链接的第二个人。", source_ids=ids)
            if text == "讲浅点，暂时不出题":
                assert "第二个人" in str(data["recent"])
                return dict(action="explain", reply="两人一起看同一张纸。", source_ids=ids)
            if text == "刚才为什么换成 9":
                return dict(action="explain", reply="赋值表达式右侧给出了替换值。", source_ids=ids)
            if text == "是那个吗":
                return dict(action="clarify", reply="你指哪一行？", source_ids=ids)
            if text in {"接着做", "先别告诉我，我想再试一次"}:
                return dict(action="resume", reply="继续想这道题，我先不提示。", source_ids=ids)
            if text == "能帮我一下吗":
                gap = data["to_verify"][-1]
                if gap["observed"] == COPY and "对象" in gap["check"]:
                    return dict(action="explain", reply="比较拿到同一个链接和复印一份的区别。", source_ids=ids)
                assert gap["observed"] == INDEX and "下标" in gap["check"]
                return dict(action="hint", reply="请在第一个格子上方先写下标 0。", source_ids=ids)
            if text == PREFERENCE:
                return dict(action="explain", reply="已经记下。", preference=text, source_ids=ids)
            if text == "我觉得你判错了":
                return dict(action="dispute", reply="先冻结这次判断。", source_ids=ids)
            if text == "先放着":
                return dict(action="defer", reply="这道暂时挂起。", source_ids=ids)
            if text == "换道题独立试试":
                return dict(action="practice", reply="换个应用场景。", source_ids=ids)
            if text == "请给我答案":
                return dict(action="solution", reply="来看解法。", source_ids=ids)
            return dict(action="answer", reply="", source_ids=ids)
        if action == "grade":
            assert set(data) == {"item", "answer", "sources"}
            if self.fail_grade:
                return {}
            answer = data["answer"]
            correct = answer in (CORRECT, "有一个 8", "[4]") and not self.misgrade
            focus = "核对下标对应的位置" if answer == INDEX else "核对赋值前后的对象数量"
            return dict(verdict="correct" if correct else "incorrect", focus="" if correct else focus,
                        feedback="对象的变化判断正确。" if correct else focus + "。",
                        checks=[dict(id="R1", status="met" if correct else "contradicted", quote=answer)])
        assert action == "review" and data["objection"] == "我觉得你判错了"
        return dict(decision="void" if data["blind_grade"]["verdict"] == "correct" else "pending",
                    reason="对照原答和原题重新核对。", repair="核对第一项。", source_ids=ids)


class Teaching(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(server, "DB", folder / "temporary.db"))
        self.enterContext(patch.dict(os.environ, AI_PROVIDER="offline", DEEPSEEK_API_KEY=""))
        self.enterContext(patch.object(providers, "HTTPSConnection", side_effect=AssertionError("network")))
        self.teacher = Teacher()
        self.enterContext(patch.object(providers.DeepSeekProvider, "request", side_effect=self.teacher.request))
        self.start()

    def start(self):
        sid = self.action("import", text=BOOK)["id"]
        self.uid = self.action("study", choice="deepseek", target=sid, guided=True, consent=True, last=4)["id"]
        self.move("plan")
        self.move("beginGuided")
        self.assertEqual(self.view()["followup"], "")

    def view(self):
        return server.classroom(self.uid)

    def action(self, action, **kw):
        return server.act(server.Command(action=action, token=uuid4(), **kw))

    def move(self, action, text="", **kw):
        return self.action(action, text=text, target=self.uid, revision=self.view()["revision"], **kw)

    def say(self, words):
        self.move("speak", words)

    def answer(self, words):
        self.say(words)
        self.assertEqual(self.view()["pendingAnswer"], words)
        self.move("assess")

    def test_two_followups_do_not_grade_or_overwrite_saved_draft(self):
        first = self.view()
        self.move("draft", DRAFT)
        self.move("aside")
        self.say("换个例子")
        self.say("刚才谁是 b")
        self.say("讲浅点，暂时不出题")
        self.move("pause")
        self.move("resume")
        self.say("接着做")
        view = self.view()
        self.assertEqual(view["draft"], DRAFT)
        self.assertFalse(view["aside"])
        self.assertEqual(view["version"], first["version"])
        self.assertEqual([action for action, _ in self.teacher.calls], ["plan", "lesson"] + ["turn"] * 4)
        self.assertNotIn(PRIVATE, str(view))
        self.answer(CORRECT)
        self.assertIn("受助完成", self.view()["evidence"][0]["tags"])

    def test_different_errors_and_independent_transfer(self):
        self.answer(COPY)
        self.say("能帮我一下吗")
        first = self.view()["evidence"][0]["events"][-1]
        self.assertEqual(first["action"], "explain")
        self.assertIn("复印", first["text"])
        self.start()
        self.answer(INDEX)
        self.say("能帮我一下吗")
        second = self.view()["evidence"][0]["events"][-1]
        self.assertEqual(second["action"], "hint")
        self.assertIn("下标 0", second["text"])
        self.say("换道题独立试试")
        self.move("advance")
        self.assertTrue(self.view()["blind"])
        self.assertIn("alias.append", self.view()["task"]["exercise"])
        self.answer("有一个 8")
        self.assertIn("本次独立完成", self.view()["evidence"][1]["tags"])

    def test_question_or_unclear_reference_is_not_a_guess(self):
        self.say("刚才为什么换成 9")
        self.say("是那个吗")
        self.assertFalse(self.view()["pendingAnswer"])
        self.assertFalse(any(event.get("verdict") for event in self.view()["evidence"][0]["events"]))
        self.assertEqual(self.view()["evidence"][0]["events"][-1]["action"], "clarify")
        self.answer("我猜是 3，对吗")
        self.assertEqual(self.teacher.calls[-1][1]["answer"], "我猜是 3，对吗")
        self.assertEqual(self.view()["evidence"][0]["events"][-1]["sequence"], 1)

    def test_different_subject_keeps_its_own_evidence_and_task(self):
        material = "标本卡上的编号按采集先后递增。没有登记日期时不能据此推出两次采集相隔的天数。"
        sid = self.action("import", text=material)["id"]
        self.uid = self.action("study", target=sid, choice="deepseek", guided=True, consent=True)["id"]

        def museum(action, data):
            self.assertEqual([s["text"] for s in data["sources"]], [material])
            if action == "plan":
                self.assertIn("其他学科", data["objective"])
                return dict(units=[dict(goal="读标本卡", task="区分顺序与日期", priority="A",
                                        reason="检查标本登记依据", source_ids=["P1"], requires=[])])
            if action == "lesson":
                self.assertFalse(data["recent"])
                return dict(public=dict(source_ids=["P1"], explanation="要核对记录就先看哪些栏有值。",
                                        exercise="两张卡编号连续，能断定它们是连续两天采集的吗？"),
                            private=dict(solution="不能，编号只反映先后关系。", trap="把顺序当成天数",
                                         hints=["哪一栏没有填？", "同一天也能采集多份。"],
                                         criteria=[dict(id="R1", requirement="分清是否能断定", accept="否")]))
            if action == "turn":
                return dict(action="answer", reply="", source_ids=["P1"])
            self.assertEqual((action, data["answer"]), ("grade", "不能"))
            return dict(verdict="correct", feedback="编号只告诉我们哪个在先。", focus="",
                        checks=[dict(id="R1", status="met", quote="不能")])

        with patch.object(self.teacher, "respond", side_effect=museum):
            self.move("plan")
            self.move("beginGuided")
            self.answer("不能")
        self.assertNotIn("Python", str(self.view()["transcript"]))
        self.assertIn("本次独立完成", self.view()["evidence"][0]["tags"])

    def test_correct_answer_crosses_a_section_without_manual_plan(self):
        self.answer(CORRECT)
        self.assertEqual(self.view()["followup"], "extend")
        self.move("extend")
        self.assertEqual(self.view()["followup"], "advance")
        self.move("advance")
        self.assertEqual(self.view()["title"], "重新绑定")
        self.assertIn("独立完成", self.teacher.calls[-1][1]["gap"])
        self.answer("[4]")
        self.assertEqual(self.view()["followup"], "finish")
        self.move("finish")
        self.assertEqual(len(self.view()["transcript"]), 2)
        self.assertTrue(self.view()["finished"])

    def test_no_automatic_reveal_and_explicit_solution_is_assisted(self):
        self.answer(COPY)
        self.answer(INDEX)
        self.say("先别告诉我，我想再试一次")
        self.assertEqual(self.view()["state"], "open")
        self.assertNotIn(PRIVATE, str(self.view()))
        self.say("请给我答案")
        self.assertIn(PRIVATE, str(self.view()["evidence"]))
        self.assertEqual(self.view()["state"], "shown")
        self.assertTrue(self.view()["assisted"])

    def test_failed_grade_keeps_pending_answer_and_deduplicates_replay(self):
        self.say(CORRECT)
        self.teacher.fail_grade = True
        self.assertRaises(Invalid, self.move, "assess")
        self.assertEqual(self.view()["pendingAnswer"], CORRECT)
        self.assertEqual(self.view()["evidence"][0]["events"], [])
        self.teacher.fail_grade = False
        cmd = server.Command(action="assess", token=uuid4(), target=self.uid, revision=self.view()["revision"])
        self.assertEqual(server.act(cmd), server.act(cmd))
        self.assertEqual(len(self.view()["evidence"][0]["events"]), 1)
        self.assertIsNone(self.view()["pendingAnswer"])

    def test_blind_review_adds_correction_without_rewriting_first_verdict(self):
        self.teacher.misgrade = True
        self.answer(CORRECT)
        self.teacher.misgrade = False
        self.say("我觉得你判错了")
        self.assertEqual(self.view()["followup"], "verify")
        self.assertIn("已冻结", self.view()["evidence"][0]["tags"][0])
        self.move("verify")
        self.assertEqual([a for a, d in self.teacher.calls[-3:]], ["grade", "review", "grade"])
        evidence = self.view()["evidence"][0]
        self.assertEqual(evidence["events"][0]["verdict"], "incorrect")
        self.assertEqual(evidence["events"][-1]["kind"], "更正判定")
        self.assertIn("本次独立完成", evidence["tags"])
        self.move("extend")
        recent = self.teacher.calls[-1][1]["recent"]
        self.assertIn(CORRECT, str(recent))
        self.assertNotIn("核对赋值前后的对象数量", str(recent))

    def test_chapter_jump_keeps_unsent_draft_out_of_next_plan(self):
        self.assertEqual(self.move("chapters")["chapters"], [{"number": 3, "title": "重新绑定"}])
        self.move("draft", DRAFT)
        self.move("chooseChapter", first=3)
        self.assertEqual(self.view()["followup"], "extend")
        self.assertEqual(len(self.teacher.calls), 2)
        self.move("extend")
        self.move("advance")
        self.assertIn(DRAFT, str(self.view()["evidence"][0]).replace("\\n", "\n"))
        self.assertIn("b = []", self.view()["task"]["exercise"])
        self.assertEqual(self.move("chapters")["chapters"][0]["number"], 1)

    def test_student_names_chapter_and_teacher_can_switch(self):
        respond = self.teacher.respond

        def select(action, data):
            if action == "turn":
                self.assertEqual(data["chapters"], ["P3 · 重新绑定"])
                return dict(action="switch", target=data["chapters"][0], reply="接着看重新绑定。", source_ids=["P2"])
            return respond(action, data)

        with patch.object(self.teacher, "respond", side_effect=select):
            self.say("直接讲重新绑定")
        self.assertEqual(self.view()["followup"], "extend")
        self.move("extend")
        self.move("advance")
        self.assertIn("b = []", self.view()["task"]["exercise"])

    def test_chapter_jump_cannot_extend_consent(self):
        sid = self.action("import", text=BOOK)["id"]
        self.uid = self.action("study", choice="deepseek", target=sid, guided=True, consent=True, last=2)["id"]
        self.move("plan")
        self.move("beginGuided")
        self.assertEqual(self.move("chapters")["chapters"], [])
        self.assertRaises(Invalid, self.move, "chooseChapter", first=3)
        self.move("revoke")
        self.assertRaises(Invalid, self.move, "chapters")
        self.assertEqual(len(self.teacher.calls), 4)

    def test_disputed_evidence_stays_frozen_during_next_section(self):
        self.answer(COPY)
        self.say("我觉得你判错了")
        self.move("verify")
        self.assertTrue(self.view()["canDefer"])
        self.say("先放着")
        self.move("extend")
        self.move("advance")
        self.assertIn("已冻结", self.view()["evidence"][0]["tags"][0])
        self.assertEqual(self.view()["title"], "重新绑定")

    def test_retain_last_deferred_answer_reopens_for_correction(self):
        self.answer(CORRECT)
        self.move("extend")
        self.move("advance")
        self.answer(COPY)
        self.say("我觉得你判错了")
        self.move("verify")
        self.move("defer")
        self.move("finish")
        calls = len(self.teacher.calls)
        self.move("resolveReview", first=1, choice="retain")
        self.assertFalse(self.view()["finished"])
        self.assertEqual(calls, len(self.teacher.calls))
        self.answer("[4]")
        self.assertIn("订正完成", self.view()["evidence"][1]["tags"])

    def test_reader_position_survives_drafts_but_not_new_tasks_or_deletion(self):
        revision = self.view()["revision"]
        self.move("position", first=390, choice="run")
        self.assertEqual(self.view()["revision"], revision)
        self.move("draft", DRAFT)
        stale = self.action("position", target=self.uid, revision=revision, first=5, choice="run")
        self.assertFalse(stale["saved"])
        self.assertEqual(self.view()["place"], 390)
        self.answer(CORRECT)
        self.assertIsNone(self.view()["place"])
        sid = self.action("import", text="翻页定位")["id"]
        self.action("position", target=sid, first=160, choice="source")
        self.assertEqual(server.material(sid)["place"], 160)
        self.action("deleteSource", target=sid)
        with closing(server.connect()) as db:
            self.assertFalse(db.execute("SELECT * FROM reading_positions").fetchall())

    def test_revoke_prevents_future_requests_and_preference_is_local_to_course(self):
        self.say(PREFERENCE)
        self.move("revoke")
        count = len(self.teacher.calls)
        self.assertRaises(Invalid, self.move, "speak", "换个例子", consent=True)
        self.assertEqual(len(self.teacher.calls), count)
        self.move("grant", consent=True)
        self.assertEqual(self.view()["preference"], PREFERENCE)
        old = self.uid
        self.start()
        self.assertEqual(self.view()["preference"], "")
        self.assertNotIn(PREFERENCE, str(self.teacher.calls[-1]))
        with closing(server.connect()) as db:
            self.assertEqual(server.get_run(db, old)["preference"], PREFERENCE)

    def test_explanation_only_does_not_invent_a_task_or_grade(self):
        sid = self.action("import", text=BOOK)["id"]
        self.uid = self.action("study", choice="deepseek", target=sid, guided=True, consent=True, last=4)["id"]
        respond = self.teacher.respond

        def lecture(action, data):
            if action == "plan" and data["sources"][0]["id"] == "P1":
                self.assertTrue(data["allow_explanation"])
                unit = respond(action, data)["units"][0]
                return dict(units=[unit | dict(priority="B", explanation=SHOP)])
            if action == "turn":
                self.assertEqual(data["state"], "reading")
                self.assertIn(SHOP, str(data["recent"]))
            return respond(action, data)

        with patch.object(self.teacher, "respond", side_effect=lecture):
            self.move("plan")
            self.assertEqual(self.view()["state"], "reading")
            self.move("readDraft", "刚才谁是 b")
            self.move("pause")
            self.move("resume")
            self.assertEqual(self.view()["readDraft"], "刚才谁是 b")
            self.say("刚才谁是 b")
            self.assertEqual(self.view()["evidence"], [])
            self.assertIn("第二个人", str(self.view()["talks"]))
            self.move("continueTalk")
            self.assertEqual(self.view()["followup"], "extend")
            self.move("extend")
            self.move("beginGuided")
            self.assertEqual(self.view()["title"], "重新绑定")
            self.assertEqual(self.view()["number"], 1)

    def test_park_last_blocked_unit_keeps_following_section(self):
        sid = self.action("import", text=BOOK)["id"]
        self.uid = self.action("study", choice="deepseek", target=sid, guided=True, consent=True, last=4)["id"]
        self.move("plan")
        with patch.object(self.teacher, "respond", return_value=dict(blocked="missing_source",need="请补充定义")):
            self.move("beginGuided")
        self.move("parkUnit")
        self.assertEqual(self.view()["followup"], "extend")
        self.move("extend")
        self.move("beginGuided")
        self.assertEqual(self.view()["title"], "重新绑定")
        self.assertEqual(self.view()["held"], ["共用列表"])

    def test_aside_does_not_block_new_question_or_leak_a_saved_draft(self):
        self.move("aside")
        self.move("asideDraft", DRAFT)
        self.move("skip")
        self.move("extend")
        self.move("advance")
        self.assertFalse(self.view()["aside"])
        self.assertEqual(self.view()["asideDraft"], "")
        self.assertIn(DRAFT, str(self.view()["evidence"][0]["events"][-1]["text"]))
        self.answer("[4]")
        self.assertEqual(self.view()["state"], "passed")
        self.assertEqual(self.view()["scope"]["first"], 1)
        self.assertEqual(self.view()["scope"]["end"], 4)

    def test_challenge_after_finish_preserves_previous_record(self):
        self.answer(CORRECT)
        self.move("extend")
        self.move("advance")
        self.answer("[4]")
        self.move("finish")
        self.move("challenge", "我觉得你判错了", first=1)
        self.assertEqual(self.view()["followup"], "verify")
        self.assertIn("已冻结", self.view()["evidence"][1]["tags"][0])
        self.assertIn("本次独立完成", self.view()["evidence"][0]["tags"])
        self.move("verify")
        self.assertTrue(self.view()["canDefer"])
        self.move("defer")
        self.assertEqual(self.view()["followup"], "finish")

    def test_summary_keeps_analogy_and_uncertainty_without_draft(self):
        self.answer(COPY)
        self.say("换个例子")
        for _ in range(6):
            self.say("是那个吗")
        context = self.teacher.calls[-1][1]
        self.assertNotIn(SHOP, str(context["recent"]))
        self.assertIn(SHOP, str(context["summary"]))
        self.assertNotIn(PRIVATE, str(context))
        report = self.view()["learning"]
        self.assertEqual(report["to_verify"][-1]["observed"], COPY)
        self.assertFalse(report["verified"])
        self.say("我觉得你判错了")
        report = self.view()["learning"]
        self.assertFalse(report["to_verify"])
        self.assertEqual(report["pending"][0]["step"], 1)

    def test_verified_new_attempt_replaces_only_its_original_gap(self):
        self.answer(INDEX)
        self.say("换道题独立试试")
        self.move("advance")
        self.answer("有一个 8")
        report = self.view()["learning"]
        self.assertFalse(report["to_verify"])
        self.assertIn("下标", report["verified"][-1]["from_check"])
        self.assertEqual(report["verified"][-1]["from_step"], 1)
        self.assertEqual(report["verified"][-1]["step"], 2)
        self.assertIn("已跳过", self.view()["evidence"][0]["tags"][0])

    def test_bounded_transfer_after_final_correction(self):
        sid = self.action("import", text=BOOK)["id"]
        self.uid = self.action("study", choice="deepseek", target=sid, guided=True, consent=True, last=2)["id"]
        self.move("plan")
        self.move("beginGuided")
        self.answer(COPY)
        self.answer(CORRECT)
        self.assertEqual(self.view()["followup"], "advance")
        self.move("advance")
        self.assertTrue(self.view()["blind"])
        self.assertNotIn("outline", self.view())
        self.answer("有一个 8")
        self.assertEqual(self.view()["followup"], "finish")
        self.assertFalse(self.view()["learning"]["to_verify"])
        self.assertEqual(self.view()["learning"]["verified"][0]["from_step"], 1)

    def test_diagnose_only_first_step_and_no_hint_before_attempt(self):
        sid = self.action("import", text=BOOK)["id"]
        self.uid = self.action("study", choice="deepseek", target=sid, guided=True, consent=True,
                               diagnose=True, last=4)["id"]
        self.move("plan")
        self.assertFalse(self.teacher.calls[-1][1]["allow_explanation"])
        self.move("beginGuided")
        self.assertTrue(self.view()["blind"])
        self.assertEqual(self.view()["transcript"][0]["task"]["explanation"], "")
        self.assertFalse(self.view()["sources"])
        self.answer(CORRECT)
        self.move("extend")
        self.move("advance")
        self.assertFalse(self.view()["blind"])

    def test_inline_rename_is_not_a_new_situation(self):
        from classroom.study import structure
        self.assertEqual(structure("设 a=[1]，令 b=a，此时 b[0] 是什么？"),
                         structure("设 x=[3]，令 y=x，此时 y[0] 是什么？"))
