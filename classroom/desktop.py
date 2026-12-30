"""ZhiStep desktop worker. Read one local RPC per line and exit on window EOF."""
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
import json
import sqlite3
import sys
from uuid import UUID

from pydantic import ValidationError
from fastapi.responses import JSONResponse

from . import providers, server
from .engine import Invalid


def dispatch(path, cmd=None):
    if path == "model":
        return providers.change_model(cmd, server.DB.parent)
    if path == "books":
        return server.books.handle(server.books.BookRequest.model_validate(cmd))
    if path == "pdf":
        return server.pdf(server.PDFRequest.model_validate(cmd))
    if path == "action":
        return server.act(server.Command.model_validate(cmd))
    if cmd is not None:
        raise ValueError("unexpected command")
    if path == "planner":
        return server.planner_view()
    if path == "roadmap":
        return server.roadmap_view()
    if path == "home":
        return server.home()
    kind, _, raw = path.partition("/")
    if kind in ("run", "source"):
        return {"run": server.classroom, "source": server.material}[kind](UUID(raw))
    raise ValueError("unknown path")


def response(line):
    ident = None
    try:
        message = json.loads(line)
        if not isinstance(message, dict) or not isinstance(message.get("id"), str):
            raise ValueError("missing id")
        ident = message["id"]
        limit = 11_200_000 if message.get("path") == "pdf" else 3_000_000
        if len(line) > limit or not isinstance(message.get("path"), str):
            raise ValueError("bad request")
        result = dispatch(message["path"], message.get("cmd"))
        if isinstance(result, JSONResponse):
            return dict(id=ident, status=result.status_code, data=json.loads(result.body))
        return dict(id=ident, status=200, data=result)
    except Invalid as exc:
        status, error = 400, str(exc)
    except (ValueError, ValidationError):
        status, error = 400, "请检查输入内容及长度。"
    except (sqlite3.Error, OSError):
        status, error = 503, "无法打开知阶的本地数据，请检查目录权限和可用空间。"
    except Exception:
        status, error = 500, "课堂遇到异常，请重新打开知阶。"
    return dict(id=ident, status=status, data=dict(error=error))


if __name__ == "__main__":
    output = Lock()

    def handle(raw):
        reply = json.dumps(response(raw), ensure_ascii=True, allow_nan=False)
        with output:
            print(reply, flush=True)

    with ThreadPoolExecutor(max_workers=6) as pool:
        for raw in sys.stdin.buffer:
            pool.submit(handle, raw)
