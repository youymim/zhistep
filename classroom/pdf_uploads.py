"""Short-lived local PDF files shared by the desktop and browser transports."""
import base64
from dataclasses import dataclass, field
from tempfile import TemporaryFile
from threading import Lock, Timer
from time import monotonic
from typing import BinaryIO, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from .engine import Invalid, require
from .materials import preview_pdf, read_pdf

MAX_BYTES = 512 * 1024**2
CHUNK = 2 * 1024**2
IDLE_SECONDS = 10 * 60


class PDFRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    op: Literal["preview", "append", "read", "close"] = "preview"
    content: str = Field(default="", max_length=11_184_812)
    upload: UUID | None = None
    offset: int = Field(default=0, ge=0, le=MAX_BYTES, strict=True)
    first: int = Field(default=1, ge=1, le=100_000, strict=True)
    count: int = Field(default=20, ge=1, le=100, strict=True)


@dataclass
class Pending:
    stream: BinaryIO = field(default_factory=TemporaryFile)
    touched: float = field(default_factory=monotonic)
    sealed: bool = False


_pending: dict[UUID, Pending] = {}
_lock = Lock()
_timer = None


def _close(key):
    item = _pending.pop(key, None)
    if item:
        item.stream.close()


def _expire():
    global _timer
    with _lock:
        _timer = None
        for key, item in list(_pending.items()):
            if monotonic() - item.touched >= IDLE_SECONDS:
                _close(key)
        if _pending:
            _schedule_cleanup()


def _schedule_cleanup():
    global _timer
    delay = min(item.touched for item in _pending.values()) + IDLE_SECONDS - monotonic()
    _timer = Timer(max(1, delay), _expire)
    _timer.daemon = True
    _timer.start()


def _append(payload):
    require(len(payload.content) <= 4 * ((CHUNK + 2) // 3), "请按每次最多 2 MiB 读取 PDF。")
    try:
        chunk = base64.b64decode(payload.content, validate=True)
    except ValueError:
        raise Invalid("无法解码 PDF 分块。") from None
    require(0 < len(chunk) <= CHUNK, "请按每次最多 2 MiB 读取 PDF。")
    require(payload.offset + len(chunk) <= MAX_BYTES, "PDF 超过 512 MiB，请先另存所需章节。")
    key = payload.upload
    if key is None:
        require(payload.offset == 0 and chunk.startswith(b"%PDF-"), "文件不是有效 PDF。")
        require(len(_pending) < 2, "请先关闭其他 PDF 预览，再重新选择文件。")
        key = uuid4()
        _pending[key] = Pending()
        if _timer is None:
            _schedule_cleanup()
    item = _get(key)
    require(not item.sealed and item.stream.tell() == payload.offset, "PDF 分块顺序有误，请重新选择文件。")
    try:
        item.stream.write(chunk)
        item.touched = monotonic()
        return {"upload": str(key), "offset": item.stream.tell()}
    except OSError:
        _close(key)
        raise


def _get(key):
    require(key in _pending, "本机 PDF 预览已结束，请重新选择文件。")
    return _pending[key]


def handle_pdf(payload):
    # Serializing file access also bounds simultaneous PDF extraction workers.
    with _lock:
        try:
            if payload.op == "preview":
                # The original one-shot base64 API remains available.
                return preview_pdf(payload.content)
            if payload.op == "append":
                return _append(payload)
            require(payload.upload and not payload.content)
            if payload.op == "close":
                _close(payload.upload)
                return {}
            item = _get(payload.upload)
            item.sealed = True
            item.stream.seek(0)
            item.touched = monotonic()
            return read_pdf(item.stream, payload.first, payload.count)
        except OSError:
            raise Invalid("无法暂存 PDF，请检查本机临时目录和可用空间。") from None
