"""Read just Word's main body. No Office, external links, macros or extracted files."""
from io import StringIO
import re
from xml.parsers import expat
from zipfile import BadZipFile, ZipFile
import zlib

from .engine import Invalid, require

XML_BYTES = 24 * 1024**2
MAIN = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
STRICT = "http://purl.oclc.org/ooxml/wordprocessingml/main"


def extract(stream, limit):
    output, headings, warnings = StringIO(), [], []
    stack = []
    row = paragraph = None

    def reject(*args):
        raise Invalid("DOCX 含不支持的外部定义，请另存为常规 DOCX。")

    def local(name):
        uri, _, tag = name.partition(" ")
        return tag if uri in (MAIN, STRICT) else ""

    def start(name, attributes):
        nonlocal row, paragraph
        tag = local(name)
        stack.append(tag)
        require(len(stack) < 128, "DOCX 嵌套过深，请另存正文。")
        if "body" not in stack or "del" in stack or "drawing" in stack[:-1]:
            return
        if tag in ("drawing", "pict", "object") and not warnings:
            warnings.append("未导入图片和嵌入对象，可另行粘贴文字。")
        if tag == "p":
            paragraph = (output.tell(), False)
        elif tag == "pStyle" and paragraph is not None:
            value = next((v for name, v in attributes.items() if local(name) == "val"), "")
            if re.fullmatch(r"(?i)(?:heading|标题)\s*[1-9]|title", value):
                paragraph = (paragraph[0], True)
        elif tag in ("tab", "br", "cr") and paragraph is not None:
            output.write("\t" if tag == "tab" else "\n")
        elif tag == "tr":
            row = True
        elif tag == "tc":
            if row is False:
                output.write("\t")
            row = False

    def content(text):
        if stack[-1:] == ["t"] and paragraph is not None and "del" not in stack and "drawing" not in stack:
            output.write(text)
            require(output.tell() <= limit, "DOCX 正文过长，请按章节导入。")

    def end(name):
        nonlocal row, paragraph
        tag = stack.pop()
        if "body" not in stack or "del" in stack or "drawing" in stack:
            return
        if tag == "p" and paragraph is not None:
            before, heading = paragraph
            if output.tell() > before:
                if heading and row is None:
                    headings.append(before)
                output.write("\n\n" if row is None else "\n")
            paragraph = None
        elif tag == "tc" and row is not None and output.tell():
            # Drop only the generated paragraph terminator at the end of a cell.
            end = output.tell()
            output.seek(end - 1)
            if output.read(1) == "\n":
                output.seek(end - 1)
                output.truncate()
        elif tag == "tr":
            row = None
            output.write("\n\n")

    parser = expat.ParserCreate(namespace_separator=" ")
    parser.StartDoctypeDeclHandler = reject
    parser.ExternalEntityRefHandler = reject
    parser.StartElementHandler = start
    parser.CharacterDataHandler = content
    parser.EndElementHandler = end
    try:
        with ZipFile(stream) as archive:
            parts = [item for item in archive.infolist() if item.filename == "word/document.xml"]
            require(len(parts) == 1, "未找到唯一的 DOCX 正文。")
            require(parts[0].file_size <= XML_BYTES, "DOCX 正文结构过大，请按章节导入。")
            with archive.open(parts[0]) as body:
                while chunk := body.read(64 * 1024):
                    parser.Parse(chunk, False)
                    require(output.tell() <= limit, "DOCX 正文过长，请按章节导入。")
                parser.Parse(b"", True)
    except (BadZipFile, RuntimeError, expat.ExpatError, ValueError, zlib.error, LookupError, OSError):
        raise Invalid("无法读取 DOCX，请检查是否加密或损坏，或直接粘贴正文。") from None
    text = output.getvalue()
    require(text.strip(), "DOCX 没有可读文字，图片请另行补贴正文。")
    return text.encode("utf-8"), headings, warnings
