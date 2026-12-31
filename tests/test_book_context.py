"""Only synthetic sources, temporary databases and local document RPCs."""
from base64 import b64encode
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from classroom import books, desktop, server, study
from classroom.engine import Invalid
from classroom.materials import Page, assemble, split_source


class BookContext(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(server, "DB", root / "测试.db"))
        self.enterContext(patch("classroom.providers.HTTPSConnection", side_effect=AssertionError("network")))

    def action(self, action, **values):
        return server.act(server.Command(token=uuid4(), action=action, **values))

    def book(self, op, **values):
        return desktop.dispatch("books", dict(op=op, **values))

    def upload(self, name, raw):
        upload = self.book("append", content=b64encode(raw).decode())
        return self.book("seal", name=name, **upload)

    def step(self, job):
        return self.book("batch", target=job["id"], cursor=job["cursor"])

    def test_guided_start_and_consent_exclude_contents_and_preface(self):
        text = ("# 目录\n第一章 内存……3\n第二章 外存……9\n\n"
                "# 前言\n感谢参与编写的同事。\n\n# 内存\n页表记录虚拟页与物理页的映射。\n"
                "# 其他\n后续章节")
        uid = self.action("import", text=text)["id"]
        selection = dict(target=uid, first=1, last=8)
        view = self.action("previewLesson", **selection)
        self.assertEqual(view["guide"], dict(first=5, last=6, end=8, more=True))
        self.assertEqual([s["id"] for s in view["sources"]], ["P5", "P6"])
        lesson = self.action("study", **selection, guided=True, choice="deepseek", consent=True)
        run = server.classroom(lesson["id"])
        self.assertEqual(run["scope"]["first"], 5)
        self.assertEqual(run["sources"], view["sources"])
        # A deliberate selection of the preface alone remains readable.
        only = self.action("previewLesson", target=uid, first=3, last=4)
        self.assertEqual([s["id"] for s in only["sources"]], ["P3", "P4"])

    def test_definition_and_plain_code_straddling_a_batch_are_both_selected(self):
        prefix = "概念。\n\n" * 5 + "赋值让两个名字指向同一个列表。\n\n"
        raw = (prefix + "a = [1]\nb = a\nb.append(2)\n\n# 下一章\n不可发送").encode()
        with patch.object(books, "BLOCK", len(prefix)):
            job = self.step(self.upload("赋值.md", raw))
            self.assertEqual(job["count"], 6)
            while job["state"] == "pending":
                job = self.step(job)
        self.assertEqual(job["state"], "done")
        selection = dict(target=job["id"], first=1, last=7)
        preview = self.action("previewLesson", **selection)
        self.assertEqual([s["id"] for s in preview["sources"]][-2:], ["P6", "P7"])
        self.assertNotIn("不可发送", str(preview))
        limited = self.action("previewLesson", **(selection | {"last": 6}))
        self.assertNotIn("b.append", str(limited))

    def test_long_closed_code_resumes_across_multiple_blocks_without_losing_bytes(self):
        block = "```python\r\n" + "    arr.append('🌱')\r\n" * 8600 + "```\r\n"
        raw = (block + "\r\n# 后文\r\n输入为空时的处理。").encode("utf-8-sig")
        with patch.object(books, "BLOCK", 60_000):
            first = self.step(self.upload("循环.md", raw))
            self.assertEqual(first["state"], "pending")
            self.assertFalse(first["ready"])
            self.book("pause", target=first["id"])
            paused, = self.book("list")["jobs"]
            self.assertEqual(paused["cursor"], first["cursor"])
            job = self.book("resume", target=first["id"])
            for _ in range(8):
                if job["state"] != "pending":
                    break
                job = self.step(job)
        self.assertEqual(job["state"], "done", job)
        source = server.material(job["id"])
        self.assertEqual(source["original"], raw.decode("utf-8-sig"))
        parts = source["spans"][:-2]
        self.assertTrue(all(s["kind"] == "codePart" and s["end"] - s["start"] <= 6000 for s in parts))
        self.assertEqual("".join(source["original"][s["start"]:s["end"]] for s in parts), block)
        self.assertTrue(job["ready"])

    def test_pdf_fence_crosses_page_and_extraction_batch(self):
        pages = ["定义。\n\n```py\nif ok:", "    print('甲')", "    print('乙')\n```\n\n结束。"]

        def pdf(stream, first, count):
            return dict(total=len(pages), pages=[
                dict(number=first, heading="", text=pages[first-1], warnings=[])])

        with patch.object(books, "read_pdf", side_effect=pdf):
            first = self.step(self.upload("阅读.pdf", b"%PDF-test"))
            self.assertTrue(first["ready"])
            old = self.action("study", target=first["id"], first=1, last=1, guided=True,
                              choice="deepseek", consent=True)
            job = self.step(self.step(first))
        self.assertEqual(job["state"], "done")
        source = server.material(job["id"])
        self.assertEqual(source["original"], "\n\n".join(pages))
        parts = source["spans"][1:-1]
        self.assertEqual([s["page"] for s in parts], [1, 2, 3])
        self.assertTrue(all(s["kind"] == "codePart" for s in parts))
        preview = self.action("previewLesson", target=job["id"], first=1, last=4)
        self.assertEqual([s["id"] for s in preview["sources"]], ["P1", "P2", "P3", "P4"])
        # The active class never inherits later pages of an unfinished book.
        self.assertEqual(server.classroom(old["id"])["scope"]["end"], 1)

    def test_missing_page_does_not_turn_an_unclosed_example_into_valid_code(self):
        text, spans = assemble([Page(number=7, text="```\nx = 1"),
                                Page(number=9, text="print(x)\n```")])
        self.assertEqual(spans[0]["kind"], "unclosed")
        with self.assertRaises(Invalid):
            study.excerpts(dict(original=text, spans=spans, version=1),
                           server.Command(action="study", token=uuid4(), first=1, last=1))

    def test_single_long_line_cannot_fake_a_closing_marker_at_read_boundary(self):
        text = "~~~py\r\n" + "x" * 32 + "~~~\r\n# 代码注释\r\n"
        with patch.object(books, "BLOCK", 32):
            job = self.upload("单行.md", text.encode())
            for _ in range(6):
                if job["state"] != "pending":
                    break
                job = self.step(job)
        self.assertEqual(job["state"], "done")
        self.assertFalse(job["ready"])
        source = server.material(job["id"])
        self.assertEqual(source["original"], text)
        self.assertTrue(all(s["kind"] == "unclosed" for s in source["spans"]))

    def test_read_failure_stops_the_queue_and_retries_at_the_same_cursor(self):
        job = self.upload("合成.md", b"local")
        with patch.object(books, "_open", side_effect=OSError("do not show private path")):
            failed = self.step(job)
        self.assertEqual(failed["state"], "failed")
        self.assertNotIn("private", str(failed))
        self.assertEqual(failed["cursor"], 0)
        resumed = self.book("resume", target=job["id"])
        self.assertEqual(self.step(resumed)["state"], "done")

    def test_repeated_pdf_header_keeps_the_next_page_with_its_definition(self):
        first = "第1章 队列\n" + ("说明。\n\n" * 4) + "只能移除队首的元素。"
        text, spans = assemble([Page(number=20, text=first, heading="第1章 队列"),
                                Page(number=21, text="第1章 队列\nqueue.pop(0)", heading="第1章 队列"),
                                Page(number=23, text="未连续的附录。")])
        source = dict(original=text, spans=spans)
        self.assertEqual(study.section(source, 1, 9)["last"], 8)
        self.assertEqual(study.section(source, 1, 7)["last"], 6)
        self.assertEqual(study.section(source, 6, 9)["last"], 8)

    def test_overlap_can_only_reuse_a_previously_authorized_definition(self):
        text = "范围外。\n\n队列先入先出。\n\n```py\nqueue.pop(0)\n```\n\n# 后文\n不在范围"
        source = dict(original=text, spans=split_source(text))
        self.assertEqual(study.section(source, 3, 3)["first"], 3)
        self.assertEqual(study.section(source, 3, 3, floor=2)["first"], 2)
        self.assertEqual(study.section(source, 3, 3, floor=3)["first"], 3)
        self.assertRaises(Invalid, study.section, source, 3, 3, floor=4)
