import { $, button, modal, escape, icon } from "./ui.js";
import { pageLabel } from "./documents.js";
import { routeNote } from "./roadmap.js";

function rateText(prices) {
  return prices ? `本机估算费率 · 每百万输入 ${escape(prices.input)} 美元，输出 ${escape(prices.output)} 美元`
    : "费率未知，仅显示用量。请核对数据目录中的 rates.json。";
}

export function budgetForm(prices, budgetId="budget") {
  return `<p>${rateText(prices)}。实际费用以供应商账单为准。</p>
    <div class="actions"><label>预算（美分）<input type="number" id="${budgetId}" min="1" max="100" value="10" required></label>
      <label>请求上限<input type="number" id="limit" min="1" max="20" value="10" required></label></div>
    <details class="saved"><summary>输出、超时与提醒</summary>
      <label>每次最多输出（tokens）<input id="maxOutput" type="number" min="256" max="4096" value="1800" required></label>
      <label>网络超时（秒）<input id="timeout" type="number" min="5" max="60" value="25" required></label>
      <label>已用及预留达到预算的百分之几时提醒<input id="warnAt" type="number" min="1" max="100" value="80" required></label>
      <small>过小的输出上限可能导致截断。重试与复核都会计入本课用量。</small></details>`;
}

export function limits(budgetId="budget") {
  const fields = {};
  for (const id of [budgetId,"limit","maxOutput","timeout","warnAt"]) {
    const field = $("#" + id);
    if (!field.checkValidity()) {
      for (let p = field.parentElement; p; p = p.parentElement)
        if (p.tagName === "DETAILS") p.open = true;
      field.reportValidity();
      return null;
    }
    fields[id === budgetId ? "budget" : id] = field.valueAsNumber;
  }
  return fields;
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
    ${configured && (after || location.hash.startsWith("#source/")) && prices ? button(after || "autoStudy", after === "mapStart" ? "继续规划" : "继续上课", "primary", "arrow") : ""}
    ${configured && !after && ["", "#home"].includes(location.hash) ? button("chooseFile", "去导入资料", "primary", "file") : ""}
    ${configured ? `<details class="saved"><summary>更换密钥</summary>${form}</details>` : form}
    <div class="actions">
    ${configured ? button("probe", "测试连接", "outline") : ""}
    ${configured || model.mode === "locked" ? button("disconnectModel", configured ? "断开连接" : "清除密钥", "danger") : ""}
    </div>
    ${model.environment && ["session", "off"].includes(model.mode) ?
      "<p>本机还设置了环境变量，重启后会恢复使用。</p>" : ""}
    <p>资料课联网授课和批改可能收费，发送前会请你确认。${rateText(prices)}。实际费用以供应商账单为准。</p>`);
  const field = $("#apiKey");
  field.dataset.after = after;
  $("dialog").addEventListener("close", () => { field.value = ""; }, {once: true});
}

export function guidedPreview({ guide, name, sources, route }, prices) {
  const { first, last, more } = guide;
  modal("开始一节短课", `<strong>${escape(name)} · 第 ${first}–${last} 段</strong>
    ${routeNote(route)}
    <p>DeepSeek 会标出本节重点和理由，先讲一个例子，再让你试一道题。纯背景内容可跳过。${more ? "学完可以接着学下一节。" : ""}</p>
    <details class="saved"><summary>本次发送的原文和标注</summary>
    ${sources.map(s => `<p><b>${escape(s.id)} · v${s.version}${pageLabel(s)}</b></p><div class="quoted">${escape(s.text)}</div>`).join("")}</details>
    <p>只发送以上选段和教学要求${route ? "（含求职目标、重点等级、验收任务和节奏）" : ""}，用于划重点和出首题。通常 2 次请求，含重试最多 4 次，可能收费。后续作答单独确认。</p>
    <details class="saved"><summary id="limitLabel">本节上限 · 10 美分 / 10 次请求</summary>
      ${budgetForm(prices)}</details>
    <div class="actions">${button("startSection","确认发送并上课","primary","arrow")}${button("close","取消","outline")}</div>`);
  $("#limit").min = 2;
  const update = () => {
    $("#limitLabel").textContent = "本节上限 · " + $("#budget").value + " 美分 / " + $("#limit").value + " 次请求";
  };
  $("#budget").oninput = $("#limit").oninput = update;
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
    ${configured ? `<p>可针对其他材料生成题目并核对自由回答。联网可能收费，每次发送前确认。</p>
      ${budgetForm(prices)}
      ${prices ? button("deepseek", "创建 DeepSeek 课堂", "outline") : ""}` : button("settings", "查看模型设置", "outline")}`);
}

export function usage(r) {
  const u = r.usage;
  if (!u) return "";
  const remote = r.provider === "deepseek";
  const heading = remote
    ? `DeepSeek · ${u.calls.length}/${u.limit} 次 · ` + (u.reserved == null ? "费率未知，仅显示用量" :
      `预估及预留 ${u.reserved.toFixed(3)}/${u.budget} 美分`)
    : "离线规则练习 · 不调用外部模型";
  const warning = u.warning ? `<p role="status">预算提醒 · 已用及预留达到 ${u.warnAt}% 提醒线，继续前请核对用量。</p>` : "";
  return `${warning}<details class="saved"><summary>${heading}</summary>
    ${remote ? `<p>${rateText(u.prices)}。每次输出上限 ${u.maxOutput} tokens · 超时 ${u.timeout} 秒。含失败及重试，用量不明时保留预算。</p>` : ""}
    ${u.calls.map(c => `<p>${escape(c.action)} · ${escape(c.model)} · ${c.ms ?? "…"} ms · ${escape(c.status)}
    ${c.retry ? " · 重试" : ""}${remote ? ` · 输入/输出 ${c.input ?? "?"}/${c.output ?? "?"} tokens` : ""}${c.cost == null ? "" : ` · ${c.input == null ? "预留" : "估算"} ${c.cost.toFixed(5)} 美分`} · ${escape(c.prompt)}</p>`).join("")}</details>`;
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

export function reviewPack(r) {
  const record = r.evidence.at(-1);
  const answer = record.events.find(e => e.kind === "原答");
  if (!answer) return;
  const fields = {
    题目版本: r.version,
    题面: r.task.exercise,
    原答: answer.text,
    作答情况: [answer.simulated ? "模拟" : "本人作答", answer.assisted ? "受助" : "未记录帮助", ...record.tags].join(" · "),
    原判: answer.verdict + " · " + answer.feedback,
    ...Object.fromEntries(r.sources.map(s => ["片段 " + s.id, s.text])),
  };
  modal("本题复核包", `<p>仅在本机处理。请勾选要保留的项目，手动遮盖姓名、敏感代码和无权分享的内容。修改不影响原记录。</p>
    ${Object.entries(fields).map(([key, value]) => `<div class="saved pack"><label>
      <input type="checkbox" value="${escape(key)}"> ${escape(key)}</label>
      <textarea rows="2" aria-label="编辑${escape(key)}">${escape(value)}</textarea></div>`).join("")}
    ${button("packPreview", "预览选中内容", "primary")}`);
}

export function confirmSend(r, cmd) {
  if (r?.provider !== "deepseek") return true;
  // The section preview authorizes exactly the plan and first lesson in startSection.
  if (cmd.consent && r.guide && ["plan", "beginGuided"].includes(cmd.action)) return true;
  const detail = {
    plan: r.route ? "选段正文和段号" : "选段正文、段号和默认学习目标（优先计算机求职应用）",
    beginGuided: "本节的第一个目标和对应选段",
    teach: "目标、问题和相关选段。复测还会附上该目标上次的题干摘要" +
      (r.reviewReady && r.route?.pace === "support" ? "及需要补练的评分要求，不含原答" : ""),
    loadUnit: "当前目标、选段 " + (r.sources || []).map(s=>s.id).join("、") + "、已见题干摘要和上一题完成情况",
    next: r.number < r.total && "下一个目标、相关选段、已见题干摘要和上一题完成情况，不含原答",
    submit: !["不会", "没听懂", "我不会", "不知道", "不懂", "我不知道"].includes((cmd.text || "").trim()) &&
      "本次回答、相关选段、题目与评分标准",
    question: "追问、公开题面和相关选段",
    recheck: "相关选段、原题与原答盲评，再附原判和已保存异议复核（两次调用）",
  }[cmd.action];
  if (!detail) return true;
  const context = r.route && ["plan","teach","beginGuided","loadUnit","next"].includes(cmd.action)
    ? `另附目标「${r.route.goal}」、章节等级、验收任务和教学节奏。` : "";
  cmd.consent = confirm(`发送至 DeepSeek？\n${detail}。${context}${r.reviewReady ? "复测沿用原选段和页码等标注。" : r.sources?.some(s => s.page) ? "选段含文件页序、标题和印刷页码等标注。不会发送 PDF 文件。" : ""}\n${r.usage.warning ? "预算提醒线已达到。" : ""}每个动作生成异常最多重试一次，每次最多输出 ${r.usage.maxOutput} tokens。本课上限 ${r.usage.limit} 次、预算 ${r.usage.budget} 美分。取消不会发送。`);
  return cmd.consent;
}
