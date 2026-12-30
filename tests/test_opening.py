"""P15 classroom incident. Only the HTTPS endpoint is synthetic in these desktop RPC tests."""
from contextlib import closing
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from classroom import desktop, pricing, providers, server
from contracts import validate


TEXT = "每有一个连接就为它保留一个专用线程，直到连接关闭。若 500 个连接均未断开，即使只有少量连接正在传输数据，也仍有 500 个专用线程占用资源。"
BOOK = "\n\n".join([
    "自写网络小记。客户端和服务器通过网络交换消息。", "主机名便于记忆设备。",
    "域名可以对应多个地址。", "端口可以区分同一台主机上的服务。",
    "接收端把等待读取的数据放在缓冲区。", "应用可以分多次读取一个消息。",
    "消息边界可以由长度字段指明。", "客户端提交请求后等候响应。",
    "队列里的请求需要等待处理。", "排队等待也会影响响应时间。",
    "记录到达时间有助于核对顺序。", "访问日志可以用于分析流量变化。",
    "测试环境中的数据要与正式数据分开。", "比较两个方案时要先统一测试条件。", TEXT,
])
UNIT = dict(goal="线程资源分配", priority="A", requires=[], task="判断专用线程占用", reason="估计资源需求",
            source_ids=["P15"])


def lesson(ids=None):
    return dict(public=dict(explanation="连接从建立到关闭经历一段时间，传输数据可能只占其中一小段。",
                            exercise="保持 30 个连接，其中仅 2 个传输数据，要为多少个连接保留专用线程？",
                            source_ids=["P15"] if ids is None else ids),
                private=dict(solution="30", hints=["看一下资源何时释放。", "先判断没有传输的连接是否已关闭。"],
                             trap="混淆正在传输与保持连接", criteria=[
                                 dict(id="R1", requirement="给出连接数量", accept="三十个或等价表述")]))


def envelope(value, finish="stop"):
    return json.dumps(dict(choices=[dict(finish_reason=finish, message=dict(
        content=value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)))],
        usage=dict(prompt_tokens=180, completion_tokens=42, prompt_cache_hit_tokens=100))).encode()


class Opening(unittest.TestCase):
    def rpc(self, path, **cmd):
        request = dict(id="5", path=path)
        if cmd:
            request["cmd"] = cmd
        return desktop.response(json.dumps(request))

    def ok(self, action, **kw):
        reply = self.rpc("action", action=action, token=str(uuid4()), **kw)
        self.assertEqual(reply["status"], 200, reply["data"].get("error"))
        return reply["data"]["id"]

    def view(self):
        return self.rpc("run/" + self.uid)["data"]

    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(server, "DB", directory / "temporary.sqlite3"))
        self.conn = self.enterContext(patch.object(providers, "HTTPSConnection")).return_value
        self.response = self.conn.getresponse.return_value
        self.response.status = 200
        self.response.read.return_value = json.dumps(dict(data=[dict(id=providers.MODEL)])).encode()
        self.assertEqual(self.rpc("model", action="connect", key="local-test-only", consent=True)["status"], 200)
        sid = self.ok("import", choice="网络小记.md", text=BOOK)
        self.uid = self.ok("study", target=sid, choice="deepseek", first=15, last=15, guided=True)
        self.assertEqual(self.view()["sources"][0]["text"], TEXT)
        self.assertEqual(self.view()["sources"][0]["id"], "P15")
        self.response.read.return_value = envelope(dict(units=[UNIT]))
        self.ok("plan", target=self.uid, revision=0, consent=True)
        self.conn.request.reset_mock()

    def begin(self):
        return self.rpc("action", action="beginGuided", token=str(uuid4()),
                        target=self.uid, revision=self.view()["revision"], consent=True)

    def test_p15_first_attempt_short_answer_is_also_a_condition(self):
        self.response.read.return_value = envelope(lesson())
        result = self.begin()
        self.assertEqual(result["status"], 200, result["data"].get("error"))
        self.assertEqual(self.conn.request.call_count, 1)
        self.assertNotIn("三十个或等价表述", str(self.view()))
        self.assertEqual(self.view()["task"]["exercise"], lesson()["public"]["exercise"])
        self.assertEqual([row["phase"] for row in self.view()["usage"]["calls"]], ["persisted", "persisted"])

    def test_repair_is_specific_and_never_replays_a_bad_answer(self):
        self.response.read.side_effect = [envelope(lesson(["P15", "P15"])), envelope(lesson())]
        result = self.begin()
        prompts = [json.loads(c.args[2])["messages"][0]["content"] for c in self.conn.request.call_args_list]
        self.assertIn('"source_ids":["P15"]', prompts[0])
        self.assertNotEqual(*prompts)
        self.assertIn("public.source_ids", prompts[1])
        self.assertIn("重复", prompts[1])
        self.assertNotIn("三十个或等价表述", prompts[1])
        self.assertEqual(result["status"], 200)

    def test_no_question_after_two_errors_then_retry_without_replanning(self):
        self.response.read.return_value = envelope(lesson(["P1"]))
        result = self.begin()
        self.assertEqual(result["status"], 400)
        self.assertIn("来源", result["data"]["error"])
        calls = self.view()["usage"]["calls"]
        self.assertEqual(calls[-1]["path"], "public.source_ids")
        self.assertEqual(calls[-1]["reason"], "unknown_source")
        self.assertEqual(calls[-1]["sources"], 1)
        with closing(server.connect()) as db:
            stored = server.get_run(db, self.uid)
            self.assertEqual(stored["steps"], [])
            self.assertEqual(stored["units"], [UNIT])
        self.response.read.return_value = envelope(lesson())
        self.assertEqual(self.begin()["status"], 200)
        self.assertEqual([c["action"] for c in self.view()["usage"]["calls"]],
                         ["plan", "lesson", "lesson", "lesson"])
        with closing(server.connect()) as db:
            self.assertEqual(len(server.get_run(db, self.uid)["steps"]), 1)

    def test_never_guess_a_source_or_accept_a_public_solution(self):
        leak = lesson()
        leak["public"]["explanation"] = "答案是 30。"
        repeated = lesson()
        repeated["private"]["criteria"] *= 2
        missing = lesson()
        del missing["public"]["source_ids"]
        long = lesson()
        long["public"]["explanation"] = "字" * 601
        extra = lesson()
        extra["public"]["sensitive_unknown_field"] = "private marker"
        cases = [
            (lesson([]), "missing_source", "public.source_ids"),
            (lesson(["P15", "P15"]), "duplicate_source", "public.source_ids"),
            (missing, "missing_source", "public.source_ids"),
            (leak, "solution_leak", "public.explanation"),
            (repeated, "duplicate_criterion", "private.criteria.id"),
            (long, "explanation_length", "public.explanation"),
            (extra, "extra_field", "public"),
            ("", "empty", "content"),
            (" \n ", "empty", "content"),
            ("not json", "invalid_json", "content"),
            ('{"public":2,"public":"private marker"}', "duplicate_key", ""),
            (dict(private=lesson()["private"]), "missing_field", "public"),
        ]
        for obj, reason, path in cases:
            with self.subTest(reason=reason):
                self.response.read.return_value = envelope(obj)
                result = self.begin()
                self.assertEqual(result["status"], 400)
                call = self.view()["usage"]["calls"][-1]
                self.assertEqual((call["reason"], call["path"]), (reason, path))
                self.assertEqual((call["retry"], call["http"], call["finish"]), (1, 200, "stop"))
                self.assertEqual(call["length"], len(json.loads(envelope(obj))["choices"][0]["message"]["content"]))
                with closing(server.connect()) as db:
                    self.assertFalse(server.get_run(db, self.uid)["steps"])
        payload = json.loads(self.conn.request.call_args.args[2])
        self.assertIn(TEXT, payload["messages"][1]["content"])
        for marker in ("private marker", "sensitive_unknown_field", "local-test-only", TEXT, "三十个或等价表述"):
            self.assertNotIn(marker, str(self.view()["usage"]))
            self.assertNotIn(marker, payload["messages"][0]["content"])
        for marker in ("自写网络小记", "local-test-only", "三十个或等价表述", "private marker"):
            self.assertNotIn(marker, payload["messages"][1]["content"])
        self.response.read.return_value = envelope(lesson(), "length")
        self.assertEqual(self.begin()["status"], 400)
        self.assertEqual(self.view()["usage"]["calls"][-1]["reason"], "truncated")
        self.assertEqual(self.view()["usage"]["calls"][-1]["finish"], "length")

    def test_valid_subset_and_lossless_wrapping(self):
        obj = lesson()
        obj["public"]["explanation"] = "字" * 301
        data = {"sources": [{"id": "P14"}, {"id": "P15"}]}
        self.assertEqual(validate("lesson", data, json.dumps(obj)), obj)
        wrapped = "\ufeff```json\n" + json.dumps(obj) + "\n```"
        self.response.read.return_value = envelope(wrapped)
        self.assertEqual(self.begin()["status"], 200)
        self.assertEqual(self.conn.request.call_count, 1)

    def test_list_success_does_not_hide_generation_errors_or_trigger_network_retries(self):
        for status, reason in ((401, "auth"), (402, "balance"), (422, "request"), (500, "service"),
                               (503, "service"), (504, "timeout"), (429, "rate_limit")):
            with self.subTest(status=status):
                self.conn.request.reset_mock()
                self.response.status = status
                self.assertEqual(self.begin()["status"], 400)
                row = self.view()["usage"]["calls"][-1]
                self.assertEqual((row["status"], row["http"]), (reason, status))
                self.assertIsNone(row["cost"])
                self.assertEqual(self.conn.request.call_count, 1)
        self.assertEqual(self.begin()["status"], 400)
        self.assertEqual(self.conn.request.call_count, 1)
        self.assertTrue(server.home()["configured"])

    def test_timeout_before_and_after_sending_then_bad_envelope(self):
        self.conn.connect.side_effect = TimeoutError()
        self.assertIn("尚未发出", self.begin()["data"]["error"])
        self.assertFalse(self.view()["usage"]["calls"][-1]["sent"])
        self.assertEqual(self.view()["usage"]["current"]["unknown"], 0)
        self.conn.request.assert_not_called()
        self.conn.connect.side_effect = None
        self.response.read.side_effect = TimeoutError("private marker")
        self.assertIn("结果未知", self.begin()["data"]["error"])
        self.assertTrue(self.view()["usage"]["calls"][-1]["sent"])
        self.assertEqual(self.view()["usage"]["current"]["unknown"], 1)
        self.response.read.side_effect = None
        self.response.read.return_value = b"not-a-response"
        self.assertEqual(self.begin()["status"], 400)
        last = self.view()["usage"]["calls"][-1]
        self.assertEqual(last["status"], "malformed")
        self.assertIsNone(last["cost"])
        self.assertNotIn("private marker", str(self.view()["usage"]))

    def test_missing_usage_does_not_discard_valid_lesson(self):
        body = json.loads(envelope(lesson()))
        del body["usage"]
        self.response.read.return_value = json.dumps(body).encode()
        self.assertEqual(self.begin()["status"], 200)
        usage = self.view()["usage"]
        self.assertEqual(usage["current"]["unknown"], 1)
        self.assertIsNone(usage["current"]["cost"])
        self.assertEqual(usage["calls"][-1]["status"], "ok")

    def test_rates_cache_breakdown_and_expiry(self):
        with patch("classroom.pricing.date") as clock:
            clock.today.return_value.isoformat.return_value = "2026-12-31"
            self.assertEqual(pricing.rates(server.DB.parent), pricing.FLASH)
            self.assertEqual(pricing.estimate(pricing.FLASH, (180, 42), 100), (25000, 50000))
            self.assertEqual(pricing.estimate(pricing.FLASH, (180, 42), None), (17160, 69600))
            clock.today.return_value.isoformat.return_value = "2027-04-01"
            self.assertIsNone(pricing.rates(server.DB.parent))
            self.response.read.return_value = envelope(lesson())
            self.assertEqual(self.begin()["status"], 200)
        self.assertIsNone(self.view()["usage"]["current"]["cost"])

    def test_revoke_before_body_rejects_inflight_result_and_retry(self):
        def revoke():
            self.ok("revoke", target=self.uid, revision=self.view()["revision"])
        self.conn.connect.side_effect = revoke
        self.response.read.return_value = envelope(lesson())
        self.assertEqual(self.begin()["status"], 400)
        self.conn.request.assert_not_called()
        self.assertFalse(self.view()["authorized"])
        receipt = self.view()["usage"]["calls"][-1]
        self.assertEqual((receipt["sent"], receipt["reason"]), (False, "cancelled"))
        self.assertEqual(self.begin()["status"], 400)
        self.conn.request.assert_not_called()

    def test_disconnecting_while_waiting_keeps_actual_tokens_but_discards_reply(self):
        def disconnect(*_args):
            self.rpc("model", action="disconnect")
            return envelope(lesson())
        self.response.read.side_effect = disconnect
        self.assertEqual(self.begin()["status"], 400)
        view = self.view()
        self.assertEqual(view["transcript"], [])
        receipt = view["usage"]["calls"][-1]
        self.assertEqual((receipt["sent"], receipt["reason"], receipt["input"]), (True, "cancelled", 180))

    def test_malformed_envelope_retains_known_usage_without_disclosing_error(self):
        self.response.read.return_value = json.dumps(dict(choices=[], note="private marker", usage=dict(
            prompt_tokens=90, completion_tokens=2, prompt_tokens_details=dict(cached_tokens=60)))).encode()
        result = self.begin()
        self.assertEqual(result["status"], 400)
        self.assertNotIn("private marker", str(result))
        row = self.view()["usage"]["calls"][-1]
        self.assertEqual((row["status"], row["hits"], row["input"]), ("malformed", 60, 90))
        self.assertNotIn("private marker", str(row))

    def test_waiting_whitespace_cannot_extend_the_deadline(self):
        with patch.object(providers, "Timer") as timer:
            def expire(*_args):
                timer.call_args.args[1](self.conn.sock)
                return b"  "
            self.response.read.side_effect = expire
            self.assertEqual(self.begin()["status"], 400)
            self.assertEqual(self.view()["usage"]["calls"][-1]["reason"], "timeout")
            self.conn.sock.shutdown.assert_called_once()
            self.assertEqual(self.conn.request.call_count, 1)
            timer.return_value.cancel.assert_called_once()
