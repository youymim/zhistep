"""Model setup uses synthetic keys and a stubbed HTTPS transport only."""

import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi import Request

from classroom import desktop, providers, server
from classroom.credentials import KeyStore
from classroom.engine import Invalid


class ModelTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(server, "DB", folder / "data.sqlite3"))
        self.keys = providers.key_store(folder)
        self.enterContext(patch.dict(os.environ, AI_PROVIDER="offline", DEEPSEEK_API_KEY="",
                                     DEEPSEEK_MODEL=providers.MODEL))
        self.transport = self.enterContext(patch.object(providers, "HTTPSConnection"))
        self.connection = self.transport.return_value
        self.response = self.connection.getresponse.return_value
        self.response.status = 200
        self.response.read.return_value = json.dumps({"data": [{"id": providers.MODEL}]}).encode()
        self.payload = dict(action="connect", key="dummy-local-only", consent=True)

    def change_model(self, payload):
        return providers.change_model(payload, server.DB.parent)

    def action(self, action, **fields):
        return server.act(server.Command(token=uuid4(), action=action, **fields))

    def test_probe_connect_reconnect_and_forget_without_storage(self):
        self.assertFalse(server.home()["configured"])
        self.transport.assert_not_called()
        reply = desktop.response(json.dumps(dict(id="1", path="model", cmd=self.payload)))
        self.assertEqual(reply["data"]["model"]["mode"], "session")
        self.transport.assert_called_once_with("api.deepseek.com", timeout=providers.TIMEOUT)
        self.connection.request.assert_called_once_with(
            "GET", "/models", headers={"Authorization": "Bearer dummy-local-only",
                                       "Content-Type": "application/json"})
        self.assertTrue(server.home()["configured"])
        self.assertNotIn(self.payload["key"], json.dumps([reply, server.home()]))
        self.assertNotIn(self.payload["key"].encode(), server.DB.read_bytes())
        self.assertFalse(self.keys.path.exists())
        self.assertEqual(os.environ["DEEPSEEK_API_KEY"], "")
        desktop.dispatch("model", self.payload | {"key": "other-dummy-key"})
        self.action("probe", consent=True)
        self.assertEqual(self.connection.request.call_args.kwargs["headers"]["Authorization"],
                         "Bearer other-dummy-key")
        self.response.read.return_value = json.dumps({
            "choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 2, "completion_tokens": 1}
        }).encode()
        providers.DeepSeekProvider(directory=server.DB.parent).complete("plan", [])
        method, path, body, headers = self.connection.request.call_args.args
        self.assertEqual((method, path), ("POST", "/chat/completions"))
        self.assertEqual(headers["Authorization"], "Bearer other-dummy-key")
        self.assertNotIn(b"other-dummy-key", body)
        self.assertFalse(desktop.dispatch("model", {"action": "disconnect"})["configured"])
        self.assertRaises(Invalid, self.action, "probe", consent=True)
        self.assertEqual(self.transport.call_count, 4)

    def test_rejected_or_cancelled_input_never_contacts_provider(self):
        for fields in [{"key": "invalid\r\nheader"}, {"key": ""}, {"key": "密钥无效"},
                       {"consent": 1}, {"consent": False}, {"remember": "false"},
                       {"url": "https://example.invalid"}]:
            request = dict(id="1", path="model", cmd=self.payload | fields)
            reply = desktop.response(json.dumps(request))
            self.assertEqual(reply["status"], 400)
            self.assertNotIn(self.payload["key"], json.dumps(reply))
        with patch.object(self.keys, "can_remember", False):
            self.assertRaises(Invalid, self.change_model, self.payload | {"remember": True})
        self.transport.assert_not_called()

    def test_bad_web_json_never_echoes_the_credential(self):
        async def receive():
            return {"type": "http.request", "body": json.dumps(self.payload).encode()[:-1]}
        request = Request({"type": "http", "method": "POST"}, receive)
        result = asyncio.run(server.model_settings(request))
        self.assertEqual(result.status_code, 400)
        self.assertNotIn(self.payload["key"].encode(), result.body)
        self.transport.assert_not_called()

    def test_failed_probe_preserves_existing_configuration(self):
        os.environ.update(AI_PROVIDER="deepseek", DEEPSEEK_API_KEY="existing-dummy")
        self.assertEqual(server.home()["model"]["mode"], "environment")
        self.response.status = 401
        self.assertRaisesRegex(Invalid, "认证失败", self.change_model, self.payload)
        self.response.status = 200
        self.response.read.return_value = b'{"data": []}'
        self.assertRaisesRegex(Invalid, "模型不可用", self.change_model, self.payload)
        self.assertEqual(server.home()["model"]["mode"], "environment")
        self.assertFalse(self.change_model({"action": "disconnect"})["configured"])
        self.assertEqual(os.environ["DEEPSEEK_API_KEY"], "existing-dummy")

    def test_disconnect_overrides_pending_probe_without_charging_future_actions(self):
        def disconnect(*args):
            self.change_model({"action": "disconnect"})
            return self.response.read.return_value
        self.response.read.side_effect = disconnect
        self.assertRaisesRegex(Invalid, "模型设置已更新", self.change_model, self.payload)
        self.assertFalse(providers.configured(server.DB.parent))
        source = self.action("import", text="一条示例材料。")["id"]
        course = self.action("study", choice="deepseek", target=source, budget=10, limit=1)["id"]
        self.assertRaisesRegex(Invalid, "模型设置", self.action, "plan",
                               target=course, revision=0, consent=True)
        usage = server.classroom(course)["usage"]
        self.assertEqual(usage["reserved"], 0)
        self.assertEqual(usage["calls"], [])
        self.transport.assert_called_once()

    def test_windows_saved_key_lifecycle(self):
        if os.name != "nt":
            # Exercise file management on other platforms with an opaque stand-in.
            def transform(data, *, decrypt=False):
                if decrypt and data != b"protected":
                    raise ValueError
                return self.payload["key"].encode() if decrypt else b"protected"
            self.enterContext(patch.object(KeyStore, "can_remember", True))
            self.enterContext(patch("classroom.credentials._dpapi", side_effect=transform))
        path = self.keys.path
        result = self.change_model(self.payload | {"remember": True})
        self.assertEqual(result["model"]["mode"], "saved")
        self.assertNotIn(self.payload["key"].encode(), path.read_bytes())
        self.assertEqual(KeyStore(path.parent).key, self.payload["key"])
        path.write_bytes(b"corrupt")
        self.assertEqual(KeyStore(path.parent).mode, "locked")
        self.change_model({"action": "disconnect"})
        self.assertFalse(path.exists())
