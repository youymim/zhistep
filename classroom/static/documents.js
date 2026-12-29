import { $, button, escape, modal } from "./ui.js";

export function pageLabel(s) {
  if (!s.page) return "";
  return " · 文件第 " + s.page + " 页" + (s.printed ? " · 印刷页 " + escape(s.printed) : "") +
    (s.heading ? " · " + escape(s.heading) : "") + (s.edited ? " · 已校订" : "");
}

export async function pdfPreview(file, api, input) {
  if (file.size > 8 * 1024 ** 2) throw Error("请选取不超过 8 MiB 的 PDF 章节。");
  const bytes = new Uint8Array(await file.arrayBuffer());
  let content = "";
  for (let i=0; i<bytes.length; i+=32768)
    content += String.fromCharCode(...bytes.subarray(i, i+32768));
  const {pages} = await api("pdf", {content:btoa(content)});
  if (!input.isConnected) return;
  const sample = [1, Math.ceil(pages.length/2), pages.length];
  modal("校对 PDF 文字", `<p>共 ${pages.length} 页。已展开首、中、尾页。请对照原文件检查缺图、错列、乱码和代码缩进。未做 OCR。</p>
    <p>可逐页取消勾选或粘贴替换。印刷页码留空表示未知。只保存勾选页的校订文字和标注，原 PDF 留在本机原位置。</p>
    <label>资料名称<input id="pdfName" maxlength="100" value="${escape(file.name.slice(0,100))}"></label>
    ${pages.map(p => `<details class="saved pdfPage" data-number="${p.number}" ${sample.includes(p.number) ? "open" : ""}>
      <summary>文件第 ${p.number} 页 · ${p.text.length} 字<small>${p.warnings.length ? "待处理 · " + escape(p.warnings.join("；")) : "请核对"}</small></summary>
      <label class="check"><input type="checkbox" ${p.text.trim() ? "checked" : ""}> 保存这一页</label>
      <label>印刷页码<input class="printed" maxlength="30" placeholder="例如 iv 或 12"></label>
      <label>标题<input class="heading" maxlength="80" value="${escape(p.heading)}"></label>
      <label>正文<textarea rows="8" maxlength="180000"></textarea></label></details>`).join("")}
    <div class="actions">${button("savePDF","确认所选页并保存","primary")}${button("close","取消")}</div>`);
  document.querySelectorAll(".pdfPage textarea").forEach((area,i) => {
    area.defaultValue = pages[i].text;
    area.addEventListener("input", () => {
      area.closest("details").querySelector('[type="checkbox"]').checked = !!area.value.trim();
    });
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
  return `<section class="saved"><label>查找出处<input id="query" maxlength="80" placeholder="关键词或段号，例如 P3"></label>
    <div class="actions">${button("find","查找","outline")}<small>仅检索本版本已保存的文字和标题。</small></div>
    <div id="hits" aria-live="polite">${hitsList(source.lastHits)}</div></section>`;
}
