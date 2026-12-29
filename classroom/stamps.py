"""A controlled-language, non-programming exercise on grouping and remainders."""
import re

from .engine import require

RULE = re.compile(r"每集满\s*([1-9][0-9]{0,3})\s*枚印章[，,]?\s*可兑换\s*(?:1|一)\s*张书签[。.]?")


def rate(source):
    if source["kind"] != "paragraph":
        return None
    match = RULE.fullmatch(source["text"].strip())
    if match and int(match[1]) >= 2:
        return int(match[1])


def goal(source):
    if rate(source):
        return dict(goal="用整组和余数判断兑换数量", task="根据兑换规则算出所求数量",
                    requires=["整数除法"], source_ids=[source["id"]])


def clarify():
    return "把饼干按固定数量装袋。装满的袋数、剩下的块数和还差几块能装满下一袋，是三个不同的问题。"


def repair():
    return "核对每组需要几枚、能组成几组，以及题目要求的单位。"


def lesson(data):
    source = data["sources"][0]
    n = rate(source)
    require(n, "请检查兑换规则。")
    rule = f"每集满 {n} 枚印章可兑换一张书签，每枚只能使用一次。"
    groups = 2 + n % 4
    total = groups*n + n//2
    if data["mode"] != "review":
        question = f"你有 {total} 枚印章，最多能换几张书签？"
        value, unit = total // n, "张"
        solution = f"{total} ÷ {n} 的整数商是 {value}，余下 {total % n} 枚不够再换一张。"
        hints = ["看清问题要的是书签数还是印章数。", "用印章总数除以每组枚数，只数完整的组。"]
    elif data["prior_tasks"][0].startswith("补足一组"):
        question = f"兑换后还剩 1 枚印章，刚好换走 {groups} 张书签。兑换前有几枚印章？"
        value, unit = groups*n + 1, "枚"
        solution = f"原有 {groups} × {n} + 1 = {value} 枚印章。"
        hints = ["先确认已换走的数量和剩余数量。", "把已使用的印章和剩余的印章合在一起。"]
    else:
        question = f"补足一组。你已有 {total} 枚印章，还要至少几枚才能换到 {groups+1} 张书签？"
        value, unit = (groups+1)*n - total, "枚"
        solution = f"需要 {groups+1} × {n} = {(groups+1)*n} 枚，尚差 {(groups+1)*n} − {total} = {value} 枚。"
        hints = ["题目要的是还差的数量。", "先算出兑换目标一共需要多少枚。"]
    return dict(
        public=dict(explanation=clarify(), exercise=f"{question}\n{rule}只写整数，可带单位「{unit}」。",
                    source_ids=[source["id"]]),
        private=dict(solution=solution, hints=hints, trap="混淆完整组数、余数和缺口。",
                     criteria=[dict(id="R1", requirement=question, accept=f"{value}{unit}")]))


def grade(data):
    expected = data["item"]["private"]["criteria"][0]["accept"]
    unit = expected[-1]
    match = re.fullmatch(r"([0-9]{1,9})\s*" + unit + r"?[。.]?", data["answer"].strip())
    require(match, f"只核对一个整数，可带单位「{unit}」。请检查单位，原答未计错。")
    ok = int(match[1]) == int(expected[:-1])
    return dict(verdict="correct" if ok else "incorrect",
                checks=[dict(id="R1", status="met" if ok else "contradicted", quote=match[1])],
                feedback="与兑换规则一致。" if ok else "请核对每张书签需要的枚数，再看题目要求的数量。",
                focus="" if ok else "完整组数和余数")
