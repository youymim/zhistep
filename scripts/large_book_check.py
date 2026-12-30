"""Opt-in local 513 MiB PDF boundary test. Writes a real file in a disposable profile."""
from base64 import b64encode
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pdf_fixture import synthetic_pdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from classroom import books, desktop, server


def check():
    # Padding comments precede the xref section. No object offset or page text is changed.
    raw = synthetic_pdf()
    xref = int(raw.split(b"startxref\n")[1].splitlines()[0])
    pad = (b"%" + b"x" * 254 + b"\n") * 2048
    repeat = 513 * 2
    after = raw[xref:].replace(b"startxref\n" + str(xref).encode(),
                               b"startxref\n" + str(xref + len(pad)*repeat).encode())
    with TemporaryDirectory() as tmp, patch.object(server, "DB", Path(tmp) / "合成教材" / "local.db"):
        def command(op, **fields):
            return desktop.dispatch("books", dict(op=op, **fields))

        upload = command("append", content=b64encode(raw[:xref]).decode())
        block = b64encode(pad).decode()
        for _ in range(repeat):
            upload = command("append", content=block, **upload)
        upload = command("append", content=b64encode(after).decode(), **upload)
        assert upload["offset"] > 512 * 1024**2
        job = command("seal", name="自写资料.pdf", **upload)
        assert books._stage(job["id"]).stat().st_size == upload["offset"]
        final = command("batch", target=job["id"], cursor=job["cursor"])
        assert (final["state"], final["total"], final["skipped"]) == ("done", 3, 1), final
        assert not books._stage(job["id"]).exists()
        assert "print(stock)" in server.material(job["id"])["original"]
        print(f"PASS actual {upload['offset']:,} bytes, local desktop RPC, 3 pages, 1 blank skipped, cache removed")


if __name__ == "__main__":
    check()
