import { $, button, modal, escape, icon } from "./ui.js";
import { pageLabel } from "./documents.js";
import { routeNote } from "./roadmap.js";

function rateText(p) {
  return p?.idle ? `每百万 tokens 人民币估价（闲时／忙时），缓存命中 ${p.idle.hit}／${p.peak.hit}，其余输入 ${p.idle.input}／${p.peak.input}，输出 ${p.idle.output}／${p.peak.output}。DeepSeek 公开价，核对于 ${p.checked}` : "缺少可核实的当前单价，仅显示用量";
}

export function settings({ configured, prices, model }, message = "", after = "") {
  const state = {
    off: "未接入 · 仍可用示例课练习",
    session: "已接入 · 仅本次运行使用",
    saved: "已接入 · 已在此 Windows 账户加密保存",
    environment: "已接入 · 使用本机环境变量",
    locked: "无法读取已保存的密钥，请重新接入或清除",
  }[model.mode];
  const url = "https://platform.deepseek.com/api_keys";
  const form = `<p>到 <a href="${url}" target="_blank" rel="noopener noreferrer">DeepSeek 控制台</a> 创建 API 密钥。只粘贴到下方输入框。</p>
    <label>DeepSeek API 密钥<input id="apiKey" type="password" maxlength="512" required
      autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="在此粘贴密钥"></label>
    ${model.canRemember ? `<label class="pack"><input id="rememberKey" type="checkbox" ${model.mode === "saved" ? "checked" : ""}>
      在此 Windows 账户加密保存</label>` : ""}
    <p><small>${model.canRemember ? "不勾选则" : ""}仅在本次运行使用。测试只查询模型列表，不发送学习数据。</small></p>
    ${button("connectModel", configured ? "测试并更换密钥" : "测试并接入", "primary", "shield")}`;
  modal("接入 DeepSeek", `<p>${escape(model.name)} · ${state}</p>
    <div id="modelResult" role="status">${escape(message)}</div>
    ${configured && (after || location.hash.startsWith("#source/")) ? button(after || "autoStudy", after === "mapStart" ? "继续规划" : "继续上课", "primary", "arrow") : ""}
    ${configured && !after && ["", "#home"].includes(location.hash) ? button("chooseFile", "去导入资料", "primary", "file") : ""}
    ${configured ? `<details class="saved"><summary>更换密钥</summary>${form}</details>` : form}
    <div class="actions">
    ${button("lastMeter","最近用量与诊断","outline","list")}
    ${configured ? button("probe", "测试连接", "outline") : ""}
    ${configured || model.mode === "locked" ? button("disconnectModel", configured ? "断开连接" : "清除密钥", "danger") : ""}
    </div>
    ${model.environment && ["session", "off"].includes(model.mode) ?
      "<p>本机还设置了环境变量，重启后会恢复使用。</p>" : ""}
    ${(configured && !after && location.hash.startsWith("#run/")) ? "<p>回到课堂继续，或仅重试未完成的步骤。</p>" : ""}
    <p>资料课联网授课和批改可能收费，首次上课会确认发送范围。${rateText(prices)}。实际费用以供应商账单为准。</p>`);
  const field = $("#apiKey");
  field.dataset.after = after;
  $("dialog").addEventListener("close", () => { field.value = ""; }, {once: true});
}

export function guidedPreview({ guide, name, sources, route, scope, appended }, prices) {
  const first = scope?.first ?? guide?.first, end = scope?.end ?? guide?.end;
  const range = scope?.selected?.map(n => "P"+n).join("、") || `第 ${first}–${end} 段`;
  modal("允许 DeepSeek 用这份资料上课？", `<p><b>${escape(name)}</b> · ${escape(range)}</p>
    ${appended ? "<p>这些内容在上次开课后才导入。本次单独确认新增范围，原课堂授权保持不变。</p>" : ""}
    <p>每次只发送本课所需的片段、标题和页序，以及相关目标、近期对话、偏好、作答与判定依据，用于讲解、出题、批改、答疑和复核。不会发送原文件。全文分析单独确认。${scope ? "恢复授权也包含此前在这个范围内的课堂记录。" : ""}</p>
    <p>使用 deepseek-flash，按实际用量收费。可随时暂停，或在课堂「更多」撤回授权。已经发送的请求可能计费。</p>
    ${routeNote(route)}
    <details class="saved"><summary>查看当前选段和计价依据</summary>
    ${(sources || []).map(s => `<p class="quoted">${escape(s.id)}${pageLabel(s)}　${escape(s.text)}</p>`).join("")}
    <small>${rateText(prices)}。最终以供应商账单为准。</small></details>
    ${!scope && !route ? `<details class="saved"><summary>有基础，想先测一题？</summary><label class="check"><input id="firstTry" type="checkbox">先独立尝试，再听讲解</label><small>只影响第一道练习，可以随时转入辅导。</small></details>` : ""}
    <div class="actions">${button(scope ? "grant" : "startSection","确认发送并上课","primary","arrow")}${button("close","取消")}</div>`);
}

export function priorityLine(u) {
  const name = { S:"核心必会", A:"重点掌握", B:"理解即可", C:"暂时跳过" }[u?.priority];
  return name ? `<div class="priority-line"><strong class="priority p${escape(u.priority)}">${escape(u.priority)}</strong>
    <b>${name}</b><span>${escape(u.reason)}</span></div>` : "";
}

export function outline(r) {
  if (!r.outline?.length) return "";
  return `<details class="saved" ${r.finished ? "open" : ""}><summary>本节重点与取舍</summary>
    ${r.outline.map(u => `<p><strong>${escape(u.goal)}</strong> · ${escape(u.source_ids.join("、"))}</p>${priorityLine(u)}`).join("")}</details>`;
}

export function setup(source, configured, prices) {
  const first = Number($("#first").value), last = Number($("#last").value);
  modal("用选段上课", `<p>第 ${first}–${last} 段 · v${source.version}。先在本机保存选段快照，之后可调整学习目标。</p>
    <h3>离线规则练习</h3>
    <p>每段一份 Python 整数更新代码或一条印章兑换规则。按原文顺序取前 3 个可识别段落。按题目核对数量，记为模拟练习。</p>
    ${button("offline", "离线备课", "primary", "book")}
    <h3>DeepSeek 课堂</h3>
    ${configured ? button("autoStudy", "开始上课", "outline") : button("settings", "查看模型设置", "outline")}`);
}

function amount(row) {
  if (!row || !row.count) return "尚未调用";
  if (row.unknown) return "用量待核对";
  if (row.input == null || row.output == null) return "未发出";
  if (row.cost == null) return `${row.input + row.output} tokens`;
  const fmt = n => n > 0 && n < 0.0001 ? "<0.0001" : Number(n.toFixed(4));
  return `约 ¥${fmt(row.lowCost ?? row.cost)}${row.cost !== row.lowCost ? "–"+fmt(row.cost) : ""}`;
}

export function corner(r) {
  return `<div class="corner">${button("meter", "本次"+amount(r.usage.current))}</div>`;
}

export function usage(r) {
  if (r.provider !== "deepseek") return "";
  const u = r.usage;
  return `<details class="saved"><summary>用量与诊断</summary>${meter(u)}</details>`;
}

export function mapCorner(id, current) {
  return `<div id="mapMeter" class="corner">${button("mapMeter","本次"+amount(current),"","",id)}</div>`;
}

export function meter(u, current="本次") {
  const details = c => {
    const label = c.sent===false ? "未发出" : c.status==="waiting" ? "等待响应" :
      c.status==="interrupted" ? "请求中断 · 待核对" : c.status==="ok" ? "已返回" : c.status;
    const usage = c.sent===false ? "" :
      `输入 ${c.input ?? "待核对"} / 输出 ${c.output ?? "待核对"}${c.hits != null ? " · 缓存命中 "+c.hits : ""}`;
    return `<p>${escape(c.action)} · 第 ${c.retry+1} 次 · ${escape(label)} · ${c.ms ?? "…"} ms<br>
      ${escape(c.path || "")} ${escape(c.message || "")} ${escape(usage)}</p>`;
  };
  return `${[[current,u.current],["今日",u.today],["累计",u.total]].map(([label,row]) =>
    `<p><strong>${label} ${escape(amount(row))}</strong>
      ${row.count ? `<br>${row.unknown ? "已知部分 · " : ""}输入 ${row.input ?? "待核对"} · 输出 ${row.output ?? "待核对"} tokens
      <br>${row.count} 次请求，失败 ${row.failed} 次，待核对 ${row.unknown} 次` : ""}</p>`).join("")}
    <small>${rateText(u.prices)}。仅统计本机保留的请求记录。已发送但结果未知的请求可能产生费用，最终以供应商账单为准。</small>
    <details class="saved"><summary>请求明细 · 超时 ${u.timeout} 秒</summary>
    ${u.calls.map(details).join("") || "<p>暂无请求。</p>"}</details>
    ${button("diagnostics","复制脱敏诊断","outline","file")}`;
}

export function planning(r) {
  if (r.reviewReady) {
    const unit = r.units[0];
    return `<div class="narrow"><a class="back" href="#home">${icon("back")}首页</a>
      <section class="card"><small>${escape(r.name)} · ${escape(unit.source_ids.join("、"))}</small>
      <h1>变式复测</h1><h2>${escape(unit.goal)}</h2>
      <p>本轮只测这个目标，约 3–6 分钟。先独立尝试，随时可以转入讲解。</p>
      ${button("beginReview","开始变式复测","primary","arrow")}
      <div class="meter">${usage(r)}</div></section></div>`;
  }
  const cards = r.units.map((unit, i) => `<div class="saved unit" data-index="${i}">
    ${priorityLine(unit)}
    <label>学习目标 · ${escape(unit.source_ids.join("、"))}<input maxlength="300" value="${escape(unit.goal)}"></label>
    <small>${escape(unit.task)} · 前置　${escape(unit.requires.join("、") || "无")}</small>
    <div class="actions">${button("up", "上移", "", "", i)}${button("down", "下移", "", "", i)}
    ${button("diagnoseUnit", "我会了，先测我", "outline", "", i)}${button("teach", "从这里开始", "primary", "arrow", i)}</div></div>`).join("");
  return `<div class="narrow"><a class="back" href="#home">${icon("back")}首页</a>
    <section class="card"><div class="line"><strong>${escape(r.name)}</strong>${button("sources", "选段", "link")}</div>
    <h1>${cards ? "选择起点" : "准备一节短课"}</h1>
    <p>${cards ? "可编辑目标、调整顺序。从选中目标学到最后，每题约 3–6 分钟。前面的目标保留在「课程重点」，可单独补学。" : "从选段中找出 1–3 个练习目标，再决定从哪里开始。"}</p>
    ${r.guide && cards ? button("beginGuided", "按推荐顺序开课", "primary", "arrow") : ""}
    ${cards || button("plan", "生成小节计划", "primary", "layers")}
    ${r.provider === "deepseek" && r.sources.length <= 6 ? `<details class="saved"><summary>我有具体问题</summary>
      <textarea id="objective" rows="2" maxlength="300" aria-label="具体问题"></textarea>${button("direct", "直接出一题", "outline")}</details>` : ""}
    <div class="meter">${usage(r)}</div></section></div>`;
}

export function question(r, value = "") {
  modal("我想追问", `<p>格式说明不计受助。概念答疑会标记受助，保留原题和作答草稿。</p>
    ${button("format", "如何填写答案？", "row")}
    <label>${r.provider === "offline" ? "离线只提供预设类比，不分析问题。" : "想进一步弄清什么？"}
    <textarea id="question" rows="3" maxlength="1000">${escape(value)}</textarea></label>
    <div class="actions">${button("question", r.provider === "offline" ? "换个例子" : "请解释", "primary")}
    ${button("later", "稍后再看", "outline")}</div>`);
}

export function reviewPack(r, index=r.evidence.length-1) {
  const record = r.evidence[index];
  const task = r.transcript?.[index] || r;
  const answer = record.events.find(e => e.kind === "原答");
  if (!answer) return;
  const fields = {
    题目版本: task.version,
    题面: task.task.exercise,
    原答: answer.text,
    作答情况: [answer.simulated ? "模拟" : "本人作答", answer.assisted ? "受助" : "未记录帮助", ...record.tags].join(" · "),
    原判: answer.verdict + " · " + answer.feedback,
    教学协议: r.protocol || "offline",
    提示词版本: [...new Set((r.usage?.calls || []).map(c=>c.prompt).filter(Boolean))].join("、") || "无",
    历次作答与更正: record.events.filter(event=>event.verdict || ["更正判定","撤销坏题","复核结论"].includes(event.kind))
      .map(event=>[event.kind,event.text,event.verdict,event.feedback,event.grade?.verdict].filter(Boolean).join(" · ")).join("\n"),
    本轮判断依据: JSON.stringify(answer.checks),
    近期对话: record.events.filter(e => ["插话","老师","概念答疑","追问"].includes(e.kind)).slice(-8).map(e => e.kind+" · "+e.text).join("\n"),
    错误分类: r.usage?.calls.filter(c => c.reason).map(c => c.reason).join("、") || "无",
  };
  modal("本题复核包", `<p>仅在本机处理。请勾选要保留的项目，手动遮盖姓名、敏感代码和无权分享的内容。修改不影响原记录。</p>
    ${Object.entries(fields).map(([key, value]) => `<div class="saved pack"><label>
      <input type="checkbox" value="${escape(key)}"> ${escape(key)}</label>
      <textarea rows="2" aria-label="编辑${escape(key)}">${escape(redact(value))}</textarea></div>`).join("")}
    ${button("packPreview", "预览选中内容", "primary")}`);
}


export function redact(value) {
  return String(value).replace(/(?:sk-|Bearer\s+|github_pat_|gh[pousr]_)[\w.-]+|(?:[A-Z]:[\\/]|\/(?:Users|home)\/|\\\\)[^\n]*/gi, "[已遮盖]");
}

// A spoken dispute also creates a separate event that freezes the verdict.
// Keep the complete audit trail in storage, but render the utterance only once.
export function conversationEvents(rows) {
  return rows.filter((row, i) => {
    if (!["异议","异议说明"].includes(row.kind)) return true;
    const spoken = rows[i-2], reply = rows[i-1];
    return !(spoken?.kind === "插话" && spoken.action === "dispute" && spoken.text === row.text
      && reply?.kind === "老师" && reply.action === "dispute");
  });
}

export function conversationPack(r) {
  const sections = [];
  const add = (title, lines) => sections.push(`<div class="saved pack">
    <label><input type="checkbox" value="${escape(title)}"> ${escape(title)}</label>
    <textarea rows="6" aria-label="编辑${escape(title)}">${escape(redact(lines.join("\n")))}</textarea></div>`);
  const events = rows => conversationEvents(rows).flatMap(e => {
    if (["未判定草稿","异议草稿","教师例解","稍后再看"].includes(e.kind)) return [];
    return [e.kind+" · "+e.text,...(e.verdict ? [e.verdict+" · "+e.feedback,JSON.stringify(e.checks)] : [])];
  });
  const relevant = r.usage.calls.filter(c=>c.reason).map(c=>[c.action,c.reason,c.path].filter(Boolean).join(" · "));
  add("教学协议和错误分类",[r.protocol,...new Set(r.usage.calls.map(c=>c.prompt).filter(Boolean)),...relevant]);
  for (let i=0;i<=r.transcript.length;i++) {
    r.talks.forEach((talk,n)=>{
      if (talk.before===i) add("讲解 "+(n+1),[talk.version,talk.text,...events(talk.events)]);
    });
    const task=r.transcript[i];
    if (task) add("练习 "+(i+1),[task.version,task.task.explanation,task.task.exercise,...events(r.evidence[i].events)]);
  }
  modal("导出课堂片段",`<p>只勾选需要分享的讲解和练习。未勾选的内容不会导出。可在框内遮盖个人信息，确认预览后才会保存到本机。</p>
  <small>不附教材原文、未提交草稿、课堂笔记和私有答案。对话可能含有转述的内容，请逐段核对。</small>
  ${sections.join("")}${button("packPreview","预览选中内容","primary")}`);
}
