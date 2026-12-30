"""End-to-end local book import via the desktop RPC, with synthetic documents only."""
from base64 import b64encode
from contextlib import closing
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile, ZIP_DEFLATED

from pypdf import PdfReader, PdfWriter

from classroom import desktop, server
from classroom.engine import Invalid
from scripts.pdf_fixture import synthetic_pdf


def docx(content, declaration=""):
    data = BytesIO()
    with ZipFile(data, "w", compression=ZIP_DEFLATED) as file:
        xml = (declaration + '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
               '<w:body>' + content + '</w:body></w:document>')
        file.writestr("word/document.xml", xml.encode())
    return data.getvalue()


def many_pages():
    writer = PdfWriter()
    pages = PdfReader(BytesIO(synthetic_pdf())).pages
    for _ in range(34):
        for page in pages:
            writer.add_page(page)
    stream = BytesIO()
    writer.write(stream)
    return stream.getvalue()


class BookTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())) / "随堂练习"
        self.enterContext(patch.object(server, "DB", self.root / "study.db"))

    def request(self, op, **payload):
        return desktop.dispatch("books", dict(op=op, **payload))

    def load(self, data, name="示例.md", **kw):
        upload = {}
        for i in range(0, len(data), 400_000):
            content = b64encode(data[i:i+400_000]).decode("ascii")
            upload = self.request("append", content=content, **upload)
        return self.request("seal", name=name, **upload, **kw)

    def advance(self, job):
        return self.request("batch", target=job["id"], cursor=job["cursor"])

    def complete(self, job):
        for _ in range(100):
            if job["state"] != "pending":
                break
            job = self.advance(job)
        self.assertEqual(job["state"], "done", job)
        return job

    def test_first_batch_early_resume_pause_and_delete(self):
        raw = many_pages()
        job = self.load(raw, "网络基础.pdf")
        partial = self.advance(job)
        self.assertEqual(partial["total"], 102)
        self.assertLess(partial["cursor"], 102)
        first = server.material(partial["id"])
        self.assertIn("print(stock)", first["original"])
        self.assertEqual(self.advance(job)["cursor"], partial["cursor"])
        self.request("pause", target=job["id"])
        self.assertEqual(self.advance(partial)["state"], "paused")
        saved, = self.request("list")["jobs"]
        self.assertEqual(saved["cursor"], partial["cursor"])
        job = self.complete(self.request("resume", target=saved["id"]))
        final = server.material(job["id"])
        self.assertEqual(len(server.home()["sources"]), 1)
        self.assertEqual(job["skipped"], 34)
        self.assertEqual(final["spans"][:len(first["spans"])], first["spans"])
        pages = {s["page"] for s in final["spans"]}
        self.assertEqual(pages, {i for i in range(1, 103) if i % 3 != 2})
        self.assertEqual(self.load(raw, "网络基础.pdf")["id"], job["id"])
        self.assertEqual(len(server.home()["sources"]), 1)
        server.act(server.Command(action="deleteSource", target=job["id"], token=uuid4()))
        self.assertEqual(self.request("list")["jobs"], [])
        self.assertEqual(server.home()["sources"], [])

    def test_text_same_name_distinct_content_and_precise_unicode(self):
        sentence = "   🌱 例题。  \r\n"
        code = "\r\n```py\r\n    print('课')\r\n```\r\n"
        text = "# 例子\r\n" + (sentence * 15000) + code + (sentence * 15000)
        job = self.complete(self.load(text.encode("utf-8-sig")))
        first = server.material(job["id"])
        self.assertEqual(first["original"], text)
        spans = first["spans"]
        self.assertEqual([s["number"] for s in spans], list(range(1, len(spans)+1)))
        block, = [s for s in spans if s["kind"] == "code"]
        self.assertEqual(text[block["start"]:block["end"]], code[2:])
        other = self.complete(self.load("同名的另一本书".encode()))
        self.assertNotEqual(job["id"], other["id"])
        self.assertNotEqual(job["name"], other["name"])
        with closing(server.connect()) as db:
            catalog = server.roadmap.chapters.catalog(db)
        self.assertEqual({c["sourceId"] for c in catalog}, {job["id"], other["id"]})

    def test_docx_heading_table_code_and_image(self):
        raw = docx("""
            <w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>算法</w:t></w:r></w:p>
            <w:p><w:r><w:tab/><w:t>if ready:</w:t><w:br/><w:t xml:space="preserve">    run()</w:t></w:r></w:p>
            <w:tbl><w:tr><w:tc><w:p><w:r><w:t>键</w:t></w:r></w:p></w:tc>
                <w:tc><w:p><w:r><w:t>值</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
            <w:p><w:r><w:drawing/></w:r></w:p>
        """)
        job = self.complete(self.load(raw, "算法.docx"))
        source = server.material(job["id"])
        self.assertIn("键\t值", source["original"])
        self.assertIn("\tif ready:\n    run()", source["original"])
        self.assertEqual(source["spans"][0]["kind"], "heading")
        self.assertIn("图片", str(job["warnings"]))

    def test_pdf_range_identity(self):
        data = synthetic_pdf()
        one = self.complete(self.load(data, "章节.pdf", first=1, last=1))
        three = self.complete(self.load(data, "章节.pdf", first=3, last=3))
        self.assertEqual(self.load(data, "章节.pdf", first=1, last=1)["id"], one["id"])
        self.assertNotEqual(one["id"], three["id"])
        self.assertEqual(server.material(three["id"])["spans"][0]["page"], 3)


    def test_cancel_reselect_and_resume_without_reauthorizing(self):
        from classroom import books
        raw = ("内容。\r\n" * 50000).encode()
        job = self.advance(self.load(raw, "课程.txt"))
        self.assertEqual(job["state"], "pending")
        before = server.material(job["id"])
        cancelled = self.request("cancel", target=job["id"])
        self.assertFalse(books._stage(job["id"]).exists())
        self.assertEqual(cancelled["state"], "cancelled")
        self.assertEqual(self.advance(job)["cursor"], job["cursor"])
        again = self.load(raw, "课程.txt")
        self.assertEqual(again["cursor"], job["cursor"])
        self.assertEqual(again["id"], job["id"])
        server.act(server.Command(token=uuid4(), action="range", target=job["id"], first=1, last=2))
        final = server.material(self.complete(again)["id"])
        self.assertEqual((final["first"], final["last"]), (1, 2))
        self.assertEqual(final["original"], raw.decode())
        self.assertEqual(before["spans"], final["spans"][:len(before["spans"])])
        self.assertEqual(server.home()["runs"], [])

    def test_rejected_inputs_and_failed_recovery(self):
        from classroom import books
        self.assertRaises(ValueError, self.request, "append", offset=books.PDF_BYTES+1)
        self.assertRaises(Invalid, self.load, b"hello", "../test.txt")
        self.assertRaises(Invalid, self.load, b"broken", "bad.docx")
        self.assertRaises(Invalid, self.load, docx("<w:p/>", '<!DOCTYPE test [<!ENTITY a "b">]>'), "bad.docx")
        self.assertRaises(Invalid, self.request, "append", content="!not base64")
        for data, name in ((b"\xff\xff", "bad.md"), (b"%PDF-\ntruncated", "bad.pdf"),
                           (synthetic_pdf("secret"), "locked.pdf")):
            job = self.advance(self.load(data, name))
            self.assertEqual(job["state"], "failed")
            self.assertTrue(job["error"])
            self.assertEqual(job["cursor"], 0)
            self.request("cancel", target=job["id"])
        self.assertEqual(server.home()["sources"], [])
        job = self.load(b"local text", "input.txt")
        books._stage(job["id"]).write_bytes(b"unexpected")
        failed = self.advance(job)
        self.assertEqual(failed["state"], "failed")
        self.assertTrue(self.complete(self.load(b"local text", "input.txt"))["ready"])
        self.assertEqual(server.material(job["id"])["original"], "local text")

    def test_long_code_preserved_and_fit_for_class(self):
        code = "```python\n" + "    arr.append(1)\n"*2000 + "```\n"
        result = self.complete(self.load(code.encode()))
        source = server.material(result["id"])
        self.assertEqual(source["original"], code)
        self.assertTrue(all(s["kind"] == "codePart" and s["end"]-s["start"] <= 6000 for s in source["spans"]))
        self.assertEqual("".join(code[s["start"]:s["end"]] for s in source["spans"]), code)

    def test_course_collection_preserves_origins_and_versions(self):
        markdown = self.complete(self.load("循环\n\n缩进".encode()))
        pdf = self.complete(self.load(synthetic_pdf(), "练习.pdf"))
        request = dict(members=[markdown["id"], pdf["id"]], name="我的课程")
        course = self.request("combine", **request)
        self.assertEqual(self.request("combine", **request), course)
        self.assertRaises(Invalid, self.request, "combine", members=[markdown["id"]]*2)
        self.assertRaises(Invalid, self.request, "combine", members=[course["id"], pdf["id"]])
        server.act(server.Command(token=uuid4(), action="deleteSource", target=pdf["id"]))
        material = server.material(course["id"])
        self.assertEqual(material["spans"][0]["document"], 1)
        last = material["spans"][-1]
        self.assertEqual((last["document"], last["page"], last["documentSpan"]), (2, 3, 3))
        self.assertEqual(material["original"][last["start"]:last["end"]], "End of chapter")
