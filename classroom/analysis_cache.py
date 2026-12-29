"""Goal-independent analysis of complete source ranges. No raw textbook copies in drafts."""
from hashlib import sha256
import json

from contracts import ROOT
from . import chapters, providers
from .engine import require

SCHEMA = """
CREATE TABLE IF NOT EXISTS analysis_cache(
    protocol TEXT, key TEXT, data TEXT NOT NULL, checksum TEXT NOT NULL,
    PRIMARY KEY(protocol, key)
);
CREATE TABLE IF NOT EXISTS analysis_sources(
    key TEXT, source TEXT, PRIMARY KEY(key, source)
);
CREATE INDEX IF NOT EXISTS analysis_source ON analysis_sources(source);
"""


def protocol(action):
    """A change to the analyzer invalidates notes, a change to the planner only its route."""
    digest = sha256(("full-text-v1/" + providers.MODEL).encode())
    for path in ("prompts/base.txt", f"prompts/{action}.txt", f"prompts/{action}.shape.json",
                 "schemas/blocked.json", f"schemas/{action}.json"):
        digest.update((ROOT / path).read_bytes())
    return digest.hexdigest()


def _checksum(key, content):
    return sha256((key + content).encode()).hexdigest()


def notes(db, version, key):
    row = db.execute("SELECT data,checksum FROM analysis_cache WHERE protocol=? AND key=?",
                     (version, key)).fetchone()
    if row and row[1] == _checksum(key, row[0]):
        return json.loads(row[0])
    return None


def inventory(db, catalog, version):
    """Describe exactly what must leave the device. One request per group of unique misses."""
    cached, seen, batches = {}, set(), []
    chars = sent = count = hits = size = 0
    for chapter in catalog:
        for part in chapter["parts"]:
            length, key = part["end"] - part["start"], part["key"]
            chars += length
            count += 1
            if key not in seen:
                saved = notes(db, version, key)
                if saved:
                    cached[key] = saved
            if key in cached:
                hits += 1
            elif key not in seen:
                if not batches or len(batches[-1]) == 8 or size + length > 12000:
                    batches.append([])
                    size = 0
                batches[-1].append(dict(**part, source=chapter["sourceId"],
                                        title=chapters.analysis_title(chapter)))
                sent += length
                size += length
            seen.add(key)
    stats = dict(characters=chars, sendCharacters=sent, partCount=count, cachedParts=hits,
                 uniqueMissing=len(seen) - len(cached), analysisBatches=len(batches))
    return cached, batches, stats


def view(catalog, cached):
    result = []
    for chapter in catalog:
        parts = [dict(start=p["start"], end=p["end"], analysis=cached.get(p["key"]))
                 for p in chapter["parts"]]
        result.append(chapter | dict(parts=parts))
    return result


def register(db, catalog):
    db.executemany("INSERT OR IGNORE INTO analysis_sources(key,source) VALUES (?,?)",
                   ((p["key"], c["sourceId"]) for c in catalog for p in c["parts"]))


def forget(db, source):
    """Erase derived content when its final source is removed."""
    db.execute("DELETE FROM analysis_sources WHERE source=?", (source,))
    # A replacement or a pre-upgrade older version may still contain identical sections,
    # even if the learner has never opened the planner for that version.
    if db.execute("SELECT 1 FROM analysis_cache LIMIT 1").fetchone():
        rows = db.execute("""SELECT id,name,version,original,spans FROM sources WHERE id NOT IN
                             (SELECT source FROM analysis_sources) ORDER BY rowid""")
        register(db, chapters.indexed(rows))
    db.execute("""DELETE FROM analysis_cache WHERE NOT EXISTS (
        SELECT 1 FROM analysis_sources AS owners WHERE owners.key=analysis_cache.key
    )""")


def request(db, batch):
    parts = []
    for i, p in enumerate(batch, 1):
        # SQLite substr(TEXT) uses one-based Unicode code points, like the stored spans + 1.
        row = db.execute("SELECT substr(original,?,?) FROM sources WHERE id=?",
                         (p["start"] + 1, p["end"] - p["start"], p["source"])).fetchone()
        require(row and chapters.part_key(p["title"], row[0]) == p["key"],
                "资料内容已变化，中止分析。请重新查看发送范围。")
        parts.append(dict(id=f"p{i}", title=p["title"], text=row[0]))
    return dict(parts=parts)


def save(db, version, batch, answer):
    # Generation has already verified exact coverage, schema and source quotes.
    # Commit the complete group together with the corresponding job revision.
    by_id = {row["id"]: row for row in answer["parts"]}
    for i, p in enumerate(batch, 1):
        fields = {k: v for k, v in by_id[f"p{i}"].items() if k != "id"}
        content = json.dumps(fields, ensure_ascii=False, separators=(",", ":"))
        db.execute("INSERT OR REPLACE INTO analysis_cache VALUES (?,?,?,?)",
                   (version, p["key"], content, _checksum(p["key"], content)))


def collect(db, version, chapter):
    summaries = [notes(db, version, p["key"]) for p in chapter["parts"]]
    require(summaries and all(summaries), "分析记录不完整，请回到求职路线补齐缺失的片段。")
    return dict(id=chapter["id"], course=chapter["course"], title=chapter["title"], analysis=summaries)


def ensure_complete(db, version, batches, problems):
    keys = {p["key"] for group in [*batches, problems] for chapter in group for p in chapter["parts"]}
    require(all(notes(db, version, key) for key in keys),
            "还有片段没有有效分析，请回到求职路线补齐后再规划。")
