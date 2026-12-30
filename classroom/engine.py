"""Transactional transitions for one frozen task at a time."""

import json
from datetime import date
from uuid import uuid4

from contracts import validate

from .challenges import PROBES
from .lessons import CATALOG, match, snapshot


STUCK = {"不会", "没听懂", "我不会", "不知道", "不懂", "我不知道"}


class Invalid(Exception):
    pass


def require(condition, message="当前步骤不能执行此操作，请刷新后确认进度。"):
    if not condition:
        raise Invalid(message)


def present(run, previous):
    key = run["keys"][len(run["steps"])]
    history = [s["lesson"]["key"] for r in previous for s in r["steps"]]
    mode = run.get("mode", "")
    skill = {"patch": "repair", "counter": "append", "cause": "bind"}.get(key, key)
    if mode == "review" or (mode == "diagnose" and key in history):
        variants = [f"{skill}-{i}" for i in range(len(PROBES[skill]))]
        key = next((v for v in variants if v not in history),
                   max(variants, key=lambda v: history.index(v) if v in history else -1))
        mode = "review"
    run["steps"].append(dict(lesson=snapshot(key), events=[], draft="", state="open",
                             seen=key in history, mode=mode,
                             priorKeys=[skill, *[f"{skill}-{i}" for i in range(len(PROBES[skill]))]]
                             if mode == "review" else []))


def start(course, previous):
    require(course in CATALOG)
    name, keys, duration = CATALOG[course]
    run = dict(
        course=course,
        name=name,
        keys=keys,
        duration=duration,
        steps=[],
        revision=0,
        paused=False,
        finished=False,
    )
    present(run, previous)
    return run


def attempts(step):
    corrections = {e["attempt"]: e["grade"] for e in step["events"] if e.get("grade") and e["kind"] == "更正判定"}
    return [e | corrections[e["id"]] if e.get("id") in corrections else e
            for e in step["events"] if e["kind"] in ("原答", "补充作答")]


def helped(step):
    return any(e.get("help") for e in step["events"])


def status(step):
    """Derive evidence only from the effective events, never overwrite an original grade."""
    answers = attempts(step)
    if step["state"] == "pending":
        return "有异议 · 已冻结"
    if step["state"] == "void":
        return "已撤销 · 待复习"
    if step["state"] == "skipped":
        return "已跳过 · 待复习"
    if step["state"] == "shown":
        return "看过答案 · 待复习"
    if not answers:
        return "已受助" if helped(step) else "已呈现"
    last = answers[-1]
    if last["verdict"] != "correct":
        return "待复查" if last["verdict"] != "unclear" else "待澄清"
    if last["simulated"]:
        return "模拟订正" if len(answers) > 1 else "模拟通过"
    if len(answers) > 1:
        return "订正完成"
    if last["assisted"]:
        return "受助完成"
    if step["seen"]:
        return "重复练习完成"
    return "本次独立完成"


def blind(step):
    return (bool(step.get("mode")) and step["state"] == "open"
            and not attempts(step) and not helped(step))


def guard(step, action, text, choice):
    if blind(step):
        require(action not in ("hint", "example", "question", "solution")
                and not (action == "submit" and (choice or text.strip() in STUCK)),
                "请先独立尝试，或选择转入讲解。")


def delayed(step, previous):
    if step.get("mode") != "review" or status(step) != "本次独立完成":
        return False
    return any(old["lesson"]["key"] != step["lesson"]["key"]
               and old["state"] not in ("pending", "void")
               and any(not a["simulated"] and a["day"] < attempts(step)[0]["day"] for a in attempts(old))
               for past in previous for index, old in enumerate(past["steps"])
               if old["lesson"]["key"] in step.get("priorKeys", [])
               and (not step.get("reviewOf") or step["reviewOf"] == [past.get("id"), index]))


def evidence(run, previous=()):
    rows = []
    for step in run["steps"]:
        lesson = step["lesson"]
        label = status(step)
        tags = [label]
        if helped(step):
            tags.append("用过帮助")
        if label == "本次独立完成":
            tags.append("首次独立")
            if delayed(step, previous):
                tags.append("延后复测通过")
        if (lesson["key"] in ("repair", "review", "patch", "counter", "cause")
                or (step.get("mode") == "review" and not run.get("provider"))) and label == "本次独立完成":
            tags.append("已迁移")
            if lesson["key"] == "review" and any(
                old["lesson"]["key"] == "repair"
                and status(old) == "本次独立完成"
                and attempts(old)[0]["day"] < attempts(step)[0]["day"]
                for past in previous
                for old in past["steps"]
            ):
                tags.append("延后复测通过")
        rows.append(
            dict(
                title="独立尝试" if blind(step) else lesson["title"],
                tags=tags,
                events=step["events"],
                review=step["state"] in ("skipped", "shown", "void"),
            )
        )
    return rows


def public(run, previous=()):
    base = {k: run[k] for k in ("id", "course", "name", "revision", "paused", "finished", "duration")}
    if run.get("guide"):
        base.update(guide=run["guide"], sourceId=run["sourceId"])
    if run.get("provider") == "deepseek" and not run.get("prior") and not run.get("mode"):
        base["outline"] = [
            {k: u[k] for k in ("goal", "source_ids", "priority", "reason")}
            for u in run["units"] + run.get("parked", []) if "priority" in u
        ]
    blockers = run.get("blockedUnits", {})
    base["held"] = [unit["goal"] for key, unit in zip(run.get("unitIds", [])[len(run.get("units", [])):],
                                                       run.get("parked", [])) if key in blockers]
    if run.get("awaitLesson"):
        index = len(run["steps"])
        unit = run["units"][index]
        issue = blockers.get(run["unitIds"][index])
        return base | dict(provider=run["provider"], number=index, total=len(run["units"]),
                           title=unit["goal"], state="awaitLesson", issue=issue, sourceId=run["sourceId"],
                           testing=bool(run.get("prior") or run.get("mode")),
                           sources=[s for s in run["sources"] if s["id"] in unit["source_ids"]],
                           evidence=evidence(run, previous))
    if run["finished"] and not run["steps"]:
        return base | dict(provider=run["provider"], number=0, total=0,
                           state="finished", title="待补资料" if base["held"] else "背景材料", evidence=[])
    if not run["steps"]:
        review = bool(run.get("prior"))
        return base | dict(units=run["units"], provider=run["provider"],
            reviewReady=review, sources=[] if review else run["sources"],
            number=0, total=len(run["units"]), state="planning",
            title="准备变式复测" if review else "准备小节", evidence=[])
    step = run["steps"][-1]
    lesson = step["lesson"]
    hidden = blind(step)
    if base.get("outline") and not hidden:
        unit = run["units"][len(run["steps"]) - 1]
        if "priority" in unit:
            base["emphasis"] = dict(priority=unit["priority"], reason=unit["reason"])
    return base | dict(
        provider=run.get("provider"),
        number=len(run["steps"]),
        total=len(run["keys"]),
        state=step["state"],
        blind=hidden, mode=step.get("mode", ""),
        goal="独立尝试 · 可随时转入讲解" if hidden else lesson["goal"],
        title=("变式复测" if step["mode"] == "review" else "先测一题") if hidden else lesson["title"],
        version=lesson["version"],
        task=lesson["item"]["public"] | ({"explanation": ""} if hidden else {}),
        sources=[] if hidden else lesson["sources"],
        draft=step["draft"],
        objectionDraft=step.get("objectionDraft", ""),
        options=[] if hidden else [c["label"] for c in lesson["cases"] if c["label"]],
        evidence=evidence(run, previous),
        hintLevel=sum(e["kind"] == "提示" for e in step["events"]),
        assisted=helped(step),
        seen=step["seen"],
    )


def submit(step, answer, choice):
    lesson = step["lesson"]
    result = match(lesson, answer, choice)
    require(result, "模拟教学只能识别预设回答，无法判断这段文字。草稿已保留，可以试试「模拟作答」。")
    original, grade = result
    checked = validate("grade", lesson | {"answer": original}, json.dumps(grade))
    record_grade(step, original, checked, choice)


def record_grade(step, original, checked, choice="", simulated=False):
    n = len(attempts(step)) + 1
    if choice:
        archive_draft(step)
    step["events"].append(
        dict(
            id=str(uuid4()),
            kind="原答" if n == 1 else "补充作答",
            sequence=n,
            text=original,
            assisted=helped(step),
            simulated=bool(choice) or simulated,
            day=date.today().isoformat(),
            **checked,
        )
    )
    step["draft"] = ""
    if checked["verdict"] == "invalid":
        step["events"].append(dict(kind="异议", text="题目可能无效，请人工复核。",
                                   original="feedback", sequence=n))
        step["state"] = "pending"
    elif checked["verdict"] == "correct":
        step["state"] = "passed"
    else:
        step["state"] = "feedback"


def archive_draft(step):
    if step.get("draft", "").strip():
        step["events"].append(dict(kind="未判定草稿", text=step["draft"]))
    step["draft"] = ""


def explain(step):
    archive_draft(step)
    step["events"].append(
        dict(kind="教师例解", help=True, text=step["lesson"]["item"]["private"]["solution"])
    )
    step["state"] = "shown"


def transition(run, action, text="", choice="", previous=()):
    if action == "resume":
        require(run["paused"])
        run["paused"] = False
        return
    require(not run["paused"] and not run["finished"])
    if action == "pause":
        run["paused"] = True
        return
    require(run["steps"])
    step = run["steps"][-1]
    state, lesson, events = step["state"], step["lesson"], step["events"]
    guard(step, action, text, choice)
    if action == "coach":
        require(blind(step))
        events.append(dict(kind="转入讲解", text="已结束独立尝试，草稿保留。", help=True))
        help_event(events, lesson)
    elif action == "next":
        require(state in ("passed", "skipped", "shown", "void"))
        if len(run["steps"]) < len(run["keys"]):
            present(run, previous)
        else:
            run["finished"] = True
    elif action == "appeal":
        require(state in ("feedback", "shown", "passed", "open") and attempts(step))
        events.append(
            dict(
                kind="异议",
                text=text or "对本次判定有异议",
                original=state,
                sequence=len(attempts(step)),
            )
        )
        step["state"] = "pending"
    elif state == "pending":
        dispute = next(e for e in reversed(events) if e["kind"] == "异议")
        if action == "draft":
            step["objectionDraft"] = text
            return
        if action == "object":
            require(text.strip(), "请先写下需要核对的地方。")
            events.append(dict(kind="异议说明", text=text))
        elif action in ("retain", "void"):
            if step.get("objectionDraft", "").strip():
                events.append(dict(kind="异议草稿", text=step["objectionDraft"]))
            void = action == "void"
            events.append(
                dict(
                    kind="本地人工复核", text="核实撤销，本题不计入证据。" if void else "确认保留原判。"
                )
            )
            step["state"] = "void" if void else dispute["original"]
        elif action == "clarify":
            require(text.strip(), "请先填写澄清内容。")
            events.append(dict(kind="澄清补答", text=text, assisted=True))
        else:
            raise Invalid("异议尚未解决，判定已冻结。")
        step["objectionDraft"] = ""
    elif action == "retry":
        require(state == "feedback")
        prior = attempts(step)[-1]
        if len(prior["checks"]) == 2 and prior["checks"][1]["status"] == "missing" and prior["checks"][0]["status"] == "met":
            step["draft"] = prior["text"].strip() + "，"
        step["state"] = "open"
    else:
        require(state in ("open", "feedback"))
        if action == "draft":
            step["draft"] = text
        elif action == "submit":
            require(state == "open")
            require(choice or text.strip(), "请先写下你的回答。")
            if not choice and text.strip() in STUCK:
                help_event(events, lesson)
            else:
                submit(step, text, choice)
        elif action == "hint":
            help_event(events, lesson)
        elif action == "format":
            events.append(
                dict(
                    kind="答疑",
                    text="只回答题干明确要求的内容即可。没要求推导过程时，无需列出每一步。",
                )
            )
        elif action == "example":
            events.append(dict(kind="答疑", help=True, text=lesson["analogy"]))
        elif action == "solution":
            explain(step)
        elif action == "skip":
            archive_draft(step)
            events.append(dict(kind="跳过", text="已放入待复习。"))
            step["state"] = "skipped"
        else:
            raise Invalid("无法识别此操作。")


def help_event(events, lesson):
    level = sum(e["kind"] == "提示" for e in events)
    require(level < 2, "两级提示都已用过，可查看例解。")
    events.append(
        dict(kind="提示", level=level + 1, help=True, text=lesson["item"]["private"]["hints"][level])
    )
