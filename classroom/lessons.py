"""Offline teaching fixtures. Only the public projection leaves the server."""

import json
import re

from contracts import read, validate
from . import challenges

CATALOG = {
    "python": ("Python 列表与赋值", ["append", "bind", "repair"], "约 10 分钟"),
    "cpp": ("C++ 赋值与输出", ["cpp"], "争议复核 · 约 3 分钟"),
    "cart": ("购物车排错实战", list(challenges.PROJECT), "改动、反例与解释 · 约 10 分钟"),
    "review": ("函数中的共享列表", ["review"], "延后复测 · 约 3 分钟"),
}

PYTHON = read("examples/grade.input.json")
CPP = read("examples/cpp.review.json")
SOURCES = PYTHON["sources"] + [
    dict(
        id="P3",
        text="函数参数接收传入的对象。对普通整数列表，copy() 生成一份独立列表，列表相加也会产生新列表。",
    ),
    dict(id="P4", text="列表的 clear() 会原地移除所有元素。函数里的局部名字在函数返回后不再使用。"),
]


def lesson(goal, title, intro, code, question, ids, solution, criteria, hints, trap, analogy):
    return dict(
        goal=goal,
        title=title,
        analogy=analogy,
        sources=[s for s in SOURCES if s["id"] in ids],
        item=dict(
            public=dict(
                explanation=intro, exercise=question + "\n\n```python\n" + code + "\n```", source_ids=ids
            ),
            private=dict(
                solution=solution,
                hints=hints,
                trap=trap,
                criteria=[dict(id=f"R{i}", requirement=c, accept=c) for i, c in enumerate(criteria, 1)],
            ),
        ),
    )


LESSONS = {
    "append": dict(
        title="两个名字，一份列表",
        goal="预测列表的输出，并解释原因",
        sources=PYTHON["sources"],
        item=PYTHON["item"],
        analogy="把名字画成便利贴。把两张贴纸贴在同一只盒子上，再往盒子里放一支笔。先数盒子，再数贴纸。",
    ),
    "bind": lesson(
        "判断重新赋值会影响哪个名字",
        "换个操作，再判断一次",
        "假设 x 和 y 都指向同一本笔记。执行 y = [7] 就像把 y 的标签移到一本新笔记上。读下面的代码时，留意第三行的操作。",
        "a = [1]\nb = a\nb = [2]\nprint(a)",
        "这次 print(a) 会显示什么？请说明第三行对 a 的影响。",
        ["P1", "P2"],
        "输出 [1]。b 被重新绑定到新列表 [2]，a 仍然指向原列表。",
        ["给出列表 [1]", "说明 b 换绑，a 仍指向原列表"],
        ["第三行出现了哪一对新的方括号？", "画两个列表，移动等号左边那个名字的箭头。"],
        "把换绑当成原地修改",
        "想象两个人都收藏了同一篇文章。其中一个更换了自己的书签，文章内容会变吗？",
    ),
    "repair": lesson(
        "修复函数意外改动输入的问题",
        "给购物车做一次排错",
        "购物车用普通整数列表保存商品编号。函数的参数接收传入的对象。你可以用 copy() 浅拷贝列表，也可以用 + 拼接两个列表。",
        "def preview(cart):\n    result = cart\n    result.append(7)\n    return result",
        "预览时购物车也多了商品。怎样修改函数，让它返回末尾新增 7 的列表，同时保持原购物车不变？写出替换的代码即可。",
        ["P1", "P2", "P3"],
        "把第二行换成 result = cart.copy()。只向副本追加 7。也可将整个函数体换为 return cart + [7]。",
        ["返回末尾新增 7 的列表", "原购物车保持不变"],
        ["看看 result 和 cart 是否共用一份数据。", "试着在追加前为预览准备单独的列表。"],
        "通过别名修改输入",
        "试想打印一份菜单再在纸上加菜。函数中哪一步相当于打印？",
    ),
    "review": lesson(
        "区分函数内的两种清空操作",
        "日志真的清空了吗？",
        "一个脚本需要在上传后清空调用方的普通列表。下面两个函数都没有返回值。请只根据代码判断。",
        "def reset_a(log):\n    log = []\n\ndef reset_b(log):\n    log.clear()",
        "调用哪个函数能清空原日志？请说明两个函数的区别。",
        ["P1", "P3", "P4"],
        "reset_b 会清空原日志。clear() 改动传入的列表，reset_a 只把局部名字指向空列表。",
        ["选择 reset_b", "区分原地清空和局部换绑"],
        ["调用结束后，调用方还能看到哪个对象？", "标出每一行操作的对象是名字还是列表。"],
        "把局部赋值当成修改输入",
        "换一个空文件夹，和把旧文件夹里的纸取走，有什么区别？",
    ),
    "cpp": dict(
        title="变量的值从哪里来？",
        goal="区分变量赋值和屏幕输出",
        sources=CPP["sources"],
        item=CPP["item"],
        analogy="把变量想成记分牌，输出想成给它拍照。假如不拍照，记分牌上还有数字吗？",
    ),
}
first = LESSONS["append"]["item"]["public"]
first["explanation"] = (
    "把变量名想成贴在盒子上的标签。写下 x = [5]，再写 y = x，两张标签就贴在同一个盒子上。"
    "列表的 append 会在原来的盒子末尾放入一个新元素。"
)
first["exercise"] = "这段代码会打印什么？请用一句话解释原因。\n\n" + first["exercise"].split("\n\n")[1]
cpp = LESSONS["cpp"]["item"]["public"]
code, question = cpp["exercise"].split("\n")
cpp["exercise"] = question + "\n\n```cpp\n" + code.replace("; ", ";\n") + "\n```"


def sample(label, result, reason, states, feedback):
    answer = result + ("，" + reason if reason else "")
    verdict = {"++": "correct", "+-": "partial", "+!": "partial", "!!": "incorrect", "!-": "incorrect"}[
        states
    ]
    checks = [
        dict(id=f"R{i}", status={"+": "met", "-": "missing", "!": "contradicted"}[s], quote=q)
        for i, (s, q) in enumerate(
            zip(states, (result, reason or (result if states[1] != "-" else ""))), 1
        )
    ]
    return dict(
        label=label,
        answer=answer,
        grade=dict(
            verdict=verdict,
            checks=checks,
            feedback=feedback,
            focus="" if verdict == "correct" else feedback,
        ),
    )


CASES = {
    "append": [
        sample(
            "完整回答",
            "[1, 2]",
            "a 和 b 指向同一个列表，append 原地修改了它。",
            "++",
            "输出和原因都对。你抓住了关键点，两个名字指向同一份数据。",
        ),
        sample(
            "",
            "[1]",
            "",
            "!-",
            "这个结果漏掉了第三行的影响。试着画出两个名字指向的列表，再沿着 b 的箭头走一步。",
        ),
        sample("只答结果", "[1, 2]", "", "+-", "输出对了。请补充说明，为什么通过 b 做的操作能影响 a？"),
        sample(
            "误以为复制",
            "[1]",
            "赋值时复制了一份，改 b 不影响 a。",
            "!!",
            "先核对“复制”这一步。请回看第二行，找一找创建新列表的操作。",
        ),
        sample(
            "有争议的解释",
            "[1, 2]",
            "因为生成了两份列表，Python 自动同步了它们。",
            "+!",
            "结果正确。“自动同步”需要依据。请指出是哪一行生成了第二份列表。",
        ),
    ],
    "bind": [
        sample(
            "完整回答",
            "[1]",
            "b 指向新列表，a 仍指向原列表。",
            "++",
            "判断正确。你把名字的变化和列表内容的变化分开了。",
        ),
        sample("", "[2]", "", "!-", "请再看第三行等号左边的名字，判断它是否和 print 读取的名字相同。"),
        sample("只答结果", "[1]", "", "+-", "结果对。请再解释一次第三行改变了哪个名字的绑定。"),
        sample(
            "误以为同步",
            "[2]",
            "a 和 b 会一起变。",
            "!!",
            "注意第三行等号左边的名字。请把它和上一题的追加操作对比一下。",
        ),
    ],
    "repair": [
        sample("完整回答", "result = cart.copy()", "", "++", "这样保留了后两行，追加只发生在副本上。"),
        sample("另一种正确写法", "return cart + [7]", "", "++", "拼接产生新列表，原购物车保持不变。"),
        sample(
            "只完成追加",
            "cart.append(7)\nreturn cart",
            "",
            "+!",
            "返回的内容对了，但仍在修改输入。请让预览和购物车各有一份列表。",
        ),
        sample(
            "只修改输入",
            "cart.append(7)",
            "",
            "!!",
            "这里改动了输入，也没有返回新列表。先想想怎样构造一份新列表。",
        ),
    ],
    "cpp": [
        dict(label="有争议的解释", answer=CPP["answer"], grade=CPP["prior_grade"]),
        sample("", "10", "", "!-", "结果还需核对。请把最后一次赋值右边的 tickets 换成上一行保存的数。"),
        sample("只答结果", "8", "", "+-", "结果对。请说明这个值在哪一步得到。"),
        sample(
            "完整回答",
            "8",
            "之前的赋值已经算好并保存了结果，cout 读取它。",
            "++",
            "你准确区分了写入和显示。无需列出每个中间值。",
        ),
        sample("漏看一步", "17", "只加了 5。", "!!", "往下再看一行。输出之前还有一次更新。"),
    ],
    "review": [
        sample(
            "完整回答",
            "reset_b",
            "clear 原地清空，reset_a 只改变局部绑定。",
            "++",
            "对，调用结束后仍可观察到对原对象的修改。",
        ),
        sample("只答名称", "reset_b", "", "+-", "选择正确。请再比较两个函数对原列表的影响。"),
        sample("选错函数", "reset_a", "空列表会覆盖原列表。", "!!", "先确认赋值改变的是哪一个名字。"),
    ],
}


challenges.register(LESSONS, CASES, lesson, SOURCES, CPP["sources"])


def snapshot(key):
    data = LESSONS[key] | dict(cases=CASES[key], key=key, version="demo-1.0")
    validate("lesson", data, json.dumps(data["item"]))
    return data


# Additional literal presets, kept out of the simulation menu. No semantic guesses.
VARIANTS = {
    "append": [
        ("[1,2]", "两个名字用的同一份列表，往里面加 2，谁看都是这个结果。"),
        ("[1, 2]", "a 和 b 指向同一个列表，b.append(2) 原地修改了列表。"),
        ("[1, 2]", "a 和 b 共享同一个列表，append 原地修改列表。"),
        ("[1, 2]", "因为 a 和 b 指向同一个列表，append 会原地修改列表。"),
        ("[1, 2]", "a 和 b 共用同一列表，追加改变它本身。"),
    ],
    "bind": [("[1]", "b 被重新赋值，a 不变。"), ("[1]", "b 重新绑定到新列表，a 不变。")],
    "cpp": [("8", "12 + 5 - 9"), ("8", "赋值时计算，cout 只负责输出。")],
}
for key, variants in VARIANTS.items():
    feedback = next(c["grade"]["feedback"] for c in CASES[key] if c["grade"]["verdict"] == "correct")
    for result, reason in variants:
        CASES[key].append(sample("", result, reason, "++", feedback))


CASES["cpp"].append(sample("", "8", "因为 cout 算出来的", "+!",
                           "结果 8 正确。运算发生在赋值时，cout 只显示已有的值。请指出哪一行写入了最终值。"))


def match(question, answer, choice):
    for case in question["cases"]:
        if choice:
            if case["label"] == choice:
                return case["answer"], case["grade"]
            continue
        if answer.strip() == case["answer"]:
            return answer, case["grade"]
        # Permit spaces and final punctuation in the literal templates. Quotes
        # are always obtained from the original student text by span.
        grade = case["grade"]
        if question["key"] == "repair":
            continue
        result, reason = ([row["quote"] for row in grade["checks"]] + [""])[:2]

        def pattern(value):
            return r" *".join(map(re.escape, re.findall(r"[a-zA-Z_0-9]+|[^ ]", value.rstrip("。"))))

        regex = r"\s*(" + pattern(result) + ")"
        if reason and reason != result:
            regex += r" *[，,。]? *(" + pattern(reason) + ")"
        m = re.fullmatch(regex + r"[。.]?\s*", answer)
        if m:
            quotes = [m[1], m[1] if reason == result else m[2] if reason else ""]
            return answer, grade | {
                "checks": [c | {"quote": q} for c, q in zip(grade["checks"], quotes)]
            }
    return None
