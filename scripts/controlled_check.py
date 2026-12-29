"""Run the actual UI, desktop dispatcher and DeepSeek parser with a scripted transport."""
from datetime import date, timedelta
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from time import monotonic
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from browser_check import fit, press
from desktop_check import ORIGIN, SHIM, static

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from classroom import desktop, providers, server  # noqa: E402


FIFO = "队列（queue）按先进先出处理。新来的请求加入队尾，每次处理只取队首一个请求。"
CACHE = "缓存（cache）按写入时间计算有效期。经过的时间小于有效期才命中，否则需要重新读取。"


class TestDate(date):
    day = date.today()

    @classmethod
    def today(cls):
        return cls.day


class Script:
    """Prescribed observations, never used by the application or in real classrooms."""

    def __init__(self):
        self.actions = []

    def request(self, payload=None):
        assert payload and payload["response_format"]["type"] == "json_object"
        assert payload["max_tokens"] == (980 if len(self.actions) >= 4 and
                                         self.actions[:4] == ["plan","lesson","grade","grade"] else 1200)
        system, user = payload["messages"]
        action = system["content"].split("动作 ")[1].split("。")[0]
        data = json.loads(user["content"])
        assert [s["id"] for s in data["sources"]] == ["P2"]
        assert "不可发送" not in user["content"]
        queue = data["sources"][0]["text"].strip() == FIFO
        assert queue or data["sources"][0]["text"].strip() == CACHE
        self.actions.append(action)
        if action == "plan":
            goals = ["找出等待最久的请求"] if queue else ["判断缓存过期", "识别有效期边界"]
            result = dict(units=[dict(goal=g, requires=[], source_ids=["P2"], task="给出判断并说明依据",
                                      priority="A", reason="用具体请求检验处理规则。")
                                 for g in goals])
        elif action == "lesson":
            first = not data["prior_tasks"]
            if queue and data["mode"] == "review":
                assert len(data["prior_tasks"]) == 1 and "青、蓝、橙" in data["prior_tasks"][0]
                assert "蓝色，排在" not in user["content"]
                exercise = "甲乙先后排队，甲办完后丙才加入。此时先接待谁？请说明原因。"
                solution = "乙。乙在丙到达之前就已经排队。"
            elif queue:
                exercise = "青、蓝、橙三个请求依次入队。处理一次后，下一个是谁？请说明理由。"
                solution = "蓝。青先到先被取走，蓝随后排到队首。"
            elif first:
                exercise = "有效期是十分钟，当前缓存是否命中？请说明理由。"
                solution = "此处故意缺少写入时刻，用于验证撤题。"
            else:
                exercise = "有效期十分钟，恰好已经过十分钟。是否命中？请说明理由。"
                solution = "不命中。等于十分钟不满足严格小于的条件。"
            result = dict(public=dict(source_ids=["P2"], explanation="只使用所给规则进行判断。",
                                      exercise=exercise),
                          private=dict(solution=solution, trap="误读规则的适用顺序",
                                       hints=["找出操作前的状态。", "逐字对照条件中的限制词。"],
                                       criteria=[dict(id="R1", requirement="判断", accept="同义判断"),
                                                 dict(id="R2", requirement="理由", accept="等价解释")]))
        elif action == "grade":
            if queue:
                if data["answer"] == "乙，乙比丙先到":
                    result = self.correct("乙", "乙比丙先到")
                elif data["answer"] == "中间那个吧":
                    result = dict(verdict="unclear", feedback="你指的是原顺序中的哪一个请求？", focus="指代",
                                  checks=[dict(id="R1", status="uncertain", quote="中间那个"),
                                          dict(id="R2", status="missing", quote="")])
                else:
                    assert data["answer"] == "蓝色，排在它前面的青已被取走"
                    result = self.correct("蓝色", "排在它前面的青已被取走")
            elif "恰好" not in data["item"]["public"]["exercise"]:
                assert data["answer"] == "缺少写入时间"
                result = dict(verdict="invalid", checks=[], feedback="缺少写入时间，无法判断。", focus="")
            else:
                assert data["answer"] == "未命中，等于就已经失效"
                result = self.correct("未命中", "等于就已经失效")
        else:
            raise AssertionError(action)
        return dict(choices=[dict(message=dict(content=json.dumps(result)), finish_reason="stop")],
                    usage=dict(prompt_tokens=222, completion_tokens=44))

    @staticmethod
    def correct(result, explanation):
        return dict(verdict="correct", feedback="结论和理由均符合材料。", focus="",
                    checks=[dict(id="R1", status="met", quote=result),
                            dict(id="R2", status="met", quote=explanation)])


def exercise(browser, script, material):
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(5000)

    def invoke(request):
        result = desktop.response(json.dumps(request))
        assert result["status"] == 200, result
        if request["path"].startswith("run/"):
            body = json.dumps(result, ensure_ascii=False)
            assert all(k not in body for k in ("不可发送", '"private"', '"criteria"', "找出操作前的状态"))
        return result

    page.route("**/*", static)
    page.add_init_script(SHIM)
    page.expose_function("rpc", invoke)
    page.goto(ORIGIN + "/index.html")
    page.locator('[data-do="library"]').click()
    page.locator("#material").fill("# 不可发送\n" + material + "\n\n不可发送的尾段")
    press(page, "保存并预览")
    page.locator("#first").fill("2")
    page.locator("#last").fill("2")
    press(page, "用选段上课")
    page.locator("#budget").fill("1")
    page.get_by_text("输出、超时与提醒",exact=True).click()
    page.locator("#warnAt").fill("1")
    page.locator("#maxOutput").fill("1200")
    page.locator("#timeout").fill("10")
    press(page, "创建 DeepSeek 课堂")
    expect(page.get_by_text("准备一节短课", exact=True)).to_be_visible()
    page.once("dialog", lambda d: d.dismiss())
    press(page, "生成小节计划")
    assert not script.actions
    page.on("dialog", lambda d: d.accept())
    start = monotonic()
    press(page, "生成小节计划")
    page.locator('[data-do="teach"]').first.click()
    draft = page.locator("#draft")
    expect(draft).to_be_visible()
    print(f"Scripted plan + lesson {monotonic() - start:.2f}s")
    assert script.actions == ["plan", "lesson"]
    expect(page.locator(".meter")).to_contain_text("预算提醒")
    expect(page.locator(".meter")).to_contain_text("超时 10 秒")
    fit(page)
    if material == FIFO:
        draft.fill("中间那个吧")
        press(page, "提交回答")
        expect(page.get_by_text("需要澄清", exact=True)).to_be_visible()
        press(page, "补充作答")
        draft.fill("蓝色，排在它前面的青已被取走")
        press(page, "暂停")
        press(page, "继续学习")
        expect(draft).to_have_value("蓝色，排在它前面的青已被取走")
        press(page, "提交回答")
        expect(page.get_by_text("订正完成", exact=True)).to_be_visible()
        assert script.actions == ["plan", "lesson", "grade", "grade"]
    else:
        draft.fill("缺少写入时间")
        press(page, "提交回答")
        expect(page.locator("#objection")).to_be_visible()
        page.reload()
        expect(page.get_by_text("题目待核实", exact=True)).to_be_visible()
        press(page, "本地人工复核")
        press(page, "核实撤销")
        press(page, "下一题")
        draft.fill("未命中，等于就已经失效")
        press(page, "提交回答")
        expect(page.get_by_text("本次独立完成 · 首次独立", exact=True)).to_be_visible()
        assert script.actions == ["plan", "lesson", "grade", "lesson", "grade"]
    press(page, "查看小结")
    expect(page.get_by_text("本课小结")).to_be_visible()
    if material == FIFO:
        # Advance local dates in the disposable service only, never change the OS clock.
        with patch("classroom.planning.date",TestDate), patch("classroom.engine.date",TestDate):
            TestDate.day = date.today() + timedelta(days=1)
            press(page, "返回首页")
            expect(page.locator(".daily")).to_contain_text("复测")
            press(page, "推迟到明天")
            expect(page.locator('[data-do="deferReview"]')).to_have_count(0)
            TestDate.day += timedelta(days=1)
            page.reload()
            expect(page.locator(".daily")).to_contain_text("复测")
            press(page, "继续学习")
            page.locator("#reviewBudget").fill("10")
            page.get_by_text("输出、超时与提醒",exact=True).click()
            page.locator("#maxOutput").fill("980")
            press(page, "创建复测课堂")
            expect(page.locator('[data-do="sources"]')).to_have_count(0)
            expect(page.locator(".unit")).to_have_count(0)
            press(page, "开始变式复测")
            expect(page.locator(".question").first).to_contain_text("甲乙")
            assert "青、蓝、橙" not in page.content()
            expect(page.locator('[data-do="hint"]')).to_have_count(0)
            draft.fill("乙，乙比丙先到")
            press(page, "暂停")
            press(page, "继续学习")
            expect(draft).to_have_value("乙，乙比丙先到")
            press(page, "提交回答")
            expect(page.locator("main")).to_contain_text("延后复测通过")
            press(page, "查看小结")
            press(page, "查看学习计划")
            press(page, "课程重点")
            expected = (TestDate.day + timedelta(days=7)).isoformat()
            expect(page.locator(".topic").filter(has_text="找出等待最久的请求")).to_contain_text(expected)
            assert script.actions == ["plan", "lesson", "grade", "grade", "lesson", "grade"]
            fit(page)
            print("PASS simulated dates: due, defer, scoped review, pause/resume, seven-day interval")
    assert not errors, errors
    page.close()


def blocked_lesson(browser):
    page = browser.new_page()
    page.set_default_timeout(5000)
    errors, sent = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("dialog", lambda d: d.accept())
    page.route("**/*", static)
    page.add_init_script(SHIM)
    page.expose_function("rpc", lambda request: desktop.response(json.dumps(request)))

    def request(payload):
        system, user = payload["messages"]
        action = system["content"].split("动作 ")[1].split("。")[0]
        data = json.loads(user["content"])
        ids = [s["id"] for s in data["sources"]]
        sent.append((action,ids))
        if action == "plan":
            result = dict(units=[dict(goal=title,requires=[],task="写一个整数",source_ids=[src],
                                      priority="A",reason="练习基本数量关系。")
                                 for title,src in [("所需印章","P1"),("算出余额","P3")]])
        elif action == "lesson" and ids == ["P1"]:
            result = dict(blocked="missing_source",need="缺少兑换条件 <img src=x>")
        elif action == "lesson":
            if ids == ["P3"]:
                question = "余额增加前是多少？"
            else:
                assert ids == ["P1","P2"]
                question = "兑换一张需要几枚？"
            result = dict(public=dict(explanation="只核对已知量。",exercise=question,source_ids=ids),
                          private=dict(solution="根据条件为 5。",hints=["先找限定条件。","看第一项已知量。"],
                                       trap="遗漏初始条件",criteria=[dict(id="R1",requirement="整数",accept="5")]))
        else:
            assert action == "grade" and data["answer"] == "5"
            result = dict(verdict="correct",feedback="与题意相符。",focus="",
                          checks=[dict(id="R1",status="met",quote="5")])
        return dict(choices=[dict(message=dict(content=json.dumps(result)),finish_reason="stop")],
                    usage=dict(prompt_tokens=330,completion_tokens=99))

    with patch.object(providers.DeepSeekProvider, "request", side_effect=request):
        page.goto(ORIGIN + "/index.html")
        page.locator('[data-do="library"]').click()
        page.locator("#material").fill("本店可兑换书签。\n\n兑换一张需要五枚印章。\n\n余额为五元，增加一元。")
        press(page,"保存并预览")
        press(page,"用选段上课")
        page.locator("#budget").fill("20")
        press(page,"创建 DeepSeek 课堂")
        press(page,"生成小节计划")
        page.locator('[data-do="teach"]').first.click()
        expect(page.locator("main")).to_contain_text("缺少兑换条件")
        expect(page.locator("main img")).to_have_count(0)
        expect(page.locator("#draft")).to_have_count(0)
        fit(page)
        page.reload()
        press(page,"暂存并继续")
        expect(page.locator("main")).to_contain_text("算出余额")
        assert len(sent) == 2
        press(page,"开始下一目标")
        page.locator("#draft").fill("5")
        press(page,"提交回答")
        press(page,"查看小结")
        expect(page.locator("main")).to_contain_text("资料待补")
        press(page,"查看学习计划")
        press(page,"课程重点")
        topic = page.locator(".topic").filter(has_text="所需印章")
        topic.locator("summary").click()
        press(page,"补充资料")
        page.locator("#reviewBudget").fill("10")
        press(page,"打开待补目标")
        press(page,"重新选段")
        page.locator("#supportLast").fill("2")
        expect(page.locator("#supportPreview")).to_contain_text("五枚印章")
        press(page,"保存本题选段")
        expect(page.locator("main")).to_contain_text("已更新本目标选段")
        assert len(sent) == 4
        press(page,"重新备课")
        page.locator("#draft").fill("5")
        press(page,"提交回答")
        press(page,"查看小结")
        expect(page.locator("main")).to_contain_text("本次独立完成")
        assert sent == [("plan",["P1","P2","P3"]),("lesson",["P1"]),("lesson",["P3"]),
                        ("grade",["P3"]),("lesson",["P1","P2"]),("grade",["P1","P2"])]
        assert not errors,errors
    page.close()
    print("PASS blocked lesson, park, continue, select local support and resume with scoped consent")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH") or shutil.which("chromium"))
        try:
            for material in (FIFO, CACHE):
                script = Script()
                with (patch.object(server, "DB", Path(tmp) / "cases.sqlite3"),
                      patch.object(providers, "configured", return_value=True),
                      patch.object(providers, "HTTPSConnection", side_effect=AssertionError("network")),
                      patch.object(providers.DeepSeekProvider, "request", side_effect=script.request)):
                    exercise(browser, script, material)
            with (patch.object(server,"DB",Path(tmp)/"blocked.sqlite3"),
                  patch.object(providers,"configured",return_value=True),
                  patch.object(providers,"HTTPSConnection",side_effect=AssertionError("network"))):
                blocked_lesson(browser)
            print("PASS scripted consent, scope, ambiguity, correction, invalid task, void and next")
        finally:
            browser.close()
