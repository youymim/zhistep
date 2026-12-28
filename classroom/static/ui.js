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
    `<h3>从一道题开始</h3><p>初次点「继续学习」从 Python 第一题开始。每题先自己试一试。按 Ctrl / ⌘ + Enter 提交。暂停后可从首页恢复，历史课堂保存在「体验示例课」中。</p>
 <h3>模拟教学能做什么？</h3><p>这里只比对预置案例，无法理解任意表述。模拟作答会直接提交示例，单独标记。提示、概念答疑、重复练习和订正都不会计作首次独立完成。</p>
 <h3>判定有疑问时</h3><p>点击「有异议」冻结结果，在本机对照原文复核。撤销不加分。资料课也可请求复核建议，最终由你核实。</p>
 <h3>本机数据</h3><p>预览不外发。使用 DeepSeek 前请确认选段及回答适合发送。原文和课堂都保存在运行服务的电脑上，删除资料将删除该版本关联的课堂。请只导入有权使用的内容。</p>
 <h3>本地备份</h3><p>升级前先备份。桌面版在 %LOCALAPPDATA%\\ZhiStep\\data\\backups，网页版在 data/backups。备份包含原文与作答，需单独保管和删除。</p>${button("backup", "备份本机数据", "outline", "file")}`,
  );
}

export function home(data) {
  const current = data.runs.find((r) => !r.finished);
  const item = current || data.courses[0];
  const n = current?.number || 1;
  const title = current?.title || "两个名字，一份列表";
  const intro =
    current?.state === "pending"
      ? "待复核"
      : current?.paused
        ? "已暂停"
        : "当前课程";
  return `<div class="welcome"><h1>学一点，<span>练一步<svg aria-hidden="true" viewBox="0 0 120 12"><path d="M3 10Q49 -2 117 6" stroke="#ffbc37" stroke-width="5" fill="none" stroke-linecap="round"/></svg></span>。</h1></div>
 <section class="hero">
 <div class="hero-copy">
 <span class="kicker">${icon("book")}${intro}</span>
 <h2>${escape(item.name)}</h2>
 <div class="meta">${icon("clock")}${escape(item.duration.split(" · ").pop())}<i></i>${icon("layers")}${item.total} 道练习</div>
 <div class="track" aria-hidden="true">${Array.from({ length: item.total }, (_, i) => `<i class="${i < n ? "active" : ""}"></i>`).join("")}</div>
 <p class="step">${current?.state === "planning" ? "待备课" : `第 ${n} 题`}<span>·</span>${escape(title)}</p>
 <button class="primary continue" data-do="continue">继续学习 ${icon("arrow")}</button>
 </div></section>
 <div class="entries">
 ${entry("library", "notes", "导入一段资料", "粘贴文本或上传 TXT、Markdown")}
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
 <p>将以下代码粘贴到原文。每段支持一个变量、1–6 次整数加减更新和一次打印。不会执行代码。</p>
 <pre>stock = 24
stock -= 7
stock += 2
print(stock)</pre></details>
 <section class="card stack">
 <label>资料名称<input type="text" maxlength="100" placeholder="未命名资料" id="filename"></label>
 <label>原文<textarea id="material" rows="8" maxlength="200000" placeholder="在此粘贴文本或 Markdown，最多 20 万字"></textarea></label>
 <label>或从本机选择 UTF-8 文件<input type="file" id="upload" accept=".txt,.md,.markdown"></label>
 <div>${button("import", "保存并预览", "primary", "file")}</div>
 </section>
 ${sources.length ? `<h2>已导入资料</h2>` + sources.map((s) => `<div class="line saved">${button("source", s.name + " · v" + s.version, "", "file", s.id)}${button("deleteSource", "删除", "danger", "trash", s.id)}</div>`).join("") : ""}</div>`;
}
export function preview(source) {
  const chars = Array.from(source.original);
  return `<div class="narrow"><a class="back" href="#library">${icon("back")}资料库</a>
 <h1>${escape(source.name)} · v${source.version}</h1>
 <p>共 ${source.spans.length} 段。字符从 0 起计，区间不含终点。</p>
 <div class="actions">${["first", "last"].map((key, i) => `<label>${i ? "至" : "从"}第 <input type="number" id="${key}" min="1" max="${source.spans.length}" value="${source[key]}"> 段</label>`).join("")}
 ${button("range", "保存范围", "outline")}${button("setup", "用选段上课", "primary", "book")}${button("deleteSource", "删除", "danger", "trash", source.id)}</div>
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
     return `<section class="snippet ${s.number >= source.first && s.number <= source.last ? "selected" : ""}" id="P${s.number}"><small>第 ${s.number} 段 · [${s.start}, ${s.end}) ${s.kind === "unclosed" ? "· 代码围栏未闭合" : ""}</small><${tag}>${escape(chunk)}</${tag}></section>`;
   })
   .join("")}</div>`;
}
