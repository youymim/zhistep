"""Exercise the guided UI in Chromium with disposable data and no external service."""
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
from classroom import desktop, providers, server  # noqa: E402

SAMPLE = """# 队列
队列按先进先出处理。新来的请求加入队尾，每次只取队首一个请求。

“队列”也常写作 queue。

# 附录
本书初版写于春季。"""


def exercise(browser):
    page = browser.new_page(viewport={"width": 1120, "height": 850})
    errors, calls = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("dialog", lambda d: d.accept())
    page.set_default_timeout(6000)

    def serve(route):
        url = route.request.url
        assert url.startswith(ORIGIN + "/")
        path = url.removeprefix(ORIGIN + "/").removeprefix("static/")
        route.fulfill(path=ROOT / "classroom/static" / path)

    def request(payload=None, *, candidate=None):
        if payload is None:
            assert candidate == "test-credential"
            return dict(data=[dict(id=providers.MODEL)])
        system, user = payload["messages"]
        action = system["content"].split("动作 ")[1].split("。")[0]
        data = json.loads(user["content"])
        ids = [s["id"] for s in data["sources"]]
        calls.append((action, ids))
        assert "test-credential" not in str(payload)
        if action == "plan":
            if "P2" in ids:
                assert "初版" not in user["content"]
                result = dict(units=[
                    dict(goal="预测请求的处理顺序", priority="S", reason="排查任务调度顺序需要判断谁先执行。",
                         task="给出下一个处理对象和理由", source_ids=["P2"], requires=[]),
                    dict(goal="识别英文名称", priority="C", reason="名称拼写不影响队首判断。",
                         task="辨认术语", source_ids=["P3"], requires=[])])
            else:
                result = dict(units=[dict(goal="了解出版背景", priority="C", reason="对排查队列没有影响。",
                                          task="略读", source_ids=["P5"], requires=[])])
        elif action == "turn":
            assert data["student"] == "乙，因为它比丙先来"
            result = dict(action="answer", reply="", source_ids=ids)
        elif action == "lesson":
            assert data["unit"]["priority"] == "S"
            result = dict(public=dict(explanation="把队列想成排队买票。新来的人排到最后，窗口每次只服务最前面的人。想判断下一位是谁，可以先划去已经办完的人。",
                                      exercise="请求甲、乙依次入队。处理一个请求后，丙才到达。接下来处理谁？说说理由。",
                                      source_ids=ids),
                          private=dict(solution="乙先于丙入队，甲已经处理完。", trap="混淆入队与出队",
                                       hints=["先看看有几个请求。", "划去离开队伍的那一位。"],
                                       criteria=[dict(id="R1", requirement="判断并说明原因", accept="同义表述")]))
        else:
            assert action == "grade" and data["answer"] == "乙，因为它比丙先来"
            result = dict(verdict="correct", focus="", feedback="你用到达先后解释了队首的位置。",
                          checks=[dict(id="R1", status="met", quote=data["answer"])])
        return dict(choices=[dict(message=dict(content=json.dumps(result)), finish_reason="stop")],
                    usage=dict(prompt_tokens=230, completion_tokens=105))

    page.route("**/*", serve)
    page.add_init_script(SHIM)
    page.expose_function("rpc", lambda data: desktop.response(json.dumps(data)))
    with patch.object(providers.DeepSeekProvider, "request", side_effect=request):
        page.goto(ORIGIN + "/index.html")
        page.locator('[data-do="library"]').click()
        page.locator("#filename").fill("数据结构 · 队列")
        page.locator("#material").fill(SAMPLE)
        press(page, "保存并预览")
        press(page, "开始上课")
        page.locator("#apiKey").fill("test-credential")
        press(page, "测试并接入")
        press(page, "继续上课")
        expect(page.locator("dialog")).not_to_contain_text("初版")
        press(page, "取消")
        assert not calls and not server.home()["runs"]
        press(page, "开始上课")
        fit(page)
        press(page, "确认发送并上课")
        expect(page.locator("#draft")).to_be_visible()
        expect(page.locator("#thread")).to_contain_text("预测请求的处理顺序")
        assert calls == [("plan", ["P1", "P2", "P3"]), ("lesson", ["P2"])]
        fit(page)
        page.locator("#draft").fill("乙，因为它比丙先来")
        press(page, "暂停")
        press(page, "继续上课")
        expect(page.locator("#draft")).to_have_value("乙，因为它比丙先来")
        press(page, "发送")
        expect(page.locator("main")).to_contain_text("本课小结")
        expect(page.locator("main")).to_contain_text("你用到达先后")
        assert calls[-3:] == [("turn",["P2"]),("grade",["P2"]),("plan",["P4","P5"])]
        assert len(calls) == 5
        page.reload()
        expect(page.locator("main")).to_contain_text("你用到达先后")
        press(page, "查看记录")
        expect(page.locator("dialog")).to_contain_text("暂时跳过")
        assert not errors, errors
    page.close()


if __name__ == "__main__":
    with (tempfile.TemporaryDirectory() as tmp, sync_playwright() as p,
          patch.object(server, "DB", Path(tmp) / "guided.sqlite3"),
          patch.dict(os.environ, AI_PROVIDER="offline", DEEPSEEK_API_KEY=""),
          patch.object(providers, "HTTPSConnection", side_effect=AssertionError("network"))):
        browser = p.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH") or shutil.which("chromium"))
        try:
            exercise(browser)
            print("PASS guided setup, scoped consent, priority, draft, grade, next section, background only")
        finally:
            browser.close()
