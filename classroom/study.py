"""Material classrooms use frozen excerpts and the existing plan/lesson/grade contracts."""
from hashlib import sha256
import json
import re
import unicodedata
from uuid import uuid4

import appeals
from contracts import OutputIssue, messages
from .engine import STUCK, attempts, guard, record_grade, require, status, transition


OBJECTIVE = ("自学计算机，准备求职，时间有限。优先能读懂、解释、排错和动手应用的能力，"
             "不预设岗位。若材料属于其他学科，改按该领域的实际应用和必要前置选重点。")


_INTRO = re.compile(
    r"(?:目\s*录|前言|序言?|引言|致谢|背景(?:介绍)?|写在前面|关于本书|本书简介|版权(?:声明)?"
    r"|(?:table of )?contents|preface|foreword|acknowledg(?:e)?ments|introduction)[：:]?", re.I)
_CHAPTER = re.compile(r"^(?:第[\s\d零〇一二三四五六七八九十百]+[章篇节讲]|chapter\s+\d+|[0-9]+(?:\.\d+)+\s)", re.I)
_CONTENTS = re.compile(r"(?:[.…·]{2,}|\s{3,})\s*\d+\s*$|\]\(#[^)]*\)\s*$")
_CODE = re.compile(r"^(?:(?:def|class|if|for|while|return|import|from|public|const|let|var)\s+"
                   r"|#include\b|[a-zA-Z_]\w*(?:\.\w+)*\s*(?:\(|[+*/-]?=(?!=)))")


def _body_start(source, end):
    """Skip only recognizable front matter with a usable successor in this selection."""
    found, intro, candidate = False, False, None
    for s in source["spans"][:end]:
        if s["kind"] in ("unclosed", "code", "codePart"):
            return (candidate or s["number"]) if found and s["kind"] != "unclosed" else 1
        text = source["original"][s["start"]:s["end"]].strip()
        lines = text.splitlines()
        title = lines[0].strip("# \t") if lines else ""
        contents = bool(lines and all(_CONTENTS.search(line[-160:]) for line in lines))
        if _INTRO.fullmatch(title) or contents:
            found, candidate = True, None
            intro = not contents and not re.fullmatch(r"目\s*录|(?:table of )?contents", title, re.I)
        elif s["kind"] == "heading" or _CHAPTER.match(title):
            if found:
                candidate = candidate or s["number"]
                intro = False
                if len(lines) > 1 and s["kind"] != "heading":
                    return candidate
        elif not found:
            break
        elif not intro:
            return candidate or s["number"]
    return 1


def _paired(source, previous, current):
    if previous.get("document") != current.get("document"):
        return False
    if previous.get("page") != current.get("page"):
        return current.get("page") == (previous.get("page") or 0) + 1
    if current["kind"] in ("code", "codePart"):
        return True
    start = current["start"]
    return bool(_CODE.match(source["original"][start:min(start + 200, current["end"])].lstrip()))


def section(source, first, end, *, floor=None):
    """Select whole spans. Only a continuing class can reuse previously authorized context."""
    spans = source["spans"]
    require(1 <= first <= end <= len(spans), "请选择有效段号。")
    if floor is None:
        if first == 1:
            first = _body_start(source, end)
    else:
        require(1 <= floor <= first, "请核对本课的授权范围。")
    start = first
    overlap = 0
    if floor is not None and first > floor:
        previous, current = spans[first - 2:first]
        if (current["kind"] != "heading" and previous["kind"] not in ("unclosed", "heading")
                and _paired(source, previous, current)
                and current["end"] - current["start"] + previous["end"] - previous["start"] <= 12_000):
            # Reserve room for one predecessor, but always advance by at least one new span.
            start -= 1
            overlap = previous["end"] - previous["start"]
    size, body, last = 0, False, first - 1
    for s in spans[first - 1:end]:
        length = s["end"] - s["start"]
        previous = spans[last - 1] if last >= first else None
        if body and (s.get("document") != previous.get("document") or
                     s.get("page", 0) > previous.get("page", 0) + 1):
            break
        paired = previous and _paired(source, previous, s)
        if body and s["kind"] == "heading":
            # A repeated PDF running header is useful only with the actual next paragraph.
            following = spans[s["number"]] if s["number"] < end else None
            if not (paired and s.get("heading") and s["heading"] == previous.get("heading")
                    and following and following.get("page") == s.get("page")
                    and following["kind"] not in ("heading", "unclosed")
                    and last - first + 1 < 7
                    and size + overlap + length + following["end"] - following["start"] <= 12_000):
                break
        if body and previous["kind"] == "heading":
            paired = True
        boundary = size + length > 3600 or last - first + 1 >= 6
        if body and (s["kind"] == "unclosed" or size + length + overlap > 12000
                     or (boundary and (not paired or last - first + 1 >= 8))):
            break
        size += length
        last = s["number"]
        body |= s["kind"] != "heading"
    require(size <= 12000, "这段内容过长。请将长代码拆成独立示例后重新导入。")
    require(body, "所选范围末尾只有标题，请扩大范围或从正文开始。")
    # A trailing title without any body should not create an empty follow-up lesson.
    more = any(s["kind"] != "heading" for s in spans[last:end])
    return dict(first=start, last=last, end=end, more=more)


def excerpts(source, cmd):
    spans = source["spans"]
    require(1 <= cmd.first <= cmd.last <= len(spans), "请选择有效段号。")
    sources = []
    for span in spans[cmd.first - 1:cmd.last]:
        require(span["kind"] != "unclosed", f"请先补齐第 {span['number']} 段代码围栏，或另选范围。")
        sources.append(dict(id=f"P{span['number']}", version=source["version"], **span,
                            text=source["original"][span["start"]:span["end"]]))
    require(any(s["kind"] != "heading" for s in sources), "只有标题，请补充正文或示例。")
    require(sum(len(s["text"]) for s in sources) <= 12000, "请缩小选段至 12000 字以内。")
    return sources


def appended_guide(run, source):
    """Offer a local preview only. The old guide, frozen excerpts and grant never change."""
    guide = run["guide"]
    spans = source["spans"]
    end = len(spans)
    if (source["first"] != 1 or source["last"] != end or source["id"] != run["sourceId"]
            or any(s.get("version") != source["version"] for s in run["sources"])
            or not 1 <= guide["last"] <= guide["end"] == run["bookThrough"] < end):
        return None
    # After a jump the last span read may precede the original limit. Only orphan
    # headings can be carried forward, never mark skipped material as completed.
    if any(s["kind"] != "heading" for s in spans[guide["last"]:guide["end"]]):
        return None
    for span in spans[guide["end"]:]:
        if span["kind"] == "unclosed":
            end = span["number"] - 1
            break
    if not any(s["kind"] != "heading" for s in spans[guide["end"]:end]):
        return None
    return guide | dict(end=end, more=True)


def prepare(source, cmd):
    guide = None
    if cmd.guided:
        require(cmd.choice == "deepseek")
        guide = section(source, cmd.first, cmd.last)
        cmd = cmd.model_copy(update={"first": guide["first"], "last": guide["last"]})
    sources = excerpts(source, cmd)
    require(cmd.choice in ("offline", "deepseek"))
    return dict(course="material", name=f"{source['name']} · v{source['version']}",
                sourceId=source["id"], sources=sources, provider=cmd.choice,
                duration="每题 3–6 分钟",
                guide=guide, steps=[], units=[], keys=[], revision=0, paused=False, finished=False,
                **({"mode": "diagnose"} if cmd.guided and cmd.diagnose else {}))


def catalog(run):
    """Steps index only the active prefix. Parked units still belong to the plan."""
    return run["units"] + run.get("parked", [])


def unit_id(run, index):
    if run.get("unitIds"):
        return run["unitIds"][index]
    unit = catalog(run)[index]
    # Preserve the 0.6 identity for existing runs and freeze it before any edits.
    identity = [run["sourceId"], unit["source_ids"], unit["goal"], unit["task"]]
    return "unit-" + sha256(json.dumps(identity).encode()).hexdigest()[:24]


def select_units(run, cmd):
    units = run["units"]
    require(cmd.order and len(cmd.order) == len(cmd.goals) == len(set(cmd.order)))
    require(all(0 <= i < len(units) for i in cmd.order))
    require(1 <= cmd.first <= len(cmd.order))
    require(all(g.strip() and len(g) <= 300 for g in cmd.goals), "每个目标请填写 1–300 字。")
    if run.get("prior"):
        require(cmd.goals == [units[0]["goal"]], "复测沿用原目标，修改目标请另开新课。")
    names = dict(zip(cmd.order, cmd.goals))
    split = cmd.first - 1
    active = cmd.order[split:]
    parked = cmd.order[:split] + [i for i in range(len(catalog(run))) if i not in names]
    ids = [unit_id(run, i) for i in active + parked]
    units = catalog(run)
    updated = [units[i] | {"goal": names.get(i, units[i]["goal"]).strip()} for i in active + parked]
    run.update(units=updated[:len(active)], parked=updated[len(active):], unitIds=ids)


def revisit(old, cmd):
    units = catalog(old)
    require(0 <= cmd.first < len(units))
    key = unit_id(old, cmd.first)
    require(not cmd.choice or cmd.choice == key, "目标顺序已变动，请刷新计划。")
    unit = units[cmd.first]
    # A fresh review is scoped to one target, even when its original course had several.
    prior = [s["lesson"]["item"]["public"]["exercise"][:300]
             for s in old["steps"][cmd.first:cmd.first + 1]]
    keys = [s["lesson"]["key"] for s in old["steps"][cmd.first:cmd.first + 1]]
    blocker = old.get("blockedUnits", {}).get(key)
    anchor = [old["id"], cmd.first] if prior else None
    if blocker and old.get("prior"):
        # A parked review still belongs to its original attempt, even after reopening.
        prior, keys, anchor = old["prior"], old["priorKeys"], old.get("reviewOf")
    return dict(course="material", priorKeys=keys, name=old["name"], sourceId=old["sourceId"],
                awaitLesson=bool(blocker), blockedUnits={key: blocker} if blocker else {},
                unitIds=[key], reviewOf=anchor,
                sources=related(old, unit["source_ids"]), provider=old["provider"],
                duration=old["duration"], prior=prior, reviewGoal=unit["goal"],
                steps=[], units=[unit], keys=[0] if blocker else [], revision=0, paused=False, finished=False)


def related(run, ids):
    return [s for s in run["sources"] if s["id"] in ids]


def structure(exercise):
    """Conservative check for renaming or changing literals, not semantic equivalence."""
    parts = unicodedata.normalize("NFKC", exercise).casefold().split("```")
    names = {}
    assigned = set(re.findall(r"(?<![.a-z_0-9])([a-z_][a-z_0-9]*)\s*(?:[+*/%-]?=|\[)", exercise.casefold()))

    def rename(match):
        name = match[0]
        if name in {"if", "else", "for", "in", "while", "def", "return", "print",
                    "int", "cout", "true", "false", "python", "cpp", "and", "or", "not"}:
            return name
        return names.setdefault(name, f"@{len(names)}")

    for i, part in enumerate(parts):
        if i % 2:
            parts[i] = re.sub(r"(?<![.\w])[a-z_]\w*(?![\w(])", rename, part)
        else:
            # Keep technical terms intact. Resolve bare references to assigned inline names too.
            parts[i] = re.sub(r"(?<![.a-z_0-9])[a-z_][a-z_0-9]*",
                              lambda m: rename(m) if len(m[0]) == 1 or m[0] in assigned else m[0], part)
    return re.sub(r"\s+", "", re.sub(r"(?<![@\d])\d+", "#", "```".join(parts)))


def check_problem(item):
    """Reject only explicit contradictions and disclosures before the lesson is shown."""
    public, private = item["public"], item["private"]
    exercise = public["exercise"]
    shape = structure(exercise)
    if len(shape) >= 16 and shape in structure(public["explanation"]):
        raise OutputIssue("copied_example", "public.exercise")

    # A bare number can be a given, as in P15. Match a stated conclusion,
    # including a short answer followed by a longer justification.
    solution = unicodedata.normalize("NFKC", private["solution"]).strip()
    first = re.split(r"[。,;\n]", solution, maxsplit=1)[0].strip(" `")
    declaration = None
    if 0 < len(first) <= 64:
        declaration = re.compile(
            r"(?:^|[。!?\n])\s*(?:本题的?)?(?:正确答案|参考答案|答案|最终结果|最终输出)"
            r"\s*(?:是|为|等于|:|=)\s*`?" + re.escape(first) + r"`?(?:$|[。,;!\n])")
        for field in ("exercise", "explanation"):
            if declaration.search(unicodedata.normalize("NFKC", public[field])):
                raise OutputIssue("solution_leak", "public." + field)
    for i, hint in enumerate(private["hints"]):
        wording = unicodedata.normalize("NFKC", hint).strip()
        if (wording.rstrip("。.") == solution.rstrip("。.") or
                (len(solution) >= 12 and solution in wording) or
                (declaration and declaration.search(wording))):
            raise OutputIssue("revealing_hint", f"private.hints[{i}]")

    # Do not infer that a free-form question needs no reasons. Only a clear
    # result-only instruction and an explicit extra scoring demand conflict.
    statement = re.sub(r"```.*?```", "", exercise, flags=re.S).strip()
    if re.search(r"(?:^|[。，！？\n])\s*只(?:需)?(?:写|填|回答|给出)"
                 r"(?:数字|结果|答案|整数|输出)(?:即可)?[。.!！]?$", statement):
        for i, criterion in enumerate(private["criteria"]):
            if re.fullmatch(r"(?:说明|解释|写出|给出)(?:理由|原因|推导过程|计算过程)[。.]?", criterion["requirement"].strip()):
                raise OutputIssue("unasked_reason", f"private.criteria[{i}].requirement")


def practice_focus(run, index):
    """Reuse only the first unmet requirement, never the learner's text or grading quotes."""
    if index >= len(run["steps"]):
        return ""
    step = run["steps"][index]
    criteria = {c["id"]: c["requirement"] for c in step["lesson"]["item"]["private"]["criteria"]}
    for answer in attempts(step):
        for check in answer["checks"]:
            if check["status"] in ("missing", "contradicted"):
                return criteria.get(check["id"], "")[:180]
    return ""


def route_context(run):
    # No source, run or point IDs, and no answers, grades or stored private criteria.
    return {k: run["route"][k] for k in ("goal", "priority", "task", "pace")}


def teach(run, previous, ask):
    unit = run["units"][len(run["steps"])]
    sources = related(run, unit["source_ids"])
    data = dict(unit=unit, level="初学", mode=run.get("mode") or "teach", sources=sources, gap="",
                prior_tasks=[s["lesson"]["item"]["public"]["exercise"][:160] for s in run["steps"][-5:]])
    if run.get("route"):
        data["route"] = route_context(run)
    if run.get("prior"):
        data.update(mode="review", prior_tasks=run["prior"])
        if run.get("route") and run["route"]["pace"] == "support":
            data["gap"] = "尚未独立验证，缩短推理链，换一个情境先测，不提示答案。"
            if run.get("practiceFocus"):
                data["practice_focus"] = run["practiceFocus"]
    elif run["steps"] and data["mode"] == "teach":
        # Convey pacing only. Never send previous answers, private rubrics or objections.
        last = run["steps"][-1]
        if status(last) == "本次独立完成":
            data["gap"] = "上一题独立完成，可换一个场景应用。"
        elif last["state"] in ("passed", "shown"):
            data["gap"] = "上一题经过订正、帮助或示范，先用更小的例子讲解。"
        else:
            data["gap"] = "上一题未验证，请勿假定已经学会。"
    if run.get("scope"):
        from .turn import teaching_context
        data.update(teaching_context(run))
        if unit.get("variation") and not run.get("prior"):
            data.update(mode="transfer", gap="换一个实际情境验证同一关系，不能只改数字和变量。")
    # The prompt contains only short, authorized summaries. Compare complete
    # questions locally, including older variants that no longer fit in the prompt.
    remote = run["provider"] == "deepseek"
    review = data["mode"] == "review"
    independent = data["mode"] in ("transfer", "review")
    current = {s["lesson"]["item"]["public"]["exercise"].strip() for s in run["steps"]}
    prior_keys = set(run.get("priorKeys", ()))
    shapes = set()
    if remote and independent:
        shapes = {structure(text) for text in current}
        for past in previous:
            if past.get("sourceId") != run["sourceId"]:
                continue
            shapes.update(structure(s["lesson"]["item"]["public"]["exercise"]) for s in past["steps"])
        # A source classroom may have been deleted. Do not compare a truncated
        # 300-character summary as though it were a complete question.
        shapes.update(structure(text) for text in run.get("prior", []) if len(text) < 300)

    def duplicate(question):
        return (question.strip() in current or sha256(question.encode()).hexdigest() in prior_keys
                or (bool(shapes) and structure(question) in shapes))

    def validate_problem(result):
        check_problem(result)
        # Keep a legacy single-action approval from causing a new paid retry
        # on a cosmetically edited review. Its final guard remains below.
        if (run.get("scope") or not review) and duplicate(result["public"]["exercise"]):
            raise OutputIssue("repeated_exercise", "public.exercise")

    item = ask("lesson", data, validator=validate_problem if remote else None)
    index = len(run["steps"])
    key = unit_id(run, index)
    if "blocked" in item:
        if not run.get("unitIds"):
            run["unitIds"] = [unit_id(run, i) for i in range(len(catalog(run)))]
        run.setdefault("blockedUnits", {})[key] = item
        run["awaitLesson"] = True
        return
    issue = run.get("blockedUnits", {}).pop(key, None)
    run.pop("awaitLesson", None)
    exercise = item["public"]["exercise"]
    key = sha256(exercise.encode()).hexdigest()
    seen = any(s["lesson"]["key"] == key for r in previous for s in r["steps"])
    lesson = dict(key=key, version=str(uuid4()), title=unit["goal"], goal=unit["task"],
                  sources=sources, item=item, cases=[])
    mode = data["mode"] if data["mode"] != "teach" else ""
    if mode == "diagnose" and run.get("guide"):
        run.pop("mode", None)
    if review:
        require(not ((remote and seen) or duplicate(exercise)),
                "复测题与已见题重复或仅替换了数值和变量，未记成绩。请换题重试。")
    events = []
    if issue and mode:
        events.append(dict(kind="核对资料", text="先测期间已重新查看相关材料，本题只记辅导。", help=True))
    unfinished = run.pop("asideDraft", "")
    if unfinished and run["steps"]:
        # Keep unfinished interruptions in the previous record, never send them as answers.
        run["steps"][-1]["events"].append(dict(kind="未判定草稿", text=unfinished))
    run.pop("aside", None)
    run["steps"].append(dict(lesson=lesson, events=events, draft="", state="open", seen=seen,
                             mode=mode, priorKeys=run.get("priorKeys", []), reviewOf=run.get("reviewOf")))


def objection_history(events, start):
    """Keep complete submissions, bounded by four individual input limits."""
    additions = [e["text"] for e in events[start+1:] if e["kind"] == "异议说明"]
    return events[start]["text"], additions[-3:], max(0, len(additions) - 3)


def review(step, ask):
    events = step["events"]
    index = max(i for i, e in enumerate(events) if e["kind"] == "异议")
    dispute = events[index]
    answer = attempts(step)[dispute["sequence"] - 1]
    initial, additions, omitted = objection_history(events, index)
    objection = [initial]
    if omitted:
        objection.append(f"〔中间省略 {omitted} 条较早的补充说明〕")
    objection.extend(additions)
    lesson = step["lesson"]
    frozen = dict(sources=lesson["sources"], item=lesson["item"], answer=answer["text"],
                  prior_grade={k: answer[k] for k in ("verdict", "feedback", "focus", "checks")},
                  objection="\n".join(objection))
    blind = ask("grade", appeals.clean_input(frozen), appeals.blind_messages(frozen))
    data = appeals.review_input(frozen, blind)
    advice = ask("review", data, messages("review", data))
    route = appeals.route(frozen, blind, advice)
    label = {"pending": "待澄清", "retain_original": "建议保留原判",
             "verify_void": "建议核实撤销"}[route]
    events.append(dict(kind="复核建议", attempt=answer["id"],
                       text=f"{label}（仍冻结） · {advice['reason']} {advice['repair']}"))
    return route, blind, advice


def supplement(run, source, cmd):
    """Rebind only an unpresented goal. Never mutate an earlier task's excerpts."""
    require(run.get("awaitLesson") and not run["paused"] and not run["finished"])
    index = len(run["steps"])
    require(unit_id(run, index) in run["blockedUnits"])
    require(cmd.last - cmd.first < 6, "单个目标最多选 6 段。")
    selected = excerpts(source, cmd)
    ids = [s["id"] for s in selected]
    require(ids != run["units"][index]["source_ids"], "选段没有变化，可直接重试。")
    merged = {s["id"]: s for s in run["sources"] + selected}
    run["sources"] = sorted(merged.values(), key=lambda s: s["number"])
    run["units"][index] = run["units"][index] | {"source_ids": ids}
    run["blockedUnits"][unit_id(run, index)]["updated"] = True


def park(run):
    index = len(run["steps"])
    require(unit_id(run, index) in run["blockedUnits"])
    run.setdefault("parked", []).append(run["units"].pop(index))
    run["unitIds"].append(run["unitIds"].pop(index))
    run["keys"] = list(range(len(run["units"])))
    if run.get("scope"):
        run.pop("awaitLesson")
        run["finished"] = len(run["units"]) == index and not (run.get("guide") or {}).get("more")
    elif len(run["units"]) == index:
        run.pop("awaitLesson")
        run["finished"] = True


def change(run, cmd, previous, ask):
    action, text = cmd.action, cmd.text
    require(not run["paused"] and not run["finished"] and not cmd.choice)
    if run.get("awaitLesson"):
        if action == "parkUnit":
            park(run)
        else:
            require(action == "loadUnit", "请先处理待备课目标。")
            teach(run, previous, ask)
        return
    if action == "plan":
        require(not run["steps"] and not run["units"])
        data = dict(objective=OBJECTIVE, level="初学", scope="仅所选片段", sources=run["sources"])
        if run.get("scope") and run.get("guide"):
            data["allow_explanation"] = not run.get("mode")
        if run.get("route"):
            data.update(route=route_context(run), objective=run["route"]["goal"])
        units = ask("plan", data)["units"]
        if run.get("guide"):
            from .turn import split_plan
            units, run["parked"] = split_plan(run, units)
            run["finished"] = not units and not run.get("reading") and not (run.get("scope") and run["guide"]["more"])
        run["units"] = units
        return
    if action == "beginGuided":
        require(run.get("guide") and not run["steps"] and run["units"])
        run["keys"] = list(range(len(run["units"])))
        teach(run, previous, ask)
        return
    if action == "teach":
        require(not run["steps"])
        if text.strip():
            require(not run.get("prior"), "复测请使用原目标。")
            require(run["provider"] == "deepseek" and len(run["sources"]) <= 6,
                    "从问题直接开课需要 DeepSeek，请选至多 6 段。")
            existing = catalog(run)
            run["unitIds"] = [unit_id(run, i) for i in range(len(existing))]
            run["parked"] = existing
            run["units"] = [dict(goal=text.strip(), requires=[], task="回答一个具体问题",
                                 source_ids=[s["id"] for s in run["sources"]])]
            run["unitIds"].insert(0, unit_id(run | {"unitIds": []}, 0))
        else:
            select_units(run, cmd)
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
