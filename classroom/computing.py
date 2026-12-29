"""Static Python integer traces. Never execute learner code."""
import ast
import keyword
import re

from .engine import require


def goal(source):
    if parse(source):
        return dict(goal="跟踪整数变量的变化", task="预测输出", requires=["整数加减"],
                    source_ids=[source["id"]])


def clarify():
    return "离线预设示例：想象一张只写一个数的便签。每次更新后擦去旧数，下一行从便签上的新数开始。"


def repair():
    return "逐行核对原始代码和原答。"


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


def lesson(data):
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


def grade(data):
    answer = data["answer"].strip()
    match = re.fullmatch(r"(?:(?:输出|打印|结果|答案)(?:是|为|等于)?[：:]?\s*)?([+-]?\d{1,12})[。.]?", answer)
    require(match, "离线模式只核对整数输出，例如「结果为 3」。无法判断这段话，未计错。")
    ok = int(match[1]) == int(data["item"]["private"]["criteria"][0]["accept"])
    return dict(verdict="correct" if ok else "incorrect",
                checks=[dict(id="R1", status="met" if ok else "contradicted", quote=match[1])],
                feedback="整数正确，已按题目核对。" if ok else "这个数与逐行计算不符。请检查所求值对应的时刻。",
                focus="" if ok else "整数变化")
