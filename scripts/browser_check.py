"""Real Chromium acceptance run. Starts and stops a disposable loopback classroom."""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright
from pdf_fixture import check_pdf

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def serve(db, port):
    base = f"http://127.0.0.1:{port}"
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "classroom.server:app",
            "--port",
            str(port),
            "--no-access-log",
            "--log-level",
            "error",
            "--no-proxy-headers",
        ],
        cwd=ROOT,
        env=os.environ | {"ZHISTEP_DB": str(db)},
    )
    try:
        for _ in range(100):
            if process.poll() is not None:
                raise RuntimeError("Classroom exited")
            try:
                with urlopen(base + "/api/home", timeout=1):
                    break
            except OSError:
                time.sleep(0.1)
        else:
            raise TimeoutError(base)
        yield base
    finally:
        process.terminate()
        process.wait(timeout=10)


def fit(page, widths=(320, 390, 768, 1024, 1440)):
    for width in widths:
        page.set_viewport_size({"width": width, "height": 900})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (page.url, width)


def press(page, name):
    page.get_by_role("button", name=name, exact=True).click()


def main():
    errors = []
    with tempfile.TemporaryDirectory() as directory, sync_playwright() as p:
        db = Path(directory) / "test.db"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        chromium = os.getenv("CHROMIUM_PATH") or shutil.which("chromium")
        with serve(db, port) as base:
            browser = p.chromium.launch(executable_path=chromium)
            page = browser.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            network = []
            page.on("response", lambda r: network.append(r))
            page.goto(base, wait_until="networkidle")
            fit(page)
            expect(page.locator(".hero .primary")).to_have_count(1)
            expect(page.locator(".hero .primary")).to_have_text("导入教材")
            press(page, "试一节 Python 课")
            draft = page.locator("#draft")
            expect(draft).to_be_visible()
            fit(page)
            page.wait_for_load_state("networkidle")
            assert all(r.url.startswith(base + "/") for r in network)
            bodies = "".join(r.text() for r in network) + page.content()
            private = json.loads((ROOT / "examples/lesson.output.json").read_text(encoding="utf-8"))[
                "private"
            ]
            for secret in [
                private["solution"],
                *private["hints"],
                private["trap"],
                '"criteria"',
                '"private"',
                '"checks"',
                "打印 [1, 2]",
            ]:
                assert secret not in bodies, secret
            assert page.evaluate("localStorage.length+sessionStorage.length") == 0
            assert page.evaluate("indexedDB.databases()") == []
            assert page.evaluate("caches.keys()") == []
            assert not page.context.cookies()
            print("PASS pre-answer isolation (network, DOM, browser storage)")
            draft.fill("任意解释")
            draft.press("Control+Enter")
            expect(page.get_by_role("alert")).to_contain_text("无法判断")
            expect(draft).to_have_value("任意解释")
            press(page, "关闭")
            press(page, "提示 1/2")
            expect(page.get_by_text(private["hints"][0])).to_be_visible()
            expect(draft).to_have_value("任意解释")
            page.reload()
            expect(draft).to_have_value("任意解释")
            draft.fill("[1,2]")
            page.route(
                "**/api/action",
                lambda route: (
                    route.abort()
                    if route.request.post_data_json["action"] == "submit"
                    else route.continue_()
                ),
            )
            press(page, "提交回答")
            expect(page.get_by_role("alert")).to_contain_text("重试")
            expect(draft).to_have_value("[1,2]")
            page.unroute("**/api/action")
            press(page, "重试")
            expect(page.get_by_text("部分正确", exact=True)).to_be_visible()
            browser.close()

        with serve(db, port) as base:
            browser = p.chromium.launch(executable_path=chromium)
            page = browser.new_page(viewport={"width": 390, "height": 844})
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("dialog", lambda d: d.accept())
            page.goto(base)
            press(page, "继续上课")
            expect(page.get_by_text("部分正确", exact=True)).to_be_visible()
            expect(page.get_by_text("[1,2]", exact=True)).to_be_visible()
            print("PASS retry, draft, refresh, browser + process restart")
            press(page, "补充作答")
            expect(page.locator("#draft")).to_have_value("[1,2]，")
            page.locator("#draft").fill("[1,2]，a和b指向同一个列表，append原地修改了它")
            press(page, "提交回答")
            expect(page.get_by_text("订正完成", exact=False)).to_be_visible()
            press(page, "下一题")
            press(page, "看答案")
            expect(page.get_by_text("教师例解", exact=True)).to_be_visible()
            expect(page.locator("#draft")).to_have_count(0)
            press(page, "下一题")
            press(page, "跳过")
            press(page, "查看小结")
            expect(page.get_by_text("本课小结")).to_be_visible()
            fit(page)
            press(page, "预览脱敏记录")
            expect(page.locator("pre.summary")).not_to_contain_text("[1,2]")
            with page.expect_download() as download:
                press(page, "下载到本机")
            assert len(json.loads(download.value.path().read_text(encoding="utf-8"))["记录"]) == 3
            press(page, "返回首页")
            page.locator('[data-do="examples"]').click()
            page.locator('[data-value="cpp"]').click()
            press(page, "模拟作答")
            press(page, "有争议的解释")
            press(page, "有异议")
            page.locator("#objection").fill("你批改结果有问题")
            press(page, "保存异议说明")
            expect(page.get_by_text("异议说明", exact=True)).to_be_visible()
            press(page, "暂停")
            press(page, "继续上课")
            expect(page.locator("#objection")).to_be_visible()
            page.reload(wait_until="networkidle")
            expect(page.get_by_text("异议已冻结 · 待澄清")).to_be_visible()
            expect(page.get_by_text("8，cout是直接计算tickets值然后输出", exact=True)).to_be_visible()
            fit(page)
            press(page, "本地人工复核")
            press(page, "核实撤销")
            expect(page.get_by_text("已撤销", exact=False)).to_be_visible()
            print("PASS correction, reveal, skip, summary, C++ pending, resume, void")
            press(page, "暂停")
            press(page, "使用帮助")
            press(page, "备份本机数据")
            expect(page.locator("#notice")).to_contain_text("已校验并保存")
            press(page, "使用帮助")
            press(page, "从本机备份恢复")
            page.locator('[data-do="previewBackup"]').first.click()
            expect(page.locator("dialog")).to_contain_text("包含 2 份课堂记录")
            press(page, "取消")
            press(page, "使用帮助")
            press(page, "从本机备份恢复")
            page.locator('[data-do="previewBackup"]').first.click()
            press(page, "确认恢复并保留现状备份")
            expect(page.locator("#notice")).to_contain_text("学习记录已恢复")
            press(page, "使用帮助")
            press(page, "从本机备份恢复")
            expect(page.locator('[data-do="previewBackup"]')).to_have_count(2)
            page.locator('dialog [data-do="close"]').click()
            print("PASS local backup, preview, decline, restore and safety copy")
            page.locator('[data-do="library"]').click()
            check_pdf(page, expect)
            fit(page)
            press(page,"删除")
            expect(page.locator("#material")).to_be_visible()
            for ext in ("md", "txt", "paste"):
                content = (
                    "# 测试🌱\r\n正文\r\n\r\n```txt\r\n<script>alert(1)</script>\r\n\r\n"
                    + "x" * 180
                    + "\r\n```"
                )
                if ext == "paste":
                    page.locator("#material").fill(content)
                else:
                    page.locator("#upload").set_input_files(
                        {"name": "sample." + ext, "mimeType": "text/plain", "buffer": content.encode()}
                    )
                    expect(page.locator("#filename")).to_have_value("sample." + ext)
                press(page, "保存并预览")
                expect(page.locator(".snippet")).to_have_count(3)
                expect(page.locator("pre")).to_contain_text("<script>")
                assert not page.locator("main script").count()
                fit(page)
                page.get_by_text("自选范围与离线练习", exact=True).click()
                page.locator("#first").fill("2")
                press(page, "保存范围")
                expect(page.locator(".selected")).to_have_count(2)
                page.reload()
                expect(page.locator("#first")).to_have_value("2")
                press(page, "删除")
                expect(page.locator("#material")).to_be_visible()
                expect(page.locator('[data-do="source"]')).to_have_count(0)
            page.get_by_text("试试离线规则练习", exact=True).click()
            press(page,"填入整数更新示例")
            press(page,"填入印章兑换示例")
            press(page,"保存并预览")
            page.get_by_text("自选范围与离线练习", exact=True).click()
            press(page,"用选段上课")
            press(page,"离线备课")
            press(page,"生成小节计划")
            page.locator(".unit input").first.fill("稍后补学库存更新")
            page.locator('[data-do="diagnoseUnit"]').last.click()
            expect(page.locator(".question").first).to_contain_text("20 枚印章")
            expect(page.locator(".code")).to_have_count(0)
            expect(page.locator('[data-do="hint"]')).to_have_count(0)
            press(page,"转入讲解 · 计受助")
            expect(page.locator(".assist").last).to_contain_text("书签")
            page.locator("#draft").fill("3张")
            press(page,"提交回答")
            press(page,"补充作答")
            page.locator("#draft").fill("2张")
            press(page,"提交回答")
            press(page,"查看小结")
            expect(page.locator("main")).to_contain_text("尚未验证独立完成")
            expect(page.locator("main")).to_contain_text("模拟订正")
            fit(page)
            press(page,"查看学习计划")
            press(page,"课程重点")
            earlier = page.locator(".topic").filter(has_text="稍后补学库存更新")
            earlier.locator("summary").click()
            expect(earlier).to_contain_text("尚未验证")
            earlier.locator('[data-do="learnPoint"]').click()
            press(page,"从这里开始")
            expect(page.locator("code")).to_contain_text("stock")
            press(page,"暂停")
            page.locator('[data-do="library"]').click()
            page.locator('[data-do="deleteSource"]').click()
            expect(page.locator('[data-do="source"]')).to_have_count(0)
            print("PASS middle start, non-code diagnosis, help, correction, evidence and next step")
            page.on("response", lambda r: network.append(r))
            # Material lesson from an actual selection, with no paid transport.
            network = []
            page.locator("#material").fill("# 草稿🌱\n\nstock = 21\nstock -= 5\nprint(stock)")
            press(page, "保存并预览")
            page.get_by_text("自选范围与离线练习", exact=True).click()
            page.locator("#first").fill("2")
            press(page, "用选段上课")
            press(page, "离线备课")
            start = time.monotonic()
            press(page, "生成小节计划")
            expect(page.locator(".unit")).to_have_count(1)
            fit(page)
            press(page, "从这里开始")
            expect(page.locator("#draft")).to_be_visible()
            print(f"PASS offline plan + lesson in {time.monotonic() - start:.2f}s including UI")
            fit(page)
            page.wait_for_load_state("networkidle")
            bodies = page.content() + "".join(r.text() for r in network)
            for secret in ("最终值为 16", "先把第一处复合", '"private"', '"criteria"', '"solution"'):
                assert secret not in bodies, secret
            assert page.evaluate("localStorage.length+sessionStorage.length") == 0
            assert page.evaluate("indexedDB.databases()") == []
            assert page.evaluate("caches.keys()") == []
            page.locator("#draft").fill("输出为16")
            press(page, "暂停")
            press(page, "继续上课")
            expect(page.locator("#draft")).to_have_value("输出为16")
            press(page, "提交回答")
            expect(page.get_by_text("回答正确", exact=True)).to_be_visible()
            press(page, "有异议")
            press(page, "请求复核建议")
            expect(page.get_by_text("复核建议", exact=True)).to_be_visible()
            page.reload()
            expect(page.locator("#objection")).to_be_visible()
            fit(page)
            assert all(r.url.startswith(base + "/") for r in network)
            press(page, "记录")
            press(page, "本题复核包")
            page.get_by_role("checkbox", name="原答", exact=True).check()
            page.get_by_label("编辑原答", exact=True).fill("已遮盖")
            press(page, "预览选中内容")
            assert json.loads(page.locator("pre.summary").inner_text()) == {"原答": "已遮盖"}
            print("PASS offline materials, private data isolation, resume, grade, frozen review and redaction")
            browser.close()
            assert not errors, errors
            print("PASS paste, UTF-8 TXT/MD, safe code preview, range, deletion, viewport sweep")


if __name__ == "__main__":
    main()
