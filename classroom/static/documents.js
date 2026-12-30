import { batchName } from "./file-batches.js";
import { $, button, escape, modal } from "./ui.js";

export function pageLabel(s) {
  const part = s.document ? " · 资料 " + escape(s.document) + " · 原段 P" + escape(s.documentSpan) : "";
  const code = s.kind === "codePart" ? " · 长代码片段（请结合相邻段阅读）" : "";
  if (!s.page) return part + code;
  return part + code + " · 文件第 " + escape(s.page) + " 页" + (s.printed ? " · 印刷页 " + escape(s.printed) : "") +
    (s.heading ? " · " + escape(s.heading) : "") + (s.edited ? " · 已校订" : "");
}

let pdf;

export async function pdfPreview(file, api, input) {
  if (!file.size || file.size > 512 * 1024 ** 2) throw Error("请选择非空且不超过 512 MiB 的文字 PDF。更大的书可先另存所需章节。");
  let upload, offset = 0;
  const release = () => {
    window.removeEventListener("pagehide", release);
    if (upload) api("pdf", {op:"close", upload}, true).catch(() => {});
    if (pdf?.upload === upload) pdf = null;
  };
  try {
    while (offset < file.size) {
      if (!input.isConnected) return release();
      const bytes = new Uint8Array(await file.slice(offset, offset + 2 * 1024 ** 2).arrayBuffer());
      let content;
      if (bytes.toBase64) content = bytes.toBase64();
      else {
        let binary = "";
        for (let i = 0; i < bytes.length; i += 32768)
          binary += String.fromCharCode(...bytes.subarray(i, i + 32768));
        content = btoa(binary);
      }
      ({upload, offset} = await api("pdf", {op:"append", upload, offset, content}));
      if (input.isConnected) $("#fileProgress").textContent = "正在本机读取 · " + Math.floor(offset / file.size * 100) + "%";
    }
    if (!input.isConnected) return release();
    $("#fileProgress").textContent = "正在提取前 20 页…";
    const data = await api("pdf", {op:"read", upload});
    if (!input.isConnected) return release();
    pdf = {api, upload, name:file.name};
    showPdf(data, 20);
    $("dialog").addEventListener("close", release, {once:true});
    window.addEventListener("pagehide", release, {once:true});
  } catch (err) {
    release();
    throw err;
  }
}

export async function switchPDF(action, saved = "") {
  const {api, upload, first, last, count} = pdf;
  const panel = $("#pdfFirst");
  const custom = action === "rangePDF";
  if (custom && (!panel.reportValidity() || !$("#pdfCount").reportValidity())) return;
  if (!saved && pdf.edited && !confirm("换页将放弃本批尚未保存的校订，继续吗？")) return;
  const start = custom ? panel.valueAsNumber : action === "prevPDF" ? Math.max(1, first - count) : last + 1;
  const size = custom ? $("#pdfCount").valueAsNumber : count;
  const status = $("#pdfStatus");
  status.textContent = saved + "正在本机提取文字…";
  try {
    const preview = await api("pdf", {op:"read", upload, first:start, count:size});
    if (!panel.isConnected || !$("dialog").open) return;
    showPdf(preview, size, saved);
  } catch (err) {
    status.textContent = saved;
    throw err;
  }
}

function showPdf({pages, total}, count, saved = "") {
  const first = pages[0].number, last = pages.at(-1).number;
  Object.assign(pdf, {first, last, count, edited:false});
  const sample = [first, Math.floor((first + last) / 2), last];
  const name = batchName(pdf.name, first === 1 && last === total ? "" : " · 第 " + first + "–" + last + " 页");
  modal("校对 PDF 文字", `<p>共 ${total} 页，正在预览第 ${first}–${last} 页。每批最多 100 页、18 万字。</p>
    <div class="actions">
      <label>从第 <input id="pdfFirst" type="number" min="1" max="${total}" value="${first}" required> 页</label>
      <label>读取 <input id="pdfCount" type="number" min="1" max="100" value="${count}" required> 页</label>
      ${button("rangePDF","按页读取","outline")}
      ${first > 1 ? button("prevPDF","上一批") : ""}
      ${last < total ? button("nextPDF","下一批") : ""}
    </div>
    <small id="pdfStatus" role="status"></small>
    <p>已展开首、中、尾页。核对缺图、错列、乱码和代码缩进。无 OCR，可粘贴替换。只保存勾选页的文字和标注。</p>
    <label>资料名称<input id="pdfName" maxlength="100" value="${escape(name)}"></label>
    ${pages.map(p => `<details class="saved pdfPage" data-number="${p.number}" ${sample.includes(p.number) ? "open" : ""}>
      <summary>文件第 ${p.number} 页 · ${p.text.length} 字<small>${p.warnings.length ? "待处理 · " + escape(p.warnings.join("；")) : "请核对"}</small></summary>
      <label class="check"><input type="checkbox" ${p.text.trim() ? "checked" : ""}> 保存这一页</label>
      <label>印刷页码<input class="printed" maxlength="30" placeholder="例如 iv 或 12"></label>
      <label>标题<input class="heading" maxlength="80" value="${escape(p.heading)}"></label>
      <label>正文<textarea rows="8" maxlength="180000"></textarea></label></details>`).join("")}
    <div class="actions">${button("savePDF","确认所选页并保存","primary")}
      ${last < total ? button("saveMorePDF","保存并读下一批","outline") : ""}
      ${button("close","取消")}</div>`);
  $("#pdfStatus").textContent = saved;
  document.querySelectorAll(".pdfPage textarea").forEach((area,i) => {
    area.defaultValue = pages[i].text;
    area.addEventListener("input", () => {
      area.closest("details").querySelector('[type="checkbox"]').checked = !!area.value.trim();
    });
  });
  document.querySelectorAll(".pdfPage input, .pdfPage textarea, #pdfName").forEach(field => {
    field.addEventListener("input", () => { pdf.edited = true; });
  });
}

export function selectedPages() {
  return [...document.querySelectorAll(".pdfPage")].filter(el => el.querySelector('[type="checkbox"]').checked)
    .map(el => {
      const area = el.querySelector("textarea");
      return {number:Number(el.dataset.number), printed:el.querySelector(".printed").value,
        heading:el.querySelector(".heading").value, text:area.value, edited:area.defaultValue !== area.value};
    });
}

export function hitsList(hits) {
  if (!hits) return "";
  if (!hits.length) return "这份资料的已保存段落中未命中。";
  return `<p>上次检索命中 ${hits.length} 段，先列所选范围和邻近段落。${hits.length > 30 ? "仅列前 30 段。" : ""}</p>` +
    hits.slice(0,30).map(n => button("locate","P"+n,"outline","",n)).join(" ");
}

export function findForm(source) {
  return `<div id="bookInfo" data-id="${escape(source.id)}"></div>
    <section class="saved"><label>查找出处<input id="query" maxlength="80" placeholder="关键词或段号，例如 P3"></label>
    <div class="actions">${button("find","查找","outline")}<small>仅检索本版本已保存的文字和标题。</small></div>
    <div id="hits" aria-live="polite">${hitsList(source.lastHits)}</div></section>`;
}
