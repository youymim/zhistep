"""Material classrooms use frozen excerpts and the existing plan/lesson/grade contracts."""
from hashlib import sha256
from uuid import uuid4

import appeals
from contracts import messages
from .engine import STUCK, attempts, guard, record_grade, require, transition


def prepare(source, cmd):
    spans = source["spans"]
    require(1 <= cmd.first <= cmd.last <= len(spans), "请选择有效段号。")
    sources = []
    for span in spans[cmd.first - 1:cmd.last]:
        require(span["kind"] != "unclosed", f"请先补齐第 {span['number']} 段代码围栏，或另选范围。")
        sources.append(dict(id=f"P{span['number']}", version=source["version"], **span,
                            text=source["original"][span["start"]:span["end"]]))
    require(any(s["kind"] != "heading" for s in sources), "只有标题，请补充正文或示例。")
    require(sum(len(s["text"]) for s in sources) <= 12000, "请缩小选段至 12000 字以内。")
    require(cmd.choice in ("offline", "deepseek"))
    if cmd.choice == "deepseek":
        require(cmd.budget > 0, "请先填写本课预算（美分）。")
    return dict(course="material", name=f"{source['name']} · v{source['version']}",
                sourceId=source["id"], sources=sources, provider=cmd.choice,
                budget=cmd.budget, limit=cmd.limit, duration="每题 3–6 分钟",
                steps=[], units=[], keys=[], revision=0, paused=False, finished=False)


def revisit(old, cmd):
    unit = old["units"][cmd.first]
    require(old["provider"] == "offline" or cmd.budget > 0, "请为新一轮复测设置预算。")
    # A fresh review is scoped to one target, even when its original course had several.
    prior = [s["lesson"]["item"]["public"]["exercise"][:300]
             for s in old["steps"][cmd.first:cmd.first + 1]]
    keys = [s["lesson"]["key"] for s in old["steps"][cmd.first:cmd.first + 1]]
    return dict(course="material", priorKeys=keys, name=old["name"], sourceId=old["sourceId"],
                sources=related(old, unit["source_ids"]), provider=old["provider"],
                budget=cmd.budget, limit=cmd.limit, duration=old["duration"], prior=prior, reviewGoal=unit["goal"],
                steps=[], units=[unit], keys=[], revision=0, paused=False, finished=False)


def related(run, ids):
    return [s for s in run["sources"] if s["id"] in ids]


def teach(run, previous, ask):
    unit = run["units"][len(run["steps"])]
    sources = related(run, unit["source_ids"])
    data = dict(unit=unit, level="初学", mode=run.get("mode", "teach"), sources=sources, gap="",
                prior_tasks=[s["lesson"]["item"]["public"]["exercise"][:160] for s in run["steps"]])
    if run.get("prior") and unit["goal"] == run.get("reviewGoal"):
        data.update(mode="review", prior_tasks=run["prior"])
    item = ask("lesson", data)
    exercise = item["public"]["exercise"]
    key = sha256(exercise.encode()).hexdigest()
    seen = any(s["lesson"]["key"] == key for r in previous for s in r["steps"])
    lesson = dict(key=key, version=str(uuid4()), title=unit["goal"], goal=unit["task"],
                  sources=sources, item=item, cases=[])
    mode = data["mode"] if data["mode"] != "teach" else ""
    if mode == "review":
        require(exercise[:300] not in run["prior"], "复测题重复，未入课。可换目标或稍后重试。")
    run["steps"].append(dict(lesson=lesson, events=[], draft="", state="open", seen=seen,
                             mode=mode, priorKeys=run.get("priorKeys", [])))


def review(step, ask):
    events = step["events"]
    index = max(i for i, e in enumerate(events) if e["kind"] == "异议")
    dispute = events[index]
    answer = attempts(step)[dispute["sequence"] - 1]
    objection = [dispute["text"]] + [e["text"] for e in events[index+1:]
                                      if e["kind"] == "异议说明"]
    lesson = step["lesson"]
    frozen = dict(sources=lesson["sources"], item=lesson["item"], answer=answer["text"],
                  prior_grade={k: answer[k] for k in ("verdict", "feedback", "focus", "checks")},
                  objection="\n".join(objection)[:4000])
    blind = ask("grade", appeals.clean_input(frozen), appeals.blind_messages(frozen))
    data = appeals.review_input(frozen, blind)
    advice = ask("review", data, messages("review", data))
    route = appeals.route(frozen, blind, advice)
    label = {"pending": "待澄清", "retain_original": "建议保留原判",
             "verify_void": "建议核实撤销"}[route]
    events.append(dict(kind="复核建议", attempt=answer["id"],
                       text=f"{label}（仍冻结） · {advice['reason']} {advice['repair']}"))


def change(run, cmd, previous, ask):
    action, text = cmd.action, cmd.text
    require(not run["paused"] and not run["finished"] and not cmd.choice)
    if action == "plan":
        require(not run["steps"] and not run["units"])
        data = dict(objective="做一次可验证的练习", level="初学", scope="所选片段", sources=run["sources"])
        run["units"] = ask("plan", data)["units"]
        return
    if action == "teach":
        require(not run["steps"])
        if text.strip():
            require(run["provider"] == "deepseek" and len(run["sources"]) <= 6,
                    "从问题直接开课需要 DeepSeek，请选至多 6 段。")
            run["units"] = [dict(goal=text.strip(), requires=[], task="回答一个具体问题",
                                 source_ids=[s["id"] for s in run["sources"]])]
        else:
            units = run["units"]
            require(cmd.order and len(cmd.order) == len(cmd.goals) == len(set(cmd.order)))
            require(all(0 <= i < len(units) for i in cmd.order))
            require(all(g.strip() and len(g) <= 300 for g in cmd.goals), "每个目标请填写 1–300 字。")
            run["units"] = [units[i] | {"goal": g.strip()} for i, g in zip(cmd.order, cmd.goals)]
        if cmd.diagnose:
            run["mode"] = "diagnose"
        run["keys"] = list(range(len(run["units"])))
        teach(run, previous, ask)
        return
    require(run["steps"])
    step = run["steps"][-1]
    state, lesson, events = step["state"], step["lesson"], step["events"]
    guard(step, action, text, cmd.choice)
    if action == "next" and len(run["steps"]) < len(run["keys"]):
        require(state in ("passed", "skipped", "shown", "void"))
        teach(run, previous, ask)
    elif action == "submit" and text.strip() not in STUCK:
        require(state == "open" and text.strip(), "请先写下你的回答。")
        data = dict(sources=lesson["sources"], item=lesson["item"], answer=text)
        grade = ask("grade", data)
        record_grade(step, text, grade, simulated=run["provider"] == "offline")
    elif action == "question":
        require(state in ("open", "feedback") and text.strip(), "请输入追问。")
        public = lesson["item"]["public"]
        data = dict(sources=lesson["sources"], public=public, question=text)
        result = ask("clarify", data)
        private = lesson["item"]["private"]
        leaked = any(v in result["reply"] for v in [private["solution"], *private["hints"]])
        events.append(dict(kind="追问", text=text))
        events.append(dict(kind="概念答疑", text=result["reply"], help=True,
                           source_ids=result["source_ids"]))
        if leaked:
            # Discard the leaked response and close independent assessment.
            events[-1]["text"] = "答疑涉及本题解法，已隐藏。后续仅记辅导。"
    elif action == "later":
        require(state in ("open", "feedback") and text.strip(), "请输入问题。")
        events.append(dict(kind="稍后再看", text=text))
    elif action == "recheck":
        require(state == "pending")
        review(step, ask)
    else:
        require(action != "example")
        transition(run, action, text)
