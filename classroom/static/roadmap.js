import { button, escape, icon, modal } from "./ui.js";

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
        <div>${button("analysisDetail","分析依据","link","list",r.id)}${button("source","查看资料","link","file",r.sourceId)}</div></div>
      </li>`;
    }).join("")}</ol>
    <small>本次分析与规划 ${usage.calls.length} 次请求，估算含预留 ${(usage.reserved ?? 0).toFixed(4)} 美分。${usage.pastCalls ?
      `先前同一规划另有 ${usage.pastCalls} 次请求，约 ${usage.pastCost.toFixed(4)} 美分。` : ""}以供应商账单为准。</small>`;
}

const number = n => n.toLocaleString("zh-CN");

export function analysisDetail(chapter, source) {
  const chars = Array.from(source.original);
  const blocks = chapter.parts.map((p, i) => {
    const note = p.analysis;
    return `<section class="analysis-part">
      <strong>片段 ${i+1} · ${number(p.end - p.start)} 字</strong>
      <small>${note ? "已保存" : "待分析"}</small>
      ${note ? `<p>${escape(note.concepts)}</p>
        <p><b>可练能力</b>　${escape(note.skills)}</p>
        ${note.prerequisites ? `<p><b>前置知识</b>　${escape(note.prerequisites)}</p>` : ""}
        <div class="quoted">${escape(note.evidence)}</div>` : ""}
      <details class="saved" ${!note && i===0 ? "open" : ""}><summary>查看本段原文</summary>
        <div class="quoted">${escape(chars.slice(p.start,p.end).join(""))}</div></details>
    </section>`;
  });
  modal(chapter.title, `<small>${escape(chapter.course)} · 第 ${chapter.first}–${chapter.last} 段</small>
    ${chapter.issue ? `<p>${escape(chapter.issue)}</p>` : ""}${blocks.join("")}`);
}

export function quote(data, goal) {
  const unchanged = data.id && data.goal === goal && !data.analysisBatches;
  const completed = data.draftGoal === goal ? data.completed : 0;
  const total = unchanged ? 0 : data.batches - completed;
  const budget = data.batches ? data.budget / data.batches * total : 0;
  return {unchanged, total, budget, completed, plans:data.planBatches - completed};
}

export function priceLine(data, goal) {
  const q = quote(data, goal);
  if (q.unchanged) return "当前目标和资料未变，已沿用现有路线，不会再次调用模型。";
  if (!data.prices) return "费率未知，已暂停付费请求。";
  const resume = q.completed ? `已保留 ${q.completed} 批规划。` : "";
  return `${resume}全文分析 ${data.analysisBatches} 批 · 求职规划 ${q.plans} 批 · 含重试预算上限 ${q.budget} 美分。以 DeepSeek 账单为准。`;
}

function setup(data) {
  const goal = data.draftGoal ?? data.goal;
  return `<div class="route-setup">
    <label>求职目标 <small>· 选填，留空按计算机通用求职准备</small>
      <input id="routeGoal" type="text" maxlength="150" placeholder="例如，准备 Java 后端开发的第一份工作"
        value="${escape(goal)}"></label>
    <p>先分析每份已保存的正文，再比较各门课的重点和前置。只取同名资料的最新版，包含选段范围外的内容。</p>
    <div class="analysis-stats">
      <div><b>${number(data.characters)}</b><small>正文总字数</small></div>
      <div><b>${data.cachedParts} / ${data.partCount}</b><small>已有分析的片段</small></div>
      <div><b>${number(data.sendCharacters)}</b><small>待分析字数</small></div>
    </div>
    <details class="saved route-samples"><summary>核对 ${data.count} 份资料的原文与分析范围</summary>
      ${data.catalog.map(c => `<div class="analysis-row">
        <strong>${escape(c.course)} · ${escape(c.title)}</strong>
        <div class="line"><small>${c.parts.length ?
          `已分析 ${c.parts.filter(p=>p.analysis).length} / ${c.parts.length} 段` : "无可分析正文，不发送"}</small>
          ${c.parts.length ? button("analysisDetail","查看全文","link","file",c.id) : ""}</div>
        ${c.issue ? `<small>${c.parts.length ? "仅分析，暂不上课。" : ""}${escape(c.issue)}</small>` : ""}
      </div>`).join("")}
    </details>
    ${!data.partCount ? button("library","添加课程","primary","file") :
      `<p>${data.analysisBatches ?
        "确认后向 DeepSeek 分批发送尚未分析的正文和标题。相同内容只分析一次，每批完成后自动保存。" :
        "已保存全部分析结果。更换求职目标时可直接使用，无需重发全文。"}
        规划时发送目标、目录、分析结果和原文短引，不发送答题记录。</p>
      <small id="mapPrice" aria-live="polite">${priceLine(data, goal)}</small>
      <div class="actions">${data.prices ? button("mapStart",data.analysisBatches ? "分析全文并规划" : "使用已有分析规划","primary","layers") : ""}
      ${button("library","再导入一门课","outline","file")}</div>`}
    </div>`;
}

export function roadmapView(data) {
  const intro = data.legacy ? "旧版路线仅参考章首。确认后会按全文重新分析，并沿用原有答题记录。" :
    data.stale ? "资料或目标有变化。重新规划会复用已有分析和可对应的答题记录。" :
    "把几门课放在一起，找出现在最值得学的一步。";
  return `<div class="narrow roadmap">
    <a class="back" href="#home">${icon("back")}首页</a>
    <h1>求职路线</h1>
    ${data.id ? `<p>${escape(data.goal || data.defaultGoal)}</p>
      ${recommendation(data)}
      <p>根据实际作答自动调整下一步，随时可以暂停。调整顺序在本机完成。</p>
      <details class="saved" ${data.draftGoal != null ? "open" : ""}><summary>${data.analysisBatches ? "补齐分析" : "已保存 " + data.cachedParts + " 个片段的分析"} · 更改目标</summary>${setup(data)}</details>
      ${chapterList(data)}` :
      `<p>${intro}</p>
      ${data.count ? `<section class="card">${setup(data)}</section>` : button("library","先导入课程资料","primary","file")}`}
  </div>`;
}

export function confirmMap(data, goal, q) {
  const send = data.analysisBatches ?
    `全文分析 · 将发送待分析的 ${number(data.sendCharacters)} 字正文和对应标题，按内容去重。${data.analysisBatches} 批。` :
    "已复用本机分析，不会重发全文。";
  return confirm(`确认发送至 DeepSeek？\n${send}\n规划 · ${q.plans} 批，发送目标、课程名、章节目录、分析结果和原文短引。\n目标 · ${goal || data.defaultGoal}\n请核对许可范围。分析结果保存在本机。\n共 ${q.total} 批，含重试最多 ${2*q.total} 次请求，预算 ${q.budget} 美分。每次最多输出 4096 tokens。\n每百万 tokens 输入 ${data.prices.input} 美元，输出 ${data.prices.output} 美元。以供应商账单为准。`);
}
