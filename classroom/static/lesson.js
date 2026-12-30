import { button, escape, icon, modal } from "./ui.js";

import { outline, planning, priorityLine, usage } from "./study.js";

function materialExercise(text) {
  return text.split(/(```[^\n]*\n[\s\S]*?\n```)/g).map((part, i) =>
    i % 2 ? `<div class="code"><small>静态分析</small><pre><code>${escape(part.slice(part.indexOf("\n") + 1, -3))}</code></pre></div>`
    : `<p class="question quoted">${escape(part)}</p>`).join("");
}
function codeblock(exercise) {
  const [question, block] = exercise.split("\n\n```");
  const [lang, ...lines] = block.split("\n");
  const source = lines
    .slice(0, -1)
    .map(
      (line, i) =>
        `<span class="ln">${i + 1}</span>` +
        escape(line).replace(
          /\b(def|return|int|print|cout|endl|append|clear|\d+)\b/g,
          (x) => `<b class="${/^\d/.test(x) ? "number" : "verb"}">${x}</b>`,
        ),
    )
    .join("\n");
  return `<p class="question">${escape(question)}</p><div class="code"><small>${lang === "cpp" ? "C++" : "Python 3"} · 静态分析</small><pre><code>${source}</code></pre></div>`;
}
const verdicts = {
  invalid: "题目待核实",
  correct: "回答正确",
  partial: "部分正确",
  incorrect: "再想一想",
  unclear: "需要澄清",
};
const checks = {
  met: "符合",
  missing: "待补充",
  contradicted: "需修正",
  uncertain: "待澄清",
};
function record(e, appeal = false) {
  const header =
    e.kind +
    (e.level ? " " + e.level : "") +
    (e.simulated ? " · 模拟练习" : "") +
    (e.assisted ? " · 受助" : "");
  return `<div class="record ${e.help ? "assist" : ""}"><strong>${header}</strong><div class="quoted">${escape(e.text)}</div>
 ${
   e.verdict
     ? `<div class="feedback ${e.verdict}"><div class="line"><b>${verdicts[e.verdict]}</b>${appeal ? button("appeal", "有异议", "link") : ""}</div>
 ${escape(e.feedback)}${e.focus && ["incorrect","partial"].includes(e.verdict) ? `<p><b>下一步</b>　${escape(e.focus)}</p>` : ""}<details><summary>查看分项依据</summary>${e.checks.map((c, i) => `<div>第 ${i + 1} 项 · ${checks[c.status]} ${c.quote ? "「" + escape(c.quote) + "」" : ""}</div>`).join("")}</details></div>`
     : ""
 }</div>`;
}
export function progress(r) {
  return (
    `<p>阅读进度　已打开 ${r.number} / ${r.total} 道练习</p><h3>能力证据</h3>` +
    r.evidence
      .map(
        (row, i) =>
          `<details class="saved"><summary>${i + 1}. ${escape(row.title)}<small>${row.tags.join(" · ")}</small></summary>${row.events.map((e) => record(e)).join("") || "还没有作答。"}
          ${r.transcript && row.events.some(e=>e.verdict) ? button("reviewPack","本次练习复核包","outline","",i) : ""}</details>`,
      )
      .join("") +
    (r.held?.length ? `<p>资料待补 · ${escape(r.held.join("、"))}。已保留在课程重点，未计作答。</p>` : "") +
    outline(r) + usage(r) + `<p>模拟作答不算独立证据。可在学习计划中查看复测安排。</p>${button("exportPreview", "预览脱敏记录", "outline", "file")}${r.state !== "awaitLesson" && r.evidence.at(-1)?.events.some(e => e.verdict) ? button("reviewPack", "本题复核包", "outline") : ""}`
  );
}
export function simulate(r) {
  modal(
    "模拟作答",
    `<p>选择一个案例直接提交。会保留当前题的历史记录，模拟结果不算独立完成。已输入的文字将另存为未判定草稿。</p>` +
      r.options.map((x) => button("simulate", x, "row", "pen", x)).join("") +
      (r.hintLevel < 2 ? button("hint", "不会，给我提示", "row", "hint") : ""),
  );
}
export function ask() {
  modal(
    "我想追问",
    `<p>示范课提供两种预设答疑，答疑内容不会作为作答提交。</p>` +
      button("format", "需要写出每一步吗？ · 不计受助", "row", "chat") +
      button("example", "换个例子讲讲 · 计入受助", "row", "hint"),
  );
}
function renderControls(r) {
  const b = button;
  if (r.state === "pending") {
    return `<div class="pending"><h3>异议已冻结 · 待澄清</h3>
 <p>原答和原判已保留，暂不计入能力证据。请对照题干、原话和出处核查。澄清补答仅作辅导，不影响原判。</p>
 ${r.course === "cpp" ? "<p>原题无需列每一步。请核对原答是否说清了计算发生的时机。假设在输出前停下，变量里已经有值了吗？</p>" : ""}
 <textarea id="objection" rows="2" aria-label="异议说明" maxlength="4000" placeholder="可选，指出原答中被忽略的依据">${escape(r.objectionDraft)}</textarea>
 <div class="actions">${b("object", "保存异议说明", "outline")}${b("clarify", "单独记为澄清补答", "outline")}${r.provider ? b("recheck", "请求复核建议", "outline") : ""}${b("review", "本地人工复核", "primary")}</div></div>`;
  }
  if (!["open", "feedback"].includes(r.state)) {
    return `<div class="actions"><span class="muted">${r.evidence.at(-1).tags.join(" · ")}</span>${b("next", r.number === r.total ? "查看小结" : "下一题", "primary", "arrow")}</div>`;
  }
  const help = r.blind ? `<div class="actions secondary">${b("coach","转入讲解 · 计受助","outline","hint")}${b("skip","跳过")}</div>` : `<div class="actions secondary">${r.hintLevel < 2 ? b("hint", "提示 " + (r.hintLevel + 1) + "/2", "", "hint") : ""}${b("ask", "追问", "", "chat")}${b("reveal", "看答案")}${b("skip", "跳过")}</div>`;
  if (r.state === "feedback")
    return `<div class="actions">${b("retry", "补充作答", "primary", "pen")}</div>${help}`;
  return `<div class="line"><label for="draft">你的回答</label><small id="save" role="status">${r.assisted ? "已受助" : r.seen ? "重复练习" : "草稿自动保存"}</small></div>
 <textarea id="draft" rows="3" maxlength="4000" placeholder="按题目要求作答…">${escape(r.draft)}</textarea>
 <div class="line submitrow"><small>${r.provider === "deepseek" ? "提交前将确认外发" : r.provider ? "仅核对整数" : "仅匹配预置回答"}</small><div class="actions">${r.provider || r.blind ? "" : b("simulateMenu", "模拟作答", "outline")}${b("submit", "提交回答", "primary")}</div></div>${help}`;
}
function nextStep(r) {
  const unverified = r.evidence.filter(row => !row.tags.includes("本次独立完成"));
  const target = unverified[0] || r.evidence.at(-1);
  if (!target) return button("calendarTab","查看课程重点","primary","","points") + button("home","返回首页","outline");
  const summary = unverified.length
    ? "尚未验证独立完成的目标 · " + unverified.map(row => escape(row.title)).join("、")
    : "本课各题已有独立作答，长期保持情况仍需跨日检验。";
  const action = target.review ? "核对原题与出处，再尝试变式" :
    target.tags.some(tag => tag.startsWith("模拟")) ? "遮住原答，尝试用自己的话解释判断过程" :
      unverified.length ? "暂时收起提示，独立尝试一题" : "隔天换一个场景再试";
  return `<h3>下次起点</h3><p>${summary}</p><p>从「${escape(target.title)}」开始，${action}。</p>
    <div class="actions">${button("calendar","查看学习计划","primary")}${button("home","返回首页","outline")}</div>`;
}

export function lesson(r) {
  if (r.paused || r.finished)
    return `<div class="narrow"><a class="back" href="#home">${icon("back")}首页</a><section class="card"><h1>${r.paused ? "已暂停" : "本课小结"}</h1><h2>${escape(r.name)}</h2>
 ${r.finished && r.guide && !r.number && !r.held.length ? "<p>本节以背景知识为主，先不出题。需要时可从「课程重点」回看。</p>" : ""}
 ${r.finished && r.route ? button("roadmap","按答题表现继续","primary","arrow")
   : r.finished && r.guide?.more ? button("continueSection","继续下一节","primary","arrow") : ""}
 ${r.paused ? button("resume", "恢复学习", "primary", "arrow") : ""}${progress(r)}
 ${r.finished ? nextStep(r) : ""}</section></div>`;
  if (r.state === "planning") return planning(r);
  if (r.state === "awaitLesson") {
    const issue = r.issue;
    const reasons = {missing_source:"缺少资料",conflict:"来源冲突",unreadable:"原文无法辨认"};
    return `<div class="narrow"><section class="card">
      <small>${escape(r.name)} · ${escape(r.sources.map(s => s.id).join("、"))}</small>
      <h1>${escape(r.title)}</h1>
      ${issue ? `<h3>${reasons[issue.blocked]}</h3><p class="quoted">${escape(issue.need)}</p>
        <p>尚未出题，不计入作答。${r.testing ? "核对资料后本次仅作辅导。" : ""}${issue.updated ? "已更新本目标选段，等待重新备课。" : "可以重新选段，或先把目标留在课程重点。"}</p>`
        : "<p>上一目标已留在课程重点。继续前可核对本目标的出处。</p>"}
      <div class="actions">${button("sources","出处","link")}
        ${issue ? button("pickSupport","重新选段","outline") : ""}
        ${button("loadUnit",issue ? "重新备课" : "开始下一目标","primary")}
        ${issue ? button("parkUnit",r.number + 1 < r.total ? "暂存并继续" : "暂存并结束本课","outline") : ""}</div>
      <div class="meter">${usage(r)}</div></section></div>`;
  }
  const events = r.evidence.at(-1).events;
  const eligible = events.findLast((e) => e.verdict);
  return `<div class="narrow classroom"><div class="line crumb"><span>${escape(r.name)}</span><strong>第 ${r.number} / ${r.total} 题</strong></div>
 <section class="card">
 <div class="line"><span class="goal">${icon("book")}${escape(r.goal)}</span>${r.blind ? "" : button("sources", "出处", "link")}</div>
 ${priorityLine(r.emphasis)}
 <h1>${escape(r.title)}</h1>${r.seen ? "<small>已见题型与原题相同，仅作重复练习。</small>" : ""}<p class="intro quoted">${escape(r.task.explanation).replace(/(x = \[5\]|y = x|append|y = \[7\]|copy\(\))/g, "<code>$1</code>")}</p>
 ${r.provider ? materialExercise(r.task.exercise) : codeblock(r.task.exercise)}
 <div aria-live="polite">${events.map((e) => record(e, eligible === e && !["void", "pending", "skipped"].includes(r.state))).join("")}</div>
 ${renderControls(r)}</section>
 ${["open", "feedback"].includes(r.state) ? events.map((e, i) => e.kind === "稍后再看" ? button("revisit", "继续追问 · " + e.text, "row", "chat", i) : "").join("") : ""}
 <div class="meter">${usage(r)}</div></div>`;
}
