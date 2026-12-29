"""In-memory synthetic PDF for browser, desktop and unit tests. No external files."""
from io import BytesIO

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject


def synthetic_pdf(password=None):
    writer = PdfWriter()
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    for lines in (["Chapter 1 Inventory", "stock = 24", "stock -= 7", "print(stock)"], [], ["End of chapter"]):
        page = writer.add_blank_page(width=360, height=500)
        if not lines:
            continue
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        stream = DecodedStreamObject()
        code = "BT /F1 12 Tf 18 TL 20 450 Td " + " T* ".join(f"({s}) Tj" for s in lines) + " ET"
        stream.set_data(code.encode("ascii"))
        page[NameObject("/Contents")] = stream
    if password:
        writer.encrypt(password)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()

def check_pdf(page, expect):
    page.locator("#upload").set_input_files(
        {"name":"example.pdf", "mimeType":"application/pdf", "buffer":synthetic_pdf()})
    pages = page.locator(".pdfPage")
    expect(pages).to_have_count(3,timeout=15000)
    expect(pages.nth(1)).to_contain_text("扫描页")
    expect(pages.nth(1).locator("input[type=checkbox]")).not_to_be_checked()
    pages.first.locator(".printed").fill("iii")
    pages.nth(1).locator("textarea").fill("手动补录 🌱 <img src=x>")
    page.locator('[data-do="savePDF"]').click()
    expect(page.locator("#P2")).to_contain_text("印刷页 iii")
    expect(page.locator("#P3")).to_contain_text("已校订")
    expect(page.locator("#P3 img")).to_have_count(0)
    page.locator("#query").fill("stock")
    page.locator('[data-do="find"]').click()
    page.locator('#hits [data-value="2"]').click()
    expect(page.locator(".located")).to_contain_text("print(stock)")
    page.locator('#P2 [data-do="onlySpan"]').click()
    expect(page.locator("#first")).to_have_value("2")
    expect(page.locator("#last")).to_have_value("2")
    expect(page.locator("#hits")).to_contain_text("命中 1 段")
    print("PASS synthetic PDF, scan warning, edits, printed page, local search and selection")
