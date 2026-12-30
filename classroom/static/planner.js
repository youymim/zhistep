import { $, button as b, escape as e, icon, modal } from "./ui.js";

const levels = { S: "核心必会", A: "重点掌握", B: "理解即可", C: "暂时跳过" };
const days = [..."一二三四五六日"];
const select = (name, values, current) =>
  `<select name="${name}">${values.map(([id, label]) =>
    `<option value="${e(id)}" ${current === id ? "selected" : ""}>${e(label)}</option>`).join("")}</select>`;
const field = (key, value, extra = "") => `<input name="${key}" value="${e(value)}" ${extra}>`;
const number = (key, value) => field(key, value, 'type="number" min="0" max="1440" required');
const check = (key, value, label) => `<label class="check"><input type="checkbox" name="${key}" ${value ? "checked" : ""}> ${label}</label>`;
const badge = (level) => `<strong class="priority p${level}">${level}</strong>`;
const tab = (page, current, label) => b("calendarTab", label, current === page ? "active" : "", "", page);
const back = () => `<a class="back" href="#home">${icon("back")}首页</a>`;
const point = (plan, id) => plan.points.find(p => p.id === id);
const minutes = s => Math.round(s / 6) / 10;
const label = p => p.course + " · " + p.title;

export function todayCard(data) {
  const day = data.today, task = day.tasks[0];
  const current = data.runs.find(r => !r.finished);
  const flexible = day.capacity == null;
  const left = flexible ? null : Math.max(0, day.capacity - day.spent);
  const resume = current && (!task || task.current);
  const title = task?.title || current?.title || current?.name || "暂时没有待办";
  const tag = flexible
    ? `<span class="kicker">${icon("book")}自由学习 · ${resume ? "接着上次学" : "随时可以暂停"}</span>`
    : `<span class="kicker">${icon("clock")}${left ? "今天还可用 " + left + " 分钟" : "今天不再排课，仍可学习"}</span>
      ${b("quickTime", "调整时间", "link")}`;
  return `<section class="hero"><div class="hero-copy daily">
    <div class="actions">${tag}</div>
    <h2>${e(title)}</h2>
    ${task ? `<div class="meta">${badge(task.level)} ${e(task.course)} · ${task.kind}${flexible || task.checkpoint ? "" : " · 约 " + task.minutes + " 分钟"}</div>` : ""}
    ${resume ? `<p class="step">${current.paused ? "已暂停，" : ""}课堂进度和草稿已保存，随时可以继续。</p>`
      : task ? `<p class="step">${e(task.why)}。<br>${e(task.stop)}</p>`
      : `<p class="step">可以导入新资料，或在课程重点中选择想学的内容。</p>`}
    <div class="actions">${task || current ? b("continue", "继续学习", "primary continue", "arrow") : ""}
    ${task?.kind === "复测" ? b("deferReview","推迟到明天","link","",task.point) : ""}
    ${b("calendar", "学习计划", task || current ? "outline" : "primary", "list")}
    ${current && !resume ? b("open", "回到上次课堂", "link", "", current.id) : ""}</div>
    </div></section>`;
}

export function quickTime(data) {
  modal("今天有多少时间？", `<p>只调整今天。所有课程、复测和项目共用，填 0 可以休息。</p>
    <label>今日总时间<input id="available" value="${data.today.capacity}" placeholder="今天只有 15 分钟"></label>
    <div class="actions">${[0, 10, 15, 30, 45].map(n => b("presetTime", n + " 分钟", "outline", "", n)).join("")}</div>
    <div class="actions">${b("saveToday", "更新今天", "primary")}</div>`);
}

function weekSummary(plan, index) {
  const day = plan.days[index];
  return `<div class="line"><h2>未来七天</h2>${b("calendarTab", "调整可用时间", "link", "clock", "settings")}</div>
    <p class="muted totals"><span>共 ${plan.capacity} 分钟</span><span>已用 ${plan.spent}</span><span>计划 ${plan.planned}</span><span>空余 ${plan.free}</span></p>
    <div class="week">${plan.days.map((d, i) =>
      `<button data-do="day" data-value="${i}" aria-pressed="${i === index}">
        <span>${i ? "周" + days[d.weekday] : "今天"}</span><b>${d.day.slice(8)}</b>
        <meter value="${d.planned + d.spent}" max="${Math.max(1,d.capacity)}"></meter>
        <small>${d.capacity ? d.planned + "/" + d.capacity : "休息"}</small></button>`).join("")}</div>
    <small>每日为计划 / 总分钟。今天已用时间单独扣除。</small>
    <p class="muted">${Object.entries(plan.totals).map(([k,v])=>k+" "+v+" 分钟").join(" · ")}</p>
    ${day.tasks.length && plan.deferred.length ? `<p class="shortest">最短路线 · 先用 ${day.tasks[0].minutes} 分钟完成「${e(day.tasks[0].title)}」的本次停点。</p>` : ""}
    <div class="line"><h3>${day.day.slice(5)} · 计划 ${day.planned} 分钟</h3><small>余 ${day.free} 分钟</small></div>`;
}

function agenda(plan, index) {
  const day = plan.days[index], times = plan.times;
  const flexible = plan.capacity == null;
  const upcoming = flexible ? plan.days.slice(1).flatMap(d =>
    d.tasks.filter(t => t.kind === "复测").map(t => `<p>${d.day} · ${e(label(t))}</p>`)) : [];
  return `<section class="card schedule">
    ${flexible ? `<h2>建议顺序</h2><p class="muted">从未完课堂和到期复测开始，按自己的节奏学。用时仅供参考。</p>`
      : weekSummary(plan,index)}
    ${day.tasks.map((t,i) => `<article class="slot">
      <div>${badge(t.level)} <small>${e(t.course)} · ${t.kind} · ${t.minutes} 分钟</small>
      <h3>${e(t.title)}</h3><p>${e(t.why)}。${e(t.stop)}。</p></div>
      <div class="slotTools">${!index ? b("doTask", i ? "去学习" : "开始", i ? "outline" : "primary","",i) : ""}
      ${index || t.kind === "复测" ? b("editPoint",t.kind === "复测" ? "调整复测" : "调整","link","",t.point) : ""}</div></article>`).join("") ||
      `<p>${day.capacity == null ? "暂时没有待办，可在课程重点中任选一项。" : "当天没有安排，仍可在课程重点中自由学习。"}</p>`}
    ${upcoming.length ? `<details class="later"><summary>未来六天的复测 · ${upcoming.length}</summary>${upcoming.join("")}</details>` : ""}
    ${plan.deferred.length ? `<details class="later"><summary>${plan.deferred.length} 项推迟或未安排</summary>
      ${plan.deferred.map(d => `<p><b>${e(label(d))}</b><br>${e(d.reason)}</p>`).join("")}</details>` : ""}
    </section>
    <section class="card schedule"><div class="line"><h2>今天的记录</h2>${b("adjustTime","修正用时","link")}</div>
    <p>有效学习 ${minutes(times.active)} 分钟 · 暂停 ${minutes(times.paused)} 分钟 · 模型等待 ${minutes(times.wait)} 分钟</p>
    <small>${flexible ? "记录仅用于回顾和预估，不会提醒你停课。" : "只扣有效时间，不足一分钟向上取整。按近期学习时长调整预估。"}</small></section>`;
}

function inventory(plan) {
  const courses = new Map();
  for (const p of plan.points) {
    const group = p.course + (p.chapter ? " · " + p.chapter : "");
    if (!courses.has(group)) courses.set(group, []);
    courses.get(group).push(p);
  }
  return `<section class="card schedule"><div class="line"><h2>课程重点</h2>${b("newPoint", "添加知识点", "primary", "pen")}</div>
    <p class="muted">${Object.entries(levels).map(([l,name]) => badge(l) + " " + name).join("　")}</p>
    ${[...courses].map(([course, items]) =>
      `<h3 class="chapter">${e(course)}</h3>${items.map(p => `<details class="topic" data-point="${p.id}">
        <summary>${badge(p.level)} <strong>${e(p.title)}</strong>
        <small>${p.locked ? "已锁定 · " : ""}${p.mark ? "已自记 · " : ""}${p.issue ? "资料待补" : p.skip ? "已跳过" : p.nextReview ? "复测 " + p.nextReview : p.done ? "本轮完成" : p.level === "C" ? "暂不安排" : p.estimated + " 分钟"}</small></summary>
        <p>${e(p.stop)} · ${e(p.depth)}</p>
        <p>${e(p.origin)} · ${e(p.location || "自定位置")} · ${p.low}–${p.high} 分钟<br>
        ${e(p.reason)}${p.tentative ? "（暂定）" : ""}${p.quote ? `<br>岗位样本 ${p.quote.sample} 原文「${e(p.quote.quote)}」` : ""}
        <br>前置　${e([...p.deps.map(k => point(plan,k)?.title || "已移除"), ...(p.requires || [])].join("、") || "无")}
        ${p.issue ? `<br>需补充　${e(p.issue.need)}` : ""}
        <br>证据　${e(p.label)}${p.mark ? " · " + p.mark + " 自记完成" : ""}
        ${p.related.map(k => `<br>关联　${e(label(point(plan,k)))} · ${e(point(plan,k).location)}`).join("")}</p>
        <div class="actions">${b("editPoint", "调整重点", "outline", "", p.id)}
        ${p.launch && !p.resume ? b("testPoint","我会了，先测我","outline","",p.id) : ""}
        ${b("learnPoint", p.resume ? "回到课堂" : p.issue ? "补充资料" : p.owner && p.evidenceRun ? "变式复测" : "单独补学", "link", "", p.id)}
        ${p.evidenceRun ? b("historyPoint", "查看证据", "link", "", p.evidenceRun) : ""}
        ${p.mark ? b("unmark","撤销自记","link","",p.id) : ""}
        ${p.id.startsWith("own-") ? b("removePoint","移除","danger","",p.id) : ""}</div></details>`).join("")}`).join("")}</section>`;
}

function settings(plan) {
  const prefs = plan.prefs;
  const modes = ["求职冲刺","标准学习","深入学习"];
  return `<section class="card schedule" id="prefs"><h2>学习节奏</h2>
    <div class="plannerForm">${check("scheduled",prefs.scheduled,"按每周可用时间排课")}</div>
    <p>默认自由学习。启用排课后会根据空闲时间安排任务，到时提醒一次，你仍可继续。</p>
    <div id="weekly" ${prefs.scheduled ? "" : "hidden"}>
      <p>填写每天的分钟数，0 表示休息。保存后按每周设置重算今天。</p>
      <div class="weekdays">${days.map((d,i) => `<label>周${d}${number("m"+i,prefs.minutes[i])}</label>`).join("")}</div>
    </div>
    <div class="pair"><label>学习模式${select("mode",modes.map(m=>[m,m]),prefs.mode)}</label>
    <label>求职日期（可选）${field("deadline",prefs.deadline,'type="date"')}</label></div>
    <label>目标岗位或技能${field("goal",prefs.goal,'maxlength="150" placeholder="未确定时优先共通能力"')}</label>
    <label>已有基础（个人备注）${field("foundation",prefs.foundation,'maxlength="250"')}</label>
    <label>岗位描述（可选，用空行分隔）<textarea rows="4" name="jobs" maxlength="6000">${e(prefs.jobs)}</textarea></label>
    <small>仅在本机提取职责原句并匹配关键词。单份样本不能代表行业频率。冲刺偏重岗位任务，深入学习为重点多留 3 分钟举反例，评分标准不变。</small>
    <div class="actions">${b("savePrefs","保存并重排","primary")}</div>
    ${plan.quotes.length ? `<h3>岗位任务候选</h3>${plan.quotes.map((q,i) =>
      `<div class="line"><span>样本 ${q.sample} · ${e(q.quote)}</span>${b("jobPoint","加入计划","link","",i)}</div>`).join("")}` : ""}
    </section>`;
}

export function calendar(plan, tabName="agenda", index=0) {
  return `<div class="planning">${back()}<div class="line"><h1>学习计划</h1>${b("roadmap","求职路线","outline","layers")}${b("newPoint","添加任务","outline","pen")}</div>
    <p class="muted">${e(plan.prefs.goal || "岗位未定，优先共通能力")} · ${plan.prefs.mode} · <span class="rangeLabel">${plan.capacity == null ? "自由学习" : plan.prefs.deadline ? "截止 " + plan.prefs.deadline : "滚动七天"}</span></p>
    <div class="tabs">${tab("agenda",tabName,plan.capacity == null ? "学习顺序" : "七日安排")}${tab("points",tabName,"课程重点")}${tab("settings",tabName,"时间与目标")}${tab("recap",tabName,"错题与周回顾")}</div>
    ${tabName === "recap" ? reflection(plan.recap) : tabName === "settings" ? settings(plan) : tabName === "points" ? inventory(plan) : agenda(plan,index)}</div>`;
}

export function editPoint(plan, id) {
  const p = point(plan,id), others = plan.points.filter(q => q.id !== id);
  const matches = others.filter(q => q.title === p.title);
  modal("调整重点", `<div class="plannerForm"><strong>${e(p.title)}</strong><p>建议 ${p.suggested} · ${e(p.reason)}</p>
    <label>重要性${select("override",[["","跟随建议"], ...Object.entries(levels)],p.override)}</label>
    ${check("locked",p.locked,"锁定当前等级")} ${check("skip",p.skip,"暂时跳过")}
    <label>安排或推迟复测${field("due",p.due,'type="date"')}</label>
    <small>留空按证据自动安排。${p.nextReview ? "当前日期 " + p.nextReview : ""}</small>
    <details><summary>设置关键前置（${p.deps.length}）</summary>
    ${others.map(o => check("dep-"+o.id,p.deps.includes(o.id),e(label(o)))).join("")}</details>
    <label>共享同一能力${select("share",[["","保持独立"],...others.filter(q=>!q.share).map(q=>[q.id,label(q)])],p.share)}</label>
    <small>${matches.length ? "发现同名目标，请核对语言和约束。" : ""}只关联确实相同的能力。关联后合并排程、共享独立证据，选「保持独立」可撤销。</small>
    <div class="actions">${b("saveRule","保存重点","primary","",id)}${b("restorePoint","恢复建议","link","",id)}</div></div>`);
}

export function createPoint(defaults={}) {
  modal("添加知识点", `<div class="plannerForm">
    <div class="pair"><label>课程${field("course",defaults.course || "",'maxlength="120"')}</label>
    <label>章节${field("chapter",defaults.chapter || "",'maxlength="160"')}</label></div>
    <label>目标${field("title",defaults.title || "",'maxlength="300" placeholder="例如，判断何时缓存失效"')}</label>
    <label>做到什么就停${field("stop",defaults.stop || "",'maxlength="500" placeholder="举一个命中和一个失效的例子"')}</label>
    ${defaults.source ? `<p>已绑定第 ${defaults.first}–${defaults.last} 段</p>` : `<label>出处或约束${field("location",defaults.location || "",'maxlength="200"')}</label>`}
    <label>任务类型${select("kind",["新课","练习","复测","项目","阅读"].map(k=>[k,k]),defaults.kind || "新课")}</label>
    <div class="pair"><label>最短（分钟）${number("low",3)}</label><label>最长（分钟）${number("high",6)}</label></div>
    <small>按上界排程。长任务请拆成可独立完成的小目标。</small>
    <div class="actions">${b("savePoint","加入计划","primary")}</div></div>`);
}

export function values(scope) {
  const fields = {};
  for (const input of $(scope).querySelectorAll("[name]")) {
    fields[input.name] = input.type === "number" ? input.valueAsNumber :
      input.type === "checkbox" ? input.checked : input.value.trim();
  }
  return fields;
}

export function focusCard(p, task, excerpt) {
  return `<div class="narrow planning"><a href="#planner" class="back">${icon("back")}学习计划</a>
    <section class="card schedule">${badge(p.level)} ${e(p.course)} · ${task.minutes} 分钟
    <h1>${e(p.title)}</h1><p>${e(task.why)}</p>
    <h3>本次停点</h3><p>${e(task.stop)}</p>
    ${excerpt ? `<div class="snippet quoted">${e(excerpt)}</div>` : ""}
    <small>${task.checkpoint ? "原课堂保持不变，下次可接着学习。" : e(p.location || p.chapter) + " · 自记只表示做过，不算独立通过。"}</small>
    <div class="actions">${task.checkpoint ? b("calendar","保留进度，回到计划","primary") : b("mark","记为完成","primary","check",p.id) + b("calendar","暂停","outline","pause")}</div>
    </section></div>`;
}

function reflection(data) {
  const evidence = (r, extra="", id="") => `<details class="saved" ${id}>
    <summary>${e(r.title)} · ${r.day} ${r.simulated ? "· 模拟" : ""}<small>${e(r.course)} · 第 ${r.number} 题 · 第 ${r.sequence} 次作答</small></summary>
    <p class="quoted">${e(r.task)}</p><strong>我的原答</strong><p class="quoted">${e(r.text)}</p>
    <p>${e(r.feedback)} · ${e(r.label)}</p>${extra}
    ${b("historyPoint","查看课堂","link","",r.id)}</details>`;
  const group = rows => rows.map(r => evidence(r)).join("") || "<p>尚未验证</p>";
  const suggestion = !data.practice.length ? "" : data.practice[0].label === "本次独立完成"
    ? "少重复已经答对的原题，改做一个新场景。"
    : "少开一节新课，先重现下面的例子，再独立换题。";
  return `<section class="card schedule">
    ${data.skipped ? "<p>本周回顾已跳过。</p>" : `<div class="line"><h2>本周回顾</h2>${b("skipWeek","本周跳过","link")}</div>
    <small>自 ${data.week} 起 · 展开可核对原答</small>
    <h3>能独立做什么</h3>${group(data.independent)}
    <h3>哪里仍靠提示</h3>${group(data.helped)}
    <h3>下周少学什么、多做什么</h3>${suggestion}${group(data.practice)}`}
    <h2>错题与待复查 · ${data.errors.length}</h2>
    <p>保留每次原答。自行标注原因只影响复习建议，判定有误请在课堂提出异议。</p>
    ${data.errors.map((r,i) => evidence(r, `<strong>${r.selfTagged ? "自记 · " : ""}${e(r.reason)}</strong>
      <p>${e(r.remedy)}</p>${r.editable ? `<label>我认为的原因<select id="reason${i}">
      ${Object.keys(data.reasons).map(k => `<option ${k === r.reason ? "selected" : ""}>${e(k)}</option>`).join("")}
      </select></label>${b("annotate","保存原因","outline","",i)}` : ""}`, `id="error${i}"`)).join("") || "<p>暂无错题。</p>"}
  </section>`;
}
