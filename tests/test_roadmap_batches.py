"""Roadmap transactions, consent, billing and recovery with no external I/O."""
from contextlib import closing
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from classroom import pricing, providers, server
from classroom.engine import Invalid


class RoadmapBatches(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(server, "DB", directory / "test.db"))
        self.enterContext(patch.dict(os.environ, AI_PROVIDER="deepseek", DEEPSEEK_MODEL=providers.MODEL,
                                     DEEPSEEK_API_KEY="synthetic-only"))
        self.enterContext(patch.object(providers, "HTTPSConnection", side_effect=AssertionError("network")))
        self.enterContext(patch.object(providers.DeepSeekProvider, "complete", side_effect=self.respond))
        self.rates = directory / "rates.json"
        self.calls = []
        self.analyses = []
        self.interrupt = None
        self.invalid = 0

    def send(self, action, **fields):
        fields.setdefault("token", uuid4())
        return server.act(server.Command(action=action, **fields))["id"]

    def add(self, name="基础", count=1):
        text = "\n".join(f"# {name}{i}\n第{i}个例子。\n\n应分析的第二段" for i in range(count))
        return self.send("import", choice=name, text=text)

    def start(self, goal="开发岗", preview=None, consent=True):
        view = preview or server.roadmap_view()
        return self.send("mapStart", text=goal, choice=view["fingerprint"], consent=consent)

    def batch(self, uid, revision=0, consent=True, **fields):
        return self.send("mapBatch", target=uid, revision=revision, consent=consent, **fields)

    def ledger(self, action="roadmap"):
        with closing(server.connect()) as db:
            return db.execute("SELECT status, reserved FROM calls WHERE action=? ORDER BY rowid", (action,)).fetchall()

    def analyze_only(self):
        """Isolate the planning stage without seeding the cache or bypassing consent."""
        view = server.roadmap_view()
        if view["analysisBatches"]:
            uid = self.start("仅预分析", view)
            for revision in range(view["analysisBatches"]):
                self.batch(uid, revision)
            self.send("mapCancel", target=uid)
        self.assertEqual(server.roadmap_view()["analysisBatches"], 0)
        self.assertFalse(self.calls)

    def respond(self, action, prompt):
        self.assertIn(action, ("analyze", "roadmap"))
        data = json.loads(prompt[1]["content"])
        if action == "analyze":
            self.analyses.append(data)
            self.assertEqual(set(data), {"parts"})
            self.assertTrue(1 <= len(data["parts"]) <= 8)
            self.assertLessEqual(sum(len(p["text"]) for p in data["parts"]), 12000)
            self.assertTrue(all(set(p) == {"id", "title", "text"} for p in data["parts"]))
        else:
            self.calls.append(data)
        if self.interrupt:
            interrupt, self.interrupt = self.interrupt, None
            interrupt()
        if self.invalid:
            self.invalid -= 1
            return providers.Reply("{}", "stop", (100, 20))
        if action == "analyze":
            # The model may reorder answers. Quotes must still attach to the right chapters.
            parts = [dict(id=p["id"], concepts="数量变化", skills="说明计算过程", prerequisites="",
                          evidence=p["text"].split("\n\n")[0][:60]) for p in reversed(data["parts"])]
            return providers.Reply(json.dumps(dict(parts=parts)), "stop", (500, 120))
        rows = [dict(id=row["id"], priority="C" if row["course"] == "选读" else "A",
                     reason="演示依据", task="说明过程", requires=[]) for row in data["chapters"]]
        if data["context"]:
            rows[0]["requires"] = [data["context"][0]["id"]]
        return providers.Reply(json.dumps(dict(chapters=rows)), "stop", (300, 80))

    def test_preview_and_start_are_local_send_requires_consent_and_rates(self):
        self.assertRaises(Invalid, self.start)
        self.send("import", choice="目录", text="# 没有正文")
        self.assertRaises(Invalid, self.start)
        self.add()
        self.assertRaises(Invalid, self.start, consent=False)
        with patch.dict(os.environ, DEEPSEEK_API_KEY=""):
            self.assertRaises(Invalid, self.start)
        uid = self.start()
        self.assertRaises(Invalid, self.batch, uid, consent=False)
        self.rates.write_text("{}", encoding="utf-8")
        self.assertRaises(Invalid, self.batch, uid)
        self.assertRaises(Invalid, self.start)
        self.assertFalse(self.calls)
        self.assertFalse(self.analyses)
        self.assertFalse(self.ledger())
        self.assertFalse(self.ledger("analyze"))

    def test_interleaving_and_no_partial_publication_or_private_payloads(self):
        self.add("基础", 40)
        self.add("选读", 2)
        self.send("import", choice="受阻", text="```\n无法使用的代码")
        view = server.roadmap_view()
        analyze = view["analysisBatches"]
        self.assertEqual(analyze, 6)
        self.assertEqual((view["batches"], view["planBatches"], len(view["catalog"])),
                         (analyze + 3, 3, 43))
        uid = self.start()
        for revision in range(view["batches"]):
            part = server.roadmap_view()
            self.assertEqual(part["completed"], max(0, revision - analyze))
            self.assertEqual(part["analysisBatches"], max(0, analyze - revision))
            self.assertEqual(part["rows"], [])
            self.assertFalse(part["goal"])
            token = uuid4()
            self.assertEqual(self.batch(uid, revision, token=token), uid)
            self.assertEqual(self.batch(uid, revision, token=token), uid)
            self.assertEqual(len(self.analyses), min(revision + 1, analyze))
            self.assertEqual(len(self.calls), max(0, revision + 1 - analyze))
        done = server.roadmap_view()
        self.assertEqual((done["id"], done["goal"]), (uid, "开发岗"))
        parts = [p for call in self.analyses for p in call["parts"]]
        self.assertCountEqual([p["title"] for p in parts if "无法使用的代码" not in p["text"]],
                              [r["title"] for r in view["catalog"] if "issue" not in r])
        self.assertEqual(sum("无法使用的代码" in p["text"] for p in parts), 1)
        self.assertEqual(sum("应分析的第二段" in p["text"] for p in parts), 42)
        self.assertNotIn("synthetic-only", str(self.analyses))
        self.assertEqual([c["action"] for c in done["usage"]["calls"]],
                         ["analyze"] * analyze + ["roadmap"] * 3)
        self.assertEqual(done["usage"]["limit"], 2 * view["batches"])
        self.assertEqual([len(c["chapters"]) for c in self.calls], [20, 20, 2])
        self.assertEqual([c["course"] for c in self.calls[0]["chapters"][:4]], ["基础", "选读"] * 2)
        current = [c for call in self.calls for c in call["chapters"]]
        self.assertCountEqual([c["id"] for c in current], [r["id"] for r in view["catalog"] if "issue" not in r])
        self.assertTrue(all(set(c) == {"id", "course", "title", "analysis"} for c in current))
        by_title = {p["title"]: p["text"] for p in parts}
        for c in current:
            quote = by_title[c["title"]].split("\n\n")[0]
            self.assertEqual(c["analysis"], [dict(concepts="数量变化", skills="说明计算过程",
                                                   prerequisites="", evidence=quote)])
        self.assertTrue(all({"sample", "parts", "analysis"}.isdisjoint(r) for r in done["rows"]))
        self.assertEqual(len(done["rows"]), 43)
        self.assertEqual(sum("issue" in r for r in done["rows"]), 1)
        self.assertFalse(self.calls[0]["context"])
        for call in self.calls[1:]:
            self.assertTrue(call["context"])
            self.assertLessEqual(len(call["context"]), 32)
            self.assertTrue(all({"sample", "parts", "analysis"}.isdisjoint(c)
                                and c["priority"] != "C" for c in call["context"]))
        payload = json.dumps(self.calls, ensure_ascii=False)
        for private in ("应分析的第二段", "无法使用的代码", "synthetic-only"):
            self.assertNotIn(private, payload)

    def test_retry_and_token_replay_charge_only_once_per_attempt(self):
        self.add()
        self.analyze_only()
        preview, token = server.roadmap_view(), uuid4()
        uid = self.start(preview=preview)
        self.invalid = 1
        self.assertEqual(self.batch(uid, token=token), uid)
        self.assertEqual(self.batch(uid, token=token), uid)
        self.assertRaises(Invalid, self.batch, uid)
        self.assertEqual(len(self.calls), 2)
        usage = server.roadmap_view()["usage"]
        self.assertEqual([r["status"] for r in usage["calls"]], ["invalid", "ok"])
        self.assertEqual([r["retry"] for r in usage["calls"]], [0, 1])
        self.assertEqual((usage["limit"], usage["budget"]), (2, preview["budget"]))
        self.assertGreater(usage["budget"], 0)
        total = sum(pricing.estimate(preview["prices"], *pair) for pair in ((100, 20), (300, 80)))
        self.assertEqual(usage["reserved"], total / pricing.CENT)
        self.assertLessEqual(usage["reserved"], usage["budget"])

    def test_invalid_reply_that_consumed_the_budget_cannot_trigger_paid_retry(self):
        self.add()
        self.analyze_only()
        uid = self.start()
        # Simulate unexpectedly high metered input. A retry would exceed the confirmed budget.
        reply = providers.Reply("{}", "stop", (300_000, 50))
        with patch.object(providers.DeepSeekProvider, "complete", return_value=reply) as provider:
            with self.assertRaisesRegex(Invalid, "预算"):
                self.batch(uid)
            provider.assert_called_once()
        self.assertEqual(len(self.ledger()), 1)
        self.assertFalse(server.roadmap_view()["rows"])

    def test_network_failure_keeps_reservation_and_honors_attempt_cap(self):
        self.add()
        self.analyze_only()
        uid = self.start()

        def timeout():
            raise providers.TransportError("network", "连接中断")

        for _ in range(2):
            self.interrupt = timeout
            self.assertRaises(providers.TransportError, self.batch, uid)
        self.assertRaises(Invalid, self.batch, uid)
        self.assertEqual(len(self.calls), 2)
        self.assertTrue(all(status == "network" and amount > 0 for status, amount in self.ledger()))
        self.assertIsNone(server.roadmap_view()["id"])

    def test_cancel_during_generation_rejects_late_result_and_inhibits_retry(self):
        self.add()
        self.analyze_only()
        for invalid in (0, 1):
            uid = self.start()

            def cancel():
                status, amount = self.ledger()[-1]
                self.assertEqual(status, "waiting")
                self.assertGreater(amount, 0)
                self.send("mapCancel", target=uid)

            self.invalid = invalid
            self.interrupt = cancel
            self.assertRaises(Invalid, self.batch, uid)
            self.assertRaises(Invalid, self.batch, uid)
            self.assertFalse(server.roadmap_view()["rows"])
        self.assertEqual(len(self.calls), 2)
        self.assertEqual([s for s, _ in self.ledger()], ["ok", "invalid"])

    def test_failed_replan_retains_previous_map_and_resumes_only_validated_batches(self):
        self.add(count=21)
        self.analyze_only()
        first = self.start()
        self.batch(first)
        self.batch(first, 1)
        second = self.start("测试岗")
        self.batch(second)
        self.assertRaises(Invalid, self.batch, second, 0)
        self.invalid = 2
        self.assertRaises(Invalid, self.batch, second, 1)
        view = server.roadmap_view()
        self.assertEqual((view["id"], view["goal"]), (first, "开发岗"))
        self.assertEqual((view["draftGoal"], view["completed"]), ("测试岗", 1))
        resumed = self.start("测试岗")
        self.assertNotEqual(resumed, second)
        self.assertRaises(Invalid, self.batch, second, 1)
        self.assertRaises(Invalid, self.batch, resumed, 1)
        self.batch(resumed, 0)
        self.assertEqual([len(c["chapters"]) for c in self.calls], [20, 1, 20, 1, 1, 1])
        self.assertEqual(self.calls[-1], self.calls[-2])
        final = server.roadmap_view()
        self.assertEqual(final["id"], resumed)
        usage = final["usage"]
        self.assertEqual((usage["pastCalls"], len(usage["calls"]), usage["limit"]), (3, 1, 2))
        history = self.ledger()[2:5]
        self.assertEqual(usage["pastCost"], sum(amount for _, amount in history) / pricing.CENT)
        self.assertEqual(server.planner_view()["prefs"]["goal"], "测试岗")

    def test_changed_draft_goal_or_import_discards_cached_batches(self):
        self.add(count=21)
        self.analyze_only()
        uid = self.start()
        self.batch(uid)
        changed = self.start("运维岗")
        self.assertEqual(server.roadmap_view()["completed"], 0)
        self.batch(changed)
        preview = server.roadmap_view()
        self.add("另一份资料")
        self.assertEqual(server.roadmap_view()["completed"], 0)
        self.assertRaises(Invalid, self.batch, changed, 1)
        self.assertRaises(Invalid, self.start, preview=preview)
        self.assertEqual(len(self.calls), 2)

    def test_price_change_after_preview_requires_a_fresh_confirmation(self):
        self.add()
        self.analyze_only()
        old = server.roadmap_view()
        uid = self.start(preview=old)
        rates = {providers.MODEL: {"input": "1.00", "output": "2.00"}}
        self.rates.write_text(json.dumps(rates), encoding="utf-8")
        self.assertRaises(Invalid, self.batch, uid)
        self.assertRaises(Invalid, self.start, preview=old)
        self.assertFalse(self.calls)
        updated = server.roadmap_view()
        self.assertGreater(updated["budget"], old["budget"])
        self.batch(self.start(preview=updated))
        usage = server.roadmap_view()["usage"]
        self.assertEqual(usage["prices"], updated["prices"])
        self.assertEqual(usage["reserved"], pricing.estimate(updated["prices"], 300, 80) / pricing.CENT)

    def test_goal_change_during_generation_cannot_overwrite_preferences(self):
        self.add()
        self.analyze_only()
        uid = self.start()
        self.interrupt = lambda: self.send("preferences", revision=server.planner_view()["revision"],
                                            text=json.dumps(dict(goal="新目标")))
        self.assertRaises(Invalid, self.batch, uid)
        view = server.roadmap_view()
        self.assertEqual(view["goal"], "新目标")
        self.assertFalse(view["rows"])

    def test_material_changed_during_invalid_reply_must_not_send_retry(self):
        self.add()
        self.analyze_only()
        uid = self.start()
        self.invalid = 1
        self.interrupt = lambda: self.add("另一门课")
        self.assertRaises(Invalid, self.batch, uid)
        self.assertEqual(len(self.calls), 1)
        self.assertFalse(server.roadmap_view()["rows"])

    def test_replacement_version_invalidates_route_and_delete_clears_active_and_draft(self):
        self.add()
        self.analyze_only()
        self.batch(self.start())
        sid = self.add()
        stale = server.roadmap_view()
        self.assertTrue(stale["stale"])
        self.assertFalse(stale["rows"])
        second = self.start(preview=stale)
        for revision in range(stale["batches"]):
            self.batch(second, revision)
        self.assertEqual(server.roadmap_view()["id"], second)
        replacement = self.start("新目标")
        self.interrupt = lambda: self.send("deleteSource", target=sid)
        self.assertRaises(Invalid, self.batch, replacement)
        view = server.roadmap_view()
        self.assertFalse(view["rows"])
        self.assertEqual([r["version"] for r in view["catalog"]], [1])
        with closing(server.connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM roadmaps").fetchone()[0], 0)
