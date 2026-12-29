import { $, button } from "./ui.js";

// Index byte ranges locally. Keep only one decoded block and an offset per batch.
function cut(text) {
  const limit = 200000;
  let end = 0, paragraph = 0, fence = null, open = 0, spans = 0, plain = false;
  for (const match of text.matchAll(/[^\r\n]*(?:\r\n?|\n|$)/g)) {
    const line = match[0];
    if (match.index + line.length > limit) {
      if (match.index === 0 && /^ {0,3}(`{3,}|~{3,})/.test(line))
        throw Error("单个代码块超过 20 万字。请粘贴其中一段，保留完整的代码围栏。");
      break;
    }
    if (fence) {
      if (fence.test(line)) fence = null;
    } else {
      const marker = /^ {0,3}(`{3,}|~{3,})/.exec(line);
      const heading = /^ {0,3}#{1,6}(?:\s|$)/.test(line);
      if (marker || heading || (!plain && line.trim())) {
        // Reserve space for long paragraphs that the server divides further.
        if (++spans > 1800) return match.index;
      }
      plain = !marker && !heading && !!line.trim();
      if (marker) {
        open = match.index;
        fence = new RegExp("^ {0,3}" + marker[1][0] + "{" + marker[1].length + ",}\\s*$");
      } else if (!line.trim()) paragraph = match.index + line.length;
    }
    end = match.index + line.length;
  }
  if (text.length <= limit) return text.length;
  if (fence) {
    if (!open) throw Error("单个代码块超过 20 万字。请粘贴其中一段，保留完整的代码围栏。");
    return open;
  }
  if (paragraph > limit / 2) return paragraph;
  if (end) return end;
  if (text.slice(limit - 1, limit + 1) === "\r\n") return limit - 1;
  return /[\uD800-\uDBFF]/.test(text[limit - 1]) ? limit - 1 : limit;
}

export async function textBatches(file, input) {
  if (!/\.(txt|md|markdown)$/i.test(file.name)) throw Error("请选择 UTF-8 TXT、Markdown 或文字 PDF。");
  const offsets = [0];
  const decoder = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true });
  const encoder = new TextEncoder();
  let pending = "", read = 0;
  const reader = file.stream().getReader();
  try {
    while (input.isConnected) {
      const { value, done } = await reader.read();
      read += value?.length || 0;
      pending += decoder.decode(value, { stream: !done });
      // Skip the initial UTF-8 signature when indexing fences and byte offsets.
      if (offsets.length === 1 && offsets[0] === 0 && pending.startsWith("\uFEFF")) {
        offsets[0] = 3;
        pending = pending.slice(1);
      }
      if (pending.includes("\x00")) throw Error("发现空字符，请检查文件是否为 UTF-8 文本。");
      while (pending.length > 200000 || (done && pending)) {
        const n = cut(pending);
        offsets.push(offsets.at(-1) + encoder.encode(pending.slice(0, n)).length);
        pending = pending.slice(n);
      }
      if (done) break;
      $("#fileProgress").textContent = "正在本机分批 · " + Math.floor(read / file.size * 100) + "%";
    }
  } catch (err) {
    if (err instanceof TypeError) throw Error("无法读取文件，请检查是否为 UTF-8 编码。");
    throw err;
  } finally {
    await reader.cancel();
  }
  if (offsets.length < 2) throw Error("文件中没有正文。");
  return {file, offsets, index: 0};
}

export function batchName(name, suffix) {
  return Array.from(name).slice(0, 100 - suffix.length).join("") + suffix;
}

export async function showText(batch, index, saved = "") {
  const {file, offsets} = batch;
  const total = offsets.length - 1;
  const field = $("#material");
  if (!Number.isInteger(index) || index < 0 || index >= total) throw Error("请核对批次。");
  const text = new TextDecoder("utf-8", {fatal:true, ignoreBOM:true}).decode(
    await file.slice(offsets[index], offsets[index + 1]).arrayBuffer(),
  );
  if (!field.isConnected) return null;
  batch.index = index;
  batch.text = text;
  batch.name = batchName(file.name, total > 1 ? " · 第 " + (index + 1) + " 批" : "");
  field.value = text;
  $("#filename").value = batch.name;
  const controls = $("#textBatches");
  controls.hidden = total === 1;
  controls.innerHTML = total === 1 ? "" : `
    <strong>第 ${index+1} / ${total} 批</strong> · 本机按段切分，每批最多 20 万字。保存后可继续导入下一批。
    <div class="actions">
      <label>第 <input type="number" min="1" max="${total}" value="${index+1}" id="batchIndex" required> 批</label>
      ${button("switchText","跳转","outline")}
      ${index ? button("prevText","上一批") : ""}
      ${index + 1 < total ? button("nextText","下一批") + button("saveMoreText","保存并读下一批","outline") : ""}
    </div><small role="status"></small>`;
  if (saved) controls.querySelector("small").textContent = saved;
  return text;
}
