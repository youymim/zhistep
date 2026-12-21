"""Exercise the packaged JS/Python protocol in Chromium, emulating only WebView2 transport."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "build/windows/ZhiStep"
UI = APP / "ui"
ORIGIN = "https://zhistep.example"
SHIM = """
window.chrome ??= {};
const webview = window.chrome.webview = new EventTarget();
webview.postMessage = (data) => {
  if (typeof data === "string") { window.closeReport = data; return; }
  window.rpc(data).then(reply => webview.dispatchEvent(new MessageEvent("message",{data:reply})));
};
"""


def static(route):
    url = urlparse(route.request.url)
    assert url.netloc == "zhistep.example"
    resource = (UI / url.path.lstrip("/")).resolve()
    assert resource.is_relative_to(UI)
    route.fulfill(path=resource)


def test(browser, db, first):
    worker = subprocess.Popen(
        [sys.executable, "-B", "-u", "-m", "classroom.desktop"],
        cwd=APP / "runtime/app", env=os.environ | {"ZHISTEP_DB": str(db)},
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    )
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def invoke(request):
        worker.stdin.write(json.dumps(request, ensure_ascii=False).encode() + b"\n")
        worker.stdin.flush()
        return json.loads(worker.stdout.readline())

    try:
        page.route("**/*", static)
        page.add_init_script(SHIM)
        page.expose_function("rpc", invoke)
        page.goto(ORIGIN + "/index.html")
        page.get_by_role("button", name="继续学习").click()
        draft = page.locator("#draft")
        expect(draft).to_be_visible()
        if first:
            draft.fill("我刚写下的草稿 🌱")
        else:
            expect(draft).to_have_value("我刚写下的草稿 🌱")
            draft.fill("[1,2]")
            page.get_by_role("button", name="提交回答").click()
            expect(page.get_by_text("部分正确", exact=True)).to_be_visible()
        page.evaluate("chrome.webview.dispatchEvent(new MessageEvent('message',{data:'prepare-close'}))")
        page.wait_for_function("window.closeReport === 'saved'", timeout=4500)
        assert not errors, errors
    finally:
        page.close()
        worker.stdin.close()
        assert worker.wait(timeout=5) == 0


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        chrome = os.getenv("CHROMIUM_PATH") or shutil.which("chromium")
        browser = p.chromium.launch(executable_path=chrome)
        try:
            for first in (True, False):
                test(browser, Path(tmp) / "学习记录.sqlite3", first)
            print("PASS packaged UI and worker: first launch, draft flush, restart, grading, EOF shutdown")
        finally:
            browser.close()
