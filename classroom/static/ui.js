import { findForm, pageLabel } from "./documents.js";
import { todayCard } from "./planner.js";
export const $ = (selector) => document.querySelector(selector);
export const escape = (text) =>
  String(text).replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const paths = {
  arrow: "M4 12h16m-7-7 7 7-7 7",
  right: "m9 6 6 6-6 6",
  back: "M20 12H4m7 7-7-7 7-7",
  help: "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0 M9 9a3 3 0 1 1 5 2.3Q12 12.4 12 14m0 3h.01",
  book: "M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14",
  shield: "m12 2 8.5 3v6q0 7-8.5 11Q3.5 18 3.5 11V5z M8.5 12l2.5 2.5 5-5",
  clock: "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M12 6v6l4 2",
  layers: "m12 3 10 5-10 5L2 8z M2 12l10 5 10-5M2 16l10 5 10-5",
  close: "m6 6 12 12M6 18 18 6",
  pause: "M8 5v14m8-14v14",
  list: "M8 6h13M8 12h13M8 18h13M3 6h.1M3 12h.1M3 18h.1",
  hint: "M9 18c0-3-4-4-4-9a7 7 0 1 1 14 0c0 5-4 6-4 9zm1 4h4",
  chat: "M21 14a4 4 0 0 1-4 4h-7l-6 4v-5a4 4 0 0 1-2-3V7a4 4 0 0 1 4-4h11a4 4 0 0 1 4 4zM7 9h9m-9 4h5",
  trash: "M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7",
  file: "M5 3h9l5 5v13H5zM14 3v6h5M9 13h6m-6 4h4",
  check: "m4 13 5 5L20 6",
  pen: "M3 21l5-1L21 7l-4-4L4 16zM14 6l4 4",
};
export const icon = (name) =>
  `<svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path d="${paths[name]}"/></svg>`;
export function button(action, label, cls = "", name = "", value = "") {
  return `<button type="button" class="${cls}" data-do="${action}" data-value="${escape(value)}">${name ? icon(name) : ""}${escape(label)}</button>`;
}
export const close = () => $("dialog").close();
export function modal(title, content) {
  $("#panel").innerHTML =
    `<div class="line"><h2 id="modalTitle">${escape(title)}</h2><button data-do="close" aria-label="关闭">${icon("close")}</button></div>${content}`;
  $("dialog").setAttribute("aria-labelledby", "modalTitle");
  $("dialog").showModal();
  $("dialog").scrollTop = 0;
}
export function help() {
  modal(
    "使用帮助",
    `<h3>多门课一起学</h3><p>导入各门课的资料，打开「求职路线」。可以只写一句目标。先核对发送范围和费用。确认后分批分析已导入的全文，分析结果保存在本机，再自动安排前置、重点和可跳过的内容。每节课后根据真实作答调整下一步。</p>
 <h3>用自己的资料上课</h3><p>在「模型设置」接入 DeepSeek，导入资料后点「DeepSeek 自动上课」。先看这次要发的内容，确认后自动划重点，讲一点就练一道。想停就暂停，下次从首页继续。</p>
 <h3>从一道题开始</h3><p>初次点「试一节 Python 课」从第一题开始。按 Ctrl / ⌘ + Enter 提交。历史课堂保存在「体验示例课」中。</p>
 <h3>模拟教学能做什么？</h3><p>这里只比对预置案例，无法理解任意表述。模拟作答会直接提交示例，单独标记。提示、概念答疑、重复练习和订正都不会计作首次独立完成。</p>
 <h3>判定有疑问时</h3><p>点击「有异议」冻结结果，在本机对照原文复核。撤销不加分。资料课也可请求复核建议，最终由你核实。</p>
 <h3>本机数据</h3><p>预览不外发。使用 DeepSeek 前请确认选段及回答适合发送。原文和课堂都保存在运行服务的电脑上，删除资料将删除该版本关联的课堂。请只导入有权使用的内容。</p>
 <h3>本地备份</h3><p>升级前先备份。桌面版在 %LOCALAPPDATA%\\ZhiStep\\data\\backups，网页版在 data/backups。备份包含原文与作答，需单独保管和删除。</p>${button("backup", "备份本机数据", "outline", "file")}`,
  );
}

function suggestMap(data) {
  return !data.roadmap?.id && (data.roadmap?.stale ||
    (data.roadmap?.count > 1 && !data.runs.length && !data.custom));
}
function readingCard(data) {
  const task = data.today.tasks[0], next = data.continuation;
  const map = data.roadmap;
  if (suggestMap(data)) {
    return `<section class="hero"><div class="hero-copy daily">
      <span class="kicker">${icon("layers")}求职路线 · ${map.count} 份资料</span>
      <h2>${map.stale ? "更新学习顺序" : "先从哪门课学起？"}</h2>
      <p class="step">${map.stale ? "资料或目标有变化。已有作答会继续用于判断进度。" : "让 DeepSeek 找出几门课之间的联系，安排重点和可跳过的章节。"}</p>
      <div class="actions">${button("roadmap",map.stale ? "更新求职路线" : "规划求职路线","primary","arrow")}
      ${button("calendar","学习计划","outline","list")}</div></div></section>`;
  }
  if (map?.id) {
    const row = map.recommended;
    return `<section class="hero"><div class="hero-copy daily">
      <span class="kicker">${icon("book")}求职路线 · ${row ? escape(row.course) : "自由学习"}</span>
      <h2>${row ? escape(row.title) : "暂时没有新任务"}</h2>
      <p class="step">${escape(row ? map.next.why : "随时可以添加新资料，或查看复测安排。")}</p>
      <div class="actions">${row ? button("routeNext",map.next.kind === "review" ? "换题复测" : "继续学习","primary","arrow") : ""}
      ${button("roadmap","查看求职路线","outline","layers")}
      ${button("calendar","学习计划","link","list")}</div></div></section>`;
  }
  if (!data.custom && !data.runs.length && !data.sources.length)
    return `<section class="hero"><div class="hero-copy daily">
      <span class="kicker">${icon("book")}自由学习 · 随时可以暂停</span>
      <h2>用自己的教材上课</h2>
      <p class="step">让 DeepSeek 帮你区分重点和背景知识。<br>每次讲一点，做一道题，答完就能看反馈。</p>
      <div class="actions">
        ${data.configured ? button("chooseFile","选择教材","primary continue","file") : button("settings","接入 DeepSeek","primary continue","arrow")}
        ${button("continue","试一节 Python 课","outline","book")}
        ${button("calendar","学习计划","link","list")}
      </div>
    </div></section>`;
  if (data.today.capacity != null || data.runs.some(r => !r.finished) ||
      (task && (!task.builtin || task.kind === "复测")) || (!next && (data.runs.length || !data.sources.length)))
    return "";
  const s = data.sources[0];
  return `<section class="hero"><div class="hero-copy daily">
    <span class="kicker">${icon("book")}自由学习 · ${next ? "接着上次学" : "我的资料"}</span>
    <h2>${escape(next ? next.name : s.name)}</h2>
    <p class="step">${next ? "下一节从第 " + (next.guide.last + 1) + " 段开始。" : "从一段讲解和一道随堂练习开始。"}每次发送前可以核对选段。</p>
    <div class="actions">${next ? button("continueSection","继续下一节","primary","arrow") : button("source","打开资料","primary","book",s.id)}
    ${button("calendar","学习计划","outline","list")}</div>
  </div></section>`;
}

export function home(data) {
  const reading = readingCard(data);
  return `<div class="welcome"><h1>学一点，<span>练一步<svg aria-hidden="true" viewBox="0 0 120 12"><path d="M3 10Q49 -2 117 6" stroke="#ffbc37" stroke-width="5" fill="none" stroke-linecap="round"/></svg></span>。</h1></div>
 ${reading || todayCard(data)}
 ${data.sources.length && !data.roadmap?.id && !suggestMap(data) ? `<section class="guided-intro">
   <div><strong>求职路线 · ${data.roadmap?.count || data.sources.length} 份资料</strong>
   <p>跨课程安排顺序、选重点，根据答题表现调节进度。</p></div>
   ${button("roadmap","规划求职路线","outline","layers")}</section>` : ""}
 ${!reading && data.continuation ? `<div class="line saved resume-section"><div><small>上次学到第 ${data.continuation.guide.last} 段</small><br><strong>${escape(data.continuation.name)}</strong></div>${button("continueSection","继续下一节","primary","arrow")}</div>` : ""}
 <div class="entries">
 ${entry("library", "notes", "导入一段资料", "用你的教材自动划重点，边讲边练")}
 ${entry("examples", "book", "体验示例课", "从内置互动课程开始练习")}
 </div>
 <footer>${icon("shield")}本机保存 · 外发前确认</footer>`;
}
function entry(action, img, title, description) {
  return `<button class="entry" data-do="${action}"><img alt="" src="/static/${img}.svg"><span><strong>${title}</strong><small>${description}</small></span>${icon("right")}</button>`;
}

export function catalog(data) {
  modal(
    "体验示例课",
    `<p>选择一节课，开始新的练习。已保存的课堂会保留。</p>` +
      data.courses
        .map((c) =>
          button("start", c.name + " · " + c.duration, "row", "book", c.key),
        )
        .join("") +
      (data.runs.length
        ? `<h3>我的课堂</h3>` +
          data.runs
            .map(
              (r) =>
                `<div class="line saved">${button("open", r.name + " · " + (r.finished ? "已结束" : r.state === "pending" ? "待复核" : r.state === "planning" ? "待备课" : "第 " + r.number + " 题"), "", "", r.id)}${button("remove", "删除", "danger", "", r.id)}</div>`,
            )
            .join("")
        : ""),
  );
}

export function library(sources) {
  return `<div class="narrow"><a class="back" href="#home">${icon("back")}首页</a><h1>导入一段资料</h1>
 <p>先在本机分段预览，再选择离线练习或 DeepSeek。导入不会外发。</p>
 <details class="saved"><summary>试试离线规则练习</summary>
 <p>可填入下方任一示例。两段之间留一空行，也能混合练习。每段代码支持一个变量、1–6 次整数加减更新和一次打印。不会执行代码。</p>
 <pre>stock = 24
stock -= 7
stock += 2
print(stock)</pre>${button("fillExample","填入整数更新示例","outline","","code")}
 <p>或练习整组和余数。按下方句式改写，印章数量可填 2–9999 之间的整数。</p>
 <pre>每集满 8 枚印章可兑换一张书签。</pre>${button("fillExample","填入印章兑换示例","outline","","stamps")}</details>
 <section class="card stack">
 <label>资料名称<input type="text" maxlength="100" placeholder="可留空，自动命名" id="filename"></label>
 <label>原文<textarea id="material" rows="8" maxlength="200000" placeholder="在此粘贴文本或 Markdown，最多 20 万字"></textarea></label>
 <label>或选择 UTF-8 文本、Markdown 或文字 PDF<input type="file" id="upload" accept=".txt,.md,.markdown,.pdf">
 <small>整本 PDF 可直接选择（最多 512 MiB），按页提取。大文本自动分批，均在本机处理。</small>
 <small id="fileProgress" role="status"></small></label>
 <div id="textBatches" hidden></div>
 <div>${button("import", "保存并预览", "primary", "file")}</div>
 </section>
 <div id="libraryItems">${libraryItems(sources)}</div></div>`;
}

export function libraryItems(sources) {
  return sources.length ? `<div class="line"><h2>已导入资料</h2>${button("roadmap","求职路线","outline","layers")}</div>` + sources.map((s) => `<div class="line saved">${button("source", s.name + " · v" + s.version, "", "file", s.id)}${button("deleteSource", "删除", "danger", "trash", s.id)}</div>`).join("") : "";
}
export function preview(source) {
  const chars = Array.from(source.original);
  const mark = source.bookmark;
  return `<div class="narrow"><a class="back" href="#library">${icon("back")}资料库</a>
 <div class="line"><h1>${escape(source.name)} · v${source.version}</h1>${button("deleteSource", "删除", "danger", "trash", source.id)}</div>
 <div class="actions">${button("roadmap","多门课一起规划","outline","layers")}${button("library","再导入一门课","link","file")}</div>
 ${mark?.resume ? button("resumeSection","回到未完成的课堂","row","book") :
   mark?.guide.more ? button("fromBookmark","从第 " + (mark.guide.last + 1) + " 段继续下一节","row","arrow") : ""}
 <section class="guided-intro">
   <div><strong>跟着教材，边讲边练</strong>
   <p>共 ${source.spans.length} 段。自动分成短课，优先练习求职常用的技能。</p></div>
   ${button("autoStudy","DeepSeek 自动上课","primary","arrow")}
 </section>
 <small>默认从所选范围开头学起。想自选目标或离线练习，点「用选段上课」。</small>
 <div class="actions">${["first", "last"].map((key, i) => `<label>${i ? "至" : "从"}第 <input type="number" id="${key}" min="1" max="${source.spans.length}" value="${source[key]}"> 段</label>`).join("")}
 ${button("range", "保存范围", "outline")}${button("setup", "用选段上课", "outline", "book")}${button("sourcePoint", "加入学习计划", "link")}</div>
 ${findForm(source)}
 ${source.spans
   .map((s) => {
     let chunk = chars.slice(s.start, s.end).join("");
     const isCode = s.kind == "code";
     if (isCode) {
       const lines = chunk.split(/\r\n|\n|\r/);
       if (lines.at(-1) === "") lines.pop();
       chunk = lines.slice(1, -1).join("\n");
     }
     const tag = isCode ? "pre" : s.kind == "heading" ? "h3" : "div";
     return `<section class="snippet ${s.number >= source.first && s.number <= source.last ? "selected" : ""}" id="P${s.number}"><small>第 ${s.number} 段${pageLabel(s)} · [${s.start}, ${s.end}) ${s.kind === "unclosed" ? "· 代码围栏未闭合" : ""}</small><${tag}>${escape(chunk)}</${tag}><div class="actions">${button("onlySpan","只选本段","link","",s.number)}${button("nearby","选本段及相邻段","link","",s.number)}</div></section>`;
   })
   .join("")}</div>`;
}
