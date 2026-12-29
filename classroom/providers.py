"""Bounded DeepSeek transport and an offline, deliberately narrow teaching fixture."""
from dataclasses import dataclass
from http.client import HTTPSConnection, HTTPException
import json
import keyword
import ast
import os
import re

from .engine import Invalid, require

MODEL = "deepseek-flash"
MAX_OUTPUT = 1800
TIMEOUT = 25


@dataclass
class Reply:
    content: str
    finish: str
    tokens: tuple[int, int] | None = None


def configured():
    return (os.getenv("AI_PROVIDER") == "deepseek"
            and os.getenv("DEEPSEEK_MODEL", MODEL) == MODEL
            and bool(os.getenv("DEEPSEEK_API_KEY", "").strip()))


class TransportError(Invalid):
    def __init__(self, category, message):
        self.category = category
        super().__init__(message)


class DeepSeekProvider:
    model = MODEL

    def request(self, payload=None):
        require(configured(), "请在系统环境变量中配置 DeepSeek，再重新启动知阶。")
        # A fixed HTTPS origin, no redirects, proxies, or logging of server bodies.
        conn = HTTPSConnection("api.deepseek.com", timeout=TIMEOUT)
        headers = {"Authorization": "Bearer " + os.environ["DEEPSEEK_API_KEY"].strip(),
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
            require(isinstance(data, dict), "模型响应异常，可能已产生费用。")
            return data
        except (ValueError, OSError, HTTPException, RecursionError):
            raise TransportError("network", "连接超时或响应异常，可能已产生费用，请核对用量后再试。") from None
        finally:
            conn.close()

    def probe(self):
        models = self.request().get("data")
        require(isinstance(models, list) and any(isinstance(m, dict) and m.get("id") == MODEL
                                                 for m in models), "连接成功，但模型不可用。")

    def complete(self, action, messages):
        data = self.request(dict(model=MODEL, messages=messages, max_tokens=MAX_OUTPUT,
                                 thinking={"type": "disabled"}, response_format={"type": "json_object"}))
        try:
            row = data["choices"][0]
            tokens = data["usage"]["prompt_tokens"], data["usage"]["completion_tokens"]
            require(all(type(t) is int and t >= 0 for t in tokens) and tokens[0] > 0,
                    "用量异常，可能已产生费用，请核对账单。")
            return Reply(row["message"]["content"], row["finish_reason"], tokens)
        except (KeyError, TypeError, IndexError):
            raise TransportError("malformed", "模型响应不完整，可能已产生费用。") from None


# The offline grammar is data, never evaluated as Python or C++.
PROGRAM = re.compile(
    r"(?P<name>[a-zA-Z_]\w*)\s*=\s*(?P<initial>-?\d{1,6})"
    r"(?P<ops>(?:\s*\n(?P=name)\s*[+-]=\s*\d{1,6}){1,6})"
    r"\s*\nprint\(\s*(?P=name)\s*\)"
)


def parse(source):
    lines = source["text"].strip().splitlines()
    if source["kind"] == "code":
        if not re.fullmatch(r"(?:`{3,}|~{3,})(?:python|py)?", lines[0]):
            return None
        lines = lines[1:-1]
    code = "\n".join(lines)
    match = PROGRAM.fullmatch(code)
    if not match or match["name"] == "print" or keyword.iskeyword(match["name"]):
        return None
    try:
        ast.parse(code)  # Reject invalid literals and reserved names. No code execution.
    except SyntaxError:
        return None
    value = int(match["initial"])
    for op, n in re.findall(r"([+-])=\s*(\d+)", match["ops"]):
        value += int(n) if op == "+" else -int(n)
    return code, value


class FakeProvider:
    model = "offline-1"

    def complete(self, action, messages):
        data = json.loads(messages[1]["content"])
        return Reply(json.dumps(getattr(self, action)(data), ensure_ascii=False), "stop")

    def plan(self, data):
        units = [dict(goal="跟踪整数变量的变化", task="预测输出", requires=["整数加减"],
                      source_ids=[s["id"]]) for s in data["sources"] if parse(s)]
        require(units, "离线模式只支持一个整数变量的赋值、逐行 += 或 -= 和 print。请参考资料页示例。")
        return {"units": units[:3]}

    def lesson(self, data):
        source = data["sources"][0]
        parsed = parse(source)
        require(parsed, "请选取一段完整的整数更新代码。")
        code, value = parsed
        if data.get("mode") == "review":
            lines = code.splitlines()
            name = lines[0].split("=")[0].strip()
            if data["prior_tasks"][0].startswith("提前打印"):
                question = f"倒推初值。若最终打印 {value}，第一行应给 {name} 赋哪个整数？"
                value = int(lines[0].split("=")[1])
                lines[0] = name + " = ?"
                hint = "从最后一笔变化开始，按相反顺序撤销每次更新。"
            else:
                question = "提前打印。把 print 移到最后一次更新之前，屏幕会出现哪个整数？"
                lines[-1], lines[-2] = lines[-2], lines[-1]
                value = parse(dict(text="\n".join(lines[:-1]), kind="text"))[1] if len(lines) > 3 else int(lines[0].split("=")[1])
                hint = "画一条线标记打印时刻，只保留这之前的更新。"
            return dict(public=dict(explanation="观察操作顺序。", source_ids=[source["id"]],
                                    exercise=question + "\n\n```python\n" + "\n".join(lines) + "\n```"),
                        private=dict(solution=f"{hint} 得到 {value}。",
                                     criteria=[dict(id="R1", requirement=question, accept=str(value))],
                                     hints=["先确定已知值与所求值的位置。", hint], trap="混淆观察时刻"))
        return dict(public=dict(
            explanation="每次更新都从上一次保存的值开始。比如余额为 4，增加 3 后，下一笔操作从 7 开始。试着在纸上为每行留一个格子。",
            exercise="这段 Python 3 代码最后打印哪个整数？只写输出即可。\n\n```python\n" + code + "\n```",
            source_ids=[source["id"]]),
            private=dict(solution=f"逐行更新后，变量的最终值为 {value}，print 显示这个值。",
                         criteria=[dict(id="R1", requirement="最终整数", accept=str(value))],
                         hints=["定位最后一次写入变量的位置。", "先把第一处复合赋值展开，用初值加上或减去右边的数。"],
                         trap="把初始值或中间结果当成最终值。"))

    def grade(self, data):
        answer = data["answer"].strip()
        match = re.fullmatch(r"(?:(?:输出|打印|结果|答案)(?:是|为|等于)?[：:]?\s*)?([+-]?\d{1,12})[。.]?", answer)
        require(match, "离线模式只核对整数输出，例如「结果为 3」。无法判断这段话，未计错。")
        ok = int(match[1]) == int(data["item"]["private"]["criteria"][0]["accept"])
        return dict(verdict="correct" if ok else "incorrect",
                    checks=[dict(id="R1", status="met" if ok else "contradicted", quote=match[1])],
                    feedback="整数正确，已按题目核对。" if ok else "这个数与逐行计算不符。请检查所求值对应的时刻。",
                    focus="" if ok else "整数变化")

    def clarify(self, data):
        return dict(reply="离线预设示例：想象一张只写一个数的便签。每次更新后擦去旧数，下一行从便签上的新数开始。",
                    source_ids=data["public"]["source_ids"], help="assisted")

    def review(self, data):
        return dict(decision="pending", reason="离线重算只能核对数值，无法理解异议。请人工核实题意。",
                    source_ids=data["item"]["public"]["source_ids"], repair="逐行核对原始代码和原答。")
