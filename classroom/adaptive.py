"""Choose one next action from a roadmap and the local, reversible lesson evidence."""
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field

from . import planner, study, turn
from .engine import attempts, status


@dataclass
class _Progress:
    # Coverage is a reading position. Only the original graded events can establish mastery.
    covered: set = field(default_factory=set)
    results: dict = field(default_factory=dict)
    practiced: Counter = field(default_factory=Counter)
    attempted: set = field(default_factory=set)
    locked: dict = field(default_factory=dict)
    omitted: set = field(default_factory=set)
    held: set = field(default_factory=set)
    resume: tuple | None = None
    simulations: int = 0
    complete: bool = False


def _record(progress, run, index, unit, point, today):
    step = run["steps"][index]
    answers = attempts(step)
    key = study.unit_id(run, index)
    day = step.get("settled") or (answers[-1]["day"] if answers else "")
    label = status(step)
    if day == today:
        progress.practiced[key] += 1
    # Skipping today's variant must not erase an earlier genuine attempt.
    if step["state"] not in ("void", "pending") and any(
            a["verdict"] in ("correct", "partial", "incorrect") for a in answers):
        progress.attempted.add(key)
    prior = progress.results.get(key)
    if prior and (prior["day"] > day or (prior["day"] == day and prior["runId"] != run["id"])):
        # Histories arrive newest first. Within one lesson exercises arrive
        # oldest first, so today's later variant supersedes the original.
        return
    level = point.get("level", unit.get("priority", "A"))
    explicit = point.get("due", "")
    due = explicit or point.get("nextReview", "")
    if not due and day:
        due = planner.review_day(label, day, level)
    if step["state"] == "pending":
        result, due = "待复核", ""
    elif step["state"] == "void":
        result = "已撤销"
    elif label == "本次独立完成":
        result = "独立完成"
    elif label in ("受助完成", "订正完成", "重复练习完成"):
        result = label
    elif answers and answers[-1]["verdict"] in ("incorrect", "partial"):
        result = "未通过"
    elif step["state"] == "skipped":
        result = "已跳过"
    elif step["state"] == "shown":
        result = "已看例解"
    else:
        result = "未验证"
    # One immediate, different exercise after a real struggle. A review, a user
    # postponement or a deliberate skip should never start an endless same-day loop.
    immediate = (day == today and not explicit and step.get("mode") != "review"
                 and not run.get("prior") and step["state"] != "skipped"
                 and result in ("未通过", "已看例解", "订正完成", "受助完成"))
    progress.results[key] = dict(day=day, result=result, due=due, immediate=immediate,
                                 deferred=bool(step.get("deferred")),
                                 level=level, goal=unit["goal"], point=key, runId=run["id"], unit=index)


def _index(chapters, runs):
    """Index the non-overlapping chapter ranges once per view, even for older courses."""
    material = [(i, r) for i, r in enumerate(runs) if r["course"] == "material"]
    numbers = {r["sourceId"]: {} for _, r in material}
    for c in chapters:
        if c["sourceId"] in numbers:
            numbers[c["sourceId"]].update(dict.fromkeys(range(c["first"], c["last"] + 1), c["id"]))
    grouped = defaultdict(list)
    for rank, run in material:
        lookup = numbers[run["sourceId"]]
        route = run.get("route") or {}
        for key in {lookup.get(s["number"]) for s in run["sources"]}:
            if key and route.get("chapter", key) == key:
                grouped[key].append((rank, run))
    return grouped


def _inspect(chapter, runs, points, today):
    progress = _Progress()
    first, last = chapter["first"], chapter["last"]
    for rank, run in runs:
        guide = run.get("guide") or {}
        window = bool(guide and first <= guide["first"] <= guide["last"] <= last)
        local = {s["id"]: s for s in run["sources"] if first <= s["number"] <= last
                 and s.get("version", chapter["version"]) == chapter["version"]}
        if not local:
            continue
        units = study.catalog(run)
        current = len(run["steps"]) if run.get("awaitLesson") else max(0, len(run["steps"]) - 1)
        active = (not units and (window or len(local) == len(run["sources"]))) or (window and run.get("reading"))
        simulated = run["provider"] != "deepseek" or any(
            a["simulated"] for step in run["steps"] for a in attempts(step))
        if not simulated:
            for start, end in run.get("readSections", []):
                # A chapter jump can leave gaps between ranges. Never infer a
                # read prefix from the highest numbered paragraph.
                progress.covered.update(n for n in range(max(first, start), min(last, end) + 1)
                                        if f"P{n}" in local)
            if window and units and run["finished"] and turn.section_complete(run):
                # Legacy classrooms only saved their final window. Beyond it
                # more=False can also cover a trailing title with no body.
                end = guide["last"] if guide["more"] else min(last, guide["end"])
                progress.covered.update(range(guide["first"], end + 1))
        for index, unit in enumerate(units):
            refs = unit["source_ids"]
            if not refs or not all(s in local for s in refs):
                continue
            step = run["steps"][index] if index < len(run["steps"]) else None
            if simulated:
                progress.simulations += int(bool(step))
                continue
            key = study.unit_id(run, index)
            point = points.get(key, {})
            if point.get("locked"):
                progress.locked[key] = point["level"]
            if point.get("skip") or point.get("override") == "C":
                progress.omitted.add(key)
                progress.covered.update(local[s]["number"] for s in refs)
                continue
            if point.get("issue"):
                progress.held.add(key)
            if index == current:
                active = True
            if step:
                if step.get("chapterJump") and not attempts(step):
                    continue
                _record(progress, run, index, unit, point, today)
                if run["finished"] and not step.get("chapterJump"):
                    progress.covered.update(local[s]["number"] for s in refs)
        if active and not run["finished"] and not progress.resume and not simulated:
            progress.resume = (rank, run["id"])
        if run["finished"] and not simulated:
            # Do not send a detached chapter title as the next lesson.
            progress.covered.update(s["number"] for s in local.values() if s["kind"] == "heading")
    progress.complete = len(progress.covered) == last - first + 1
    return progress


def _describe(chapter, progress, today):
    results = sorted(progress.results.values(), key=lambda r: "SABC".index(r["level"]))
    counts = Counter(r["result"] for r in results)
    if progress.simulations:
        counts["离线模拟"] = progress.simulations
    evidence = " · ".join(f"{k} {v}" for k, v in counts.items()) or "尚无作答"
    level = chapter.get("priority", "C")
    # A single skipped exercise cannot hide the rest of a long chapter.
    if progress.locked:
        levels = list(progress.locked.values())
        if not progress.complete or not progress.results.keys() <= progress.locked.keys():
            levels.append(level)
        level = min(levels, key="SABC".index)
    due = min((r["due"] for r in results if r["due"]), default="")
    start = next((n for n in range(chapter["first"], chapter["last"] + 1)
                  if n not in progress.covered), None)
    assessed = len(results) - counts["待复核"]
    independent = assessed > 0 and counts["独立完成"] == assessed
    done = independent and not counts["待复核"] and progress.complete and not (progress.resume or progress.held
                                                        or progress.omitted or chapter.get("issue"))
    row = dict(chapter, effectivePriority=level, done=done, evidence=evidence, nextReview=due)
    pace = "support" if assessed and not independent else "advance" if independent else "normal"

    def action(state, why, kind="", **fields):
        row.update(state=state, why=why)
        job = dict(chapter=chapter["id"], kind=kind, why=why, pace=pace, **fields) if kind else None
        return row, job

    if chapter.get("issue"):
        return action("资料待补", chapter["issue"])
    if any(r["result"] == "待复核" and not r["deferred"] for r in results):
        why = "原判已冻结，先核对这道题。不会根据争议结果安排补练。"
        return action("待复核", why, "resume", runId=progress.resume[1]) if progress.resume else action("待复核", why)
    if progress.resume:
        return action("待续课", "上次的进度已保留，从原课堂继续。", "resume", runId=progress.resume[1])
    if level == "C" or (progress.omitted and not results and start is None):
        return action("暂时跳过", "已按你的设置跳过。" if progress.omitted else chapter["reason"])
    if progress.held:
        return action("资料待补", "本章有待补资料的目标，可在课程重点中重新选段。")
    for result in results:
        if result["immediate"] and progress.practiced[result["point"]] == 1:
            why = f"「{result['goal']}」{result['result']}，先换个场景独立试一次。"
            return action("优先补练", why, "review", **_target(result))
    if due and due <= today:
        target = next(r for r in results if r["due"] == due)
        why = f"「{target['goal']}」到了复测日，换一道题检验能否独立完成。"
        return action("到期复测", why, "review", **_target(target))
    if start is not None:
        if progress.covered:
            return action("继续本章", f"接着学习本章第 {start} 段。", "study", start=start)
        why = "离线模拟未验证独立能力，先用一道新题检查。" if progress.simulations else chapter["reason"]
        return action("待学习", why, "study", start=start)
    if counts["待复核"]:
        return action("待复核", "争议已暂挂，原判不计入学习证据。可回到原课堂核对。")
    if done:
        return action("已独立完成", "本章已学目标均有独立作答记录。")
    if not results:
        return action("背景略读", "本节没有需要练习的目标，未计为独立完成。")
    if counts["已跳过"] == len(results):
        return action("已跳过", "已保留跳过的目标，未计为独立完成。")
    return action("待巩固", "先学其他内容，复测时再独立尝试。" if due else "尚未完全独立验证。")


def _target(result):
    return {field: result[field] for field in ("runId", "unit", "point")}


_ORDER = {"待续课": 0, "优先补练": 1, "到期复测": 2, "继续本章": 3, "待学习": 4,
          "先补前置": 4, "待复核": 5}


def _dependencies(rows, actions, tried):
    """Transfer urgency backwards, without changing how deeply a chapter is taught."""
    graph = {key: dict(deps=[d for d in r.get("requires", []) if d not in tried])
             for key, r in rows.items()}
    errors = planner.check_graph(graph)
    # Visit roots by importance. Each prerequisite inherits the highest reachable
    # priority, and ties in that tier still follow the AI's cross-course order.
    needed = {}
    urgency = {key: row["effectivePriority"] for key, row in rows.items()}
    for level in "SAB":
        queue = deque(k for k, r in rows.items() if r["effectivePriority"] == level
                      and k not in errors and actions[k] and actions[k]["kind"] == "study")
        while queue:
            key = queue.popleft()
            for dep in graph[key]["deps"]:
                if dep not in needed:
                    needed[dep] = (level, rows[key]["title"])
                    queue.append(dep)
    for key, row in rows.items():
        action = actions[key]
        if not action or action["kind"] != "study":
            continue
        if key in errors:
            row.update(state="前置待核对", why=errors[key] + "，请重新检查学习路线。")
            actions[key] = None
            continue
        missing = graph[key]["deps"]
        if missing:
            row.update(state="等待前置", why="先学「" + rows[missing[0]]["title"] + "」。")
            actions[key] = None
            continue
        if key in needed:
            level, title = needed[key]
            urgency[key] = min(level, urgency[key], key="SABC".index)
            if row["state"] == "待学习":
                row.update(state="先补前置", why=f"先为「{title}」补齐这项基础。")
        if any(not rows[d]["done"] for d in row.get("requires", [])):
            action["pace"] = "support"
            row["why"] += " 前置尚未独立验证，先用小例子衔接。"
        elif row.get("requires") and action["pace"] == "normal":
            action["pace"] = "advance"
            row["why"] += " 前置已经独立完成，可直接尝试应用。"
        action["why"] = row["why"]
    return urgency


def arrange(chapters, runs, today, points):
    """Return public recommendations. No raw answers, prompts, or calls to a provider."""
    by_chapter = _index(chapters, runs)
    point_map = {p["id"]: p for p in points}
    rows, actions, order, tried = {}, {}, {}, set()
    for index, chapter in enumerate(chapters):
        key = chapter["id"]
        progress = _inspect(chapter, by_chapter[key], point_map, today)
        row, action = _describe(chapter, progress, today)
        rows[key], actions[key] = row, action
        order[key] = progress.resume[0] if progress.resume else index
        # A section is not a whole chapter. Require coverage AND real attempts
        # before advancing. Explicit exclusions can be bypassed without credit.
        if any(r["result"] == "待复核" for r in progress.results.values()):
            continue
        if row["state"] in ("背景略读", "暂时跳过") or (
                progress.complete and progress.results and not progress.held and not progress.resume
                and row["state"] not in ("资料待补", "待复核")
                and progress.results.keys() <= progress.attempted):
            tried.add(key)

    urgency = _dependencies(rows, actions, tried)

    def rank(row):
        key, state = row["id"], row["state"]
        if not actions[key]:
            return (6, order[key])
        if state == "待续课":
            return (0, order[key])
        return (_ORDER[state], "SABC".index(urgency[key]), order[key])

    ranked = sorted(rows.values(), key=rank)
    return dict(rows=ranked, next=actions[ranked[0]["id"]] if ranked else None)
