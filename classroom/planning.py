"""Build the local planning view from preferences, lesson evidence and measured time."""
from collections import Counter, defaultdict
from datetime import date, datetime
import json
from math import ceil
import time
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import planner, reflection, study
from .engine import Invalid, attempts, delayed, require, status
from .lessons import CATALOG, LESSONS

SCHEMA = """
CREATE TABLE IF NOT EXISTS planning(id INTEGER PRIMARY KEY, revision INTEGER, data TEXT);
CREATE TABLE IF NOT EXISTS study_time(
    token TEXT PRIMARY KEY, day TEXT, owner TEXT, topic TEXT, end REAL, seconds REAL, kind TEXT
);
CREATE INDEX IF NOT EXISTS study_day ON study_time(day);
"""
# A point is distinct from both its position in a lesson and its current review date.
DEFAULTS = {
    "append": ("python", "S", 2, 4, "新课", [], "排查共享数据的常见起点"),
    "bind": ("python", "A", 2, 4, "练习", ["append"], "区分重新绑定和修改"),
    "repair": ("python", "S", 3, 6, "项目", ["append", "bind"], "把概念用于排错"),
    "cpp": ("cpp", "A", 2, 4, "新课", [], "练习跟踪变量，不预设目标岗位"),
    "patch": ("cart", "A", 2, 4, "项目", [], "独立提交修复"),
    "counter": ("cart", "A", 2, 3, "项目", ["patch"], "构造边界反例"),
    "cause": ("cart", "A", 2, 3, "项目", ["counter"], "向同事解释原因"),
    "review": ("review", "A", 2, 4, "复测", ["repair"], "延后检查能否迁移到另一个函数"),
}


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Preferences(Input):
    goal: str = Field("", max_length=150)
    deadline: str = ""
    mode: str = "标准学习"
    jobs: str = Field("", max_length=6000)
    scheduled: bool = False
    minutes: list[int] = Field(default_factory=lambda: [15]*7, min_length=7, max_length=7)
    foundation: str = Field("", max_length=250)


class Point(Input):
    title: str = Field(min_length=1, max_length=300)
    course: str = Field(min_length=1, max_length=120)
    chapter: str = Field("", max_length=160)
    location: str = Field("", max_length=200)
    stop: str = Field(min_length=1, max_length=500)
    kind: str = "新课"
    low: int = Field(ge=1, le=480)
    high: int = Field(ge=1, le=480)
    source: str = ""
    first: int = 1
    last: int = 1


class Rule(Input):
    override: str = ""
    locked: bool = False
    skip: bool = False
    due: str = ""
    deps: list[str] | None = Field(None, max_length=20)
    share: str = ""


def read(db):
    row = db.execute("SELECT revision,data FROM planning WHERE id=1").fetchone()
    if row:
        data = json.loads(row[1])
        # Old plans also saved a default week when only a goal or grade was changed.
        prefs = data["prefs"]
        prefs.setdefault("scheduled", prefs["minutes"] != [15] * 7)
        return row[0], data
    return 0, dict(prefs=Preferences().model_dump(), rules={}, extra={}, marks={}, today={})


def save(db, revision, data):
    db.execute("INSERT OR REPLACE INTO planning VALUES(1,?,?)",
               (revision + 1, json.dumps(data, ensure_ascii=False)))


def validate_date(value):
    if value:
        require(date.fromisoformat(value).isoformat() == value, "日期格式有误。")


def base_points(cart=False):
    points = {}
    for key, (course, level, low, high, kind, deps, reason) in DEFAULTS.items():
        if course == "cart" and not cart:
            continue
        lesson = LESSONS[key]
        points[key] = dict(id=key, title=lesson["title"], course=CATALOG[course][0],
                           chapter="课堂示例", location="、".join(s["id"] for s in lesson["sources"]),
                           stop=lesson["goal"], kind=kind, low=low, high=high, base=level,
                           deps=deps, basis=reason, origin="内置课程", launch=course, reading=lesson["item"]["public"]["explanation"])
    return points


def topic(run, index):
    if run["course"] != "material":
        return run["keys"][index]
    if not study.catalog(run):
        return "prepare-" + run["id"]
    return study.unit_id(run, index)


def material_points(points, run):
    for i, unit in enumerate(study.catalog(run) or [None]):
        key = topic(run, i)
        ids = unit["source_ids"] if unit else [s["id"] for s in run["sources"]]
        level = (unit or {}).get("priority", "A")
        brief = level in ("B", "C")
        points.setdefault(key, dict(
            id=key, course=run["name"], chapter="资料课", source=run["sourceId"],
            title=unit["goal"] if unit else "准备小节", location="、".join(ids),
            stop=unit["task"] if unit else "选定一个目标", kind="新课",
            low=3 if unit and not brief else 1, high=6 if unit and not brief else 2,
            base=level, basis=(unit or {}).get("reason", "所选资料的可观察目标"),
            origin="模型建议" if run["provider"] == "deepseek" and unit else "资料选段",
            requires=unit["requires"] if unit else [], deps=[], unit=i, owner=run["id"],
            issue=run.get("blockedUnits", {}).get(key)))


def collect(runs, data, today):
    points = base_points(any(r["course"] == "cart" for r in runs))
    counts = defaultdict(Counter)
    points.update({k: p.copy() for k, p in data["extra"].items()})
    # Newest observations take precedence, including a pending or invalidated attempt.
    for run in runs:
        if run["course"] == "material":
            material_points(points, run)
        # A transfer can reuse the same unit ID later in this very lesson. Visit
        # later steps first, keeping history order for ties between lessons.
        for i in reversed(range(len(run["steps"]))):
            step = run["steps"][i]
            p = points[topic(run, i)]
            reflection.recurring(step, counts[p["id"]])
            answers = attempts(step)
            if answers or step["state"] not in ("open", "feedback"):
                when = step.get("settled", answers[-1]["day"] if answers else "")
                # Resuming an older classroom must not move its evidence ahead of a newer day.
                if "label" not in p or when > p["when"]:
                    p["label"] = status(step)
                    p["frozen"] = step["state"] == "pending"
                    p["delayed"] = delayed(step, runs)
                    p["when"] = when
                    p["evidenceRun"] = run["id"]
                    if run["course"] == "material" and not p.get("issue"):
                        # A newer unstarted plan must not erase the prior task used for review.
                        p.update(owner=run["id"], unit=i, title=run["units"][i]["goal"])
        if not run["finished"]:
            i = len(run["steps"]) if run.get("awaitLesson") else max(0, len(run["steps"]) - 1)
            current = points[topic(run, i)]
            if "resume" not in current:
                current["resume"] = run["id"]
                current["closing"] = bool(not run.get("awaitLesson") and run["steps"] and run["steps"][-1]["state"]
                                          in ("shown", "passed", "void", "skipped"))
    for k, tally in counts.items():
        if (tally and tally.most_common(1)[0][1] >= 2 and not points[k].get("frozen")
                and points[k].get("label") != "本次独立完成"):
            points[k]["repairFirst"] = reflection.REMEDY[tally.most_common(1)[0][0]]
    return points


def group_points(points):
    """Links are explicit and reversible. Collapse dependencies, never erase the source."""
    groups = defaultdict(list)
    for key, p in points.items():
        target = p["share"]
        if target and target in points:
            require(not points[target]["share"] and key != target, "请直接关联到未关联的知识点。")
        else:
            target = key
        groups[target].append(key)
    return groups


def enrich(points, data, today, samples):
    prefs = data["prefs"]
    quotes = planner.jobs(prefs["jobs"])
    for key, p in points.items():
        rule = Rule(**data["rules"].get(key, {})).model_dump(exclude_none=True)
        p.update(rule)
        planner.recommend(p, prefs, quotes, samples.get(key, []))
        p["mark"] = data["marks"].get(key, "")
        p.setdefault("label", "尚未验证")
        p.setdefault("when", "")
        p["related"] = []
    for root, keys in group_points(points).items():
        # Share only actual independent evidence. A manual check-off is never a grade.
        verified = [points[k] for k in keys if points[k]["label"] == "本次独立完成"]
        for k in keys:
            p = points[k]
            p["related"] = [x for x in keys if x != k]
            if verified and p["label"] == "尚未验证":
                other = max(verified, key=lambda v: v["when"])
                p.update(label=other["label"], when=other["when"], evidenceRun=other["evidenceRun"],
                         sharedEvidence=other["id"])
            label = p["label"]
            if p.get("frozen"):
                # Keep any explicit date for a later decision, but do not use
                # disputed evidence to schedule remediation or confer credit.
                p.update(weak=False, nextReview="", done=False)
                continue
            p["weak"] = label not in ("尚未验证", "本次独立完成")
            due = planner.review_day(label, p["when"], p["level"]) if p["when"] else ""
            if p.get("delayed"):
                due = planner.after(p["when"], 7)
            if not p["when"] and p["weak"]:
                due = today  # Legacy skips lack a timestamp. Make them eligible immediately.
            if p["mark"] and p.get("repairFirst"):
                due = planner.after(p["mark"], 1)
            elif p["mark"] and p["mark"] >= p["when"]:
                due = planner.after(p["mark"], 1) if p["level"] == "S" else ""
            p["nextReview"] = p["due"] or due
            p["done"] = bool((p["mark"] or label == "本次独立完成") and not p["nextReview"])
    return quotes


def tasks_for(points, runs, today):
    active = next((r["id"] for r in runs if not r["finished"]), None)
    aliases = {k: p["share"] or k for k, p in points.items()}
    for root, keys in group_points(points).items():
        members = [points[k] for k in keys if not points[k]["skip"]]
        if not members:
            members = [points[root]]
        # A shared slot must open the same member whose date and excerpt are shown.
        eligible = [x for x in members if x.get("resume") or
                    (not x.get("issue") and not x.get("frozen") and x["level"] != "C")]
        p = min(eligible or members, key=lambda x: (
            bool(active and x.get("resume") != active), not bool(x.get("resume")),
            x["nextReview"] or "9999-12-31", x["done"], "SABC".index(x["level"]), x["high"]))
        current = bool(active and p.get("resume") == active)
        deps = sorted({aliases.get(d, d) for x in members for d in x["deps"] if aliases.get(d, d) != root})
        if any(x["id"] in x["deps"] for x in members):
            deps.append(root)
        kind, stop, why, minutes = p["kind"], p["stop"], p["reason"], p["estimated"]
        due = p["nextReview"]
        done = p["done"] and not due
        if p["id"] == "review" and not due and not done:
            previous = points["repair"]
            if previous["when"]:
                due = planner.after(previous["when"], 1)

        if due or kind == "复测":
            kind = "复测"
            why = ("有受助、订正或待复查记录，安排短复测" if p["weak"]
                   else "按复测日期检验能否独立完成")
            if p["when"] and p["level"] == "S" and not p["weak"]:
                why = "核心能力已独立作答，延后复测"
        if p.get("repairFirst") and not p.get("resume") and not p["mark"]:
            kind, minutes, stop = "前置", min(3, minutes), p["repairFirst"]
            why = "同类错误出现至少两次，先补基础，再换题验证"
        if p.get("resume"):
            if p.get("closing"):
                minutes, stop = 1, "核对反馈并决定下一步"
            kind, due, done = "续课", "", False
            why = "保留了上次的进度，先接着做完当前任务"
            # A previously opened task does not need to wait for its course again.
            deps = []
        if p["level"] == "B" and kind != "复测" and not current:
            kind, stop = "阅读", "说明用途和一个例子即可"
        deps = [d for d in deps if d not in points or points[d]["label"] not in
                ("本次独立完成", "受助完成", "订正完成", "重复练习完成")]
        if p["id"] == "review" and not p.get("resume") and not points["repair"]["when"] and not due:
            # Held in reserve until the transfer exercise has actually been attempted.
            if not any(root in other["deps"] for other in points.values()):
                continue
        blocked = ""
        if not p.get("resume"):
            if p.get("frozen"):
                blocked = "判定待核对，暂不安排复测"
            elif p.get("issue"):
                blocked = "资料待补，请到课程重点核对选段"
        yield dict(id=root, point=p["id"], course=p["course"], title=p["title"], stop=stop,
                   builtin=p["id"] in DEFAULTS,
                   minutes=minutes, kind=kind, due=due, done=done, level=p["level"], deps=deps,
                   blocked=blocked,
                   current=current, weak=p["weak"], skip=p["skip"], relevant=p["relevant"], why=why)


def periods(db, data, today):
    times = defaultdict(float)
    samples = defaultdict(list)
    for day, _, topic_id, kind, seconds in db.execute(
            """SELECT day,owner,topic,kind,SUM(seconds) FROM study_time
               WHERE day>=? GROUP BY day,owner,topic,kind ORDER BY day""", (planner.after(today, -28),)):
        if day == today:
            times[kind] += seconds
        if kind == "active" and seconds >= 60:
            samples[topic_id].append(ceil(seconds / 60))
    wait = db.execute("""SELECT COALESCE(SUM(ms),0) FROM calls
                        WHERE date(started,'unixepoch','localtime')=? AND model != 'offline-1'""",
                      (today,)).fetchone()[0]
    times["wait"] = wait / 1000
    times["active"] = max(0, round(times["active"] + times.pop("adjust", 0)))
    days = []
    for i in range(7):
        day = planner.after(today, i)
        weekday = date.fromisoformat(day).weekday()
        prefs = data["prefs"]
        capacity = data["today"].get(day, prefs["minutes"][weekday] if prefs["scheduled"] else None)
        if capacity is not None and prefs["deadline"] and day > prefs["deadline"]:
            capacity = 0
        days.append(dict(day=day, weekday=weekday, capacity=capacity,
                         spent=ceil(times["active"]/60) if not i else 0))
    return days, {k: round(times[k]) for k in ("active", "paused", "wait")}, samples


def view(db, runs, today=None):
    today = today or date.today().isoformat()
    revision, data = read(db)
    points = collect(runs, data, today)
    days, times, samples = periods(db, data, today)
    quotes = enrich(points, data, today, samples)
    prefs = data["prefs"]
    last = prefs["deadline"]
    tasks = list(tasks_for(points, runs, today))
    calendar = planner.schedule(tasks, days, prefs["mode"], last)
    return calendar | dict(revision=revision, prefs=prefs, quotes=quotes, times=times,
                           points=list(points.values()), today=today, custom=bool(revision))


def remove_points(db, data, keys):
    for key in keys:
        for table in ("rules", "marks", "extra"):
            data[table].pop(key, None)
        db.execute("DELETE FROM study_time WHERE topic=?", (key,))
    for rule in data["rules"].values():
        if rule.get("share") in keys:
            rule.pop("share")


def cleanup(db, runs, source=None):
    revision, data = read(db)
    before = json.dumps(data)
    points = collect(runs, data, date.today().isoformat())
    keys = (set(data["rules"]) | set(data["marks"])) - points.keys()
    if source:
        keys.update(k for k, v in data["extra"].items() if v.get("source") == source)
    remove_points(db, data, keys)
    if before != json.dumps(data):
        save(db, revision, data)


def update(db, runs, cmd, get_source):
    revision, data = read(db)
    today = date.today().isoformat()
    require(cmd.revision == revision, "另一页面已调整计划。请刷新后重试。")
    points = collect(runs, data, today)
    key = cmd.choice
    try:
        payload = json.loads(cmd.text)
        require(isinstance(payload, dict))
        if cmd.action == "skipWeek":
            data["skipWeek"] = reflection.monday(today)
        elif cmd.action == "preferences":
            # Legacy clients enabled weekly scheduling by sending the seven numbers.
            payload.setdefault("scheduled", "minutes" in payload)
            prefs = Preferences.model_validate(payload)
            require(prefs.mode in planner.MODES and all(0 <= m <= 1440 for m in prefs.minutes),
                    "每日可用时间应在 0–1440 分钟之间。")
            validate_date(prefs.deadline)
            data["prefs"] = prefs.model_dump()
            data["today"] = {}
        elif cmd.action == "today":
            require(type(payload.get("minutes")) is int and 0 <= payload["minutes"] <= 1440,
                    "请输入今天可用的分钟数。")
            data["today"] = {today: payload["minutes"]}
        elif cmd.action == "adjustTime":
            require(type(payload.get("minutes")) is int and 0 <= payload["minutes"] <= 1440)
            _, times, _ = periods(db, data, today)
            db.execute("INSERT INTO study_time VALUES(?,?,?,?,?,?,?)",
                       (str(cmd.token), today, "", "", time.time(),
                        payload["minutes"] * 60 - times["active"], "adjust"))
        elif cmd.action == "addPoint":
            require(len(data["extra"]) < 200, "最多添加 200 个自定知识点。")
            point = Point.model_validate(payload)
            require(point.kind in planner.KINDS[:5] and point.low <= point.high,
                    "请检查任务类型和用时范围。")
            if point.source:
                source = get_source(db, point.source)
                require(1 <= point.first <= point.last <= len(source["spans"]))
                point.location = f"{source['name']} v{source['version']} · P{point.first}–P{point.last}"
            key = "own-" + str(uuid4())
            base = "B" if point.kind == "阅读" else "A"
            data["extra"][key] = dict(**point.model_dump(), id=key, base=base, deps=[],
                                       origin="资料选段" if point.source else "自定目标",
                                       basis="只需了解用途" if base == "B" else "按典型任务暂定")
        else:
            require(key in points, "知识点已变化，请刷新计划。")
            if cmd.action == "pointRule":
                rule = Rule.model_validate(payload)
                require(rule.override in ("", *planner.LEVELS) and (not rule.locked or rule.override))
                validate_date(rule.due)
                require(not rule.share or rule.share in points)
                require(all(d in points for d in rule.deps or []), "前置已移除，请重新选择。")
                data["rules"][key] = rule.model_dump(exclude_none=True)
                if rule.share:
                    enrich(points, data, today, {})
            elif cmd.action == "deferReview":
                enrich(points, data, today, {})
                for keys in group_points(points).values():
                    if key in keys:
                        for member in keys:
                            p = points[member]
                            if member == key or (p["nextReview"] and p["nextReview"] <= today):
                                data["rules"].setdefault(member, {})["due"] = planner.after(today, 1)
                        break
            elif cmd.action == "restorePoint":
                data["rules"].pop(key, None)
            elif cmd.action == "markPoint":
                require(not points[key].get("resume"), "请在原课堂完成或跳过当前题。")
                if payload.get("done") is True:
                    data["marks"][key] = today
                    data["rules"].get(key, {}).pop("due", None)
                else:
                    data["marks"].pop(key, None)
            elif cmd.action == "removePoint":
                require(key in data["extra"])
                remove_points(db, data, {key})
            else:
                raise Invalid("不支持此计划操作。")
    except (ValueError, ValidationError, RecursionError):
        raise Invalid("请检查日期、文本长度和时间范围。") from None
    save(db, revision, data)
    return key


def log_time(db, cmd, run=None):
    # The client sends visible, active intervals only. Clip overlaps across tabs.
    now = time.time()
    if db.execute("SELECT 1 FROM study_time WHERE token=?", (str(cmd.token),)).fetchone():
        return
    require(1 <= cmd.first <= 30000)
    owner = str(cmd.target or "")
    if run:
        if run["paused"]:
            return
        require(0 <= cmd.last < max(len(run["steps"]) + int(bool(run.get("awaitLesson"))), 1))
        key = topic(run, cmd.last)
    else:
        _, data = read(db)
        key = cmd.choice
        require(key in data["extra"] or key in DEFAULTS or key.startswith("unit-"))
    last = db.execute("SELECT MAX(end) FROM study_time WHERE kind='active'").fetchone()[0]
    duration = min(cmd.first / 1000, max(0, now - last)) if last else cmd.first / 1000
    db.execute("INSERT INTO study_time VALUES(?,?,?,?,?,?,?)",
               (str(cmd.token), date.today().isoformat(), owner, key, now, duration, "active"))


def observe(db, run, cmd):
    now = time.time()
    if cmd.action == "pause" or (cmd.action == "speak" and run["paused"]):
        run["pausedAt"] = now
    if cmd.action == "resume" and "pausedAt" in run:
        since = run.pop("pausedAt")
        midnight = datetime.combine(date.today(), datetime.min.time()).timestamp()
        db.execute("INSERT INTO study_time VALUES(?,?,?,?,?,?,?)",
                   (str(cmd.token), date.today().isoformat(), run["id"], "", now,
                    max(0, now - max(midnight, since)), "paused"))
    # A review changes the interpretation of an existing attempt. It is not a
    # fresh attempt on today's last task (which can belong to another unit).
    if not run["steps"]:
        return
    step = run["steps"][-1]
    if cmd.action == "speak" and step["state"] in ("shown", "skipped"):
        previous = db.execute("SELECT json_extract(data, '$.steps[#-1].state') FROM runs WHERE id=?",
                              (run["id"],)).fetchone()
        if not previous or previous[0] == step["state"]:
            return
    elif cmd.action not in ("submit", "solution", "skip", "assess") or step["state"] == "open":
        return
    step["settled"] = date.today().isoformat()
    rev, data = read(db)
    k = topic(run, len(run["steps"]) - 1)
    if k in data["marks"] or data["rules"].get(k, {}).get("due"):
        data["marks"].pop(k, None)
        data["rules"].get(k, {}).pop("due", None)
        save(db, rev, data)
