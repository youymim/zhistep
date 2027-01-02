"""Check the cross-course UI with local Markdown and scripted, network-free responses."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from browser_check import fit, press
from desktop_check import ORIGIN, SHIM

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from classroom import desktop, providers, server  # noqa: E402

GOAL = "能排查开发岗常见的任务处理顺序问题"
INTRO = ("本章从日常生活里等待服务的场景说起，再讨论计算机怎样处理排队的请求。"
         "编写第一版讲义的时候，我们先介绍了具体设备的历史，后来发现不同年代的设备外形差别很大，"
         "读者常常记住了它们的外观，却很难解释新设备的工作方式。这一版把具体的设备放在下一章。")
BASICS = f"""# 队列操作
{INTRO}
普通队列从队尾加入新元素，从队首取出最早进入的元素。

# 编写沿革
本书初版编于夏季。"""
APPLICATION = """# 打印任务调度
打印机按到达顺序处理等待队列，一次处理一个任务。取消等待任务只会移除该任务。"""
CHAPTERS = [
    ("队列操作", "S", "先后次序决定了下一次出队的结果。", "判断出队顺序"),
    ("打印任务调度", "A", "取消任务时要保持其余请求的顺序。", "推断取消后的打印顺序"),
    ("编写沿革", "C", "成书时间不影响队列操作。", "查考版本时再读"),
]
ANSWERS = ["乙比丙更早入队", "先打印甲，再打印丙"]


def analyze(data):
    expected = {"队列操作": "从队尾加入新元素", "编写沿革": "编于夏季", "打印任务调度": "只会移除该任务"}
    assert len(data["parts"]) == len(expected)
    result = []
    for part in data["parts"]:
        title = part["title"]
        quote = expected[title]
        assert quote in part["text"]
        if title == "队列操作":
            assert part["text"].index(quote) > 100
        concepts, skills = {
            "队列操作": ("普通队列遵循先进先出。加入和取出发生在队列的两端。", "按操作顺序写出队列中的剩余元素，判断下一个出队的是谁。"),
            "编写沿革": ("介绍本书的初版时间。", "识别版本背景，暂无操作练习。"),
            "打印任务调度": ("取消一个请求保留其他请求的先后次序。", "移除已取消的任务后，预测打印顺序。"),
        }[title]
        result.append(dict(id=part["id"], concepts=concepts, skills=skills,
                           prerequisites="", evidence=quote))
    return dict(parts=result)


def roadmap(data):
    assert GOAL in data["goal"]
    assert INTRO not in str(data)
    assert next(c for c in data["chapters"] if c["title"] == "队列操作")["analysis"][0]["evidence"] == "从队尾加入新元素"
    ids = {row["title"]: row["id"] for row in data["chapters"]}
    assert len(ids) == len(data["chapters"]) == 3 and not data.get("context")
    return dict(chapters=[dict(id=ids[title], priority=level, reason=reason, task=task,
                               requires=[ids["队列操作"]] if level == "A" else [])
                          for title, level, reason, task in CHAPTERS])


def classroom(action, data):
    sources = data["sources"]
    text = "".join(s["text"] for s in sources)
    applied = "打印机" in text
    assert "初版" not in text and ("队尾" in text) != applied
    title, level, reason, task = CHAPTERS[int(applied)]
    if action in ("plan", "lesson"):
        pace = "support" if data.get("mode") == "review" else "advance" if applied else "normal"
        assert data["route"] == dict(goal=GOAL, priority=level, task=task, pace=pace)
        assert "先打印丙，再打印甲" not in str(data)
    else:
        assert "route" not in data
    ids = [s["id"] for s in sources]
    if action == "plan":
        assert ids == ["P1", "P2"]
        return dict(units=[dict(goal=title, priority=level, reason=reason,
                                task=task, source_ids=["P2"], requires=[])])
    assert ids == ["P2"]
    if action == "lesson":
        assert data["unit"]["priority"] == level
        question = ("甲乙丙依次提交打印请求。打印前撤销乙，剩下两个任务怎样排列？"
                    if applied else "甲乙丙依次入队。甲已经出队，接下来轮到谁？为什么？")
        if data["mode"] == "review":
            assert data["practice_focus"] == task and data["prior_tasks"] == [question]
            question = "甲先提交，丙随后提交。乙的任务在丙之后到达，又被撤销。打印机空闲后怎样执行？"
        return dict(public=dict(explanation="可以把等待顺序依次写下，再划去离队的任务。",
                                exercise=question, source_ids=ids),
                    private=dict(solution=ANSWERS[int(applied)], trap="弄反处理顺序",
                                 hints=["先确认谁还在等待。", "比较留下的两个任务的到达时间。"],
                                 criteria=[dict(id="R1", requirement=task, accept="表达相同顺序即可")]))
    if action == "turn":
        assert "private" not in data and "item" not in data
        assert data["student"] in [*ANSWERS, "先打印丙，再打印甲"]
        return dict(action="answer", source_ids=ids, reply="")
    assert action == "grade"
    correct = data["answer"] == ANSWERS[int(applied)]
    assert correct or (applied and data["answer"] == "先打印丙，再打印甲")
    return dict(verdict="correct" if correct else "incorrect",
                feedback="顺序判断正确。" if correct else "撤销操作没有改变其他人的先后顺序。",
                focus="" if correct else "检查最早提交的任务还在不在。",
                checks=[dict(id="R1", status="met" if correct else "contradicted", quote=data["answer"])])


def exercise(browser):
    # Import the application first to ensure recommendations can reverse import order.
    for name, text in [("设备管理.md", APPLICATION), ("数据结构.md", BASICS)]:
        server.act(server.Command(action="import", token=uuid4(), choice=name, text=text))
    page = browser.new_page(viewport={"width": 1120, "height": 850})
    page.set_default_timeout(6000)
    errors, calls, prompts = [], [], []

    def consent(dialog):
        assert dialog.type == "confirm"
        prompts.append(dialog.message)
        if len(prompts) == 1:
            dialog.dismiss()
        else:
            dialog.accept()

    def serve(route):
        url = route.request.url
        assert url.startswith(ORIGIN + "/")
        path = url.removeprefix(ORIGIN + "/").removeprefix("static/")
        route.fulfill(path=ROOT / "classroom/static" / path)

    def request(payload):
        system, user = payload["messages"]
        action = system["content"].split("动作 ")[1].split("。")[0]
        data = json.loads(user["content"])
        assert "roadmap-test-only" not in str(payload)
        if action not in ("grade", "turn"):
            assert all(answer not in user["content"] for answer in ANSWERS)
        calls.append(action)
        result = (analyze(data) if action == "analyze" else
                  roadmap(data) if action == "roadmap" else classroom(action, data))
        return dict(choices=[dict(message=dict(content=json.dumps(result)), finish_reason="stop")],
                    usage=dict(prompt_tokens=350, completion_tokens=130))

    def click(action):
        # The home page and the roadmap can recommend the same next task.
        scope = main.locator(".roadmap") if action == "routeNext" else page
        scope.locator(f'[data-do="{action}"]').first.click()

    def recommended(title, kind, pace):
        data = server.roadmap_view()
        rows = {row["title"]: row for row in data["rows"]}
        assert rows["打印任务调度"]["requires"] == [rows["队列操作"]["id"]]
        assert rows["编写沿革"]["state"] == "暂时跳过"
        step = data["next"]
        assert step["chapter"] == rows[title]["id"] and step["kind"] == kind and step["pace"] == pace

    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("dialog", consent)
    page.route("**/*", serve)
    page.add_init_script(SHIM)
    page.expose_function("rpc", lambda data: desktop.response(json.dumps(data)))
    main, dialog = page.locator("main"), page.locator("dialog")
    with patch.object(providers.DeepSeekProvider, "request", side_effect=request):
        page.goto(ORIGIN + "/index.html#home")
        click("roadmap")
        expect(page).to_have_url(ORIGIN + "/index.html#roadmap")
        page.locator("#routeGoal").fill(GOAL)
        expect(main).to_contain_text("全文分析 1 批")
        page.locator(".route-samples summary").click()
        page.get_by_role("button", name="查看全文").first.click()
        expect(dialog).to_contain_text("打印机按到达顺序")
        click("close")
        page.locator(".route-samples summary").click()
        fit(page)
        click("mapStart")
        assert len(prompts) == 1 and not calls and not server.home()["runs"]
        click("mapStart")
        expect(main).to_contain_text("等待前置")
        assert calls == ["analyze", "roadmap"] and len(prompts) == 2 and "正文" in prompts[1]
        click("mapMeter")
        expect(dialog).to_contain_text("本次分析与规划")
        expect(dialog).to_contain_text("2 次请求")
        expect(dialog).to_contain_text("仅统计本机保留的请求记录")
        click("close")
        assert calls == ["analyze", "roadmap"]
        recommended("队列操作", "study", "normal")
        for title, level, reason, _ in CHAPTERS:
            expect(main).to_contain_text(title)
            expect(main).to_contain_text(reason)
            expect(main).to_contain_text(level)
        expect(main).to_contain_text("暂时跳过")
        page.get_by_role("button", name="分析依据").first.click()
        expect(dialog).to_contain_text("普通队列遵循先进先出")
        expect(dialog).to_contain_text("从队尾加入新元素")
        click("close")
        fit(page)
        page.reload()
        click("routeNext")
        dialog.locator("summary").click()
        expect(dialog).to_contain_text("从队尾加入")
        expect(dialog).not_to_contain_text("初版")
        expect(dialog).not_to_contain_text("打印机")
        press(page, "取消")
        assert calls == ["analyze", "roadmap"] and not server.home()["runs"]
        click("routeNext")
        press(page, "确认发送并上课")
        expect(page.locator("#draft")).to_be_visible()
        assert calls == ["analyze", "roadmap", "plan", "lesson"]
        page.locator("#draft").fill(ANSWERS[0])
        press(page, "发送")
        expect(main).to_contain_text("本课小结")
        expect(main.locator(".closing")).to_contain_text("打印任务调度")
        press(page, "继续求职路线")
        expect(dialog).to_contain_text("设备管理")
        press(page, "取消")
        press(page, "返回首页")
        expect(main.locator(".hero h2").first).to_contain_text("打印任务调度")
        press(page, "继续求职路线")
        expect(dialog).to_contain_text("设备管理")
        press(page, "取消")
        click("roadmap")
        expect(main.locator(".roadmap")).to_contain_text("独立完成")
        expect(main.locator(".roadmap")).not_to_contain_text("等待前置")
        assert calls == ["analyze", "roadmap", "plan", "lesson", "turn", "grade"]
        recommended("打印任务调度", "study", "advance")
        click("routeNext")
        dialog.locator("summary").click()
        expect(dialog).to_contain_text("打印机按到达顺序")
        expect(dialog).not_to_contain_text("从队尾加入")
        press(page, "确认发送并上课")
        page.locator("#draft").fill("先打印丙，再打印甲")
        press(page, "发送")
        expect(main).to_contain_text("撤销操作没有改变其他人的先后顺序")
        expect(page.locator("#draft")).to_be_editable()
        page.locator("#draft").fill(ANSWERS[1])
        press(page, "发送")
        expect(main).to_contain_text("本课小结")
        expect(main.locator(".closing")).to_contain_text("换个场景独立练习")
        press(page, "返回首页")
        click("roadmap")
        expect(main.locator(".roadmap")).to_contain_text("优先补练")
        expect(main).to_contain_text("订正完成")
        recommended("打印任务调度", "review", "support")
        fit(page)
        assert calls == ["analyze", "roadmap", "plan", "lesson", "turn", "grade", "plan", "lesson", "turn", "grade", "turn", "grade"]
        click("routeNext")
        press(page, "授权上课")
        press(page, "确认发送并上课")
        expect(main).to_contain_text("打印机空闲后怎样执行")
        expect(main).not_to_contain_text("可以把等待顺序")
        page.locator("#draft").fill(ANSWERS[1])
        press(page, "发送")
        expect(main).to_contain_text("本课小结")
        press(page, "返回首页")
        click("roadmap")
        expect(main).to_contain_text("暂时没有新任务")
        assert not server.roadmap_view()["next"]
        assert calls[-3:] == ["lesson", "turn", "grade"]
        page.get_by_text("更改目标", exact=False).first.click()
        count = len(prompts)
        click("mapStart")
        expect(page.locator("#notice")).to_contain_text("未发送请求")
        assert len(prompts) == count
        page.locator("#routeGoal").fill(GOAL + "，侧重排错")
        expect(main).to_contain_text("全文分析 0 批")
        click("mapStart")
        expect(main).to_contain_text("，侧重排错")
        assert calls.count("analyze") == 1 and calls.count("roadmap") == 2
        assert "不会重发全文" in prompts[-1]
        assert not errors, errors
    page.close()


if __name__ == "__main__":
    with (tempfile.TemporaryDirectory() as tmp, sync_playwright() as p,
          patch.object(server, "DB", Path(tmp) / "roadmap.sqlite3"),
          patch.dict(os.environ, AI_PROVIDER="deepseek", DEEPSEEK_API_KEY="roadmap-test-only",
                     DEEPSEEK_MODEL=providers.MODEL),
          patch.object(providers, "HTTPSConnection", side_effect=AssertionError("network"))):
        browser = p.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH") or shutil.which("chromium"))
        try:
            exercise(browser)
            print("PASS cross-course consent, prerequisites, scoped teaching, automatic advance and correction")
        finally:
            browser.close()
