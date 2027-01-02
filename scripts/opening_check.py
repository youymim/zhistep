"""Replay the Markdown P15 incident through Chromium, local RPC and the real HTTP adapter.

Only HTTPSConnection and the WebView2 message carrier are simulated. No live credentials,
outside websites, existing classroom files or real clipboard are used.
"""
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from browser_check import fit, press
from desktop_check import ORIGIN, SHIM

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from test_opening import BOOK, UNIT, TEXT, envelope, lesson  # noqa: E402
from classroom import desktop, providers, server  # noqa: E402


def exercise(browser, conn, legacy):
    errors, calls = [], []
    response = conn.getresponse.return_value
    response.status = 200
    secret = "synthetic-connection-only"

    def read(_size):
        method, path, *body = conn.request.call_args.args
        if method == "GET":
            assert path == "/models"
            return json.dumps({"data": [{"id": providers.MODEL}]}).encode()
        assert method == "POST" and path == "/chat/completions"
        payload = json.loads(body[0])
        assert secret not in str(payload)
        system, user = payload["messages"]
        action = system["content"].split("动作 ")[1].split("。")[0]
        data = json.loads(user["content"])
        assert [s["id"] for s in data["sources"]] == ["P15"]
        assert data["sources"][0]["text"] == TEXT and "自写网络小记" not in str(payload)
        assert TEXT not in system["content"]
        calls.append(action)
        if action == "plan":
            return envelope(dict(units=[UNIT]))
        assert action == "lesson" and data["unit"] == UNIT
        return envelope(lesson(["P1"]) if calls.count("lesson") <= 2 else lesson())

    response.read.side_effect = read

    def serve(route):
        assert route.request.url.startswith(ORIGIN + "/")
        path = route.request.url.removeprefix(ORIGIN + "/").removeprefix("static/")
        route.fulfill(path=ROOT / "classroom/static" / path)

    def invoke(data):
        reply = desktop.response(json.dumps(data))
        assert all(f not in str(reply) for f in (secret, "'private'", "'criteria'", "三十个或等价表述"))
        return reply

    def window():
        page = browser.new_page(viewport={"width": 1040, "height": 840})
        page.set_default_timeout(8000)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("dialog", lambda dialog: dialog.accept())
        page.route("**/*", serve)
        page.add_init_script(SHIM)
        page.add_init_script("""
            Object.defineProperty(navigator, "clipboard", {
              value: { writeText: async text => { window.diagnostic = text; } }
            });
        """)
        page.expose_function("rpc", invoke)
        page.goto(ORIGIN + "/index.html")
        return page

    page = window()
    press(page, "接入 DeepSeek")
    page.locator("#apiKey").fill(secret)
    press(page, "测试并接入")
    expect(page.locator("#modelResult")).to_contain_text("模型列表可用")
    page.locator('dialog [data-do="close"]').first.click()
    assert not calls
    page.locator('[data-do="library"]').first.click()
    page.locator("#filename").fill("网络连接.md")
    page.locator("#material").fill(BOOK)
    press(page, "保存并预览")
    if legacy:
        page.locator('#P15 [data-do="onlySpan"]').click()
    else:
        # In a background or occluded window a paint can be delayed. The
        # new selection must accept clicks as soon as its controls are enabled.
        page.locator('#P15 [data-do="onlySpan"]').wait_for()
        page.evaluate("""() => {
          const frame = window.requestAnimationFrame.bind(window), held = [];
          window.requestAnimationFrame = fn => held.push(fn);
          window.paint = () => { window.requestAnimationFrame = frame; held.forEach(fn => frame(fn)); };
          document.querySelector('#P15 [data-do=onlySpan]').click();
        }""")
        try:
            page.wait_for_function("document.querySelector('#first')?.value === '15'", polling=20)
            page.evaluate("document.querySelector('[data-do=autoStudy]').click()")
        finally:
            page.evaluate("window.paint()")
    expect(page.locator("#first")).to_have_value("15")
    if legacy:
        press(page, "开始上课")
    expect(page.locator("dialog")).to_contain_text("15–15")
    press(page, "确认发送并上课")
    expect(page.locator("main")).to_contain_text("第一道题还没生成成功")
    expect(page.locator("main")).to_contain_text("未提供的来源")
    expect(page.locator('main [data-do="teach"], #draft')).to_have_count(0)
    assert calls == ["plan", "lesson", "lesson"]
    fit(page)
    expect(page.locator("#notice")).to_be_hidden()
    page.locator('[data-do="proceed"]').click(trial=True)
    press(page, "复制脱敏诊断")
    page.wait_for_function("Boolean(window.diagnostic)")
    diagnostic = page.evaluate("window.diagnostic")
    assert all(s not in diagnostic for s in (TEXT, "网络连接", secret, "三十个", "保留专用线程"))
    assert [c["phase"] for c in json.loads(diagnostic)["calls"]] == ["persisted", "validate", "validate"]
    uid = server.home()["runs"][0]["id"]
    page.close()

    with closing(server.connect()) as db, db:
        run = server.get_run(db, uid)
        assert run["steps"] == [] and run["units"] == [UNIT]
        if legacy:
            # Reconstruct the exhausted 0.12.0 fields; do not grant a new scope to old data.
            run.pop("scope")
            run.update(limit=3, budget=1, warnAt=80)
            db.execute("UPDATE runs SET data=? WHERE id=?", (server.dump(run), uid))
            db.execute("UPDATE calls SET reserved=1000000 WHERE target=?", (uid,))
            db.execute("DROP TABLE call_details")

    page = window()
    press(page, "继续上课")
    if legacy:
        press(page, "授权上课")
        assert calls == ["plan", "lesson", "lesson"]
        press(page, "确认发送并上课")
    else:
        press(page, "重试这一步")
    expect(page.locator("#draft")).to_be_visible()
    expect(page.locator("#thread")).to_contain_text(lesson()["public"]["exercise"])
    expect(page.locator(".corner")).to_contain_text("本次")
    assert calls == ["plan", "lesson", "lesson", "lesson"]
    with closing(server.connect()) as db:
        assert len(server.get_run(db, uid)["steps"]) == 1
    page.reload()
    expect(page.locator("#draft")).to_be_visible()
    assert len(calls) == 4 and not errors, errors
    page.close()


if __name__ == "__main__":
    with sync_playwright() as p, patch.dict(os.environ, AI_PROVIDER="offline", DEEPSEEK_API_KEY=""):
        browser = p.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH") or shutil.which("chromium"))
        try:
            for legacy in (False, True):
                with (tempfile.TemporaryDirectory() as tmp,
                      patch.object(server, "DB", Path(tmp) / "opening.sqlite3"),
                      patch.object(providers, "HTTPSConnection") as transport):
                    exercise(browser, transport.return_value, legacy)
                    print("PASS P15 first-question recovery and redacted diagnostics", "legacy" if legacy else "new")
        finally:
            browser.close()
