"""Local PDF boundaries, source provenance, selection and deletion."""
from base64 import b64encode
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from classroom import server
from classroom.engine import Invalid
from classroom.materials import Page, assemble, preview_pdf
from scripts.pdf_fixture import synthetic_pdf


class PDFTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(server, "DB", Path(tmp)/"study.db"))

    def send(self, action, **fields):
        return server.act(server.Command(action=action, token=uuid4(), **fields))

    def test_local_text_preview_does_not_store_source(self):
        preview = preview_pdf(b64encode(synthetic_pdf()).decode())
        first, empty, last = preview["pages"]
        self.assertEqual(first["heading"], "Chapter 1 Inventory")
        self.assertIn("print(stock)", first["text"])
        self.assertTrue(first["warnings"] and empty["warnings"])
        self.assertEqual(last["number"], 3)
        self.assertFalse(server.DB.exists())

    def test_reject_unreadable_encrypted_and_excessive(self):
        for raw in (b"invalid", b"%PDF-1.7\nbad", synthetic_pdf("example")):
            self.assertRaises(Invalid, preview_pdf, b64encode(raw).decode())
        self.assertRaises(Invalid, preview_pdf, "!"*10)
        self.assertRaises(Invalid, preview_pdf, "x"*11_184_813)

    def test_pdf_selected_pages_and_edits_preserve_unicode_and_code(self):
        code = "    if changed:\n        print('🌱')"
        pages = [dict(number=1, heading="第 1 章", text="第 1 章\n一段话"),
                 dict(number=4, printed="ii", edited=True, text=code)]
        for version in (1, 2):
            sid = self.send("importPDF", pages=pages, choice="合成测试")["id"]
            source = server.material(sid)
            self.assertEqual(source["version"], version)
            self.assertEqual(source["spans"][0]["kind"], "heading")
            span = source["spans"][-1]
            self.assertEqual((span["page"], span["printed"], span["edited"]), (4,"ii",True))
            self.assertEqual(source["original"][span["start"]:span["end"]], code)
        uid = self.send("study", target=sid, choice="offline", first=3, last=3)["id"]
        excerpt, = server.classroom(uid)["sources"]
        self.assertEqual((excerpt["page"], excerpt["text"], excerpt["id"]), (4,code,"P3"))

    def test_reject_empty_reversed_or_duplicate_pages(self):
        page = Page(number=1, text="原文")
        for rows in ([], [Page(number=3,text=" ")], [page,page], [Page(number=2,text="一"),page]):
            self.assertRaises(Invalid, assemble, rows)

    def test_search_prioritizes_selection_and_removes_hits(self):
        sid = self.send("import", text="Apple\n\napple\n\n苹果\n\nAPPLE")["id"]
        def query(text):
            return self.send("search", target=sid, text=text, first=4, last=4)["hits"]
        self.assertEqual(query("apple"), [4,2,1])
        self.assertEqual(query("P3"), [3])
        self.assertEqual(server.material(sid)["lastHits"], [3])
        self.assertEqual(query("P5"), [])
        self.assertRaises(Invalid,query," ")
        self.send("deleteSource",target=sid)
        with closing(server.connect()) as db:
            self.assertFalse(db.execute("SELECT * FROM source_hits").fetchall())


class BatchTests(unittest.TestCase):
    def request(self, op, **kwargs):
        return server.pdf(server.PDFRequest(op=op, **kwargs))

    def append(self, raw, **kwargs):
        result = self.request("append", content=b64encode(raw).decode(), **kwargs)
        if "upload" not in kwargs:
            self.addCleanup(self.request, "close", upload=result["upload"])
        return result

    def test_seekable_chunked_pdf_with_desktop_protocol(self):
        from classroom import desktop

        raw = synthetic_pdf()
        part = self.append(raw[:128])
        self.assertEqual(part["offset"], 128)
        self.assertRaises(Invalid, self.append, raw[128:], upload=part["upload"], offset=12)
        end = self.append(raw[128:], **part)
        self.assertEqual(end["offset"], len(raw))
        request = dict(op="read", upload=end["upload"])
        preview = desktop.dispatch("pdf", request | dict(first=3, count=1))
        self.assertEqual(preview["total"], 3)
        self.assertEqual(preview["pages"][0]["text"], "End of chapter")
        self.assertEqual([p["number"] for p in desktop.dispatch("pdf", request)["pages"]], [1, 2, 3])
        self.assertRaises(Invalid, self.request, **request, first=4)
        self.assertRaises(Invalid, self.append, b"more", **end)
        self.request("close", upload=end["upload"])
        self.assertRaises(Invalid, self.request, **request)

    def test_bounded_local_uploads(self):
        from classroom import pdf_uploads

        for raw in (b"bad", b"", b"%PDF-" + b"x" * pdf_uploads.CHUNK):
            self.assertRaises(Invalid, self.append, raw)
        part = self.append(synthetic_pdf())
        self.assertRaises(Invalid, self.request, "append", content="!invalid")
        self.assertRaises(Invalid, self.append, b"extra", upload=part["upload"], offset=pdf_uploads.MAX_BYTES)
        self.assertRaises(Invalid, self.request, "read", upload=uuid4())
        self.assertRaises(ValueError, self.request, "read", count=101)
        self.assertRaises(ValueError, self.request, "read", first=0)
        self.assertRaises(ValueError, self.request, "read", upload="file.pdf")
        self.append(synthetic_pdf())
        self.assertRaises(Invalid, self.append, synthetic_pdf())

    def test_idle_file_closed_and_unavailable(self):
        from classroom import pdf_uploads

        key = self.append(synthetic_pdf())["upload"]
        with patch.object(pdf_uploads, "IDLE_SECONDS", 0):
            pdf_uploads._expire()
        self.assertRaises(Invalid, self.request, "read", upload=key)

    def test_late_pdf_page_keeps_its_real_number(self):
        _, spans = assemble([Page(number=502, text="第 502 页\n\n另一个段落")])
        self.assertEqual([s["page"] for s in spans], [502, 502])

    def test_split_dense_text_keeps_offsets_and_fenced_code(self):
        from classroom.materials import split_source

        text = "测试" * 1500 + "。" + "🌱" * 5000 + "\r\n" + "字" * 1500
        spans = split_source(text)
        self.assertEqual(spans[0]["end"], 3001)
        self.assertTrue(all(0 < s["end"] - s["start"] <= 4000 for s in spans))
        self.assertEqual("".join(text[s["start"]:s["end"]] for s in spans), text)
        code = "```txt\n" + text + "\n```"
        self.assertEqual(split_source(code), [dict(start=0, end=len(code), number=1, kind="code")])
