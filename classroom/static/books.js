import { nativeBookPicker, pickNativeBooks } from "./desktop.js";
import { $, button, escape, libraryItems } from "./ui.js";

export function bookPanel() {
  return `<section class="card stack" id="bookPanel">
    <label id="dropBook">选择或拖入整本教材
      <input id="bookFile" type="file" accept=".txt,.md,.markdown,.docx,.pdf" multiple>
      <small>UTF-8 文本与 Markdown（8 MiB）、DOCX（32 MiB）、文字 PDF（1 GiB）。图片需补贴文字。</small>
    </label>
    <details><summary>只导入部分 PDF 页</summary>
      <div class="actions">
        <label>文件起始页 <input id="bookFirst" type="number" min="1" max="100000" placeholder="1"></label>
        <label>文件结束页 <input id="bookLast" type="number" min="1" max="100000" placeholder="末页"></label>
      </div><small>先填文件页序，再选 PDF。印刷页码可在按页校订中标记。</small>
    </details>
    <small>文件在本机暂存，读取完成或取消后清除缓存。已保存部分可先上课，导入中关窗后会从已保存处继续。</small>
    <div id="bookTransfer" role="status"></div>
    <div id="bookJobs" aria-live="polite"></div>
    <details id="collection" hidden>
      <summary>用多份资料上同一门课</summary>
      <p>按下列顺序合并 2–8 份已保存的资料。合集另存一份本机副本，删除原资料后仍保留，需单独删除。</p>
      <div id="collectionItems"></div>
      <label>课程名称<input id="collectionTitle" maxlength="100" placeholder="课程合集"></label>
      <button type="button" class="outline" data-book="combine">保存合集并预览</button>
    </details>
  </section>`;
}

const names = { pending:"本机读取中", paused:"已暂停", failed:"未完成", done:"读取完成", cancelled:"已取消" };
function operation(action, title, key) {
  return `<button type="button" data-book="${action}" data-id="${escape(key)}">${title}</button>`;
}

function report(job, preview = false) {
  const {id, state, cursor, total, count, skipped, ready, warnings} = job;
  if (job.kind === "collection") {
    return `<details class="saved"><summary>合集来源</summary>${warnings.map(w => `<small>${escape(w)}</small>`).join("")}</details>`;
  }
  const pdf = job.kind === ".pdf";
  const progress = pdf ? (total ? `文件页序 ${cursor} / ${total}` : "正在识别页数") :
    `${Math.floor(cursor / total * 100)}%`;
  return `<div class="saved" data-entry="${escape(id)}">
    <strong>${escape(job.name)}</strong>
    <small>${names[state]} · ${progress} · 已保存 ${count} 段${skipped ? " · 已跳过 " + skipped + " 页" : ""}</small>
    ${state === "pending" && total ? `<progress value="${cursor}" max="${total}" aria-label="本机导入进度"></progress>` : ""}
    ${job.error ? `<p>${escape(job.error)}</p>` : ""}
    ${warnings.length ? `<details><summary>查看需核对的内容</summary>${warnings.map(w => `<small>${escape(w)}</small>`).join("")}
      <small>请按页校订 PDF，或在资料库另行粘贴补充文字。</small></details>` : ""}
    <div class="actions">
      ${ready && !preview ? button("bookStudy","开始上课","primary","arrow",id) : ""}
      ${count && !preview ? button("source","查看原文","outline","file",id) : ""}
      ${state === "pending" ? operation("pause","暂停导入",id) : ""}
      ${["paused","failed"].includes(state) ? operation("resume",state === "paused" ? "继续导入" : "重试导入",id) : ""}
      ${state === "cancelled" || (state === "done" && count) ? "" :
        operation("cancel",state === "done" ? "移除记录" : "取消导入",id)}
    </div>
  </div>`;
}

function encode(bytes) {
  if (bytes.toBase64) return bytes.toBase64();
  let binary = "";
  for (let i = 0; i < bytes.length; i += 32768)
    binary += String.fromCharCode(...bytes.subarray(i, i + 32768));
  return btoa(binary);
}

export function installBooks(api, navigate, alertUser) {
  const running = new Set(), recent = new Set();
  let uploading = false, stop = false;
  const send = (op, fields) => api("books", {op, ...fields});

  function collection(jobs) {
    const hidden = new Set(jobs.filter(j => j.state !== "done" || j.kind === "collection").map(j => j.id));
    const items = [...document.querySelectorAll('#libraryItems [data-do="source"]')].filter(b => !hidden.has(b.dataset.value));
    $("#collection").hidden = items.length < 2;
    const container = $("#collectionItems");
    const selected = new Set([...container.querySelectorAll(":checked")].map(item => item.value));
    container.innerHTML = items.map(item =>
      `<label class="check"><input type="checkbox" value="${escape(item.dataset.value)}" ${selected.has(item.dataset.value) ? "checked" : ""}>
        ${escape(item.textContent)}</label>`).join("");
  }

  async function refresh() {
    const {jobs} = await send("list");
    const panel = $("#bookJobs"), info = $("#bookInfo");
    if (panel) {
      collection(jobs);
      const expanded = [...panel.querySelectorAll("details[open]")].map(el => el.closest("[data-entry]").dataset.entry);
      panel.innerHTML = jobs.filter(j => recent.has(j.id) || j.state !== "done" || !j.count).map(j => report(j)).join("");
      for (const el of panel.querySelectorAll("[data-entry]")) {
        if (expanded.includes(el.dataset.entry) && el.querySelector("details")) el.querySelector("details").open = true;
      }
    }
    if (info) {
      const job = jobs.find(j => j.id === info.dataset.id);
      info.innerHTML = job && (job.state !== "done" || job.warnings.length || job.error) ? report(job, true) : "";
    }
    for (const job of jobs) {
      if (job.state !== "pending" || running.has(job.id)) continue;
      running.add(job.id);
      send("batch", {target:job.id, cursor:job.cursor}).then(async result => {
        if (result.state === "done" && $("#libraryItems")) {
          const data = await api("home");
          if ($("#libraryItems")) $("#libraryItems").innerHTML = libraryItems(data.sources);
        }
        running.delete(job.id);
        await refresh();
      }).catch(error => {
        running.delete(job.id);
        alertUser(error.message, refresh);
      });
    }
  }

  async function upload(files) {
    if (uploading || (files && !files.length)) return;
    const first = $("#bookFirst"), last = $("#bookLast");
    if (!first.reportValidity() || !last.reportValidity()) return;
    const range = {first:first.valueAsNumber || 1, last:last.valueAsNumber || 0};
    if (range.last && range.last < range.first) return alertUser("结束页应不早于起始页。");
    uploading = true;
    stop = false;
    try {
      files ??= await pickNativeBooks();
      for (const file of files) {
        const ext = file.name.split(".").pop().toLowerCase();
        const limit = {md:8, markdown:8, txt:8, docx:32, pdf:1024}[ext];
        if (!limit || !file.size || file.size > limit * 1024 ** 2)
          throw Error("请检查教材格式和大小。超大文件请另存所需章节。");
        let part = {offset:0};
        try {
          while (part.offset < file.size && !stop) {
            if (file.append) {
              part = await file.append(part);
            } else {
              const chunk = file.slice(part.offset, part.offset + 640 * 1024);
              const content = encode(new Uint8Array(await chunk.arrayBuffer()));
              part = await send("append", {...part, content});
            }
            const field = $("#bookTransfer");
            if (field) field.innerHTML = `正在本机暂存 ${escape(file.name)} · ${Math.floor(part.offset / file.size * 100)}%
              ${operation("stop","停止读取","")}`;
          }
          if (stop) return;
          const job = await send("seal", {...part, name:file.name, ...(ext === "pdf" ? range : {})});
          part = {};
          recent.add(job.id);
          await refresh();
        } finally {
          if (part.upload) await send("close", {upload:part.upload}).catch(() => {});
        }
      }
    } catch (error) {
      alertUser(error.message || "无法读取教材，请检查文件后重试。");
    } finally {
      files?.forEach(file => file.close?.());
      uploading = false;
      if ($("#bookFile")) $("#bookFile").value = "";
      if ($("#bookTransfer")) $("#bookTransfer").replaceChildren();
    }
  }
  document.addEventListener("change", e => {
    if (e.target.id === "bookFile") upload([...e.target.files]);
  });
  document.addEventListener("dragover", e => {
    if ($("#bookPanel") && e.dataTransfer.types.includes("Files")) e.preventDefault();
  });
  document.addEventListener("drop", e => {
    if (!$("#bookPanel") || !e.dataTransfer.files.length) return;
    e.preventDefault();
    upload([...e.dataTransfer.files]);
  });
  document.addEventListener("click", async e => {
    if (nativeBookPicker && e.target.id === "bookFile") {
      e.preventDefault();
      await upload(null);
      return;
    }
    const control = e.target.closest("[data-book]");
    if (!control) return;
    if (control.dataset.book === "stop") { stop = true; return; }
    control.disabled = true;
    try {
      if (control.dataset.book === "combine") {
        const members = [...document.querySelectorAll("#collectionItems :checked")].map(item => item.value);
        const result = await send("combine", {members, name:$("#collectionTitle").value});
        return navigate("source/" + result.id);
      }
      await send(control.dataset.book, {target:control.dataset.id});
      await refresh();
    } catch (error) { alertUser(error.message); }
    finally { control.disabled = false; }
  });
  new MutationObserver(() => {
    if ($("#bookPanel") || $("#bookInfo")) refresh().catch(err => alertUser(err.message));
  }).observe($("#app"), {childList:true});
  // Recovery is local only. A pending import never starts a lesson or a network request.
  refresh().catch(() => {});
}
