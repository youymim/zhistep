"""Bounded DeepSeek transport and an offline, deliberately narrow teaching fixture."""
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from http.client import HTTPSConnection, HTTPException
import json
import math
import os
from socket import SHUT_RDWR
from threading import Event, Lock, Timer
import time

from contracts import unique

from . import computing, stamps
from .credentials import DATABASE, key_store, valid_key
from .engine import Invalid, require

MODEL = "deepseek-flash"
MAX_OUTPUT = 3072
TIMEOUT = 45


@dataclass
class Reply:
    content: str
    finish: str
    tokens: tuple[int | None, int | None] | None = None
    cache_hits: int | None = None
    matching_rate: bool = True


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
    def __init__(self, category, message, *, http=None, sent=True, delay=0, tokens=None, hits=None,
                 matching_rate=True):
        self.category = category
        self.http, self.sent, self.delay = http, sent, delay
        self.tokens, self.cache_hits = tokens, hits
        self.matching_rate = matching_rate
        super().__init__(message)


def retry_delay(value):
    # Retry-After permits a UTC HTTP date as well as delay-seconds. Only the
    # bounded numerical delay is retained; never store or echo the raw header.
    seconds = 15
    if isinstance(value, str) and len(value) <= 100:
        value = value.strip()
        if value.isascii() and value.isdecimal():
            seconds = int(value)
        else:
            try:
                when = parsedate_to_datetime(value)
                if when.tzinfo is not None:
                    seconds = math.ceil(when.timestamp() - time.time())
            except (ValueError, TypeError, OverflowError, OSError):
                pass
    return min(3600, max(5, seconds))


def response_status(response):
    status = response.status
    if status == 200:
        return
    if status in (401, 403):
        raise TransportError("auth", "认证失败，请检查本机密钥和模型权限。", http=status)
    if status == 402:
        raise TransportError("balance", "DeepSeek 余额不足，请核对账户后重试。", http=status)
    if status == 429:
        seconds = retry_delay(response.getheader("Retry-After"))
        raise TransportError("rate_limit", f"DeepSeek 请求过于频繁，请在 {seconds} 秒后重试。",
                             http=status, delay=seconds)
    if status in (408, 504):
        raise TransportError("timeout", "服务响应超时，结果未知，请稍后重试。", http=status)
    if 400 <= status < 500:
        raise TransportError("request", f"DeepSeek 未接受请求（{status}），请检查模型与请求格式。", http=status)
    raise TransportError("service", f"DeepSeek 服务暂不可用（{status}），请稍后重试。", http=status)


def metered_tokens(usage):
    """Retain each known count. Never infer a missing count from the prompt or response."""
    if not isinstance(usage, dict):
        return None, None
    inputs, outputs = usage.get("prompt_tokens"), usage.get("completion_tokens")
    if type(inputs) is not int or not 0 < inputs <= 1_000_000_000:
        inputs = None
    if type(outputs) is not int or not 0 <= outputs <= 1_000_000_000:
        outputs = None
    if inputs is None:
        return ((None, outputs) if outputs is not None else None), None
    counts = [usage.get("prompt_cache_hit_tokens")]
    details = usage.get("prompt_tokens_details")
    if isinstance(details, dict):
        counts.append(details.get("cached_tokens"))
    misses = usage.get("prompt_cache_miss_tokens")
    if misses is not None:
        counts.append(inputs - misses if type(misses) is int else -1)
    supplied = [v for v in counts if v is not None]
    # Conflicting cache counters warrant a wider estimate, not a fabricated split.
    valid = supplied and all(type(v) is int and 0 <= v <= inputs and v == supplied[0] for v in supplied)
    return (inputs, outputs), supplied[0] if valid else None


class DeepSeekProvider:
    model = MODEL

    def __init__(self, max_output=MAX_OUTPUT, timeout=TIMEOUT, *, directory=DATABASE.parent):
        self.directory = directory
        self.max_output = max_output
        self.timeout = timeout
        self.key_revision = key_store(directory).revision
        self.check_active = None
        self.cancelled = Event()
        self._lock = Lock()
        self._socket = None

    def cancel(self):
        with self._lock:
            self.cancelled.set()
            if self._socket is not None:
                try:
                    self._socket.shutdown(SHUT_RDWR)
                except OSError:
                    pass

    def check_revision(self):
        # A second process cannot interrupt this socket, but it can invalidate
        # the persistent revision while the network request is in flight.
        if self.check_active and not self.cancelled.is_set():
            try:
                self.check_active()
            except Invalid:
                self.cancelled.set()

    def check_cancelled(self, sent, **fields):
        if self.cancelled.is_set():
            effect = "已发请求可能计费，请核对账单。" if sent else "请求尚未发出。"
            raise TransportError("cancelled", "课堂已更新，已停止本次请求。" + effect, sent=sent, **fields)

    def request(self, payload=None, *, candidate=None):
        keys = key_store(self.directory)
        with keys.lock:
            if candidate is None and not configured(self.directory):
                raise TransportError("unconfigured", "请先在「模型设置」接入 DeepSeek，再继续本课。", sent=False)
            key = candidate or keys.key or os.environ["DEEPSEEK_API_KEY"].strip()
        # A fixed HTTPS origin, no redirects, proxies, or logging of server bodies.
        headers = {"Authorization": "Bearer " + key,
                   "Content-Type": "application/json"}
        sent, status = False, None
        conn = watchdog = None
        expired = Event()

        def interrupt(sock):
            # An idle timeout alone never expires if a provider keeps sending
            # whitespace during generation. Interrupt the actual TLS socket.
            expired.set()
            try:
                sock.shutdown(SHUT_RDWR)
            except OSError:
                pass

        try:
            deadline = time.monotonic() + self.timeout
            conn = HTTPSConnection("api.deepseek.com", timeout=self.timeout)
            conn.connect()
            # DNS and TLS can take seconds. Recheck cancellation and the key
            # before sending the first byte of any material, including a repair.
            self.check_revision()
            if keys.revision != self.key_revision:
                raise TransportError("unconfigured", "模型设置已更新，请重新打开核对。", sent=False)
            with self._lock:
                self.check_cancelled(False)
                self._socket = conn.sock
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            watchdog = Timer(remaining, interrupt, args=(conn.sock,))
            watchdog.daemon = True
            watchdog.start()
            sent = True
            if payload is None:
                conn.request("GET", "/models", headers=headers)
            else:
                conn.request("POST", "/chat/completions", json.dumps(payload, ensure_ascii=False).encode(), headers)
            response = conn.getresponse()
            status = response.status
            response_status(response)
            body = response.read(1_000_001)
            if expired.is_set():
                raise TimeoutError
            if len(body) > 1_000_000:
                raise ValueError
            data = json.loads(body, object_pairs_hook=unique)
            if not isinstance(data, dict):
                raise ValueError
            return data
        except (ValueError, RecursionError):
            self.check_cancelled(sent, http=status)
            message = "无法读取模型列表。" if payload is None else "DeepSeek 响应损坏，可能已产生费用。"
            raise TransportError("malformed", message, http=status, sent=sent) from None
        except (OSError, HTTPException) as exc:
            self.check_cancelled(sent, http=status)
            category = "timeout" if expired.is_set() or isinstance(exc, TimeoutError) else "network"
            why = "连接超时" if category == "timeout" else "网络异常"
            effect = "请求尚未发出。" if not sent else (
                "请重新查询模型列表。" if payload is None else "请求结果未知，可能已产生费用，请核对账单。")
            raise TransportError(category, why + "，" + effect, http=status, sent=sent) from None
        finally:
            with self._lock:
                self._socket = None
            if watchdog:
                watchdog.cancel()
            if conn:
                conn.close()

    def probe(self, candidate=None):
        models = self.request(candidate=candidate).get("data")
        require(isinstance(models, list) and any(isinstance(m, dict) and m.get("id") == MODEL
                                                 for m in models), "连接成功，但模型不可用。")

    def complete(self, action, messages):
        data = self.request(dict(model=MODEL, messages=messages, max_tokens=self.max_output,
                                 thinking={"type": "disabled"}, response_format={"type": "json_object"}))
        tokens, hits = metered_tokens(data.get("usage"))
        matching = data.get("model", MODEL) == MODEL
        receipt = dict(http=200, tokens=tokens, hits=hits, matching_rate=matching)
        self.check_revision()
        self.check_cancelled(True, **receipt)
        if self.key_revision != key_store(self.directory).revision:
            raise TransportError("cancelled", "接入设置已变更，已丢弃旧回复。已发请求可能计费。",
                                 **receipt)
        try:
            row = data["choices"][0]
            return Reply(row["message"]["content"], row["finish_reason"], tokens, hits, matching)
        except (KeyError, TypeError, IndexError):
            raise TransportError("malformed", "模型响应不完整，可能已产生费用。", http=200,
                                 tokens=tokens, hits=hits, matching_rate=matching) from None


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
