"""Replay the P15 opening failure across two real Windows processes, with local HTTPS fixtures."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile

SECRET = "synthetic-native-test-only"


def isolate():
    """Called by the disposable runtime before classroom imports its HTTP adapter."""
    import http.client
    from unittest.mock import Mock

    app = Path(__file__).resolve().parents[1]
    if Path(os.environ["ZHISTEP_DB"]) != app / "test-profile/data/classroom.sqlite3":
        raise RuntimeError("Unexpected classroom profile")

    def offline(event, args):
        if event.startswith("socket."):
            raise RuntimeError("Network access disabled")

    sys.addaudithook(offline)
    fixture = json.loads((app / "replies.json").read_text(encoding="utf-8"))

    def connect(host, *, timeout):
        assert host == "api.deepseek.com"
        conn = Mock()
        response = conn.getresponse.return_value
        response.status = 200

        def request(method, path, body=None, headers=None):
            assert headers["Authorization"] == "Bearer " + SECRET
            if (method, path) == ("GET", "/models"):
                action = reply = "models"
            else:
                assert (method, path) == ("POST", "/chat/completions")
                assert (app / "consent").exists()
                payload = json.loads(body)
                system, user = payload["messages"]
                action = system["content"].split("动作 ")[1].split("。")[0]
                data = json.loads(user["content"])
                assert [s["id"] for s in data["sources"]] == ["P15"]
                assert data["sources"][0]["text"] == fixture["text"]
                assert SECRET not in str(payload) and "自写网络小记" not in str(payload)
                assert fixture["text"] not in system["content"]
                assert action in ("plan", "lesson")
                reply = action
                if action == "lesson":
                    assert data["unit"] == fixture["unit"]
                    if not (app / "retry").exists():
                        reply = "invalid"
            with (app / "requests.txt").open("a", encoding="ascii") as log:
                print(action, file=log)
            response.read.return_value = fixture[reply].encode()

        conn.request.side_effect = request
        return conn

    http.client.HTTPSConnection = connect


def check(folder, payload=None):
    import native_check

    if not __debug__:
        raise RuntimeError("P15 regression requires Python assertions")
    sys.path[:0] = [str(native_check.ROOT / "tests"), str(native_check.ROOT)]
    try:
        from test_opening import BOOK, TEXT, UNIT, envelope, lesson
        from classroom.providers import MODEL
    finally:
        del sys.path[:2]

    def prepare(app):
        if (app / "test-profile").exists():
            raise RuntimeError("Expected a clean distribution")
        # Only the temporary copy imports this module. The window never receives the answer fixture.
        shutil.copyfile(__file__, app / "runtime/native_opening_check.py")
        with (app / "runtime/app/classroom/__init__.py").open("a", encoding="utf-8") as module:
            module.write("\nfrom native_opening_check import isolate\nisolate()\n")
        inputs = dict(book=BOOK, key=SECRET, exercise=lesson()["public"]["exercise"])
        (app / "inputs.json").write_text(json.dumps(inputs), encoding="utf-8")
        replies = dict(text=TEXT, unit=UNIT, models=json.dumps({"data": [{"id": MODEL}]}),
                       plan=envelope(dict(units=[UNIT])).decode(), invalid=envelope(lesson(["P1"])).decode(),
                       lesson=envelope(lesson()).decode())
        (app / "replies.json").write_text(json.dumps(replies), encoding="utf-8")

    original_id = None

    def verify(app, restored):
        nonlocal original_id
        database = (app / "test-profile/data/classroom.sqlite3").resolve()
        assert SECRET.encode() not in database.with_name("deepseek.key").read_bytes()
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
            [(uid, raw)] = db.execute("SELECT id, data FROM runs")
            run = json.loads(raw)
            rows = db.execute("""SELECT action, retry, json_extract(data, '$.phase'),
                                       json_extract(data, '$.reason'), json_extract(data, '$.path')
                                FROM calls LEFT JOIN call_details USING(token, seq)
                                ORDER BY calls.rowid""").fetchall()
        expected = [("plan", 0, "persisted", "", ""),
                    ("lesson", 0, "validate", "unknown_source", "public.source_ids"),
                    ("lesson", 1, "validate", "unknown_source", "public.source_ids")]
        assert run["units"] == [UNIT]
        if restored:
            assert uid == original_id
            [step] = run["steps"]
            assert step["lesson"]["item"] == lesson() and not step["events"]
            expected.append(("lesson", 0, "persisted", "", ""))
        else:
            original_id = uid
            assert run["steps"] == []
        assert rows == expected, rows
        requests = (app / "requests.txt").read_text(encoding="ascii").splitlines()
        assert requests == ["models"] + [row[0] for row in expected], requests

    native_check.check(folder, payload or native_check.BUILD / "ZhiStep",
                       driver=native_check.SRC / "OpeningSmoke.cs", prepare=prepare, verify=verify)
    print("PASS native WebView2 P15 (mock HTTPS): one plan, two rejected citations, restart, one retry, one question")


if __name__ == "__main__":
    if os.name != "nt":
        raise SystemExit("Windows required")
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="zhistep-opening-") as tmp:
        check(Path(tmp), args.app)
