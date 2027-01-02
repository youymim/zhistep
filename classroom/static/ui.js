import { findForm, pageLabel } from "./documents.js";
import { bookPanel } from "./books.js";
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
export function help(info, canRestore=false) {
  modal(
    "使用帮助",
    `<p class="build">知阶 ${escape(info.version)} · ${escape(info.channel)} · 数据版本 ${info.storage}<br>构建 ${escape(info.commit)}<br>教学协议 ${escape(info.protocol)} · ${info.configured ? "DeepSeek 已接入" : "尚未接入 DeepSeek"}</p>
 <h3>多门课一起学</h3><p>导入各门课的资料，打开「求职路线」。可以只写一句目标。先核对发送范围和费用。确认后分批分析已导入的全文，分析结果保存在本机，再自动安排前置、重点和可跳过的内容。每节课后根据真实作答调整下一步。</p>
 <h3>用自己的资料上课</h3><p>在「模型设置」接入 DeepSeek，导入资料后点「开始上课」。先看这次要发的内容，确认后自动划重点，可以直接回答，也能插话、换例子、请老师放慢或先跳过。想停就暂停，下次从首页继续。</p>
 <h3>从一道题开始</h3><p>初次点「试一节 Python 课」从第一题开始。按 Ctrl / ⌘ + Enter 提交。历史课堂保存在「体验示例课」中。</p>
 <h3>模拟教学能做什么？</h3><p>这里只比对预置案例，无法理解任意表述。模拟作答会直接提交示例，单独标记。提示、概念答疑、重复练习和订正都不会计作首次独立完成。</p>
 <h3>判定有疑问时</h3><p>点击「有异议」冻结结果，在本机对照原文复核。撤销不加分。资料课可直接说出异议，老师会核查原答，尚不确定的题可以先放下。</p>
 <h3>本机数据</h3><p>预览不外发。使用 DeepSeek 前请确认选段及回答适合发送。原文和课堂都保存在运行服务的电脑上，删除资料将删除该版本关联的课堂。请只导入有权使用的内容。</p>
 <h3>本地备份</h3><p>升级前先备份。桌面版在 %LOCALAPPDATA%\\ZhiStep\\data\\backups，网页版在 data/backups。备份包含原文与作答，需单独保管和删除。</p>${button("backup", "备份本机数据", "outline", "file")}
    ${canRestore ? button("backups","从本机备份恢复","outline","clock") : "<p>如需恢复备份，请从首页打开使用帮助。</p>"}`,
  );
}

export function backupList(items) {
  modal("从本机备份恢复", `<p>只列出知阶本机备份目录里的快照。可先查看保存时间和记录数量。</p>
    ${items.map(item=>button("previewBackup",item.date+" · "+(item.automatic ? "升级前" : "本机备份")+
      " · "+Math.ceil(item.size/1024)+" KiB","row","file",item.name)).join("") ||
      "<p>尚无可用备份。可以先保存一份当前的学习记录。</p>"}
    ${button("backup","备份本机数据","outline","file")}`);
}

export function previewBackup(name, info) {
  modal("核对要恢复的备份", `<p class="saved">${escape(name)}</p>
    <p>包含 ${info.runs} 份课堂记录和 ${info.sources} 份资料。恢复后，当前的资料、作答、进度和用量记录将替换为备份中的内容。</p>
    <p>恢复前会自动备份现有数据。课堂和资料分析需要重新授权，未完成的导入会暂停。原文件和本机 API Key 不受影响。</p>
    <div class="actions">${button("restoreBackup","确认恢复并保留现状备份","primary","",info.key)}
    ${button("backups","返回备份列表")}${button("close","取消")} </div>`);
}

export function nextLesson(data) {
  const current = data.runs.find(r => !r.finished);
  if (current) return {
    source:"上次的课堂", title:current.name, action:"open", label:"继续上课", value:current.id,
    note:current.state === "planning" ? "上次停在备课，继续时会保留已选好的目标。" :
      current.state === "pending" ? "有一道题还在核对，原答和进度已保留。" :
      `上次学到「${current.title}」，可以接着说。`
  };
  const route = data.roadmap, step = route?.next, row = route?.recommended;
  const task = data.today.tasks[0];
  const mark = data.continuation;
  if (step && row && step.chapter === row.id && !route.stale && (step.kind === "review" || task?.kind !== "复测"))
    return {source:"求职路线 · "+row.course, title:row.title, action:"routeNext",
      label:step.kind === "review" ? "换个场景独立练习" : "继续求职路线", note:step.why};
  if (task?.kind === "复测") return {source:"今日复测 · "+task.course, title:task.title,
    action:"continue", label:"开始今日复测", note:task.why};
  if (mark?.guide.more) return {source:mark.appended ? "教材有新内容" : "上次的书签",
    title:mark.name, action:"continueSection", label:"从第 "+(mark.guide.last+1)+" 段继续",
    note:mark.appended ? "已保存新增正文。先核对新范围，确认后再发给老师。" : "接着上次的位置学习，先核对下一节原文。"};
  return null;
}

export function home(data) {
  const next = nextLesson(data);
  const book = data.sources[0];
  const note = next ? escape(next.note) : book ?
    "老师会先选一段合适的内容。你可以随时打断、追问，或让老师换个例子。" :
    "带上你的教材，让老师从一个具体问题讲起。";
  const start = next ? button(next.action,next.label,"primary continue","arrow",next.value) :
    book ? button("bookStudy","开始上课","primary continue","arrow",book.id) :
    button("chooseFile","导入教材","primary continue","file");
  const day = data.today;
  return `<div class="welcome"><h1>学一点，<span>练一步<svg aria-hidden="true" viewBox="0 0 120 12"><path d="M3 10Q49 -2 117 6" stroke="#ffbc37" stroke-width="5" fill="none" stroke-linecap="round"/></svg></span>。</h1></div>
  <section class="hero"><div class="hero-copy">
    <span class="kicker">${icon("book")} ${next ? escape(next.source) : book ? "最近的教材" : "自由学习"}</span>
    <h2>${escape(next?.title || book?.name || "今天想学什么？")}</h2>
    <p class="step">${note}</p>
    <div class="actions">${start}${next || book ? "" : button("start","试一节 Python 课","outline","","python")}</div>
  </div></section>
  <div class="entries">
  ${entry("library", "notes", "资料库", "导入教材，阅读原文与定位出处")}
  ${entry("examples", "book", "我的课堂", "历史记录与本地演示课")}
  </div>
  <div class="actions shelf">${button("calendar","学习计划","","list")}${button("roadmap","求职路线","","layers")}${button("quickTime","调整时间","","clock")}${button("reminders","休息提醒","","clock")}</div>
  ${data.custom || day.tasks[0]?.kind==="复测" ? "<details class='saved'><summary>今日建议与复习</summary>"+todayCard(data)+"</details>" : ""}
  <footer>${icon("shield")}本机保存 · 授权后按需发送 · 演示课全程离线</footer>`;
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
  return `<div class="narrow"><a class="back" href="#home">${icon("back")}首页</a><h1>导入教材</h1>
 <p>选择整书或粘贴正文，先保存在本机。上课时才确认发送范围。</p>
 ${bookPanel()}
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
 <details><summary>按页或按批校订 TXT、Markdown、PDF</summary><label>或选择 UTF-8 文本、Markdown 或文字 PDF<input type="file" id="upload" accept=".txt,.md,.markdown,.pdf">
 <small>整本 PDF 可直接选择（最多 512 MiB），按页提取。大文本自动分批，均在本机处理。</small>
 <small id="fileProgress" role="status"></small></label></details>
 <div id="textBatches" hidden></div>
 <div>${button("pasteStudy", "开始上课","primary","arrow")}${button("import", "保存并预览", "outline", "file")}</div>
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
   mark?.guide.more ? button("fromBookmark",(mark.appended ? "新增正文 · 确认范围后从第 " : "从第 ") + (mark.guide.last + 1) + " 段继续下一节","row","arrow") : ""}
 <section class="guided-intro">
   <div><strong>跟着教材，边讲边练</strong>
   <p>共 ${source.spans.length} 段。根据正文选起点，保留你的提问和进度。</p></div>
   ${button("autoStudy","开始上课","primary","arrow")}
 </section>
 <details class="saved"><summary>自选范围与离线练习</summary><small>默认从所选范围开头学起。想自选目标或离线练习，点「用选段上课」。</small>
 <div class="actions">${["first", "last"].map((key, i) => `<label>${i ? "至" : "从"}第 <input type="number" id="${key}" min="1" max="${source.spans.length}" value="${source[key]}"> 段</label>`).join("")}
 ${button("range", "保存范围", "outline")}${button("setup", "用选段上课", "outline", "book")}${button("sourcePoint", "加入学习计划", "link")}</div></details>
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
     const tag = isCode || s.kind === "codePart" ? "pre" : s.kind == "heading" ? "h3" : "div";
     return `<section class="snippet ${s.number >= source.first && s.number <= source.last ? "selected" : ""}" id="P${s.number}"><small>第 ${s.number} 段${pageLabel(s)} · [${s.start}, ${s.end}) ${s.kind === "unclosed" ? "· 代码围栏未闭合" : ""}</small><${tag}>${escape(chunk)}</${tag}><div class="actions">${button("onlySpan","只选本段","link","",s.number)}${button("nearby","选本段及相邻段","link","",s.number)}</div></section>`;
   })
   .join("")}</div>`;
}
