"""Closed, hand-checked static analysis tasks. No learner code is executed."""

CART = "def preview(cart):\n    result = cart\n    result.append(7)\n    return result"
PROJECT = {
    "patch": ("最小修改", CART, "购物车用普通整数列表。只替换第二行，返回追加 7 的预览并保持输入不变。请写出这一行。",
              ["result = cart.copy()", "result = cart[:]", "result = list(cart)"], "result = cart",
              "在追加前复制外层列表，两个名字各有一份列表。"),
    "counter": ("给出反例", CART + "\ncart = []\npreview(cart)\nprint(cart)",
                "回看未修复的旧版。以空购物车为反例，调用后原购物车将显示什么？只写列表。",
                ["[7]"], "[]", "空列表也会被原地追加。预期保持 []，旧版却会留下商品 7。"),
    "cause": ("解释副作用", CART, "向同事解释旧版为什么改变输入。补全一句话「两个名字____，append ____」。",
              ["两个名字共享同一列表，append 原地修改列表", "两个名字指向同一个列表，append 原地修改列表",
               "两个名字共享列表，append 修改原列表"], "两个名字各有一份列表，append 创建新列表",
              "两个名字共享同一列表，append 原地修改列表。只换名字无法隔离修改。"),
}
# Different observations, orders and boundaries. The topic remains stable across snapshots.
PROBES = {
    "append": [
        ("保存快照", "queue = [1]\nsaved = queue.copy()\nqueue.append(2)\nprint(saved)",
         "保存后队列又收到一条消息。快照会显示什么？只写列表。", ["[1]"], "[1, 2]", "追加发生在复制之后，快照保留原内容。"),
        ("消息撤回", "queue = [1]\nwatch = queue\nqueue.append(2)\nqueue = []\nprint(watch)",
         "重置队列后，观察者会看到什么？只写列表。", ["[1, 2]"], "[]", "追加已修改旧列表。重新赋值只移动 queue。"),
    ],
    "bind": [
        ("拼接标签", "tags = [3]\nold = tags\ntags = tags + [5]\nprint(old)",
         "更新标签后旧引用显示什么？只写列表。", ["[3]"], "[3, 5]", "加法产生新列表，old 保留原列表。"),
        ("恢复备份", "a = [4]\nb = a\na = []\nb.append(8)\nprint(a)",
         "先重置再写入旧列表。最后显示什么？只写列表。", ["[]"], "[4, 8]", "a 已指向另一列表。"),
    ],
    "repair": [
        ("清空临时日志", "def preview(log):\n    temp = log\n    temp.clear()\n    return temp",
         "只替换第二行，使 clear 清空一份副本，保留日志。写出这一行。",
         ["temp = log.copy()", "temp = log[:]", "temp = list(log)"], "temp = log", "先复制再清空，原日志不受影响。"),
        ("保留历史", "history = [2]\nlatest = history\nlatest.append(3)\nlatest = latest.copy()\nprint(history)",
         "复制位置发生变化。历史记录会显示什么？只写列表。", ["[2, 3]"], "[2]", "先追加再复制已经太晚。"),
    ],
    "review": [
        ("重设缓存", "def wipe(buf):\n    buf = buf.copy()\n    buf.clear()\na = [4]\nwipe(a)\nprint(a)",
         "清空操作会怎样影响外部缓存？只写输出列表。", ["[4]"], "[]", "只清空了副本。"),
        ("交换操作顺序", "def wipe(buf):\n    buf.clear()\n    buf = [9]\na = [4]\nwipe(a)\nprint(a)",
         "调用后外部缓存显示什么？只写列表。", ["[]"], "[9]", "先清空原对象，再改绑局部名字。"),
    ],
    "cpp": [
        ("提前输出", "int n = 12;\nn += 5;\ncout << n;\nn -= 9;",
         "把输出提前一行。屏幕显示哪个整数？", ["17"], "8", "输出只反映当时的值。"),
        ("保留分数", "int n = 12;\nint saved = n;\nn += 5;\ncout << saved;",
         "结算时显示哪个整数？", ["12"], "17", "保存分数发生在加分之前。"),
    ],
}


def register(lessons, cases, make, sources, cpp):
    for key, rows in {**PROBES, **{k: [v] for k, v in PROJECT.items()}}.items():
        for index, (title, code, question, answers, wrong, reason) in enumerate(rows):
            uid = key if key in PROJECT else f"{key}-{index}"
            refs = cpp if key == "cpp" else sources
            hints = (["找到输出所在行。", "只记录输出前对这个变量的写入。"] if key == "cpp" else
                     ["先画出名字与列表的连线。", "检查发生修改时，哪些名字还指向同一个列表。"])
            row = make(title + " · 静态分析", title, "按代码推断，未执行程序。", code, question,
                       [s["id"] for s in refs], answers[0] + "。" + reason,
                       [question], hints, "忽略操作顺序或作用对象", hints[1])
            row["sources"] = refs
            if key == "cpp":
                public = row["item"]["public"]
                public["exercise"] = public["exercise"].replace("python\n", "cpp\n")
            lessons[uid] = row
            cases[uid] = [preset(a, True, reason, "参考作答" if i == 0 else "")
                          for i, a in enumerate(answers)] + [preset(wrong, False, hints[0], "常见误答")]


def preset(answer, ok, feedback, label):
    check = dict(id="R1", status="met" if ok else "contradicted", quote=answer)
    grade = dict(verdict="correct" if ok else "incorrect", checks=[check],
                 feedback=feedback, focus="" if ok else "操作顺序")
    return dict(answer=answer, grade=grade, label=label)
