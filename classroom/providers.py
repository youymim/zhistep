"""Bounded DeepSeek transport and an offline, deliberately narrow teaching fixture."""
from dataclasses import dataclass
from http.client import HTTPSConnection, HTTPException
import json
import os

from . import computing, stamps
from .credentials import DATABASE, key_store, valid_key
from .engine import Invalid, require

MODEL = "deepseek-flash"
MAX_OUTPUT = 1800
TIMEOUT = 25


@dataclass
class Reply:
    content: str
    finish: str
    tokens: tuple[int, int] | None = None


def _has_environment():
    return (os.getenv("AI_PROVIDER") == "deepseek"
            and os.getenv("DEEPSEEK_MODEL", MODEL) == MODEL
            and valid_key(os.getenv("DEEPSEEK_API_KEY", "").strip()))


def configured(directory=DATABASE.parent):
    keys = key_store(directory)
    with keys.lock:
        return bool(keys.key) if keys.mode else _has_environment()


def model_status(directory):
    keys = key_store(directory)
    with keys.lock:
        environment = _has_environment()
        return dict(configured=configured(directory), model=dict(
            name=MODEL, mode=keys.mode or ("environment" if environment else "off"),
            environment=environment, canRemember=keys.can_remember))


def change_model(data, directory):
    """A new key becomes active only after a successful, explicitly requested probe."""
    require(isinstance(data, dict), "模型设置格式无效。")
    keys = key_store(directory)
    revision = keys.revision
    if data == {"action": "disconnect"}:
        keys.replace(revision)
    else:
        require(data.get("action") == "connect" and data.get("consent") is True
                and not data.keys() - {"action", "key", "remember", "consent"},
                "请先确认向 DeepSeek 查询模型列表。")
        key, remember = data.get("key"), data.get("remember", False)
        require(valid_key(key), "请粘贴完整的 DeepSeek API 密钥，勿包含空格或换行。")
        require(type(remember) is bool and (not remember or keys.can_remember),
                "此设备仅支持本次运行使用。")
        DeepSeekProvider(directory=directory).probe(key)
        keys.replace(revision, key, remember)
    return model_status(directory)


class TransportError(Invalid):
    def __init__(self, category, message):
        self.category = category
        super().__init__(message)


class DeepSeekProvider:
    model = MODEL

    def __init__(self, max_output=MAX_OUTPUT, timeout=TIMEOUT, *, directory=DATABASE.parent):
        self.directory = directory
        self.max_output = max_output
        self.timeout = timeout

    def request(self, payload=None, *, candidate=None):
        keys = key_store(self.directory)
        with keys.lock:
            if candidate is None and not configured(self.directory):
                raise TransportError("unconfigured", "请先在「模型设置」接入 DeepSeek，再继续本课。")
            key = candidate or keys.key or os.environ["DEEPSEEK_API_KEY"].strip()
        # A fixed HTTPS origin, no redirects, proxies, or logging of server bodies.
        conn = HTTPSConnection("api.deepseek.com", timeout=self.timeout)
        headers = {"Authorization": "Bearer " + key,
                   "Content-Type": "application/json"}
        try:
            if payload is None:
                conn.request("GET", "/models", headers=headers)
            else:
                conn.request("POST", "/chat/completions", json.dumps(payload).encode(), headers)
            response = conn.getresponse()
            if response.status in (401, 403):
                raise TransportError("auth", "认证失败，请检查本机密钥和模型权限。")
            if response.status == 402:
                raise TransportError("balance", "供应商余额不足，已停止调用。")
            require(response.status == 200, f"模型服务异常（{response.status}），请稍后再试。")
            data = json.loads(response.read(1_000_000))
            require(isinstance(data, dict), "无法读取模型列表。" if payload is None else "模型响应异常，可能已产生费用。")
            return data
        except (ValueError, OSError, HTTPException, RecursionError):
            if payload is None:
                raise TransportError("network", "无法读取模型列表，请检查网络后重试。") from None
            raise TransportError("network", "连接超时或响应异常，可能已产生费用，请核对用量后再试。") from None
        finally:
            conn.close()

    def probe(self, candidate=None):
        models = self.request(candidate=candidate).get("data")
        require(isinstance(models, list) and any(isinstance(m, dict) and m.get("id") == MODEL
                                                 for m in models), "连接成功，但模型不可用。")

    def complete(self, action, messages):
        data = self.request(dict(model=MODEL, messages=messages, max_tokens=self.max_output,
                                 thinking={"type": "disabled"}, response_format={"type": "json_object"}))
        try:
            row = data["choices"][0]
            tokens = data["usage"]["prompt_tokens"], data["usage"]["completion_tokens"]
            require(all(type(t) is int and 0 <= t <= 1_000_000_000 for t in tokens) and tokens[0] > 0,
                    "用量异常，可能已产生费用，请核对账单。")
            return Reply(row["message"]["content"], row["finish_reason"], tokens)
        except (KeyError, TypeError, IndexError):
            raise TransportError("malformed", "模型响应不完整，可能已产生费用。") from None


class FakeProvider:
    model = "offline-1"
    adapters = (computing, stamps)

    def complete(self, action, messages):
        data = json.loads(messages[1]["content"])
        return Reply(json.dumps(getattr(self, action)(data), ensure_ascii=False), "stop")

    def plan(self, data):
        units = []
        for source in data["sources"]:
            for adapter in self.adapters:
                unit = adapter.goal(source)
                if unit:
                    units.append(unit | dict(priority="A", reason="离线规则练习，按典型任务练习一次。"))
                    break
            if len(units) == 3:
                break
        require(units, "未识别到支持的练习。请参考资料页的整数更新或印章兑换示例。")
        return {"units": units}

    def adapter(self, data):
        # Resolve from the same frozen excerpt, independent of editable goal text.
        source = data["sources"][0]
        for adapter in self.adapters:
            if adapter.goal(source):
                return adapter
        raise Invalid("选段无法用于离线练习。")

    def lesson(self, data):
        return self.adapter(data).lesson(data)

    def grade(self, data):
        return self.adapter(data).grade(data)

    def clarify(self, data):
        return dict(reply=self.adapter(data).clarify(),
                    source_ids=data["public"]["source_ids"], help="assisted")

    def review(self, data):
        return dict(decision="pending", reason="离线规则无法理解异议。请人工核实题意。",
                    source_ids=data["item"]["public"]["source_ids"], repair=self.adapter(data).repair())
