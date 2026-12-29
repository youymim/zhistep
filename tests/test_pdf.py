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
