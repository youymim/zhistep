"""Deterministic planning. Durations are integer minutes, dates are local ISO dates."""
from collections import Counter
from datetime import date, timedelta
from statistics import median
import re

from .engine import require

LEVELS = {"S": "独立尝试，另约新情境复测", "A": "独立完成一道典型任务",
          "B": "说清用途和一个例子即可", "C": "暂不占用主线时间"}
KINDS = ("新课", "练习", "复测", "项目", "阅读", "前置", "续课")
MODES = ("求职冲刺", "标准学习", "深入学习")


def after(day, count):
    return (date.fromisoformat(day) + timedelta(days=count)).isoformat()


def jobs(text):
    """Extract attributed lines only, never extrapolate frequency from sample counts."""
    result = []
    for i, sample in enumerate(re.split(r"\n\s*\n", text.strip()), 1):
        for line in re.split(r"[。；\n]", sample):
            if line.strip():
                result.append(dict(sample=i, quote=line.strip()))
    return result


def relevance(point, prefs, quotes):
    context = " ".join([point["course"], point["chapter"], point["title"]]).lower()
    tokens = set(re.findall(r"(?=([\u4e00-\u9fff]{2}))", context))
    tokens.update(re.findall(r"[a-z][a-z0-9+#.]*", context))
    tokens.update(re.findall(r"(?=([\u4e00-\u9fff]{3}))", context))
    tokens -= {"", "课程", "练习", "任务", "理解", "基础", "学习", "使用", "实现",
               "数据", "核对", "进行", "设计", "判断", "分析", "说明", "工作", "负责"}
    hit = lambda value: any(t in value.lower() for t in tokens)
    quote = next((q for q in quotes if hit(q["quote"])), None)
    return hit(prefs["goal"]), quote


def recommend(point, prefs, quotes, samples):
    goal, quote = relevance(point, prefs, quotes)
    level, reason = point["base"], point["basis"]
    if goal or quote:
        level = {"C": "B", "B": "A", "A": "S", "S": "S"}[level]
        reason = "目标关键词匹配" if goal else f"与岗位样本 {quote['sample']} 有共同关键词"
    point["suggested"] = level
    point["level"] = point["override"] or level
    point["reason"] = ("手动指定 · " if point["override"] else "") + reason
    point["quote"] = quote
    point["relevant"] = goal or bool(quote)
    point["tentative"] = not point["locked"]
    point["depth"] = LEVELS[point["level"]]
    # Recent overruns can raise but never undercut the configured upper bound.
    point["estimated"] = point["high"]
    if len(samples) >= 2:
        point["estimated"] = max(point["high"], min(point["high"] * 2,
                                 round((point["high"] + median(samples[-5:])) / 2)))
    if prefs["mode"] == "深入学习" and point["level"] in ("A", "S"):
        point["estimated"] += 3
        point["depth"] += "，多留 3 分钟举反例"
    if prefs["mode"] == "求职冲刺":
        point["depth"] += "，只做必要步骤"


def review_day(label, day, level):
    if label in ("有异议 · 已冻结", "已呈现", "已受助"):
        return ""
    if label == "本次独立完成":
        return after(day, 3) if level == "S" else ""
    if label == "重复练习完成":
        return after(day, 5) if level == "S" else after(day, 2)
    return after(day, 1)


def check_graph(nodes):
    """Children of an invalid prerequisite are blocked too. No silent edge removal."""
    errors, visited, path = {}, set(), []

    def walk(key):
        if key in path:
            for member in path[path.index(key):]:
                errors[member] = "前置依赖成环"
            return
        if key in visited:
            return
        path.append(key)
        for dep in nodes[key]["deps"]:
            if dep not in nodes:
                errors[key] = "缺少前置，请重新指定"
            else:
                walk(dep)
                if dep in errors:
                    errors.setdefault(key, "前置存在冲突")
        path.pop()
        visited.add(key)

    for key in nodes:
        walk(key)
    return errors


def choose(candidates, remaining, left, last):
    """Tie break by usable minutes, then by continuity. Each item counts at most once."""
    if left is None:
        # Keep eligible personal work ahead of sample lessons, even if a sample
        # would otherwise be promoted as another sample's prerequisite.
        def rank(candidate):
            priority, key = candidate
            item = remaining[key]
            return (bool(item.get("current")), item["kind"] == "复测", not item.get("builtin"),
                    priority, item["course"] == last, -item["minutes"])

        return max(candidates, key=rank)[1]
    best = max(priority for priority, _ in candidates)
    mask = (1 << (left + 1)) - 1
    fit = {}
    options = []
    for priority, key in candidates:
        if priority != best:
            continue
        item = remaining[key]
        cost = item["minutes"]
        if cost not in fit:
            reachable = 1 << cost
            for _, other in candidates:
                if other != key:
                    reachable |= (reachable << remaining[other]["minutes"]) & mask
                if reachable.bit_length() == left + 1:
                    break
            fit[cost] = reachable.bit_length() - 1
        options.append((fit[cost], item["course"] == last, -cost, key))
    return max(options)[-1]


def schedule(points, days, mode="标准学习", deadline=""):
    """A day with capacity=None is an ordered backlog, independent of time spent."""
    require(len({p["id"] for p in points}) == len(points), "任务标识重复。")
    nodes = {p["id"]: p.copy() for p in points}
    errors = check_graph(nodes)
    remaining, completed, excluded = {}, set(), {}
    for key, p in nodes.items():
        require(p["minutes"] > 0 and p["kind"] in KINDS and p["level"] in LEVELS)
        if p.get("done"):
            completed.add(key)
        elif key in errors:
            excluded[key] = errors[key]
        elif p.get("skip"):
            excluded[key] = "已手动跳过"
        elif p.get("blocked"):
            excluded[key] = p["blocked"]
        else:
            remaining[key] = p

    # Only lift dependencies that lead to a real task in the current horizon.
    needed = {}
    def prerequisites(key, title):
        for dep in nodes[key]["deps"]:
            if dep in remaining and dep not in needed and not remaining[dep].get("due"):
                needed[dep] = title
                prerequisites(dep, title)

    for key, p in remaining.items():
        if p["level"] != "C" and (not p.get("due") or p["due"] <= days[-1]["day"]):
            prerequisites(key, p["title"])
    for key, p in list(remaining.items()):
        if key in needed and p["level"] in ("B", "C"):
            p.update(minutes=min(p["minutes"], 3), kind="前置",
                     stop="说出后续任务用到的一条规则即可", why="先补「" + needed[key] + "」的必要前置")
        elif p["level"] == "C" and not p.get("current"):
            del remaining[key]
        elif p["level"] == "B" and p["kind"] == "新课":
            p.update(kind="阅读", stop="说出用途和一个例子即可")
    result, totals = [], Counter()
    for slot in days:
        day, capacity = slot["day"], slot["capacity"]
        require((capacity is None or capacity >= 0) and slot["spent"] >= 0)
        left = None if capacity is None else max(0, capacity - slot["spent"])
        tasks, last = [], ""
        if left and not result:
            current = next((p for p in remaining.values() if p.get("current")), None)
            if current and current["minutes"] > left:
                # Reserve one minute for a real checkpoint. Do not satisfy the full task.
                tasks.append(current | dict(id="checkpoint", minutes=1, checkpoint=True,
                             why="今天不够完成原任务，先确认续课位置",
                             stop="只回看当前题和草稿，记下一处卡点"))
                totals["续课"] += 1
                left -= 1
        urgent = bool(deadline and deadline <= after(day, 3))
        while left is None or left:
            candidates = []
            for key, p in remaining.items():
                if (p.get("due") or "") > day or (left is not None and p["minutes"] > left):
                    continue
                if not all(dep in completed for dep in p["deps"]):
                    continue
                priority = {"S": 40, "A": 25, "B": 5, "C": 0}[p["level"]]
                if p.get("current"):
                    priority += 500
                if p["kind"] == "复测":
                    priority += 130 if p["level"] in ("S", "A") else 40
                if p["kind"] == "项目":
                    priority += 60
                if key in needed:
                    priority += 50
                if p.get("weak"):
                    priority += 25
                if p.get("relevant"):
                    priority += 65 if mode == "求职冲刺" or urgent else 20
                if mode == "求职冲刺" and p["kind"] in ("项目", "练习"):
                    priority += 20
                candidates.append((priority, key))
            if not candidates:
                break
            key = choose(candidates, remaining, left, last)
            item = remaining.pop(key)
            last = item["course"]
            tasks.append(item)
            if left is not None:
                left -= item["minutes"]
            totals[item["kind"]] += item["minutes"]
            completed.add(key)
        result.append(slot | dict(tasks=tasks, free=left, planned=sum(t["minutes"] for t in tasks)))
    for key, p in remaining.items():
        if any(d not in completed for d in p["deps"]):
            excluded[key] = "必要前置未排入，后续任务顺延"
        elif (p.get("due") or "") > days[-1]["day"]:
            excluded[key] = "尚未到复测日期"
        else:
            excluded[key] = f"没有连续 {p['minutes']} 分钟的空档，本轮推迟"
    deferred = [dict(id=k, title=nodes[k]["title"], course=nodes[k]["course"], reason=v)
                for k, v in excluded.items()]
    flexible = any(d["capacity"] is None for d in result)
    return dict(days=result, totals=dict(totals), deferred=deferred,
                capacity=None if flexible else sum(d["capacity"] for d in result),
                free=None if flexible else sum(d["free"] for d in result),
                planned=sum(totals.values()), spent=sum(d["spent"] for d in result))
