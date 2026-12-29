"""Short-lived local worker. Read PDF bytes on stdin and return plain text only."""
from io import BytesIO
import json
import logging
import re
import sys

MAX_PAGES = 100
MAX_CHARS = 180_000


def extract(raw, start=1, count=None):
    from pypdf import PdfReader

    reader = PdfReader(BytesIO(raw) if isinstance(raw, bytes) else raw, strict=False)
    if reader.is_encrypted:
        return {"error": "不支持加密 PDF。请改用有权复制的文字。"}
    total = len(reader.pages)
    if not 1 <= total <= 100_000:
        return {"error": "请选择有正文且不超过 10 万页的 PDF。"}
    if count is None and total > MAX_PAGES:
        return {"error": "请从资料库重新选择文件，按页分批读取。"}
    if not 1 <= start <= total or (count is not None and not 1 <= count <= MAX_PAGES):
        return {"error": f"页码超出范围。请从第 1–{total} 页开始，每次最多 100 页。"}
    result = []
    size = 0
    for number in range(start, min(total + 1, start + (count or MAX_PAGES))):
        page = reader.pages[number - 1]
        warnings = []
        text = ""
        try:
            text = page.extract_text(extraction_mode="layout", layout_mode_space_vertically=False)
            text = "\n".join(line.rstrip() for line in text.splitlines()).strip("\n")
            text = re.sub(r"[\x00-\x08\x0b-\x1f\ufffd\ud800-\udfff]", "\ufffd", text)
            if "\ufffd" in text or "(cid:" in text or re.search(r"[\ue000-\uf8ff]", text):
                warnings.append("可能有乱码，请核对字符")
            if re.search(r"\S {3,}\S|\t|\|.+\|", text):
                warnings.append("可能有表格或多栏，请核对阅读顺序")
            if re.search(r"(?m)^\s*(def |class |#include|for |if |return )|[=;{}]|\w+\(", text):
                warnings.append("请核对代码缩进与换行")
            if "/Resources" in page and page["/Resources"].get("/XObject"):
                warnings.append("可能有图片或图形，文字预览未保留图像")
        except Exception:
            warnings.append("版式解析不完整，请逐行核对")
        if not text.strip():
            warnings.append("可能是扫描页或空页，未提取到文字")
        size += len(text)
        if size > MAX_CHARS:
            if count is not None and result:
                break
            return {"error": "文字超过 18 万字，请换一个起始页或粘贴部分正文。"}
        # A heading is a suggestion only. Never turn it into a fabricated source quotation.
        first = next((line.strip() for line in text.splitlines() if line.strip()), "")
        heading = first if len(first) <= 80 and re.match(r"^(第.+[章节篇]|\d+(\.\d+)*\s|Chapter\s|#\s)", first, re.I) else ""
        result.append(dict(number=number, text=text, warnings=warnings, heading=heading))
    return {"pages": result, "total": total}


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    try:
        if len(sys.argv) == 3:
            # The local temporary file is seekable. Do not duplicate it in memory.
            data = extract(sys.stdin.buffer, int(sys.argv[1]), int(sys.argv[2]))
        else:
            data = extract(sys.stdin.buffer.read())
    except Exception:
        data = {"error": "无法读取 PDF，请检查文件是否完整，或粘贴正文。"}
    print(json.dumps(data))
