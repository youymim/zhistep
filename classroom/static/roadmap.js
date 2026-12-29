import { button, escape, icon } from "./ui.js";

const levels = {S:"核心必会", A:"重点掌握", B:"理解即可", C:"暂时跳过"};
const actions = {study:"开始短课", resume:"继续课堂", review:"换题复测"};
const tempos = {normal:"讲一点，练一道", support:"拆小步骤，先补薄弱点", advance:"减少重复，换场景应用"};

export function routeNote(route) {
  if (!route) return "";
  return `<p><strong>${escape(route.goal)}</strong><br>
    ${levels[route.priority]} · ${escape(route.task)}<br>${tempos[route.pace]}</p>`;
}

function recommendation(data) {
  const step = data.next;
  if (!step)
    return `<section class="card"><strong>暂时没有新任务</strong>
      <p>可以查看下方的学习记录、复测日期或待补资料，随时再添加课程。</p>
      ${button("library","添加课程","outline","file")}</section>`;
  const row = data.rows[0];
  return `<section class="card route-lead">
    <span class="kicker">${icon("book")} 下一步 · ${escape(row.course)}</span>
    <h2>${escape(row.title)}</h2>
    <p>${escape(step.why)}</p>
    <div class="actions">${button("routeNext",actions[step.kind],"primary","arrow")}
    <small>${step.kind === "review" ? "只测上次的目标，先独立尝试" : tempos[step.pace]}</small></div>
  </section>`;
}

function chapterList({rows, usage, next}) {
  const chapters = new Map(rows.map(r => [r.id, r]));
  const done = rows.filter(r => r.done).length;
  const skipped = rows.filter(r => r.state === "暂时跳过").length;
  return `<h2>学习顺序</h2><small>${rows.length} 个章节 · ${done} 个独立完成 · ${skipped} 个暂时跳过</small>
    <ol class="chapters">${rows.map((r, i) => {
      const level = r.effectivePriority;
      const deps = r.requires.map(key => {
        const c = chapters.get(key);
        return c ? escape(c.course + " · " + c.title) : "待核对";
      });
      return `<li class="${r.done ? "completed" : ""}">
        <div class="line"><small>${escape(r.course)} · 第 ${r.first}–${r.last} 段</small>
        <small>${escape(r.state)}</small></div>
        <h3>${escape(r.title)}</h3>
        ${r.issue ? "" : `<span class="priority p${level}">${level}</span> ${levels[level]} · `}${escape(r.reason)}
        ${r.task ? `<p>${level === "C" ? "何时回看" : "学习目标"} · ${escape(r.task)}</p>` : ""}
        ${deps.length ? `<p>前置 · ${deps.join("、")}</p>` : ""}
        ${r.why !== r.reason && (i || !next) && r.state !== "等待前置" ? `<p>${escape(r.why)}</p>` : ""}
        <div class="line"><small>${escape(r.evidence)}${r.nextReview ? " · 复测 " + escape(r.nextReview) : ""}</small>
        ${button("source","查看资料","link","file",r.sourceId)}</div>
      </li>`;
    }).join("")}</ol>
    <small>本次规划 ${usage.calls.length} 次请求，估算含预留 ${usage.reserved.toFixed(4)} 美分。${usage.pastCalls ?
      `先前同一规划另有 ${usage.pastCalls} 次请求，约 ${usage.pastCost.toFixed(4)} 美分。` : ""}以供应商账单为准。</small>`;
}

function setup(data) {
  const ready = data.catalog.filter(c => !c.issue);
  const issues = data.catalog.filter(c => c.issue);
  return `<div class="route-setup">
    <label>求职目标 <small>· 选填，留空按计算机通用求职准备</small>
      <input id="routeGoal" type="text" maxlength="150" placeholder="例如，准备 Java 后端开发的第一份工作"
        value="${escape(data.draftGoal ?? data.goal)}"></label>
    <p>AI 会比较 ${data.count} 份资料，先排必要基础，再穿插练习，标明哪些可以跳过。只取同名资料的最新版，按完整资料规划。</p>
    ${issues.length ? `<details><summary>${issues.length} 个片段需要补充，不发送</summary>
      ${issues.map(c => `<p>${escape(c.course)} · ${escape(c.issue)}</p>`).join("")}</details>` : ""}
    ${!ready.length ? button("library","添加课程","primary","file") :
      `<details class="saved route-samples"><summary>查看将发送的 ${ready.length} 章目录和节选</summary>
        ${ready.map(c => `<p><b>${escape(c.course)} · ${escape(c.title)}</b><br>${escape(c.sample)}</p>`).join("")}
      </details>
      <p><small>每章最多取 100 字节选。另附目标、章节编号、已规划的前置简目，不发送答题原文。${data.completed ? "相同目标下可续接已通过的 " + data.completed + " 批。" : ""}
      ${data.prices ? "共 " + data.batches + " 批，含重试预算上限 " + data.budget + " 美分。实际费用以 DeepSeek 账单为准。" : "费率未知，已暂停规划。"}</small></p>
      <div class="actions">${data.prices ? button("mapStart",data.id ? "按目标重新规划" : "按目标自动规划","primary","layers") : ""}
      ${button("library","再导入一门课","outline","file")}</div>`}
    </div>`;
}

export function roadmapView(data) {
  return `<div class="narrow roadmap">
    <a class="back" href="#home">${icon("back")}首页</a>
    <h1>求职路线</h1>
    ${data.id ? `<p>${escape(data.goal || data.defaultGoal)}</p>
      ${recommendation(data)}
      <p>根据实际作答自动调整下一步，随时可以暂停。调整顺序在本机完成。</p>
      <details class="saved"><summary>更改目标或重新规划</summary>${setup(data)}</details>
      ${chapterList(data)}` :
      `<p>${data.stale ? "资料或目标有变化，重新规划后会沿用可对应的答题记录。" : "把几门课放在一起，找出现在最值得学的一步。"}</p>
      ${data.count ? `<section class="card">${setup(data)}</section>` : button("library","先导入课程资料","primary","file")}`}
  </div>`;
}

export function confirmMap(data, goal) {
  const start = goal === data.draftGoal ? data.completed : 0;
  const batches = data.batches - start;
  const budget = data.budget / data.batches * batches;
  return confirm(`向 DeepSeek 发送这次规划？\n目标 · ${goal || data.defaultGoal}\n发送已列出的课程名、目录、短节选、章节编号和前置简目。\n共 ${batches} 批，含重试最多 ${2*batches} 次请求，预算 ${budget} 美分。每次最多输出 4096 tokens。\n每百万 tokens 输入 ${data.prices.input} 美元，输出 ${data.prices.output} 美元。以供应商账单为准。规划成功后保存目标。`);
}
