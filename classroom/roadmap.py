"""Cross-course planning. Publish only complete maps. Re-rank from local evidence on read."""
from collections import defaultdict, deque
from hashlib import sha256
import json
from math import ceil
from uuid import uuid4

from . import adaptive, chapters, generation, planning, pricing, providers
from .engine import require

SCHEMA = """
CREATE TABLE IF NOT EXISTS roadmaps(id TEXT PRIMARY KEY, slot TEXT UNIQUE, data TEXT);
"""
DEFAULT_GOAL = "计算机通用求职准备，优先读懂、解释、排错和动手应用，不预设具体岗位。"
BATCH = 20
OUTPUT = 4096


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _get(db, slot):
    row = db.execute("SELECT data FROM roadmaps WHERE slot=?", (slot,)).fetchone()
    return json.loads(row[0]) if row else None


def _put(db, slot, value):
    db.execute("INSERT OR REPLACE INTO roadmaps VALUES (?,?,?)", (value["id"], slot, _json(value)))


def forget(db, source):
    for slot in ("draft", "active"):
        job = _get(db, slot)
        if job and source in job.get("snapshot", job)["sources"]:
            db.execute("DELETE FROM roadmaps WHERE slot=?", (slot,))


def _sources(db):
    # Imported source IDs are immutable. Selection ranges and search hits do not affect the map.
    return [row[0] for row in db.execute("""
        SELECT id FROM sources AS s WHERE version=(
            SELECT MAX(version) FROM sources WHERE name=s.name
        ) ORDER BY rowid
    """)]


def _input(db, folder):
    return dict(sources=_sources(db), goal=planning.read(db)[1]["prefs"]["goal"].strip(),
                prices=pricing.rates(folder))


def _fingerprint(snapshot, draft):
    # Another window must not change the number of batches the learner just approved.
    resume = [draft["id"], draft["revision"]] if draft else None
    return sha256(_json([snapshot, resume]).encode()).hexdigest()


def _batches(catalog):
    # Interleave courses so the model can compare them even when one book is very long.
    groups = defaultdict(deque)
    for item in catalog:
        if not item.get("issue"):
            groups[item["sourceId"]].append(item)
    queue, ordered = deque(groups.values()), []
    while queue:
        group = queue.popleft()
        ordered.append(group.popleft())
        if group:
            queue.append(group)
    return [ordered[i:i + BATCH] for i in range(0, len(ordered), BATCH)]


def _request(job):
    batch = job["batches"][job["revision"]]
    current = [{k: c[k] for k in ("id", "course", "title", "sample")} for c in batch]
    # Keep both foundation chapters and recent prerequisites available across batches.
    eligible = [c for c in job["rows"] if c["priority"] != "C"]
    prior = eligible[:12] + eligible[12:][-20:]
    context = [{k: c[k] for k in ("id", "course", "title", "priority")} for c in prior]
    overview = []
    for group in job["batches"][job["revision"] + 1:]:
        overview.extend(c["course"] + " · " + c["title"] for c in group)
        if len(overview) >= 40:
            break
    return dict(goal=job["goal"] or DEFAULT_GOAL, chapters=current, context=context,
                overview="\n".join(overview)[:1600])


def _cost(prices, count):
    # A ceiling for both attempts of every batch. Generation also checks each actual prompt.
    if not prices:
        return 0
    return count * ceil(2 * pricing.estimate(prices, 96_000, OUTPUT) / pricing.CENT)


def current(db, runs, plan):
    active = _get(db, "active")
    ids = _sources(db)
    goal = plan["prefs"]["goal"].strip()
    result = dict(count=len(ids), stale=bool(active), goal=goal, defaultGoal=DEFAULT_GOAL,
                  rows=[], next=None, id=None)
    if active and active["sources"] == ids and active["goal"] == goal:
        result.update(id=active["id"], stale=False, usage=active["usage"])
        result.update(adaptive.arrange(active["rows"], runs, plan["today"], plan["points"]))
    return result


def summary(db, runs, plan):
    result = current(db, runs, plan)
    rows = result.pop("rows")
    result.pop("usage", None)
    result["recommended"] = rows[0] if result["next"] else None
    return result


def preview(db, runs, folder):
    snapshot = _input(db, folder)
    result = current(db, runs, planning.view(db, runs))
    catalog = chapters.catalog(db)
    batches = len(_batches(catalog))
    draft = _get(db, "draft")
    ready = bool(draft and draft["snapshot"] == snapshot)
    return dict(**result, **providers.model_status(folder), prices=snapshot["prices"],
                fingerprint=_fingerprint(snapshot, draft), catalog=catalog, batches=batches,
                budget=_cost(snapshot["prices"], batches), completed=draft["revision"] if ready else 0,
                draftGoal=draft["goal"] if ready else None)


def _start(db, cmd, folder):
    snapshot = _input(db, folder)
    draft = _get(db, "draft")
    require(cmd.target is None and cmd.choice == _fingerprint(snapshot, draft),
            "资料、目标、规划进度或费率已变动，请刷新后重新确认。")
    require(providers.configured(folder), "请先接入 DeepSeek。")
    require(snapshot["prices"], "请核对本机费率。")
    goal = cmd.text.strip()
    require(len(goal) <= 150, "请把目标控制在 150 字内。")
    if draft and draft["snapshot"] == snapshot and draft["goal"] == goal:
        # Reuse validated responses, never a request in flight. A new ID invalidates old clients.
        job = draft
        past = generation.usage(db, job)
        job["pastCalls"] = job.get("pastCalls", 0) + len(past["calls"])
        job["pastCost"] = job.get("pastCost", 0) + past["reserved"]
    else:
        catalog = chapters.catalog(db)
        batches = _batches(catalog)
        require(batches, "请先导入有正文的课程资料。")
        job = dict(goal=goal, revision=0, snapshot=snapshot, batches=batches, rows=[],
                   problems=[c for c in catalog if c.get("issue")])
    remaining = len(job["batches"]) - job["revision"]
    job.update(id=str(uuid4()), roadmap=True, provider="deepseek", prices=snapshot["prices"],
               maxOutput=OUTPUT, timeout=60, limit=2 * remaining, stopped=False,
               budget=_cost(snapshot["prices"], remaining))
    _put(db, "draft", job)
    return job["id"]


def update(db, cmd, folder):
    if cmd.action == "mapCancel":
        job = _get(db, "draft")
        if job and job["id"] == str(cmd.target):
            job["stopped"] = True
            _put(db, "draft", job)
        return str(cmd.target)
    require(cmd.consent, "请先确认本次外发内容及费用。")
    if cmd.action == "mapStart":
        return _start(db, cmd, folder)
    job = _get(db, "draft")
    require(job and job["id"] == str(cmd.target) and not job["stopped"]
            and job["revision"] == cmd.revision, "规划已更新或取消，请返回路线。")
    def preflight():
        require(job["snapshot"] == _input(db, folder), "资料、目标或费率已变动，请刷新后重新规划。")
        require(providers.configured(folder), "请先接入 DeepSeek。")

    db.commit()
    answer = generation.Generation(db, job, cmd, folder, preflight)("roadmap", _request(job))
    db.execute("BEGIN IMMEDIATE")
    generation.check_revision(db, job)
    require(job["snapshot"] == _input(db, folder), "资料、目标或费率已变动，未采用本次规划。")
    batch = {c["id"]: c for c in job["batches"][job["revision"]]}
    job["rows"].extend(batch[row["id"]] | row for row in answer["chapters"])
    job["revision"] += 1
    if job["revision"] < len(job["batches"]):
        _put(db, "draft", job)
    else:
        revision, prefs = planning.read(db)
        if job["goal"] != prefs["prefs"]["goal"]:
            prefs["prefs"]["goal"] = job["goal"]
            planning.save(db, revision, prefs)
        rows = job["rows"] + [c | dict(priority="C", requires=[], reason=c["issue"], task="")
                              for c in job["problems"]]
        for row in rows:
            row.pop("sample")
        usage = generation.usage(db, job)
        usage.update(pastCalls=job.get("pastCalls", 0), pastCost=job.get("pastCost", 0))
        active = dict(id=job["id"], goal=job["goal"], sources=job["snapshot"]["sources"],
                      rows=rows, usage=usage)
        _put(db, "active", active)
    return job["id"]


def guidance(db, runs, cmd):
    """Bind lesson consent to the current recommendation, never a client-supplied prompt."""
    result = current(db, runs, planning.view(db, runs))
    step = result["next"]
    message = "路线或答题进度已更新，请回到求职路线查看下一步。"
    require(result["id"] == str(cmd.routeVersion) and step and step["chapter"] == cmd.routeChapter, message)
    row = result["rows"][0]
    if cmd.action == "revisit":
        require(step["kind"] == "review" and str(cmd.target) == step["runId"]
                and cmd.first == step["unit"] and cmd.choice == step["point"], message)
    else:
        require(step["kind"] == "study" and str(cmd.target) == row["sourceId"]
                and cmd.first == step["start"] and cmd.last == row["last"]
                and (cmd.action == "previewLesson" or cmd.guided), message)
    require(cmd.pace == step["pace"], message)
    return dict(chapter=row["id"], goal=result["goal"] or DEFAULT_GOAL,
                priority=row["effectivePriority"], task=row["task"], pace=step["pace"])
