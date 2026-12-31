// Only the Windows host maps this reserved origin to packaged, local assets.
const host = location.origin === "https://zhistep.example" && window.chrome?.webview;
const pending = new Map();
export const desktop = Boolean(host);
export const nativeBookPicker = Boolean(host && window.__zhiNativeBooks === true);

function request(message, timeout = 120000) {
  return new Promise((resolve, reject) => {
    const id = crypto.randomUUID();
    const timer = timeout && setTimeout(() => {
      pending.delete(id);
      reject(new Error("本地课堂响应超时"));
    }, timeout);
    pending.set(id, ({ data, status }) => {
      clearTimeout(timer);
      if (status === 200) resolve(data);
      else {
        const error = new Error(data.error);
        error.permanent = status < 500;
        reject(error);
      }
    });
    try {
      host.postMessage(message(id));
    } catch {
      pending.delete(id);
      clearTimeout(timer);
      reject(new Error("无法连接本地课堂，请重新打开知阶。"));
    }
  });
}

export function desktopRequest(path, cmd) {
  return request(id => ({ id, path, cmd }), cmd?.consent ? 300000 : 120000);
}

// The host holds the open files. Only opaque tickets and upload progress cross the WebView.
export async function pickNativeBooks() {
  if (!nativeBookPicker) return [];
  const selection = await request(id => `book-pick:${id}`, 0); // Allow time to browse.
  return selection.map(({ ticket, name, size }) => ({
    name: decodeURIComponent(name), size,
    append: ({ offset, upload }) => request(id => `book-read:${id}:${ticket}:${offset}:${upload ?? ""}`),
    close: () => host.postMessage(`book-close:${ticket}`),
  }));
}

export function onDesktopClose(flushDraft) {
  if (!host) return;
  host.addEventListener("message", async ({ data }) => {
    if (data === "prepare-close") {
      try {
        await flushDraft();
        host.postMessage("saved");
      } catch {
        host.postMessage("save-failed");
      }
      return;
    }
    const deliver = pending.get(data.id);
    if (deliver) {
      pending.delete(data.id);
      deliver(data);
    }
  });
}
