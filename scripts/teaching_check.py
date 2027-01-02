"""Offline Chromium acceptance of a continuous, interruptible teacher-led conversation."""
import json
import os
from pathlib import Path
import shutil
import tempfile
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from browser_check import fit, press
from desktop_check import ORIGIN, SHIM
from opening_check import ROOT, exercise as opening
from test_teaching import BOOK, COPY, CORRECT, DRAFT, PRIVATE, SHOP, Teacher, Teaching
from test_continuation import Continuation
from classroom import desktop, providers, server


def exercise(browser):
    classroom = Teacher()
    errors, dialogs = [], []
    page = browser.new_page(viewport={"width": 1080, "height": 850})
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(8000)

    def serve(route):
        assert route.request.url.startswith(ORIGIN + "/")
        path = route.request.url.removeprefix(ORIGIN + "/").removeprefix("static/")
        route.fulfill(path=ROOT / "classroom/static" / path)

    def reply(data):
        result = desktop.response(json.dumps(data))
        assert PRIVATE not in str(result) and "synthetic-only" not in str(result)
        return result

    def respond(dialog):
        dialogs.append(dialog.message)
        dialog.dismiss()

    page.route("**/*", serve)
    page.add_init_script(SHIM)
    page.expose_function("rpc", reply)
    page.on("dialog", respond)
    draft, thread = page.locator("#draft"), page.locator("#thread")

    def say(message, expected):
        draft.fill(message)
        press(page, "发送")
        expect(thread).to_contain_text(expected)

    with patch.object(providers.DeepSeekProvider, "request", side_effect=classroom.request):
        page.goto(ORIGIN + "/index.html#library")
        page.locator("#material").fill(BOOK)
        press(page, "开始上课")
        expect(page.locator("dialog")).to_contain_text("按实际用量收费")
        assert not classroom.calls
        press(page, "确认发送并上课")
        expect(draft).to_be_visible()
        expect(thread).to_contain_text("b[0] = 9")
        expect(thread.locator("pre code")).to_have_count(1)
        expect(page.locator("#budget, #limit, #warnAt")).to_have_count(0)
        fit(page)
        draft.fill(DRAFT)
        press(page, "课堂笔记与设置")
        press(page, "切换章节")
        expect(page.locator("dialog")).to_contain_text("重新绑定")
        page.locator('dialog [data-do="close"]').click()
        expect(draft).to_have_value(DRAFT)
        press(page, "插话")
        expect(draft).to_have_value("")
        draft.fill("今天只想学十分钟。")
        press(page, "发送")
        expect(page.locator("#notice")).to_contain_text("今天按 10 分钟推荐")
        expect(draft).to_have_value("")
        assert server.home()["today"]["capacity"] == 10 and len(classroom.calls) == 2
        assert server.classroom(server.home()["runs"][0]["id"])["draft"] == DRAFT
        say("换个例子", SHOP)
        say("刚才谁是 b", "拿到同一链接的第二个人")
        say("讲浅点，暂时不出题", "两人一起看同一张纸。")
        page.reload()
        expect(thread).to_contain_text(SHOP)
        press(page, "接着做")
        expect(draft).to_have_value(DRAFT)
        assert [action for action, _ in classroom.calls] == ["plan", "lesson", "turn", "turn", "turn"]
        say(COPY, "核对赋值前后的对象数量")
        say("能帮我一下吗", "复印一份的区别")
        draft.fill(CORRECT)
        draft.press("Control+Enter")
        expect(thread).to_contain_text("再执行 b = []")
        expect(thread).to_contain_text(COPY)
        expect(thread).to_contain_text(CORRECT)
        assert [action for action, _ in classroom.calls][-4:] == ["turn", "grade", "plan", "lesson"]
        draft.fill("[4]")
        press(page, "暂停")
        press(page, "继续上课")
        expect(draft).to_have_value("[4]")
        press(page, "发送")
        expect(thread).to_contain_text("本课小结")
        expect(thread).to_contain_text("下次怎样验证")
        expect(thread).to_contain_text("已独立做到")
        press(page, "查看记录")
        expect(page.locator("dialog")).to_contain_text("老师参考的课堂摘要")
        press(page, "导出课堂片段")
        expect(page.locator(".pack input:checked")).to_have_count(0)
        first = page.locator(".pack").filter(has=page.locator('input[value="练习 1"]'))
        assert COPY in first.locator("textarea").input_value()
        assert DRAFT not in first.locator("textarea").input_value()
        first.locator("input").check()
        first.locator("textarea").fill("个人路径 C:\\Users\\test\\book.txt\nBearer synthetic-test\n自选片段")
        press(page, "预览选中内容")
        preview = page.locator("dialog .summary").inner_text()
        assert "Users" not in preview and "synthetic-test" not in preview
        assert "练习 2" not in preview and "自选片段" in preview and "已遮盖" in preview
        page.locator('dialog [data-do="close"]').click()
        assert not errors and not dialogs, (errors, dialogs)
        uid = server.home()["runs"][0]["id"]
        data = server.classroom(uid)
        assert data["finished"] and len(data["transcript"]) == 2
        assert "订正完成" in data["evidence"][0]["tags"]
        assert "本次独立完成" in data["evidence"][1]["tags"]
        assert all(c["phase"] == "persisted" for c in data["usage"]["calls"])
        fit(page)
        page.close()


def mixed_and_review(browser):
    classroom = Teacher()
    question = "刚才那个例子中哪个名字对应第二个人？"
    original = CORRECT + "。" + question
    reply = "第二个人拿的是标着 b 的链接。"
    respond = classroom.respond

    def dispatch(action, data):
        if action == "turn" and data["student"] == original:
            assert SHOP in str(data["recent"])
            return dict(action="mixed", question=question, reply=reply, source_ids=["P2"])
        if action == "grade" and data["answer"] == original:
            assert set(data) == {"sources", "item", "answer"} and reply not in str(data)
            return dict(verdict="correct", feedback="共用列表判断正确。", focus="",
                        checks=[dict(id="R1", status="met", quote=CORRECT)])
        return respond(action, data)

    def serve(route):
        assert route.request.url.startswith(ORIGIN + "/")
        path = route.request.url.removeprefix(ORIGIN + "/").removeprefix("static/")
        route.fulfill(path=ROOT / "classroom/static" / path)

    with (tempfile.TemporaryDirectory() as tmp,
          patch.object(server, "DB", Path(tmp) / "mixed.sqlite3"),
          patch.object(providers, "configured", return_value=True),
          patch.object(providers, "HTTPSConnection", side_effect=AssertionError("network")),
          patch.object(providers.DeepSeekProvider, "request", side_effect=classroom.request),
          patch.object(classroom, "respond", side_effect=dispatch)):
        page = browser.new_page()
        try:
            page.set_default_timeout(8000)
            page.route("**/*", serve)
            page.add_init_script(SHIM)
            page.expose_function("rpc", lambda data: desktop.response(json.dumps(data)))
            page.goto(ORIGIN + "/index.html#library")
            page.locator("#material").fill(BOOK)
            press(page, "开始上课")
            press(page, "确认发送并上课")
            draft = page.locator("#draft")
            draft.fill("换个例子")
            press(page, "发送")
            expect(page.locator("#thread")).to_contain_text(SHOP)
            draft.fill(original)
            press(page, "发送")
            expect(page.locator("#exercise-0")).to_contain_text(reply)
            expect(page.locator("#exercise-1")).to_contain_text("b = []")
            draft.fill(DRAFT)
            press(page, "插话")
            expect(draft).to_have_value("")
            aside = "换名和修改有什么区别？"
            draft.fill(aside)
            page.locator('#exercise-0 [data-do="challenge"]').click()
            page.locator("#appealReason").fill("我觉得你判错了")
            press(page, "冻结判定并复核")
            expect(page.locator(".composer")).to_contain_text("正在核对第 1 次练习")
            expect(draft).to_have_value("")
            press(page, "更多")
            expect(page.locator('dialog [data-do="passTask"], dialog [data-do="solution"]')).to_have_count(0)
            page.locator('dialog [data-do="close"]').click()
            objection = "我想再核对第一步"
            draft.fill(objection)
            press(page, "暂停")
            press(page, "继续上课")
            expect(draft).to_have_value(objection)
            press(page, "先放着")
            expect(draft).to_have_value(aside)
            press(page, "接着做")
            expect(draft).to_have_value(DRAFT)
            assert objection not in str(classroom.calls) and aside not in str(classroom.calls)
        finally:
            page.close()


def deferred_reviews(browser):
    """The second exercise can be pending while the student is discussing the first."""
    fixture = Teaching()
    page = browser.new_page()
    draft = page.locator("#draft")
    drafts = ["第一题这里是共用", "第二题这里是重新绑定"]
    clock_steps = []

    def rpc(data):
        if (data.get("cmd") or {}).get("action") == "clock":
            clock_steps.append(data["cmd"]["last"])
        return desktop.response(json.dumps(data))

    def serve(route):
        assert route.request.url.startswith(ORIGIN + "/")
        path = route.request.url.removeprefix(ORIGIN + "/").removeprefix("static/")
        route.fulfill(path=ROOT / "classroom/static" / path)

    try:
        fixture.setUp()
        fixture.answer(CORRECT)
        fixture.move("extend")
        fixture.move("advance")
        fixture.answer(COPY)
        page.set_default_timeout(8000)
        page.route("**/*", serve)
        page.add_init_script(SHIM)
        page.expose_function("rpc", rpc)
        page.goto(ORIGIN + "/index.html#run/" + fixture.uid)
        for i in (1, 0):
            if i == 1:
                draft.fill("我觉得你判错了")
                press(page, "发送")
            else:
                page.locator('#exercise-0 [data-do="challenge"]').click()
                page.locator("#appealReason").fill("我觉得你判错了")
                press(page, "冻结判定并复核")
            expect(page.locator('[data-do="defer"]')).to_be_visible()
            expect(page.locator(f"#exercise-{i}").get_by_text("我觉得你判错了", exact=True)).to_have_count(1)
            expect(draft).to_have_value("")
            draft.fill(drafts[i])
            press(page, "先放着")
            expect(page.locator(".closing")).to_be_visible()
        before = len(fixture.teacher.calls)
        for i in (0, 1):
            page.locator(f'#exercise-{i} [data-do="resumeReview"]').click()
            expect(draft).to_have_value(drafts[i])
            clock_steps.clear()
            draft.fill(drafts[i] + "，待核对")
            press(page, "暂停")
            press(page, "继续上课")
            expect(draft).to_have_value(drafts[i] + "，待核对")
            assert clock_steps and set(clock_steps) == {i}, (i, clock_steps)
            press(page, "先放着")
            expect(page.locator(".closing")).to_be_visible()
        assert len(fixture.teacher.calls) == before
        assert all(text not in str(fixture.teacher.calls) for text in drafts)
        press(page, "查看记录")
        press(page, "导出课堂片段")
        for i in (1, 2):
            excerpt = page.locator(f'.pack:has(input[value="练习 {i}"]) textarea').input_value()
            assert excerpt.count("我觉得你判错了") == 1
            assert all(text not in excerpt for text in drafts)
    finally:
        page.close()
        fixture.doCleanups()


def appended_book(browser):
    # Real local book batches. The browser must not submit new pages on load or cancellation.
    with patch.object(providers, "configured", return_value=True):
        fixture = Continuation()
        page = browser.new_page()
        try:
            fixture.setUp()
            first = fixture.start()
            fixture.finish(first)
            fixture.append()
            fixture.append()
            page.set_default_timeout(7000)

            def serve(route):
                assert route.request.url.startswith(ORIGIN + "/")
                path = route.request.url.removeprefix(ORIGIN + "/").removeprefix("static/")
                route.fulfill(path=ROOT / "classroom/static" / path)

            page.route("**/*", serve)
            page.add_init_script(SHIM)
            page.expose_function("rpc", lambda data: desktop.response(json.dumps(data)))
            page.goto(ORIGIN + "/index.html#run/" + first)
            press(page, "从第 7 段继续")
            expect(page.locator("dialog")).to_contain_text("原课堂授权保持不变")
            press(page, "取消")
            press(page, "返回首页")
            press(page, "从第 7 段继续")
            expect(page.locator("dialog")).to_contain_text("第 7–18 段")
            assert fixture.requests == [[f"P{i}" for i in range(1, 7)]]
            press(page, "确认发送并上课")
            expect(page.locator("main")).to_contain_text("本课小结")
            assert fixture.requests[1:] == [[f"P{i}" for i in range(j, j+6)] for j in (7, 13)]
            assert server.classroom(first)["scope"]["end"] == 6
        finally:
            page.close()
            fixture.doCleanups()


if __name__ == "__main__":
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH") or shutil.which("chromium"))
        try:
            with (tempfile.TemporaryDirectory() as tmp,
                  patch.object(server, "DB", Path(tmp) / "teaching.sqlite3"),
                  patch.dict(os.environ, AI_PROVIDER="deepseek", DEEPSEEK_MODEL=providers.MODEL,
                             DEEPSEEK_API_KEY="synthetic-only"),
                  patch.object(providers, "HTTPSConnection", side_effect=AssertionError("network"))):
                exercise(browser)
                print("PASS conversation, saved interruption, targeted feedback, next section and restart")
            mixed_and_review(browser)
            print("PASS mixed reply and independent recovery of answer, interruption and previous-review drafts")
            with patch.object(providers, "configured", return_value=True):
                deferred_reviews(browser)
            print("PASS reopen two deferred reviews with separate drafts and no new requests")
            appended_book(browser)
            print("PASS late book batches: closing, home, cancellation and separate authorization")
            with patch.dict(os.environ, AI_PROVIDER="offline", DEEPSEEK_API_KEY=""):
                for legacy in (False, True):
                    with (tempfile.TemporaryDirectory() as tmp,
                          patch.object(server, "DB", Path(tmp) / "opening.sqlite3"),
                          patch.object(providers, "HTTPSConnection") as transport):
                        opening(browser, transport.return_value, legacy)
                        print("PASS P15 opening replay", "legacy" if legacy else "new")
        finally:
            browser.close()
