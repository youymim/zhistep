"""Isolated browser checks for large PDF and UTF-8 files. All inputs are synthetic."""
from io import BytesIO
import os
from pathlib import Path
import shutil
import socket
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright
from pypdf import PdfReader, PdfWriter

from browser_check import fit, press, serve
from pdf_fixture import synthetic_pdf


def book():
    writer = PdfWriter()
    for _ in range(100):
        writer.add_blank_page(width=360, height=500)
    writer.append(PdfReader(BytesIO(synthetic_pdf())))
    # Exercise multiple requests without adding millions of visible characters.
    writer.add_attachment("sample.bin", b"x" * (9 * 1024**2))
    stream = BytesIO()
    writer.write(stream)
    return stream.getvalue()


def check_pdf_batches(page):
    page.locator("#upload").set_input_files(
        {"name": "课程.pdf", "mimeType": "application/pdf", "buffer": book()})
    expect(page.locator(".pdfPage")).to_have_count(20, timeout=30000)
    expect(page.locator("dialog")).to_contain_text("共 103 页")
    fit(page)
    page.locator("#pdfFirst").fill("101")
    page.locator("#pdfCount").fill("1")
    press(page, "按页读取")
    expect(page.locator(".pdfPage")).to_have_count(1)
    expect(page.locator(".pdfPage textarea")).to_have_value("Chapter 1 Inventory\nstock = 24\nstock -= 7\nprint(stock)")
    press(page, "保存并读下一批")
    expect(page.locator("#pdfStatus")).to_contain_text("已保存")
    expect(page.locator(".pdfPage")).to_contain_text("文件第 102 页")
    press(page, "下一批")
    expect(page.locator(".pdfPage")).to_contain_text("文件第 103 页")
    press(page, "确认所选页并保存")
    expect(page.locator("#P1")).to_contain_text("文件第 103 页")
    page.locator(".back").click()
    expect(page.locator('[data-do="source"]')).to_have_count(2)
    page.locator('[data-do="source"]').last.click()
    expect(page.locator("#P2")).to_contain_text("文件第 101 页")
    page.locator(".back").click()
    print("PASS 9 MiB / 103 pages, jump, save-and-continue, page metadata")


def check_text_batches(page, base):
    head = "算" * 199_999
    code = "\r\n\r\n```python\r\nprint('多字节')\r\n```\r\n"
    text = head + "🌱" + code + "缓存。" * 50_000
    assert len(text.encode()) > 800_000
    page.locator("#upload").set_input_files(
        {"name": "课程.md", "mimeType": "text/markdown", "buffer": text.encode("utf-8-sig")})
    expect(page.locator("#textBatches")).to_contain_text("第 1 / 2 批", timeout=10000)
    assert page.locator("#material").input_value() == head
    fit(page)
    page.locator("#batchIndex").fill("2")
    press(page, "跳转")
    expect(page.locator("#textBatches")).to_contain_text("第 2 / 2 批")
    press(page, "上一批")
    press(page, "保存并读下一批")
    expect(page.locator("#textBatches")).to_contain_text("已保存")
    press(page, "保存并预览")
    expect(page.locator(".snippet pre")).to_contain_text("多字节")
    page.locator(".back").click()
    sources = page.locator('[data-do="source"]')
    expect(sources).to_have_count(4)
    data = [page.request.get(base + "/api/source/" + sources.nth(i).get_attribute("data-value")).json()
            for i in [1, 0]]
    assert "".join(row["original"] for row in data) == text
    assert all(s["end"] - s["start"] <= 4000 for row in data for s in row["spans"])
    print("PASS >800 kB TXT/Markdown, batch navigation, CRLF and Unicode round trip, fenced code")


def main():
    with TemporaryDirectory() as directory, sync_playwright() as playwright:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        with serve(Path(directory) / "study.db", port) as base:
            executable = os.getenv("CHROMIUM_PATH") or shutil.which("chromium")
            browser = playwright.chromium.launch(executable_path=executable)
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("request", lambda request: errors.append(request.url) if not request.url.startswith(base) else None)
            page.goto(base + "/#library")
            check_pdf_batches(page)
            check_text_batches(page, base)
            assert not errors, errors
            browser.close()


if __name__ == "__main__":
    main()
