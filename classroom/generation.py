"""One local ledger row per attempt. Keep DB locks out of model I/O."""
import json
import math
import time
from hashlib import sha256
from threading import Lock

from jsonschema import ValidationError
from contracts import OutputIssue, messages, validate, visible
from . import diagnostics, pricing
from .engine import Invalid, require
from .providers import DeepSeekProvider, FakeProvider, MODEL, TransportError
from .version import VERSION, COMMIT, CHANNEL

# Local socket interruption is best effort. The database revision check remains
# authoritative for concurrent workers, late replies and cancelled courses.
_active = {}
_lock = Lock()


def interrupt(folder, uid, revision=None):
    with _lock:
        pending = [provider for provider, (directory, target, current) in _active.items()
                   if directory == folder and target == uid and (revision is None or current == revision)]
    for provider in pending:
        provider.cancel()


# Keep the old table readable. Its reserved column is historical, never a cost.
SCHEMA = """
CREATE TABLE IF NOT EXISTS calls(
    token TEXT, seq INTEGER, target TEXT, revision INTEGER, action TEXT, model TEXT,
    prompt TEXT, retry INTEGER, started REAL, ms INTEGER, status TEXT,
    input INTEGER, output INTEGER, reserved INTEGER, PRIMARY KEY(token, seq)
);
CREATE INDEX IF NOT EXISTS calls_target ON calls(target);
CREATE TABLE IF NOT EXISTS call_details(
    token TEXT, seq INTEGER, low INTEGER, high INTEGER, retry_after REAL,
    data TEXT NOT NULL, PRIMARY KEY(token, seq)
);
CREATE TRIGGER IF NOT EXISTS delete_call_details AFTER DELETE ON calls
BEGIN DELETE FROM call_details WHERE token=old.token AND seq=old.seq; END;
"""


def _amount(n):
    return None if n is None else n / pricing.UNIT


def persisted(db, cmd):
    """Advance this marker within the same transaction as the successful write.

    A rollback leaves 'validated' on the separately committed call receipt.
    Failed attempts and ignored responses never become successful writes.
    """
    db.execute("""UPDATE call_details SET data=json_set(data,'$.phase','persisted')
                  WHERE token=? AND json_extract(data,'$.phase')='validated'""", (str(cmd.token),))


def totals(db, scope="", params=(), *, now=None):
    # No estimation for historical rows without usage or a matching tariff.
    count, inputs, outputs, failed, unknown, unpriced, low, high = db.execute("""
        SELECT COUNT(*), SUM(input), SUM(output),
            SUM(status NOT IN ('ok','waiting') OR
                (status='waiting' AND started + coalesce(json_extract(data,'$.timeout'),60) + 10 <= ?)),
            SUM((input IS NULL OR output IS NULL) AND json_extract(data,'$.sent') IS NOT 0),
            SUM((high IS NULL OR model!=?) AND json_extract(data,'$.sent') IS NOT 0),
            SUM(low), SUM(high)
        FROM calls LEFT JOIN call_details USING(token,seq)
        WHERE model!='offline-1' """ + scope, (time.time() if now is None else now, MODEL, *params)).fetchone()
    return dict(count=count, input=inputs, output=outputs, failed=failed or 0,
                unknown=unknown or 0, unpriced=unpriced or 0,
                lowCost=None if unpriced else _amount(low), cost=None if unpriced else _amount(high))


def usage(db, run):
    now = time.time()
    rows = db.execute("""SELECT action,model,prompt,retry,ms,status,input,output,low,high,data,started
                         FROM calls LEFT JOIN call_details USING(token,seq)
                         WHERE target=? ORDER BY calls.rowid""", (run["id"],))
    calls = []
    prices = None
    for a, m, p, retry, ms, status, i, o, low, high, raw, started in rows:
        detail = json.loads(raw) if raw else {}
        if status == "interrupted" or (status == "waiting" and started + detail.get("timeout", 60) + 10 <= now):
            # A previous process may have exited after sending. Do not mutate
            # the ledger, synthesize a zero cost or implicitly retry on reload.
            status = "interrupted"
            detail.update(phase="interrupted", reason="timeout", sent=None,
                          message="上次请求未收到完整结果，是否计费待核对。可手动重试。")
        prices = detail.pop("prices", None)
        calls.append(dict(action=a, model=m, prompt=p, retry=retry, ms=ms, status=status,
                          input=i, output=o, lowCost=_amount(low) if m == MODEL else None,
                          cost=_amount(high) if m == MODEL else None, **detail))
    return dict(**pricing.limits(run), calls=calls, prices=prices,
                current=totals(db, "AND target=?", (run["id"],), now=now),
                today=totals(db, "AND DATE(started,'unixepoch','localtime')=DATE('now','localtime')", now=now),
                total=totals(db, now=now))


def check_scope(run, data):
    """Enforce the persisted classroom grant on actual excerpts, including reviews.

    Old one-off consent still applies only to the explicit legacy operation.
    Cross-book jobs independently check their immutable snapshot at each batch.
    """
    require(not run.get("revoked"), "本课授权已撤回，请重新核对发送范围。")
    scope = run.get("scope")
    if not scope:
        return
    from .turn import authorized
    require(authorized(run), "授权状态已变更，请先核对本课的发送范围。")
    require(scope["provider"] == "deepseek" and scope["model"] == MODEL
            and scope["source"] == run["sourceId"], "发送范围已变更，请重新授权。")
    selected = scope.get("selected")
    for row in data["sources"]:
        n = row["number"]
        require(row["id"] == f"P{n}" and scope["first"] <= n <= scope["end"]
                and (selected is None or n in selected), "资料超出本课授权范围，未发送。")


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


def check_depth(action, data, result):
    if action == "plan":
        if data.get("route", {}).get("priority") == "B":
            active = [u["priority"] for u in result["units"] if u["priority"] != "C"]
            if active and active != ["B"]:
                raise OutputIssue("brief_plan", "units")
        for i, unit in enumerate(result["units"]):
            if "explanation" not in unit:
                continue
            path = f"units[{i}].explanation"
            if data.get("allow_explanation") is not True or i or unit["priority"] != "B":
                raise OutputIssue("unexpected_explanation", path)
            if not visible(unit["explanation"]):
                raise OutputIssue("blank", path)
    if action == "lesson":
        if data["unit"].get("priority") == "B" and len(result["private"]["criteria"]) != 1:
            raise OutputIssue("brief_lesson", "private.criteria")


class Generation:
    def __init__(self, db, run, cmd, directory, preflight=None):
        self.db, self.run, self.cmd = db, run, cmd
        self.preflight = preflight
        self.options = pricing.limits(run)
        self.remote = run["provider"] == "deepseek"
        self.directory = directory
        self.provider = (DeepSeekProvider(self.options["maxOutput"], self.options["timeout"], directory=directory)
                         if self.remote else FakeProvider())
        if self.remote:
            self.provider.check_active = self.check_active
        self.seq = 0

    def check_active(self):
        check_revision(self.db, self.run)
        if self.preflight:
            self.preflight()

    def complete(self, action, prompt):
        if not self.remote:
            return self.provider.complete(action, prompt)
        with _lock:
            _active[self.provider] = (self.directory, self.run["id"], self.run["revision"])
        try:
            return self.provider.complete(action, prompt)
        finally:
            with _lock:
                _active.pop(self.provider, None)

    def begin(self, action, version, retry):
        db, run, cmd = self.db, self.run, self.cmd
        if self.remote:
            require(cmd.consent, "请先确认本课外发范围和按用量收费。")
        with db:
            db.execute("BEGIN IMMEDIATE")
            self.check_active()
            if not self.seq:
                require(not db.execute("SELECT 1 FROM calls WHERE token=?", (str(cmd.token),)).fetchone(),
                        "该请求已处理，请刷新核对用量。")
            now = time.time()
            require(not db.execute("""SELECT 1 FROM calls WHERE target=? AND revision=?
                AND status='waiting' AND started>?""", (run["id"], run["revision"],
                                                       now - self.options["timeout"] - 10)).fetchone(),
                    "已有生成任务，请稍候。")
            if self.remote:
                until = db.execute("SELECT MAX(retry_after) FROM call_details WHERE retry_after>?", (now,)).fetchone()[0]
                if until is not None:
                    raise Invalid(f"DeepSeek 正在限流，请在 {math.ceil(until - now)} 秒后重试。")
            self.seq += 1
            db.execute("""INSERT INTO calls(token,seq,target,revision,action,model,prompt,retry,started,status)
                          VALUES (?,?,?,?,?,?,?,?,?,'waiting')""",
                       (str(cmd.token), self.seq, run["id"], run["revision"], action,
                        self.provider.model, version, retry, now))
            if self.remote:
                pending = dict(timeout=self.options["timeout"], phase="transport", sent=None,
                               version=VERSION, commit=COMMIT, channel=CHANNEL)
                db.execute("INSERT INTO call_details(token,seq,data) VALUES (?,?,?)",
                           (str(cmd.token), self.seq, json.dumps(pending)))

    def finish(self, status, ms, detail, tokens, delay):
        key = (str(self.cmd.token), self.seq)
        low, high = pricing.estimate(detail["prices"], tokens, detail["hits"])
        with self.db:
            if status == "unconfigured":
                self.db.execute("DELETE FROM calls WHERE token=? AND seq=?", key)
                return
            update = self.db.execute("""UPDATE calls SET status=?,ms=?,input=?,output=?
                                       WHERE token=? AND seq=?""",
                                     (status, ms, *(tokens or (None, None)), *key))
            if update.rowcount:  # The course may have been deleted during the request.
                self.db.execute("INSERT OR REPLACE INTO call_details VALUES (?,?,?,?,?,?)",
                                (*key, low, high, time.time() + delay if delay else None,
                                 json.dumps(detail, ensure_ascii=False)))

    def __call__(self, action, data, prompt=None, *, validator=None):
        if self.remote:
            check_scope(self.run, data)
        prompt = prompt or messages(action, data)
        for retry in range(2):
            version = sha256(prompt[0]["content"].encode()).hexdigest()[:12]
            self.begin(action, version, retry)
            started = time.monotonic()
            state, tokens, delay = "failed", None, 0
            detail = dict(phase="transport", http=None, finish=None, length=None,
                          sources=len(data.get("sources", [])), reason="", path="", message="",
                          version=VERSION, commit=COMMIT, channel=CHANNEL, sent=None, hits=None,
                          prices=pricing.rates(self.directory) if self.remote else None)
            try:
                reply = self.complete(action, prompt)
                tokens = reply.tokens
                if not reply.matching_rate:
                    detail["prices"] = None
                finish = reply.finish if reply.finish in ("stop", "length", "content_filter",
                                                           "tool_calls", "insufficient_system_resource") else "other"
                detail.update(phase="parse", http=200 if self.remote else None, finish=finish,
                              sent=self.remote, hits=reply.cache_hits,
                              length=len(reply.content) if isinstance(reply.content, str) else None)
                result = validate(action, data, reply.content, reply.finish)
                json.dumps(result, ensure_ascii=False).encode("utf-8")
                if "blocked" in result:
                    if action == "lesson" and len(result["need"].strip()) > 300:
                        raise OutputIssue("length", "need")
                    state = "blocked"
                    reason = "missing_material" if result["blocked"] == "missing_source" else result["blocked"]
                    detail.update(phase="validate", reason=reason, message=diagnostics.note(reason))
                    if action == "lesson":
                        return dict(blocked=result["blocked"], need=result["need"].strip())
                    raise Invalid(detail["message"] + "。")
                if self.remote:
                    check_depth(action, data, result)
                if validator:
                    validator(result)
                detail.update(phase="validated")
                state = "ok"
                return result
            except TransportError as exc:
                state, delay = exc.category, exc.delay
                tokens = exc.tokens
                if not exc.matching_rate:
                    detail["prices"] = None
                message = diagnostics.note(state) + ("，请求尚未发出" if not exc.sent else "")
                detail.update(reason=state, message=message, http=exc.http,
                              sent=exc.sent, hits=exc.cache_hits)
                raise
            except (ValidationError, ValueError, RecursionError, TypeError) as exc:
                state = "invalid"
                reason, path = diagnostics.classify(exc)
                phase = "parse" if path in ("content", "finish_reason") or reason == "duplicate_key" else "validate"
                message = diagnostics.note(reason, path)
                detail.update(phase=phase, reason=reason, path=path, message=message)
                if retry or reason == "unfinished":
                    prefix = "两次生成后仍未通过检查。" if retry else ""
                    if action == "lesson" and not self.run.get("steps"):
                        prefix = "本节已备好，第一道题还没生成成功。" + prefix
                    raise Invalid(f"{prefix}{message}。已保留原进度，可重试这一步。") from None
                # Retain only the already-authorized input. Never echo the failed
                # response, exception, raw property names or invented identifiers.
                instruction = "\n仅修正本轮。上次未通过检查，原因是" + message + "。请按上述结构重新生成。"
                prompt = [prompt[0] | {"content": prompt[0]["content"] + instruction}, *prompt[1:]]
            finally:
                self.finish(state, round((time.monotonic() - started) * 1000), detail, tokens, delay)
