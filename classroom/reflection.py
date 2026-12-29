"""Read through to original attempts. Deletion or appeal immediately changes the recap."""
from datetime import date, timedelta

from .engine import attempts, require, status

REMEDY = {
    "概念混淆": "先画出一个最小例子，逐步标注变化。",
    "边界遗漏": "补一个空输入或临界值反例。",
    "读题疏忽": "圈出要求观察的对象和时刻。",
    "理由未说明": "用一句因为补上判断依据。",
    "证据不确定": "对照题干和分项依据，必要时提出异议。",
    "题目本身有错": "暂停用这道题判断能力，先核对原文和题意。",
}


def monday(today):
    d = date.fromisoformat(today)
    return (d - timedelta(days=d.weekday())).isoformat()


def category(step, answer):
    if step["state"] == "pending":
        return "证据不确定"
    if step["state"] == "void" or answer["verdict"] == "invalid":
        return "题目本身有错"
    if answer.get("reasonTag") in REMEDY:
        return answer["reasonTag"]
    checks = answer["checks"]
    if (step["lesson"]["key"] in ("append", "bind", "review", "cpp") and len(checks) == 2
            and [c["status"] for c in checks] == ["met", "missing"]):
        return "理由未说明"
    return "证据不确定"


def annotate(run, cmd):
    for step in run["steps"]:
        for a in attempts(step):
            if a["id"] == cmd.choice:
                require(cmd.text in REMEDY and a["verdict"] != "correct"
                        and step["state"] not in ("void", "pending"))
                a["reasonTag"] = cmd.text
                return
    require(False, "找不到这条作答。")


def mistakes(step):
    for a in attempts(step):
        if a["verdict"] != "correct" or step["state"] in ("pending", "void"):
            yield a, category(step, a)


def recurring(step, counts):
    if step["state"] in ("void", "pending"):
        return
    for answer, reason in mistakes(step):
        if not answer["simulated"] and reason not in ("证据不确定", "题目本身有错"):
            counts[reason] += 1


def recap(runs, today, skipped):
    week = monday(today)
    errors, independent, helped, practice = [], [], [], []
    for r in runs:
        for i, step in enumerate(r["steps"], 1):
            def row(a):
                return dict(id=r["id"], revision=r["revision"], course=r["name"], title=step["lesson"]["title"],
                            number=i, sequence=a["sequence"], attempt=a["id"], day=a["day"], text=a["text"],
                            task=step["lesson"]["item"]["public"]["exercise"], feedback=a["feedback"],
                            simulated=a["simulated"], label=status(step))
            frozen = step["state"] in ("pending", "void")
            for a, reason in mistakes(step):
                errors.append(row(a) | dict(reason=reason, remedy=REMEDY[reason], editable=not frozen,
                                            selfTagged=not frozen and bool(a.get("reasonTag"))))
            if frozen:
                continue
            for a in attempts(step):
                if week <= a["day"] <= today and not a["simulated"]:
                    if status(step) == "本次独立完成":
                        independent.append(row(a))
                    elif a["assisted"]:
                        helped.append(row(a))
                    elif a["verdict"] != "correct":
                        practice.append(row(a))
    return dict(week=week, skipped=skipped == week, independent=independent[:3], helped=helped[:3],
                practice=(helped or practice or independent)[:1], errors=errors, reasons=REMEDY)
