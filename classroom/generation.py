"""Reserve each call before I/O. Never hold a database lock while waiting for a model."""
import json
import time
from hashlib import sha256

from jsonschema import ValidationError
from contracts import messages, validate
from .engine import Invalid, require
from .pricing import CENT, estimate, limits
from .providers import DeepSeekProvider, FakeProvider, MODEL, TransportError

SCHEMA = """
CREATE TABLE IF NOT EXISTS calls(
    token TEXT, seq INTEGER, target TEXT, revision INTEGER, action TEXT, model TEXT,
    prompt TEXT, retry INTEGER, started REAL, ms INTEGER, status TEXT,
    input INTEGER, output INTEGER, reserved INTEGER, PRIMARY KEY(token, seq)
);
CREATE INDEX IF NOT EXISTS calls_target ON calls(target);
"""


def usage(db, run):
    rows = db.execute("""SELECT action,model,prompt,retry,ms,status,input,output,reserved
                         FROM calls WHERE target=? ORDER BY rowid""", (run["id"],)).fetchall()
    options = limits(run)
    remote = run["provider"] == "deepseek"
    known = remote and options["prices"] and all(row[1] == MODEL for row in rows)
    total = sum(row[-1] for row in rows)
    return dict(**options, limit=run["limit"], budget=run["budget"],
                reserved=total / CENT if known else None,
                warning=bool(known and total * 100 >= run["budget"] * CENT * options["warnAt"]),
                calls=[dict(action=a, model=m, prompt=p, retry=r, ms=t, status=s,
                            input=i, output=o, cost=amount / CENT if known else None)
                       for a, m, p, r, t, s, i, o, amount in rows])


def check_revision(db, run):
    if run.get("roadmap"):
        row = db.execute("SELECT data FROM roadmaps WHERE id=? AND slot='draft'", (run["id"],)).fetchone()
        job = json.loads(row[0]) if row else None
        require(job and not job["stopped"] and job["revision"] == run["revision"],
                "规划已更新或取消，本次结果已丢弃。")
        return
    row = db.execute("SELECT data FROM runs WHERE id=?", (run["id"],)).fetchone()
    require(row and json.loads(row[0])["revision"] == run["revision"],
            "课堂已更新，本次结果已丢弃。请刷新确认进度。")


class Generation:
    def __init__(self, db, run, cmd, directory, preflight=None):
        self.db, self.run, self.cmd = db, run, cmd
        self.preflight = preflight
        self.options = limits(run)
        self.provider = (DeepSeekProvider(self.options["maxOutput"], self.options["timeout"], directory=directory)
                         if run["provider"] == "deepseek" else FakeProvider())
        self.seq = 0

    def reserve(self, action, prompt, retry):
        db, run, cmd = self.db, self.run, self.cmd
        remote = run["provider"] == "deepseek"
        if remote:
            require(cmd.consent, "请先确认本次外发内容及费用。")
        # Budget assuming at most one input token per UTF-8 byte plus framing.
        size = sum(len(m["content"].encode()) for m in prompt) + 512
        if remote:
            require(self.options["prices"], "费率未知，只显示用量，已暂停新的计费请求。")
        charge = estimate(self.options["prices"], size, self.options["maxOutput"]) if remote else 0
        version = sha256(prompt[0]["content"].encode()).hexdigest()[:12]
        with db:
            db.execute("BEGIN IMMEDIATE")
            check_revision(db, run)
            if self.preflight:
                self.preflight()
            if not self.seq:
                require(not db.execute("SELECT 1 FROM calls WHERE token=?", (str(cmd.token),)).fetchone(),
                        "该请求已处理，请刷新核对用量。")
            require(not db.execute("""SELECT 1 FROM calls WHERE target=? AND revision=?
                AND status='waiting' AND started>?""", (run["id"], run["revision"],
                                                       time.time() - self.options["timeout"] - 10)).fetchone(),
                    "已有生成任务，请稍候。")
            count, total, unknown = db.execute(
                "SELECT COUNT(*),COALESCE(SUM(reserved),0),SUM(model!=?) FROM calls WHERE target=?",
                (MODEL, run["id"])).fetchone()
            if remote:
                require(not unknown, "历史模型费率未知，已暂停新的计费请求。")
                if cmd.action == "recheck" and action == "grade":
                    require(count + 2 <= run["limit"], "复核至少需要两次请求。剩余次数不足，可在本机复核。")
                require(count < run["limit"], "本课请求已达上限，仍可看提示、例解或暂停。")
                require(total + charge <= run["budget"] * CENT, "本课剩余预算不足，已停止调用。")
            self.seq += 1
            db.execute("INSERT INTO calls VALUES (?,?,?,?,?,?,?,?,?,NULL,'waiting',NULL,NULL,?)",
                       (str(cmd.token), self.seq, run["id"], run["revision"], action,
                        self.provider.model, version, retry, time.time(), charge))

    def __call__(self, action, data, prompt=None):
        prompt = prompt or messages(action, data)
        for retry in range(2):
            self.reserve(action, prompt, retry)
            started = time.monotonic()
            state, tokens = "failed", None
            try:
                reply = self.provider.complete(action, prompt)
                tokens = reply.tokens
                result = validate(action, data, reply.content, reply.finish)
                # Check even the text of a blocked response before persisting it.
                json.dumps(result, ensure_ascii=False).encode("utf-8")
                if "blocked" in result:
                    if not result["need"].strip():
                        raise ValueError("missing explanation")
                    state = "blocked"
                    if action == "lesson":
                        return dict(blocked=result["blocked"], need=result["need"].strip()[:300])
                    raise Invalid("材料不足或有冲突。" + result["need"][:300])
                if action == "plan" and data.get("route", {}).get("priority") == "B":
                    active = [u["priority"] for u in result["units"] if u["priority"] != "C"]
                    if active and active != ["B"]:
                        raise ValueError("brief chapters require at most one brief check")
                if action == "lesson":
                    private, public = result["private"], result["public"]
                    if self.run["provider"] == "deepseek":
                        if len(public["explanation"]) > 300:
                            raise ValueError("explanation too long")
                        if data["unit"].get("priority") == "B" and len(private["criteria"]) != 1:
                            raise ValueError("too many checks for a brief concept")
                        if public["exercise"][:160] in data["prior_tasks"]:
                            raise ValueError("repeated exercise")
                    forbidden = [*private["hints"], private["trap"]]
                    if any(h in public["exercise"] + public["explanation"] for h in forbidden):
                        raise ValueError("hint copied")
                state = "ok"
                return result
            except TransportError as exc:
                state = exc.category
                raise
            except (ValidationError, ValueError, RecursionError, TypeError):
                state = "invalid"
                if retry:
                    raise Invalid("两次生成均未通过完整性或引用检查，已保留原进度。") from None
            finally:
                ms = round((time.monotonic() - started) * 1000)
                amount = estimate(self.options["prices"], *tokens) if tokens else None
                with self.db:
                    key = (str(self.cmd.token), self.seq)
                    if state == "unconfigured":
                        # No connection was attempted. Leave both the count and budget intact.
                        self.db.execute("DELETE FROM calls WHERE token=? AND seq=?", key)
                    else:
                        self.db.execute("""UPDATE calls SET status=?,ms=?,input=?,output=?,
                            reserved=COALESCE(?,reserved) WHERE token=? AND seq=?""",
                            (state, ms, *(tokens or (None, None)), amount, *key))
