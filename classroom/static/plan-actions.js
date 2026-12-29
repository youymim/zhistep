import { $, button, modal, close } from "./ui.js";
import { budgetForm, limits } from "./study.js";
import { calendar, createPoint, editPoint, focusCard, quickTime, values } from "./planner.js";

export function planningUI({ app, api, navigate, command, execute, clock, alertUser }) {
  let plan, defaults, focus, tab;
  const lookup = id => plan.points.find(p => p.id === id);
  async function show(name, section) {
    plan = await api("planner");
    focus = null;
    if (name === "focus") {
      const p = lookup(section);
      if (!p) return navigate("planner");
      const task = plan.days[0].tasks.find(t => t.point === p.id) ||
        { minutes:p.estimated, why:p.reason, stop:p.stop };
      let excerpt = p.reading || "";
      if (task.checkpoint) {
        const r = await api("run/" + p.resume);
        excerpt = [r.task?.exercise || r.title, r.draft && "你的草稿　" + r.draft].filter(Boolean).join("\n\n");
      } else if (p.source) {
        const s = await api("source/" + p.source);
        const chars = Array.from(s.original);
        excerpt = s.spans.filter(span => p.first ? span.number >= p.first && span.number <= p.last :
          p.location.split("、").includes("P" + span.number))
          .map(span => chars.slice(span.start,span.end).join("")).join("\n");
      }
      app.innerHTML = focusCard(p,task,excerpt);
      focus = section;
      const capacity = plan.days[0].capacity;
      clock.enter({choice:p.id}, capacity == null ? null : Math.max(0, capacity * 60 - plan.times.active));
    } else {
      tab = section || "agenda";
      app.innerHTML = calendar(plan,tab);
      if (tab === "settings") {
        const schedule = $('#prefs [name="scheduled"]');
        schedule.onchange = () => { $("#weekly").hidden = !schedule.checked; };
      }
    }
  }
  async function save(action, choice="", body={}, section="agenda") {
    await clock.stop();
    await api("action", command(action, {revision:plan.revision,choice,text:JSON.stringify(body)}));
    close();
    if (section === "home") return navigate("home");
    await navigate("planner/" + section);
  }
  async function open(id) {
    const r = await api("run/" + id);
    if (r.paused) return execute(command("resume",{target:id, revision:r.revision}));
    return navigate("run/" + id);
  }
  async function learn(p, kind) {
    if (!p) return navigate("planner");
    if (p.resume) return open(p.resume);
    if (["前置","阅读"].includes(kind) || (p.level === "C" && !kind && !p.issue))
      return navigate("focus/" + p.id);
    if (p.launch) return execute(command("focus",{choice:p.id, diagnose:kind==="诊断", retest:kind==="复测"}));
    if (p.owner) {
      const original = await api("run/" + p.owner);
      if (original.provider === "deepseek") {
        modal("新一轮练习", `<p>复用所选片段和目标，新建课堂。不会覆盖旧作答，发送前仍需确认。</p>
          ${budgetForm(plan.prices,"reviewBudget")}
          ${plan.prices ? button("newReview",p.issue ? "打开待补目标" : p.evidenceRun ? "创建复测课堂" : "创建单目标课堂","primary","",p.id) : ""}`);
        return;
      }
      return execute(command("revisit",{target:p.owner, first:p.unit, choice:p.id}));
    }
    return navigate("focus/" + p.id);
  }
  function create(data) {
    defaults = data;
    createPoint(data);
  }
  const actions = {
    calendar: () => navigate("planner"),
    calendarTab: id => navigate("planner/" + id),
    day: i => { app.innerHTML = calendar(plan,"agenda", Number(i)); },
    quickTime: (_, dashboard) => quickTime(dashboard),
    presetTime: n => { $("#available").value = n; },
    async saveToday(_, dashboard) {
      const result = $("#available").value.match(/^\s*(?:今天)?(?:只有|有|还剩)?\s*(\d+)\s*(?:分钟)?\s*$/);
      if (!result) return alertUser("请输入分钟数，例如「今天只有 15 分钟」。");
      plan = { revision:dashboard.planRevision };
      return save("today", "", {minutes: Number(result[1])}, "home");
    },
    async continue(_, dashboard) {
      const t = dashboard.today.tasks[0];
      const current = dashboard.runs.find(r => !r.finished);
      if (current && (!t || t.current)) return open(current.id);
      if (!t) return navigate("planner");
      if (!dashboard.custom && t.point === "append" && t.kind === "新课")
        return execute(command("start",{choice:"python"}));
      plan = await api("planner");
      const task = plan.days[0].tasks[0];
      if (!task || task.point !== t.point) return navigate("planner");
      return learn(lookup(task.point), task.kind);
    },
    async deferReview(id, dashboard) {
      plan = await api("planner");
      const task = plan.days[0].tasks[0];
      if (task?.point !== id || task.kind !== "复测" || dashboard.planRevision !== plan.revision)
        return navigate("home");
      return save("deferReview",id,{},"home");
    },
    doTask: i => {
      const t = plan.days[0].tasks[Number(i)];
      return t.checkpoint ? navigate("focus/" + t.point) : learn(lookup(t.point),t.kind);
    },
    learnPoint: id => learn(lookup(id)),
    testPoint: id => learn(lookup(id),"诊断"),
    skipWeek: () => save("skipWeek","",{},"recap"),
    async annotate(i) {
      const entry = plan.recap.errors[i];
      await api("action",command("annotate",{target:entry.id, revision:entry.revision,
        choice:entry.attempt, text:$("#reason"+i).value}));
      await show("planner","recap");
      document.getElementById("error"+i).open = true;
      document.getElementById("error"+i).scrollIntoView({block:"center"});
    },
    historyPoint: id => navigate("run/" + id),
    newReview(id) {
      const billing = limits("reviewBudget");
      if (billing) return execute(command("revisit",{target:lookup(id).owner,first:lookup(id).unit,choice:id,...billing}));
    },
    newPoint: () => create({}),
    jobPoint: i => {
      const q = plan.quotes[i];
      create({course:plan.prefs.goal || "岗位任务", title:q.quote.slice(0,300),
              location:"岗位样本 " + q.sample,kind:"项目"});
    },
    async sourcePoint(_, dashboard, source) {
      const first = Number($("#first").value), last = Number($("#last").value);
      if (!(first > 0 && last <= source.spans.length && first <= last)) return alertUser("请检查选段。");
      plan = await api("planner");
      const heading = source.spans.slice(0,last).findLast(s=>s.kind === "heading");
      const chapter = source.spans[first-1].heading || (heading ? Array.from(source.original).slice(heading.start,heading.end).join("").replace(/^\s*#+/,"").trim().slice(0,160) : "");
      create({course:source.name,chapter,source:source.id,first,last,kind:"阅读",
              title:chapter ? "解释" + chapter + "的用途" : "",stop:"说明用途并举一个例子"});
    },
    savePoint: () => save("addPoint","", {...defaults,...values("dialog .plannerForm")},"points"),
    removePoint: id => confirm("移除这个自定目标？已保存的课堂不受影响。") &&
      save("removePoint",id,{},"points"),
    editPoint: id => editPoint(plan,id),
    saveRule(id) {
      const data = values("dialog .plannerForm"), checked = [];
      const deps = Object.keys(data).filter(k=>k.startsWith("dep-"));
      for (const k of deps) {
        if (data[k]) checked.push(k.slice(4));
        delete data[k];
      }
      if (data.locked && !data.override) data.override = lookup(id).suggested;
      return save("pointRule",id,{...data,deps:checked},tab === "agenda" ? "agenda" : "points");
    },
    restorePoint: id => save("restorePoint",id,{},"points"),
    mark: id => save("markPoint",id,{done:true}),
    unmark: id => save("markPoint",id,{done:false},"points"),
    savePrefs() {
      const prefs = values("#prefs");
      prefs.minutes = prefs.scheduled ? Array.from({length:7},(_,i)=>prefs["m"+i]) : plan.prefs.minutes;
      for (let i=0;i<7;i++) delete prefs["m"+i];
      return save("preferences","",prefs);
    },
    adjustTime() {
      modal("修正今日有效时间", `<label>总分钟数<input type="number" min="0" max="1440" id="actual" value="${Math.ceil(plan.times.active/60)}"></label>
        <p>只调整今天的有效总时长，保留作答和等待记录。</p>${button("saveActual","确认修正","primary")}`);
    },
    saveActual: () => save("adjustTime","",{minutes:$("#actual").valueAsNumber}),
    moreTime: () => { close(); clock.suspend(false); },
    stopToday: () => { close(); return focus ? navigate("planner") : navigate("home"); },
  };
  return {show,actions};
}
