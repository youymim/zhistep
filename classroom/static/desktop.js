// Only the Windows host maps this reserved origin to packaged, local assets.
const host = location.origin === "https://zhistep.example" && window.chrome?.webview;
const pending = new Map();
export const desktop = Boolean(host);

export function desktopRequest(path, cmd) {
  return new Promise((resolve, reject) => {
    const id = crypto.randomUUID();
    const timer = setTimeout(() => {
      pending.delete(id);
      reject(new Error("本地课堂响应超时"));
    }, cmd?.consent ? 300000 : 120000);
    pending.set(id, ({ data, status }) => {
      clearTimeout(timer);
      if (status === 200) resolve(data);
      else {
        const error = new Error(data.error);
        error.permanent = status < 500;
        reject(error);
      }
    });
    host.postMessage({ id, path, cmd });
  });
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
