"""A single authorized classroom. Persist each boundary before another model call."""
import re

from uuid import uuid4

from . import study
from .engine import attempts, blind, explain, record_grade, require, status, transition
from .providers import MODEL

PROTOCOL = "teacher-2"
LOCAL = {"grant", "revoke", "preference", "aside", "asideDraft", "discardAnswer", "defer",
         "resumeTask", "resolveReview", "savePlace", "note", "challenge", "continueTalk", "readDraft"}
REMOTE = {"speak", "assess", "advance", "extend", "verify"}
SETTLED = {"shown", "skipped", "passed", "void"}


def scope(run):
    ids = [s["number"] for s in run["sources"]]
    return dict(protocol=PROTOCOL, provider="deepseek", model=MODEL, source=run["sourceId"],
                first=min(ids), end=max(max(ids), (run.get("guide") or {}).get("end", 0)),
                # A discontinuous manual selection never authorizes the gaps.
                selected=None if run.get("guide") else sorted(ids))


def authorized(run):
    return run.get("provider") == "deepseek" and bool(run.get("scope")) and run["scope"] == scope(run)


def section_complete(run):
    """Only a finished plan covers its full window, never a jump or a parked task."""
    guide = run.get("guide")
    if (not guide or run.get("reading") or run.get("jumpFirst") or run.get("awaitLesson")
            or len(run["steps"]) != len(run["units"])):
        return False
    ids = {f"P{n}" for n in range(guide["first"], guide["last"] + 1)}
    # Older builds parked lectures alongside unpresented targets. Match both
    # the title and the actual sources before counting one as read.
    heard = {(t["title"], frozenset(s["id"] for s in t["sources"]))
             for t in run.get("talks", []) if t.get("completed", True)}
    for u in run.get("parked", []):
        if (u.get("priority") != "C" and ids.intersection(u["source_ids"])
                and (u["goal"], frozenset(u["source_ids"])) not in heard):
            return False
    return all(u.get("priority") for u in run["units"])


def record_section(run):
    """Keep reading ranges on this material version, outside the grading events."""
    if not section_complete(run):
        return
    guide = run["guide"]
    window = [guide["first"], guide["last"]]
    ranges = run.setdefault("readSections", [])
    if window not in ranges:
        ranges.append(window)


def split_plan(run, units):
    """A short explanation is part of the conversation, never a scored step."""
    active, parked = [], []
    for item in units:
        unit = item.copy()
        explanation = unit.pop("explanation", None)
        if explanation:
            run.setdefault("talks", []).append(dict(
                before=len(run["steps"]), title=unit["goal"], text=explanation,
                sources=study.related(run, unit["source_ids"]), events=[], version=str(uuid4())))
            run["reading"] = True
        (parked if explanation or unit["priority"] == "C" else active).append(unit)
    if not active and not run.get("reading"):
        # An all-background section never reaches a question or a finish click.
        record_section(run)
    return active, parked


def finish_talk(run, practice=False, *, skipped=False):
    require(run.get("reading") and not run["paused"] and not run["finished"])
    talk = run["talks"][-1]
    draft = run.pop("readDraft", "")
    if draft:
        talk["events"].append(dict(kind="未判定草稿", text=draft))
    run.pop("reading")
    talk["completed"] = not skipped
    if practice:
        i = next(i for i, u in enumerate(run["parked"]) if u["goal"] == talk["title"]
                 and set(u["source_ids"]) == {s["id"] for s in talk["sources"]})
        at = len(run["steps"])
        if run.get("unitIds"):
            run["unitIds"].insert(at, run["unitIds"].pop(len(run["units"]) + i))
        run["units"].insert(at, run["parked"].pop(i))
        run["keys"] = list(range(len(run["units"])))
    if not skipped:
        record_section(run)
    if len(run["steps"]) == len(run["units"]) and not run["guide"]["more"]:
        run["finished"] = True


def followup(run):
    if run.get("paused") or run.get("finished") or run.get("awaitLesson"):
        return ""
    if run.get("pendingAnswer"):
        return "assess"
    if "reviewIndex" in run:
        return "verify"
    if run.get("reading"):
        return ""
    if run.get("jumpFirst"):
        return "extend"
    steps = run["steps"]
    if not steps and not study.catalog(run):
        return "plan"
    if not steps or steps[-1]["state"] in SETTLED or steps[-1].get("deferred"):
        if len(steps) < len(run["units"]):
            return "advance" if steps or not run.get("guide") else "beginGuided"
        if (run.get("guide") or {}).get("more"):
            return "extend"
        if steps:
            return "finish"
    return ""


def projection(run):
    visible = []
    for step in run["steps"]:
        item = step["lesson"]
        hidden = blind(step)
        visible.append(dict(task=item["item"]["public"] | ({"explanation": ""} if hidden else {}),
                            sources=[] if hidden else item["sources"], version=item["version"],
                            state=step["state"]))
    return dict(learning=learning(run), reading=bool(run.get("reading")), talks=run.get("talks", []),
                readDraft=run.get("readDraft", ""), transcript=visible, authorized=authorized(run), protocol=PROTOCOL,
                scope=scope(run), followup=followup(run), preference=run.get("preference", ""),
                aside=run.get("aside", False), asideDraft=run.get("asideDraft", ""),
                pendingAnswer=(run.get("pendingAnswer") or {}).get("text"), notes=run.get("notes", []),
                place=run.get("place"), reviewIndex=run.get("reviewIndex"),
                canDefer=any(s["state"] == "pending" and not s.get("deferred") for s in run["steps"]))


def learning(run):
    """Recompute evidence after a dispute, using the frozen unit identity, never just its title."""
    open_checks, verified, pending, summary = {}, [], [], []
    for i, step in enumerate(run["steps"]):
        lesson = step["lesson"]
        if blind(step):
            continue
        task = lesson["title"][:100]
        key = study.unit_id(run, i)
        ref = dict(step=i+1, task=task)
        if step["state"] == "pending":
            pending.append(ref)
            continue
        if step["state"] == "void":
            continue
        answers = attempts(step)
        for a in answers:
            if a["simulated"]:
                continue
            item = dict(**ref, attempt=a["sequence"], observed=a["text"][:200],
                        feedback=a["feedback"][:180], assisted=a["assisted"])
            if a["verdict"] in {"partial", "incorrect"}:
                open_checks[key] = item | dict(check=a["focus"][:180] or a["feedback"][:180])
            elif a["verdict"] == "correct" and status(step) == "本次独立完成":
                prior = open_checks.pop(key, None)
                if prior:
                    item.update(from_step=prior["step"], from_attempt=prior["attempt"], from_check=prior["check"])
                verified.append(item)
        label = status(step)
        if label in ("受助完成", "看过答案 · 待复习") and key not in open_checks:
            open_checks[key] = dict(**ref, attempt=len(answers), observed="", feedback="", assisted=True,
                                    check="换一个新情境，独立应用这个关系。")
        if answers:
            summary.append(dict(**ref, kind=label, text=answers[-1]["feedback"][:160]))
        # Keep a checkable anchor for the first analogy, even across many follow-ups.
        examples = [e for e in step["events"] if e.get("action") == "explain" and e["kind"] == "老师"]
        if examples:
            summary.append(dict(**ref, kind="讲解", text=examples[0]["text"][:220]))
    for talk in run.get("talks", [])[-4:]:
        summary.append(dict(step=talk["before"], task=talk["title"][:100], kind="听讲", text=talk["text"][:160]))
    return dict(to_verify=sorted(open_checks.values(), key=lambda row: row["step"])[-10:],
                verified=verified[-10:], pending=pending[-10:],
                summary=sorted(summary, key=lambda row: row["step"])[-10:])


def teaching_context(run):
    """Supply bounded references to the current course, omitting drafts and hidden solutions."""
    report = learning(run)
    recent = []
    for step in run["steps"][-3:]:
        if step["state"] in {"pending", "void"}:
            continue
        effective = {a["id"]: a for a in attempts(step)}
        for event in step["events"][-10:]:
            event = effective.get(event.get("id"), event)
            if event["kind"] not in {"原答", "补充作答", "插话", "老师", "概念答疑", "追问", "提示"}:
                continue
            recent.append({k: event[k][:420] for k in ("kind", "text", "feedback", "focus") if event.get(k)})
    if run.get("talks"):
        talk = run["talks"][-1]
        if talk["before"] == len(run["steps"]):
            recent.append(dict(kind="讲解", text=talk["text"]))
            recent.extend(dict(kind=e["kind"], text=e["text"][:420]) for e in talk["events"][-6:]
                          if e["kind"] != "未判定草稿")
    return dict(preference=run.get("preference", ""), recent=recent[-8:],
                to_verify=report["to_verify"][-3:], summary=report["summary"][-4:],
                verified=[dict(task=e["task"], step=e["step"]) for e in report["verified"][-3:]],
                unresolved=report["pending"][-2:])


def disputed(run):
    return next((i for i in reversed(range(len(run["steps"]))) if run["steps"][i]["state"] == "pending"
                 and not run["steps"][i].get("deferred")), None)


def defer(run):
    index = disputed(run)
    require(index is not None)
    step = run["steps"][index]
    step.update(deferred=True)
    step["events"].append(dict(kind="暂挂", text="这道题先放着。原判保留，暂不计入学习证据。"))
    run.pop("reviewIndex", None)


def local(run, cmd):
    action, text = cmd.action, cmd.text
    if action == "grant":
        require(cmd.consent, "需先同意本课的发送范围。")
        run["scope"] = scope(run)
        run.pop("revoked", None)
    elif action == "revoke":
        run.pop("scope", None)
        run["revoked"] = True
    elif action == "savePlace":
        run["place"] = max(0, min(cmd.first, 10_000_000))
    elif action == "preference":
        require(len(text) <= 100)
        run["preference"] = text.strip()
    elif action == "note":
        require(text.strip())
        run.setdefault("notes", []).append(dict(step=len(run["steps"]), text=text))
    elif action == "defer":
        defer(run)
    elif action == "continueTalk":
        finish_talk(run)
    elif action == "readDraft":
        require(run.get("reading") and not run["paused"])
        run["readDraft"] = text
    elif action == "challenge":
        require(not run["paused"] and not run.get("pendingAnswer") and not run.get("awaitLesson")
                and not run.get("reading") and "reviewIndex" not in run)
        require(0 <= cmd.first < len(run["steps"]) and text.strip())
        step = run["steps"][cmd.first]
        require(attempts(step))
        transition(dict(steps=[step], paused=False, finished=False),
                   "object" if step["state"] == "pending" else "appeal", text)
        step.pop("deferred", None)
        run.update(reviewIndex=cmd.first, finished=False)
    elif action == "resolveReview":
        index = cmd.first
        require(0 <= index < len(run["steps"]) and cmd.choice in ("retain", "void"))
        step = run["steps"][index]
        require(step["state"] == "pending")
        transition(dict(steps=[step], paused=False, finished=False), cmd.choice)
        step.pop("deferred", None)
        if run.get("reviewIndex") == index:
            run.pop("reviewIndex", None)
        if index == len(run["steps"]) - 1 and step["state"] in ("open", "feedback"):
            run["finished"] = False
        if cmd.choice == "void" and len(run["units"]) == len(run["steps"]):
            # Generate a replacement only if the learner has no other queued task.
            variation(run, index)
            run["finished"] = False
    elif action == "discardAnswer":
        proposal = run.pop("pendingAnswer", None)
        require(proposal)
        run["steps"][-1]["draft"] = proposal["text"]
    else:
        require(run["steps"] and not run["paused"] and not run["finished"])
        if action == "asideDraft":
            require(run.get("aside"))
            run["asideDraft"] = text
        else:
            run["aside"] = action == "aside"


def variation(run, index):
    """Schedule a genuinely different, blinded task without mutating a previous snapshot."""
    at = len(run["steps"])
    key = study.unit_id(run, index)
    if "unitIds" in run:
        run["unitIds"].insert(at, key)
    unit = run["units"][index]
    run["units"].insert(at, unit | {"variation": True})
    run["keys"] = list(range(len(run["units"])))


def remember(run, text, result):
    pref = result.get("preference")
    if pref and pref in text and re.search("以后|今后|长期|总是|一直|往后", text):
        run["preference"] = pref


def chapters(run, source):
    """Only present headings belonging to a continuous, authorized material range."""
    if not source or not run.get("guide") or not authorized(run) or run.get("route"):
        return {}
    grant = run["scope"]
    if source["id"] != grant["source"] or grant["selected"] is not None:
        return {}
    found = {}
    body = False
    for span in reversed(source["spans"][grant["first"]-1:grant["end"]]):
        if span["kind"] == "heading":
            title = source["original"][span["start"]:span["end"]].lstrip("# ").strip()
            if title and body and span["number"] != run["guide"]["first"]:
                found[span["number"]] = title[:100]
        elif span["kind"] != "unclosed":
            body = True
    return dict(reversed(found.items()))


def matching_chapters(run, text, source):
    # Send only the title the student mentioned, never the rest of the table of contents.
    ids = set(re.findall(r"(?<![A-Za-z0-9])P([0-9]{1,5})(?![0-9])", text))
    found = {}
    for n, title in chapters(run, source).items():
        if str(n) in ids or title in text:
            found[f"P{n} · {title}"] = n
            if len(found) >= 8:
                break
    return found


def choose_chapter(run, first):
    require(authorized(run) and not run["finished"] and not run["paused"] and not followup(run)
            and not run.get("awaitLesson") and disputed(run) is None, "先处理当前未完成的操作。")
    if run.get("reading"):
        finish_talk(run, skipped=True)
    else:
        require(run["steps"] and run["steps"][-1]["state"] in ("open", "feedback"))
        transition(run, "skip")
        run["steps"][-1]["chapterJump"] = True
    # Preserve all old evidence, the draft and the order of IDs of unpresented goals.
    at = len(run["steps"])
    run["parked"] = run["units"][at:] + run.get("parked", [])
    run["units"] = run["units"][:at]
    run.update(keys=list(range(at)), jumpFirst=first, finished=False, aside=False)


def discuss(run, text, ask, titles):
    require(text.strip())
    talk = run["talks"][-1]
    data = teaching_context(run) | dict(sources=talk["sources"], current=talk["title"],
                                        student=text, state="reading", interruption=True, chapters=list(titles))
    def check(result):
        if result["action"] == "switch" and result["target"] in titles:
            return
        if result["action"] not in {"hint", "explain", "clarify", "pause", "resume", "skip", "practice"}:
            raise ValueError("not an answer")

    result = ask("turn", data, validator=check)
    remember(run, text, result)
    talk["events"].extend([dict(kind="插话", text=text), dict(kind="老师", text=result["reply"])])
    run.pop("readDraft", None)
    if result["action"] == "switch":
        choose_chapter(run, titles[result["target"]])
    elif result["action"] in ("resume", "skip", "practice"):
        finish_talk(run, result["action"] == "practice", skipped=result["action"] == "skip")
    elif result["action"] == "pause":
        run["paused"] = True


def speak(run, cmd, ask, source=None):
    text = cmd.text
    if re.fullmatch(r"(?:今天)?(?:暂停|先暂停|先休息|休息一下|今天到这里|下课)[！。! ]*", text.strip()):
        run["paused"] = True
        if run.get("reading"):
            run.pop("readDraft", None)
        elif run.get("aside"):
            run.pop("asideDraft", None)
        elif run["steps"] and run["steps"][-1].get("draft") == text:
            run["steps"][-1]["draft"] = ""
        return
    titles = matching_chapters(run, text, source)
    if run.get("reading"):
        return discuss(run, text, ask, titles)
    require(text.strip() and run["steps"] and not run.get("awaitLesson") and not run.get("pendingAnswer"))
    step = run["steps"][-1]
    require(step["state"] in ("open", "feedback", "pending") or disputed(run) is not None)
    aside = run.get("aside", False)
    lesson, events = step["lesson"], step["events"]
    count = len(run["steps"])
    remaining = [u["goal"] for u in run["units"][count:]]
    data = teaching_context(run) | dict(sources=lesson["sources"], public=lesson["item"]["public"],
            current=lesson["title"], student=text, state=step["state"], remaining=remaining, chapters=list(titles),
            interruption=aside, review_pending=disputed(run) is not None)
    def check(result):
        action = result["action"]
        if action == "answer" and (aside or step["state"] not in ("open", "feedback")):
            raise ValueError("not an answer")
        if action == "switch" and result.get("target") not in remaining and result.get("target") not in titles:
            raise ValueError("unknown target")
        if action == "defer" and disputed(run) is None:
            raise ValueError("no dispute")
        if step["state"] == "pending" and action not in {"explain","clarify","defer","pause","dispute"}:
            raise ValueError("pending dispute")
        private = lesson["item"]["private"]
        solution = private["solution"].strip()
        if ((len(solution) > 5 and solution in result["reply"]) or
            re.search(r"(?:答案|结果|输出)\s*(?:是|为|[:：])\s*" + re.escape(solution), result["reply"])):
            raise ValueError("solution copied")
    result = ask("turn", data, validator=check)
    action = result["action"]
    remember(run, text, result)
    if action == "answer":
        run["pendingAnswer"] = dict(text=text, version=lesson["version"], sequence=len(attempts(step)) + 1)
        step["draft"] = text
        return
    if step["state"] == "pending":
        step["objectionDraft"] = ""
    elif aside:
        run["asideDraft"] = ""
    elif step.get("draft") == text:
        step["draft"] = ""
    events.append(dict(kind="插话", text=text, action=action))
    if action != "solution":
        events.append(dict(kind="老师", text=result["reply"], action=action, source_ids=result["source_ids"],
                           help=action in ("hint", "explain")))
    if action == "pause":
        run["paused"] = True
    elif action == "dispute":
        index = next((i for i in range(count-1, -1, -1) if attempts(run["steps"][i])
                      and run["steps"][i]["state"] not in ("skipped","void")), None)
        if index is None:
            events.append(dict(kind="老师", text="还没有已判的回答。请指出需要核对的地方。"))
            return
        target = run["steps"][index]
        transition(dict(steps=[target], paused=False, finished=False),
                   "object" if target["state"] == "pending" else "appeal", text)
        target.pop("deferred", None)
        run["reviewIndex"] = index
    elif action == "defer":
        defer(run)
    elif action == "resume":
        run["aside"] = False
        if step["state"] == "feedback":
            step["state"] = "open"
    elif action == "switch" and result["target"] in titles:
        choose_chapter(run, titles[result["target"]])
    elif action in ("skip", "switch", "practice", "solution"):
        run["aside"] = False
        if action == "solution":
            explain(step)
        else:
            transition(run, "skip")
        if action == "practice":
            variation(run, count-1)
        if action == "switch":
            i = count + remaining.index(result["target"])
            for key in ("units", "unitIds"):
                if key in run:
                    run[key].insert(count, run[key].pop(i))


def extend(run, source, cmd, ask):
    require(followup(run) == "extend")
    last = run["guide"]["last"]
    first = run.get("jumpFirst", last+1)
    guide = study.section(source, first, run["guide"]["end"], floor=run["scope"]["first"])
    selected = study.excerpts(source, cmd.model_copy(update={"first": guide["first"], "last": guide["last"]}))
    data = dict(objective=study.OBJECTIVE, level="沿用课堂进度", scope="仅本节", sources=selected,
                allow_explanation=True, **teaching_context(run))
    if run.get("route"):
        data.update(route=study.route_context(run), objective=run["route"]["goal"])
    units = ask("plan", data)["units"]
    record_section(run)
    run.pop("jumpFirst", None)
    run.update(guide=guide, finished=False)
    merged = {s["id"]: s for s in run["sources"] + selected}
    run["sources"] = sorted(merged.values(), key=lambda s: s["number"])
    tasks, parked = split_plan(run, units)
    for unit in tasks + parked:
        active = unit in tasks
        if "unitIds" in run:
            key = study.unit_id(run | {"units":[unit],"unitIds":[]}, 0)
            run["unitIds"].insert(len(run["units"]) if active else len(run["unitIds"]), key)
        (run["units"] if active else run.setdefault("parked", [])).append(unit)
    run["keys"] = list(range(len(run["units"])))
    if not run["units"] and not guide["more"] and not run.get("reading"):
        run["finished"] = True


def remote(run, cmd, previous, ask, source):
    require(authorized(run), "请先同意本课的发送范围。")
    require(not run["paused"] and not run["finished"])
    action = cmd.action
    if action == "speak":
        speak(run, cmd, ask, source)
        return
    require(action == followup(run))
    if action == "extend":
        extend(run, source, cmd, ask)
    elif action == "advance":
        run["keys"] = list(range(len(run["units"])))
        study.teach(run, previous, ask)
    elif action == "assess":
        step = run["steps"][-1]
        lesson = step["lesson"]
        proposal = run["pendingAnswer"]
        require(proposal["version"] == lesson["version"] and proposal["sequence"] == len(attempts(step))+1)
        data = dict(sources=lesson["sources"], item=lesson["item"], answer=proposal["text"])
        checked = ask("grade", data)
        record_grade(step, proposal["text"], checked)
        del run["pendingAnswer"]
        # At a natural stopping point a successful correction still needs independent evidence.
        # Do not displace the next planned section or schedule a chain of variants.
        actual_gap = any(a["assisted"] or a["verdict"] in {"incorrect", "partial"} for a in attempts(step))
        if (actual_gap and status(step) in ("订正完成", "受助完成") and not step.get("mode")
                and not run.get("prior") and not run.get("route") and not (run.get("guide") or {}).get("more")
                and len(run["steps"]) == len(run["units"])):
            variation(run, len(run["steps"])-1)
        if step["state"] == "pending":
            run["reviewIndex"] = len(run["steps"])-1
    elif action == "verify":
        index = run.pop("reviewIndex")
        step = run["steps"][index]
        require(step["state"] == "pending")
        route, blind_grade, advice = study.review(step, ask)
        old = attempts(step)[-1]
        if route == "verify_void" and blind_grade["verdict"] == "correct" and old["verdict"] in ("incorrect","partial","unclear"):
            # Only a second independent confirmation of the same frozen rubric can correct a verdict.
            confirm = ask("grade", dict(sources=step["lesson"]["sources"], item=step["lesson"]["item"],
                                        answer=old["text"]))
            if confirm["verdict"] == "correct":
                step["events"].append(dict(kind="更正判定", attempt=old["id"], grade=blind_grade,
                                           text=advice["reason"] + " " + blind_grade["feedback"]))
                step["state"] = "passed"
        elif route == "verify_void" and blind_grade["verdict"] == "invalid":
            step["events"].append(dict(kind="撤销坏题", text=advice["reason"]))
            step["state"] = "void"
            variation(run, index)
        elif route == "retain_original":
            original = next(e["original"] for e in reversed(step["events"]) if e["kind"]=="异议")
            step["state"] = original
            step["events"].append(dict(kind="复核结论", text="复核与原判一致。"+advice["reason"]))
