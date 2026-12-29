"""Source-level chapter coverage, durability and compatibility with the lesson selector."""
import json
import sqlite3
from types import SimpleNamespace
import unittest
from uuid import uuid4

from contracts import visible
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
            self.assertNotIn("sample", row)
            self.assertTrue(row["title"])
            sid, first, last = row["sourceId"], row["first"], row["last"]
            source = self.sources[sid]
            self.check_parts(row, source)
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

    def check_parts(self, row, source):
        original = source["original"]
        spans = source["spans"][row["first"] - 1:row["last"]]
        if not row["parts"]:
            self.assertTrue(row["issue"])
            return
        self.assertLessEqual(len(row["parts"]), 24)
        cursor = spans[0]["start"]
        for part in row["parts"]:
            self.assertEqual(set(part), {"start", "end", "key"})
            self.assertRegex(part["key"], r"^[a-f0-9]{64}$")
            start, end = part["start"], part["end"]
            self.assertGreaterEqual(start, cursor)
            self.assertFalse(visible(original[cursor:start]))
            self.assertLessEqual(end - start, 12000)
            text = original[start:end]
            self.assertTrue(visible(text))
            self.assertEqual(part["key"], chapters.part_key(chapters.analysis_title(row), text))
            cursor = end
        self.assertLessEqual(cursor, spans[-1]["end"])
        self.assertFalse(visible(original[cursor:spans[-1]["end"]]))

    def fragments(self, row):
        original = self.sources[row["sourceId"]]["original"]
        return [original[p["start"]:p["end"]] for p in row["parts"]]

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

    def test_markdown_siblings_nested_titles_and_code_comments(self):
        text = ("# 操作系统\n## 进程\n" + "调度🌱" * 80 + "\n\n同一章后文"
                "\n## 线程\n示例\n\n```python\n# 代码注释\nprint('ok')\n```\n# 空尾标题")
        self.add("系统", text)
        process, thread = self.catalog()
        self.assertEqual((process["first"], process["last"], process["title"]), (1, 4, "进程"))
        self.assertIn("同一章后文", self.fragments(process)[0])
        self.assertNotIn("同一章后文", json.dumps(process, ensure_ascii=False))
        self.assertEqual((thread["first"], thread["last"], thread["title"]), (5, 8, "线程"))
        self.assertEqual("".join(self.fragments(process) + self.fragments(thread)), text)

    def test_plain_headings_with_and_without_blank_line(self):
        self.add("算法", "第一章 查找\n顺序查找\n\n1.2 二分\n\n对半缩小范围。\n\n"
                      "Chapter 2: Sorting\r\nCompare two values.\r\n\r\n"
                      "Part III\n\nTrees\n\nGraphs\n====\n\nAdjacency")
        rows = self.catalog()
        self.assertEqual([r["title"] for r in rows],
                         ["第一章 查找", "1.2 二分", "Chapter 2: Sorting", "Part III", "Graphs"])
        self.assertIn("第一章 查找\n顺序查找", self.fragments(rows[0])[0])
        self.assertIn("Chapter 2: Sorting\r\nCompare two values.", self.fragments(rows[2])[0])

    def test_pdf_annotations_and_running_headers(self):
        self.add("书", pages=[
            Page(number=88, heading="路由", text="检查路由表。\n\n下一跳"),
            Page(number=89, heading="路由", text="路由\n同一节的后文"),
            Page(number=95, heading="拥塞", text="拥塞\n窗口"),
        ])
        route, control = self.catalog()
        self.assertEqual((route["first"], route["last"], route["title"]), (1, 4, "路由"))
        self.assertEqual(self.fragments(route), ["检查路由表。\n\n下一跳\n\n路由\n同一节的后文"])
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

    def test_entire_chapter_after_long_introduction_including_last_paragraph(self):
        intro = "# 章节内容\r\n" + "很长的引言🌱" * 1550 + "\r\n\r\n"
        body = "实际知识点。"*2250 + "\r\n\r\n末尾还有一道练习"
        self.add("课程", intro + body)
        chapter, = self.catalog()
        parts = self.fragments(chapter)
        self.assertEqual(parts[0], intro)
        self.assertTrue(parts[1].endswith("。"))
        self.assertTrue(parts[-1].endswith("末尾还有一道练习"))
        self.assertEqual("".join(parts), intro + body)
        self.assertTrue(all(len(p) >= 9000 for p in parts[:-1]))

    def test_keys_ignore_source_offset_course_and_version_but_not_title_or_text(self):
        content = "# 哈希表\n检索键为🌱\r\n\r\n原样保留空白"
        self.add("数据结构", content)
        original, = self.catalog()
        self.add("数据结构", "# 导言\n引言\n\n" + content, version=2)
        self.add("复习材料", content)
        _, moved, renamed = self.catalog()
        self.assertNotEqual(original["parts"][0]["start"], moved["parts"][0]["start"])
        key = original["parts"][0]["key"]
        self.assertEqual(moved["parts"][0]["key"], key)
        self.assertEqual(renamed["parts"][0]["key"], key)
        self.assertEqual(chapters.part_key("哈希表", content), key)
        self.assertNotEqual(chapters.part_key("散列表", content), key)
        self.assertNotEqual(chapters.part_key("哈希表", content.replace("\r", "")), key)
        self.assertNotEqual(chapters.part_key("ab", "c"), chapters.part_key("a", "bc"))

    def test_synthetic_range_label_does_not_change_analysis_key(self):
        self.add("未标章节", "同样的正文")
        self.add("移动后", "\n\n".join(["前面的内容"] * 12 + ["同样的正文"]))
        first, _, shifted = self.catalog()
        self.assertNotEqual(first["title"], shifted["title"])
        self.assertEqual(chapters.analysis_title(first), "未命名章节")
        self.assertEqual(chapters.analysis_title(shifted), "未命名章节")
        self.assertEqual(first["parts"][0]["key"], shifted["parts"][0]["key"])

    def test_explicit_title_only_formats_have_no_analysis_parts(self):
        for i, text in enumerate(["# 索引", "第一章 目录", "只有标题\n=====", "Chapter 1 Intro", "## 算法\n第1节 目录"]):
            self.add(f"目录{i}", text)
        for row in self.catalog():
            self.assertIn("只有标题", row["issue"])
            self.assertEqual(row["parts"], [])
        self.add("同段正文", "第一章 目录\n要分析的下一行")
        self.assertIn("要分析的下一行", self.fragments(self.catalog()[-1])[0])

    def test_malformed_markdown_heading_with_inline_prose_is_still_analyzed(self):
        text = "# 无换行的标题与正文 " + "这里是后文。" * 3600
        self.add("电子讲义", text)
        row, = self.catalog()
        self.assertIn("issue", row)
        self.assertEqual("".join(self.fragments(row)), text)

    def test_intact_code_blocks_with_long_surrounding_prose(self):
        code = "```python\n" + "print('列举示例')\n"*800 + "```\n"
        text = "# 代码\n" + "说明" * 4800 + "\n\n" + code + "\n" + "补充。" * 4500
        self.add("示例", text)
        row, = self.catalog()
        fragments = self.fragments(row)
        self.assertTrue(any(code in part for part in fragments))
        self.assertEqual("".join(fragments), text)

    def test_unclosed_and_oversize_code_still_analyzed_without_becoming_teachable(self):
        block = "```python\r\n" + "print('🌱')\r\n"*2700
        self.add("超长", block + "```")
        self.add("未闭合", block)
        complete, broken = self.catalog()
        for row in (complete, broken):
            self.assertIn("issue", row)
            fragments = self.fragments(row)
            self.assertGreater(len(fragments), 1)
            self.assertTrue(all(t.endswith("\r\n") for t in fragments[:-1]))
            self.assertEqual("".join(fragments), self.sources[row["sourceId"]]["original"])

    def test_code_heavy_full_import_keeps_suffix_at_24_part_ceiling(self):
        block = "```\n" + "a"*6100 + "\n```\n"
        text = "# 代码手册\n" + block * 32 + "最后一行"
        self.assertLess(len(text), 200000)
        self.add("手册", text)
        row, = self.catalog()
        self.assertEqual("".join(self.fragments(row)), text)

    def test_whitespace_only_windows_are_skipped_but_neither_side_is_lost(self):
        text = "# 大片空行\n第一段" + "\r\n"*51000 + "第末段"
        self.add("排版", text)
        row, = self.catalog()
        self.assertEqual(len(row["parts"]), 2)
        self.assertIn("第一段", self.fragments(row)[0])
        self.assertIn("第末段", self.fragments(row)[1])

    def test_zero_width_only_windows_cannot_be_used_as_evidence(self):
        self.add("无法辨认", "\u200b" * 300)
        self.add("夹杂零宽字符", "# 说明\n开头" + "\u200b" * 25000 + "结尾")
        empty, row = self.catalog()
        self.assertIn("issue", empty)
        self.assertEqual(empty["parts"], [])
        self.assertEqual(len(row["parts"]), 2)

    def test_pdf_unicode_offsets_preserve_page_separators_and_final_page(self):
        self.add("批次", pages=[
            Page(number=101, heading="序言", text="前言🌱"),
            Page(number=102, heading="网络", text="报文" * 5300),
            Page(number=104, heading="网络", text="通信🌱" * 4000),
            Page(number=109, heading="网络", text="最后一页"),
        ])
        _, row = self.catalog()
        self.assertEqual(row["parts"][0]["start"], len("前言🌱\n\n"))
        actual = "".join(self.fragments(row))
        self.assertEqual(actual, "报文" * 5300 + "\n\n" + "通信🌱" * 4000 + "\n\n最后一页")
