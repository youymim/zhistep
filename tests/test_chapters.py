"""Source-level chapter coverage, durability and compatibility with the lesson selector."""
import json
import sqlite3
from types import SimpleNamespace
import unittest
from uuid import uuid4

from classroom import chapters, study
from classroom.materials import Page, assemble, split_source


class ChapterTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("""CREATE TABLE sources(id TEXT PRIMARY KEY, name TEXT, version INTEGER,
                           original TEXT, spans TEXT, first INTEGER, last INTEGER)""")
        self.sources = {}

    def add(self, name, text=None, version=1, pages=None):
        sid = str(uuid4())
        if pages:
            text, spans = assemble(pages)
        else:
            spans = split_source(text)
        self.sources[sid] = dict(original=text, spans=spans, version=version)
        # Deliberately keep the saved selection narrower than the chapter catalog.
        self.db.execute("INSERT INTO sources VALUES (?,?,?,?,?,1,1)",
                        (sid, name, version, text, json.dumps(spans)))
        return sid

    def catalog(self):
        """Every span belongs to one range. Every healthy range can be taught to the end."""
        result = chapters.catalog(self.db)
        self.assertEqual(len(set(r["id"] for r in result)), len(result))
        seen = {}
        for row in result:
            self.assertRegex(row["id"], r"^c[a-zA-Z0-9]{10}$")
            self.assertLessEqual(len(row["sample"]), 100)
            self.assertTrue(row["title"])
            sid, first, last = row["sourceId"], row["first"], row["last"]
            source = self.sources[sid]
            self.assertEqual(first, seen.get(sid, 0) + 1)
            seen[sid] = last
            if "issue" in row:
                self.assertTrue(row["issue"])
                continue
            while first <= last:
                section = study.section(source, first, last)
                self.assertLessEqual(section["last"] - first + 1, 6)
                excerpts = study.excerpts(source, SimpleNamespace(first=first, last=section["last"]))
                self.assertTrue(any(s["kind"] != "heading" for s in excerpts))
                first = section["last"] + 1
                if not section["more"]:
                    self.assertTrue(all(s["kind"] == "heading" for s in source["spans"][first - 1:last]))
                    break
        for sid, end in seen.items():
            self.assertEqual(end, len(self.sources[sid]["spans"]))
        return result

    def test_versions_batches_and_stable_ids(self):
        self.assertEqual(self.catalog(), [])
        old = self.add("算法", "旧教材")
        rows = self.catalog()
        batch1 = self.add("网络 · 第 1–20 页", "TCP")
        new = self.add("算法", "新教材", version=3)
        self.add("算法", "中间版本", version=2)
        batch2 = self.add("网络 · 第 21–40 页", "UDP")
        current = self.catalog()
        self.assertEqual([r["sourceId"] for r in current], [batch1, new, batch2])
        self.assertEqual(current[1]["version"], 3)
        self.db.execute("DELETE FROM sources WHERE name='算法' AND version > 1")
        after = self.catalog()
        self.assertEqual(after, [rows[0], current[0], current[2]])
        self.assertEqual(after[0]["sourceId"], old)

    def test_markdown_siblings_nested_titles_and_no_sample_leakage(self):
        text = ("# 操作系统\n## 进程\n" + "调度🌱" * 80 + "\n\n不应摘要的后文"
                "\n## 线程\n示例\n\n```python\n# 代码注释\nprint('ok')\n```\n# 空尾标题")
        self.add("系统", text)
        process, thread = self.catalog()
        self.assertEqual((process["first"], process["last"], process["title"]), (1, 4, "进程"))
        self.assertTrue(process["sample"].startswith("进程\n调度🌱"))
        self.assertNotIn("不应", process["sample"])
        self.assertEqual((thread["first"], thread["last"], thread["title"]), (5, 8, "线程"))
        self.assertEqual(thread["sample"], "线程\n示例")

    def test_plain_headings_with_and_without_blank_line(self):
        self.add("算法", "第一章 查找\n顺序查找\n\n1.2 二分\n\n对半缩小范围。\n\n"
                      "Chapter 2: Sorting\r\nCompare two values.\r\n\r\n"
                      "Part III\n\nTrees\n\nGraphs\n====\n\nAdjacency")
        rows = self.catalog()
        self.assertEqual([r["title"] for r in rows],
                         ["第一章 查找", "1.2 二分", "Chapter 2: Sorting", "Part III", "Graphs"])
        self.assertEqual(rows[0]["sample"], "第一章 查找\n顺序查找")
        self.assertEqual(rows[2]["sample"], "Chapter 2: Sorting\nCompare two values.")

    def test_pdf_annotations_and_running_headers(self):
        self.add("书", pages=[
            Page(number=88, heading="路由", text="检查路由表。\n\n下一跳"),
            Page(number=89, heading="路由", text="路由\n同一节的后文"),
            Page(number=95, heading="拥塞", text="拥塞\n窗口"),
        ])
        route, control = self.catalog()
        self.assertEqual((route["first"], route["last"], route["sample"]), (1, 4, "路由\n检查路由表。"))
        self.assertEqual((control["first"], control["last"], control["title"]), (5, 6, "拥塞"))

    def test_blocked_ranges_do_not_swallow_usable_material(self):
        self.add("手册", pages=[
            Page(number=1, text="# 语法\n变量声明\n\n```py\nprint(1)"),
            Page(number=2, text="# 示例\n```\n" + "x"*12000 + "\n```\n\n后文仍能学习。"),
        ])
        self.add("目录", "# 第一章\n# 第二章")
        first, broken, large, following, empty = self.catalog()
        self.assertNotIn("issue", first)
        self.assertIn("围栏", broken["issue"])
        self.assertIn("12000", large["issue"])
        self.assertNotIn("issue", following)
        self.assertIn("只有标题", empty["issue"])

    def test_header_only_lessons_are_separated_from_teachable_bodies(self):
        self.add("掌握语法", pages=[
            Page(number=2, heading="语法", text="打印"),
            Page(number=3, heading="语法", text="语法\n```python\n" + "x" * 11985 + "\n```"),
        ])
        self.add("中文标题", "第一章 例题\n\n" + "算" * 3700)
        first, title, code, raw_title, body = self.catalog()
        self.assertNotIn("issue", first)
        self.assertIn("标题", title["issue"])
        self.assertNotIn("issue", code)
        self.assertIn("标题", raw_title["issue"])
        self.assertNotIn("issue", body)
        self.assertEqual(body["title"], "第一章 例题")

    def test_unnamed_long_document_and_large_catalog_are_not_truncated(self):
        plain = self.add("普通文本", "\n\n".join("第%d个例子。" % n for n in range(120)))
        large = self.add("带目录的书", "\n".join(f"# 主题 {i}\n正文" for i in range(1000)))
        rows = self.catalog()
        self.assertEqual(len([r for r in rows if r["sourceId"] == plain]), 10)
        self.assertEqual(len([r for r in rows if r["sourceId"] == large]), 1000)
        self.assertEqual(rows[-1]["title"], "主题 999")
