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
from pdf_fixture import check_pdf

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "build/windows/ZhiStep"
UI = APP / "ui"
ORIGIN = "https://zhistep.example"
SHIM = """
window.chrome ??= {};
const webview = window.chrome.webview = new EventTarget();
webview.postMessage = (data) => {
  if (typeof data === "string") { document.body.dataset.closeReport = data; return; }
  window.rpc(data).then(reply => webview.dispatchEvent(new MessageEvent("message",{data:reply})));
};
"""


def static(route):
    url = urlparse(route.request.url)
    assert url.netloc == "zhistep.example"
    resource = (UI / url.path.lstrip("/")).resolve()
    assert resource.is_relative_to(UI)
    route.fulfill(path=resource, content_type="text/javascript" if resource.suffix == ".js" else None)


def test(browser, db, first):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("AI_PROVIDER", "DEEPSEEK_"))}
    worker = subprocess.Popen(
        [str(APP / "runtime/python.exe") if os.name == "nt" else sys.executable,
         "-B", "-u", "-X", "utf8", "-m", "classroom.desktop"],
        cwd=APP / "runtime/app", env=env | {"ZHISTEP_DB": str(db)},
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    )
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def invoke(request):
        worker.stdin.write(json.dumps(request, ensure_ascii=False).encode() + b"\n")
        worker.stdin.flush()
        result = json.loads(worker.stdout.readline())
        if request["path"].startswith("run/") and result["data"].get("state") == "open":
            payload = json.dumps(result, ensure_ascii=False)
            assert all(k not in payload for k in ('"private"', '"criteria"', "最终值为 17", "第一处复合"))
        return result

    try:
        page.route("**/*", static)
        page.add_init_script(SHIM)
        page.expose_function("rpc", invoke)
        page.goto(ORIGIN + "/index.html")
        if first:
            page.get_by_role("button", name="学习计划", exact=True).click()
            expect(page.locator(".week button")).to_have_count(0)
            expect(page.locator(".schedule").first).to_contain_text("建议顺序")
            page.get_by_role("button", name="课程重点", exact=True).click()
            expect(page.locator('[data-point="append"] .priority')).to_have_text("S")
            page.locator(".back").click()
        page.get_by_role("button", name="试一节 Python 课" if first else "继续上课", exact=True).click()
        draft = page.locator("#draft")
        expect(draft).to_be_visible()
        if first:
            draft.fill("我刚写下的草稿 🌱")
        else:
            expect(draft).to_have_value("我刚写下的草稿 🌱")
            draft.fill("[1,2]")
            page.get_by_role("button", name="提交回答").click()
            expect(page.get_by_text("部分正确", exact=True)).to_be_visible()

            def press(label):
                page.get_by_role("button", name=label, exact=True).click()

            press("暂停")
            page.locator('[data-do="library"]').click()
            check_pdf(page, expect)
            page.get_by_text("自选范围与离线练习", exact=True).click()
            press("用选段上课")
            press("离线备课")
            press("生成小节计划")
            press("从这里开始")
            expect(draft).to_be_visible()
            assert "最终值为 17" not in page.content()
            press("出处")
            expect(page.locator("dialog")).to_contain_text("印刷页 iii")
            page.locator('dialog [data-do="close"]').click()
            draft.fill("打印17")
            press("提交回答")
            expect(page.get_by_text("回答正确", exact=True)).to_be_visible()
            press("有异议")
            press("请求复核建议")
            expect(page.get_by_text("复核建议", exact=True)).to_be_visible()
        page.evaluate("chrome.webview.dispatchEvent(new MessageEvent('message',{data:'prepare-close'}))")
        expect(page.locator("body")).to_have_attribute("data-close-report", "saved", timeout=4500)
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
            print("PASS packaged UI and worker: first launch, draft flush, restart, grading, material lesson, review, EOF shutdown")
        finally:
            browser.close()
