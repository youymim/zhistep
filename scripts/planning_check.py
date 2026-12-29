"""Exercise the local calendar from Chromium with synthetic goals and disposable data."""
import os
from pathlib import Path
import shutil
import socket
import tempfile

from playwright.sync_api import expect, sync_playwright

from browser_check import serve, press, fit


def check(page):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(5000)
    page.on("dialog", lambda d: d.accept())
    press(page, "学习计划")
    press(page, "课程重点")
    point = page.locator('[data-point="append"]')
    point.locator("summary").click()
    point.locator('[data-do="testPoint"]').click()
    expect(page.locator('[data-do="hint"]')).to_have_count(0)
    page.locator("#draft").fill("[1, 2]")
    press(page,"提交回答")
    expect(page.locator(".feedback")).to_contain_text("部分正确")
    page.goto(page.url.split("#")[0]+"#planner/recap")
    page.locator("#error0 summary").click()
    expect(page.locator("#error0 strong").last).to_have_text("理由未说明")
    page.locator("#reason0").select_option("读题疏忽")
    press(page,"保存原因")
    expect(page.locator("#error0 strong").last).to_contain_text("自记")
    press(page,"本周跳过")
    expect(page.locator(".schedule")).to_contain_text("本周回顾已跳过")
    fit(page)
    page.locator(".back").click()
    page.locator('[data-do="examples"]').click()
    page.locator('[data-do="remove"]').click()
    page.locator('dialog [data-do="close"]').click()
    print("PASS diagnosis, original answer, reason and weekly skip")
    press(page, "调整时间")
    page.locator("#available").fill("今天只有 10 分钟")
    press(page, "更新今天")
    expect(page.locator(".daily")).to_contain_text("还可用 10 分钟")
    fit(page)
    if os.getenv("ZHISTEP_LAYOUT"):
        page.screenshot(path="build/home.png")
    press(page, "学习计划")
    expect(page.locator(".week button")).to_have_count(7)
    fit(page)
    if os.getenv("ZHISTEP_LAYOUT"):
        page.screenshot(path="build/calendar.png")
        page.set_viewport_size({"width":320,"height":950})
        page.screenshot(path="build/narrow.png",full_page=True)
    press(page,"时间与目标")
    fit(page)
    page.locator('[name="goal"]').fill("数据分析")
    page.locator('[name="jobs"]').fill("整理 Python 数据。\n\n核对报表")
    for i in range(7):
        page.locator(f'[name="m{i}"]').fill("0")
    press(page,"保存并重排")
    expect(page.locator(".schedule").first).to_contain_text("共 0 分钟")
    expect(page.locator(".slot")).to_have_count(0)
    press(page,"课程重点")
    page.locator('[data-point="append"] summary').click()
    press(page,"调整重点")
    page.locator('[name="override"]').select_option("C")
    page.locator('[name="locked"]').check()
    press(page,"保存重点")
    expect(page.locator('[data-point="append"] summary')).to_contain_text("已锁定")
    page.reload()
    expect(page.locator('[data-point="append"] .priority')).to_have_text("C")
    fit(page)
    press(page,"添加知识点")
    for name, text in [("course","数据库"),("title","核对索引边界"),("stop","对比两次查询")]:
        page.locator(f'[name="{name}"]').fill(text)
    page.locator('[name="kind"]').select_option("复测")
    press(page,"加入计划")
    expect(page.locator(".topic summary").last).to_contain_text("核对索引边界")
    page.locator(".back").click()
    expect(page.locator(".daily")).to_contain_text("时间已用完")
    press(page,"调整时间")
    press(page,"10 分钟")
    press(page,"更新今天")
    expect(page.locator(".daily")).to_contain_text("核对索引边界")
    press(page,"继续学习")
    expect(page.locator(".schedule")).to_contain_text("对比两次查询")
    press(page,"记为完成")
    expect(page.locator(".week")).to_be_visible()
    press(page,"修正用时")
    page.locator("#actual").fill("3")
    press(page,"确认修正")
    expect(page.locator(".schedule").last).to_contain_text("有效学习 3 分钟")
    press(page,"课程重点")
    expect(page.locator(".topic summary").last).to_contain_text("本轮完成")
    page.locator(".back").click()
    page.locator('[data-do="library"]').click()
    page.locator("#material").fill("# 缓存\n命中时先读已有结果。")
    press(page,"保存并预览")
    press(page,"加入学习计划")
    press(page,"加入计划")
    expect(page.locator(".topic summary").last).to_contain_text("解释缓存的用途")
    page.locator(".topic summary").last.click()
    page.locator(".topic").last.locator('[data-do="learnPoint"]').click()
    expect(page.locator(".quoted")).to_contain_text("命中时先读已有结果")
    fit(page)
    # Give the UI one second to the limit, without waiting through a whole day.
    page.locator('.back[href="#planner"]').click()
    expect(page.locator(".week")).to_be_visible()
    page.locator('.back[href="#home"]').click()
    page.locator('[data-do="examples"]').click()
    def near_limit(route):
        response = route.fetch()
        data = response.json()
        data["remaining"] = 1
        route.fulfill(response=response, json=data)

    page.route("**/api/run/*", near_limit)
    page.locator('[data-value="cpp"]').click()
    page.locator("#draft").fill("到时仍应保留")
    expect(page.get_by_text("今日时间已用完",exact=True)).to_be_visible()
    press(page,"今天到这里")
    page.unroute("**/api/run/*")
    press(page,"继续学习")
    expect(page.locator("#draft")).to_have_value("到时仍应保留")
    print("PASS simulated one-second limit, automatic draft save, stop and resume")
    assert not errors, errors
    print("PASS planning UI: budget, goals, C lock, review, time correction, reading and responsive layout")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        with serve(Path(tmp)/"planner.db",port) as base:
            browser = p.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH") or shutil.which("chromium"))
            try:
                page = browser.new_page()
                page.goto(base)
                check(page)
            finally:
                browser.close()
