"""Replay two trusted, unpacked Windows releases against a disposable offline classroom."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from uuid import uuid4


@contextmanager
def worker(app, db):
    runtime = app.resolve() / "runtime"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DEEPSEEK_", "AI_PROVIDER"))}
    env["ZHISTEP_DB"] = str(db)
    executable = runtime / "python.exe" if os.name == "nt" else sys.executable
    with subprocess.Popen([executable, "-B", "-u", "-X", "utf8", "-m", "classroom.desktop"],
                          cwd=runtime / "app", stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env) as proc:
        def request(path, **data):
            message = dict(id=str(uuid4()), path=path)
            if data:
                message["cmd"] = dict(token=str(uuid4()), **data)
            proc.stdin.write(json.dumps(message).encode()+b"\n")
            proc.stdin.flush()
            reply = json.loads(proc.stdout.readline())
            assert reply["id"] == message["id"] and reply["status"] == 200, reply
            return reply["data"]

        try:
            yield request
        finally:
            proc.stdin.close()
            assert proc.wait(timeout=10) == 0


def exercise(previous, current, folder):
    db = folder / "隔离升级.sqlite3"
    with worker(previous, db) as old:
        text = "# 合成示例\n余数练习\n\nv = 15\nv -= 3\nprint(v)\n\n每集满9枚印章可兑换一张书签。"
        sid = old("action", action="import", choice="版本检查", text=text)["id"]
        uid = old("action", action="study", target=sid, choice="offline", first=3, last=4)["id"]
        path = "run/" + uid
        for action, fields in [
            ("plan", {}), ("teach", dict(order=[0,1], goals=["余额","兑换"])),
            ("submit", dict(text="12")), ("next", {}), ("hint", {}),
            ("draft", dict(text="未完成的推断 🌱")), ("pause", {}),
        ]:
            old("action", action=action, target=uid, revision=old(path)["revision"], **fields)
        before = old(path)
        plan = old("planner")
        key = next(p["id"] for p in plan["points"] if p.get("location") == "P4")
        old("action",action="pointRule",choice=key,revision=plan["revision"],
            text=json.dumps(dict(override="S",locked=True)))
        name = old("action",action="backup")["backup"]

    for snapshot in (db, folder / "backups" / name):
        with worker(current, snapshot) as new:
            assert new("source/"+sid)["original"] == text
            restored = new(path)
            for field in ("revision","number","draft","paused","hintLevel","evidence","task","sources"):
                assert restored[field] == before[field],field
            point = next(p for p in new("planner")["points"] if p["id"] == key)
            assert point["locked"] and point["level"] == "S"
            for action, fields in [("resume", {}), ("submit",dict(text="3张")), ("next",{})]:
                new("action",action=action,target=uid,revision=new(path)["revision"],**fields)
            assert new(path)["finished"] and new(path)["evidence"][1]["events"][-1]["assisted"]
            fresh = new("action",action="revisit",target=uid,choice=key,first=1)["id"]
            new("action",action="teach",target=fresh,revision=0,order=[0],goals=["兑换"])
            assert new("run/"+fresh)["blind"]
            assert new(path)["evidence"][0] == before["evidence"][0]
            if snapshot == db:
                copies = new("action", action="backups")["items"]
                assert any(item["name"] == name for item in copies)
                preview = new("action", action="previewBackup", choice=name)
                assert preview["sources"] == 1 and preview["runs"] == 1
                undo = new("action", action="restoreBackup", target=preview["key"], consent=True)
                recovered = new(path)
                assert recovered["draft"] == before["draft"] and recovered["paused"]
                assert recovered["evidence"] == before["evidence"]
                previous_state = new("action", action="previewBackup", choice=undo["backup"])
                new("action", action="restoreBackup", target=previous_state["key"], consent=True)
                assert new(path)["finished"] and new("run/"+fresh)["blind"]
                print("PASS in-app restore of legacy snapshot and reversal via automatic safety copy")
    print("PASS offline upgrade from previous package and its backup, evidence, lock, draft and review")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("previous", type=Path, help="Trusted unpacked 0.6.0 or newer application directory")
    parser.add_argument("--current", type=Path, default=Path(__file__).resolve().parents[1]/"build/windows/ZhiStep")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        exercise(args.previous, args.current, Path(folder))
