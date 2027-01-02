"""GitHub Actions release coordinator. No Git credentials or provider keys are needed for builds."""
import base64
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

if __package__:
    from .release_files import check_files, filenames, parse_version
else:
    from release_files import check_files, filenames, parse_version


REPO = "youymim/zhistep"
WEB = f"https://github.com/{REPO}"
BASE = "42ec582d97f331e0658911ac322bf4da5bb2dc6f"
SHA = r"[0-9a-f]{40}"
VERSION = r"[0-9]+\.[0-9]+\.[0-9]+"
START = "<!-- zhistep-downloads -->"
END = "<!-- /zhistep-downloads -->"
MARKER = rf"<!-- zhistep ({SHA}) ([0-9]+) ([0-9]+) -->"


def git(*args):
    return subprocess.check_output(["git", *args], encoding="utf-8").strip()


def api(path, method="GET", data=None):
    host = "uploads.github.com" if isinstance(data, bytes) else "api.github.com"
    request = Request(f"https://{host}/repos/{REPO}/{path}", method=method)
    request.add_unredirected_header("Authorization", "Bearer " + os.environ["GH_TOKEN"])
    request.add_header("Accept", "application/vnd.github+json")
    if data is not None:
        binary = isinstance(data, bytes)
        request.add_header("Content-Type", "application/octet-stream" if binary else "application/json")
        request.data = data if binary else json.dumps(data).encode()
    with urlopen(request, timeout=180) as response:
        return json.load(response)


def pages(path, key=None):
    for i in range(1, 10001):
        result = api(path + ("&" if "?" in path else "?") + f"per_page=100&page={i}")
        values = result[key] if key else result
        yield from values
        if len(values) < 100:
            return
    raise RuntimeError("Incomplete pagination")


def app_change(names):
    # Classify by what ships. Unknown application assets should trigger a build.
    return any(not (name.startswith(("docs/", "tests/")) or name.endswith(".md") or
                    name.startswith(("DeepSeek-试讲", "DeepSeek-互动授课")) or
                    name in {".gitignore", ".gitattributes", "scripts/push.py"})
               for name in names)


def candidates(history, runs, head, before, manual=False, dry=False):
    """Use complete first-parent history and actual push endpoints, not event file lists."""
    if head not in history:
        raise ValueError("Expected a post-baseline main commit")
    commits = history[:history.index(head) + 1]
    positions = {sha: i for i, sha in enumerate(commits)}
    events = {r["head_sha"]: r for r in runs if r["head_sha"] in positions}
    if manual and not dry and head not in events:
        # A missing workflow is recoverable via dispatch; do not republish intervening docs.
        before = next((sha for sha in reversed(commits[:-1]) if sha in events), BASE)
    previous = BASE
    for sha in commits:
        event = events.get(sha)
        if sha == head or event:
            start = before if sha == head and before and before != "0" * 40 else previous
            if start != BASE and (start not in positions or positions[start] >= positions[sha]):
                raise ValueError("Invalid main push boundary")
            if sha == head or (not manual and (event["conclusion"] in ("cancelled", None))):
                yield sha, start
            previous = sha


def index_versions(tags, releases, artifacts):
    used, mapped = {(0, 12, 0)}, {}
    assigned = {}

    def remember(sha, version):
        if mapped.setdefault(sha, version) != version:
            raise ValueError("Conflicting versions for this SHA")
        if assigned.setdefault(version, sha) != sha:
            raise ValueError("Version reserved by different commits")

    for tag in tags:
        if match := re.fullmatch(rf"v?({VERSION})(?:[-+].*)?", tag):
            used.add(parse_version(match[1]))
    for release in releases:
        if match := re.fullmatch(rf"v?({VERSION})(?:[-+].*)?", release["tag_name"]):
            used.add(parse_version(match[1]))
            if marker := re.search(MARKER, release.get("body") or ""):
                remember(marker[1], match[1])
    for artifact in artifacts:
        match = re.fullmatch(rf"reservation-({SHA})-({VERSION})-[0-9]+", artifact["name"])
        run = artifact.get("workflow_run") or {}
        if (match and run.get("head_branch") == "main" and run.get("repository_id")
                and run.get("head_repository_id") == run["repository_id"]):
            used.add(parse_version(match[2]))
            remember(match[1], match[2])
    return used, mapped


def allocate(source, sha, used, mapped):
    floor = parse_version(source)
    if floor <= (0, 12, 0):
        raise ValueError("0.12.0 is not releasable")
    if sha in mapped:
        if parse_version(mapped[sha]) < floor:
            raise ValueError("Reservation below source version")
        return mapped[sha]
    major, minor, patch = max(used)
    number = max(floor, (major, minor, patch + 1))
    version = ".".join(map(str, number))
    used.add(parse_version(version))
    mapped[sha] = version
    return version


def decision():
    dry = os.environ.get("DRY_RUN") == "true"
    manual = os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch"
    trigger = os.environ["GITHUB_SHA"]
    head = os.environ.get("RECOVER_SHA") or trigger
    if not re.fullmatch(SHA, head) or git("rev-parse", "HEAD") != trigger:
        raise ValueError("Invalid checkout or requested commit")
    history = git("rev-list", "--first-parent", "--reverse", BASE + "..origin/main").splitlines()
    if head not in history or trigger not in history or history.index(head) > history.index(trigger):
        raise ValueError("The target must belong to main")
    runs = list(pages("actions/workflows/release-windows.yml/runs?branch=main&event=push", "workflow_runs"))
    releases = list(pages("releases"))
    used, mapped = index_versions(git("tag", "--list").splitlines(), releases,
                                  pages("actions/artifacts", "artifacts"))
    result = []
    for sha, start in candidates(history, runs, head, os.environ.get("BEFORE"), manual, dry):
        paths = git("diff", "--name-only", "-z", "--no-renames", start, sha).split("\0")
        if not dry and not app_change(filter(None, paths)):
            continue
        match = re.search(r'^BASE_VERSION = "([0-9.]+)"$', git("show", sha + ":classroom/version.py"), re.M)
        if not match:
            raise ValueError("Missing application version")
        version = allocate(match[1], sha, used, mapped)
        release = next((r for r in releases if r["tag_name"] == "v" + version), None)
        status, run, attempt = "build", os.environ["GITHUB_RUN_ID"], os.environ["GITHUB_RUN_ATTEMPT"]
        if release and not dry:
            marker = check_owner(release, sha)
            status = "draft" if release["draft"] else "published"
            run, attempt = marker[2], marker[3]
            # A cancelled push remains marked 'cancelled' forever, even after recovery.
            # Recheck a public package only for its own rerun, not every subsequent push.
            if sha != head and status == "published":
                continue
        result.append(dict(sha=sha, version=version, status=status, run=run, attempt=attempt))
    value = json.dumps(result, separators=(",", ":"))
    print("Planned main releases", value)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        print("items=" + value, file=output)


def check_owner(release, sha):
    marker = re.search(MARKER, release.get("body") or "")
    if not marker or marker[1] != sha or release["target_commitish"] != sha or not release["prerelease"]:
        raise ValueError("Unknown release or mismatched source SHA")
    if release["author"]["login"] != "github-actions[bot]":
        raise ValueError("Unrecognized release owner")
    return marker


def tag_target(tag):
    try:
        ref = api("git/ref/tags/" + tag)["object"]
    except HTTPError as error:
        if error.code == 404:
            return None
        raise
    if ref["type"] != "commit":
        raise ValueError("Expected an immutable lightweight tag")
    return ref["sha"]


def confirmed(read, label):
    """Wait only for temporarily missing state. Identity failures must never be retried."""
    for delay in (0, 1, 2, 4, 8):
        if delay:
            print(f"Waiting {delay}s for {label} to become visible")
            time.sleep(delay)
        try:
            result = read()
        except HTTPError as exc:
            if exc.code not in (404, 408, 429, 500, 502, 503, 504):
                raise
        except OSError:
            pass
        else:
            if result is not None:
                return result
    raise ValueError(f"Could not confirm {label} after bounded read retries")


def confirm_tag(tag, sha):
    actual = confirmed(lambda: tag_target(tag), f"tag {tag}")
    if actual != sha:
        raise ValueError(f"Unexpected tag {tag}: expected {sha}, received {actual}")


def ensure_tag(tag, sha):
    current = tag_target(tag)
    if current is not None:
        if current != sha:
            raise ValueError(f"Unexpected tag {tag}: expected {sha}, received {current}")
        return
    try:
        api("git/refs", "POST", dict(ref="refs/tags/" + tag, sha=sha))
    except HTTPError as exc:
        if exc.code not in (409, 422, 500, 502, 503, 504):
            raise
        print(f"Tag creation returned HTTP {exc.code}, checking the immutable ref")
    except OSError:
        print("Tag creation response unavailable, checking the immutable ref")
    confirm_tag(tag, sha)


def note(sha, version, releases, run, attempt):
    earlier = [r for r in releases if not r["draft"] and re.search(MARKER, r.get("body") or "")
               and re.fullmatch("v" + VERSION, r["tag_name"])
               and parse_version(r["tag_name"][1:]) < parse_version(version)]
    changes = "首题校验失败可在课堂里重试，保留已有计划。支持课堂插问、继续学习和用量查看，取消每课金额与次数限制。"
    if earlier:
        last = max(earlier, key=lambda r: parse_version(r["tag_name"][1:]))["tag_name"]
        changes = f"查看[自 {last} 以来的改动]({WEB}/compare/{last}...{sha})。"
        log = git("log", "--no-merges", "--format=%s", f"{last}..{sha}", "--",
                  "classroom", "desktop", "prompts", "schemas", "*.py", "requirements*")
        if log:
            changes += "\n\n" + "\n".join("- " + row[:160].replace("@", "＠") for row in log.splitlines()[:20])
    return f"""**未签名的 Windows x64 体验版**。Windows 可能提示未知发布者，请核对 SHA-256，勿关闭系统保护。

{changes}

Windows 10/11 x64 需 .NET Framework 4.8 和 Microsoft Edge WebView2。请先退出旧版并备份学习记录。
运行 Setup.exe 安装，或完整解压 Portable.zip 后打开 ZhiStep.exe。两版共用本机学习记录。

本地示例课免密钥。联网授课需自备 DeepSeek 密钥并授权资料范围，可能产生费用。
已用合成资料和受控响应检查开课失败恢复、插问、连续学习和取消额度限制，并验证隔离安装、升级及 WebView2 草稿续接。
未用真实付费接口、私人教材或真人学习效果做验证。扫描页需补贴文字，模型反馈可能出错。

[来源提交]({WEB}/commit/{sha}) · [构建记录]({WEB}/actions/runs/{run})
<!-- zhistep {sha} {run} {attempt} -->"""


def verify_assets(assets, records, complete=True):
    seen = set()
    for asset in assets:
        name = asset["name"]
        if name in seen or name not in records or asset["state"] != "uploaded":
            raise ValueError("Unexpected or incomplete release asset")
        if any(asset.get(key) != value for key, value in records[name].items()):
            raise ValueError("Asset mismatch. Existing assets will not be overwritten")
        seen.add(name)
    if complete and seen != records.keys():
        raise ValueError("Missing release assets")
    return seen


def upload(release, folder, records):
    path = f"releases/{release['id']}"
    sha, tag = release["target_commitish"], release["tag_name"]
    original = check_owner(release, sha).groups()
    if not release["draft"]:
        raise ValueError("Only verified drafts accept uploads")
    have = verify_assets(release["assets"], records, complete=False)
    for name in sorted(records.keys() - have):
        api(f"{path}/assets?name={quote(name)}", "POST", (folder / name).read_bytes())

    def uploaded():
        current = api(path)
        if (current["id"] != release["id"] or current["tag_name"] != tag or not current["draft"]
                or check_owner(current, sha).groups() != original):
            raise ValueError("Unexpected release identity after upload")
        seen = verify_assets(current["assets"], records, complete=False)
        return current if seen == records.keys() else None

    confirmed(uploaded, "verified draft assets")
    confirm_tag(tag, sha)
    return api(path, "PATCH", dict(draft=False, prerelease=True, make_latest="false"))


def anonymous(release, version):
    names = filenames(version)
    if release["draft"] or sorted(a["name"] for a in release["assets"]) != sorted(names):
        raise ValueError("Unexpected public file list")
    links = {}
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        for asset in release["assets"]:
            name, url = asset["name"], asset["browser_download_url"]
            if url != f"{WEB}/releases/download/v{version}/{name}":
                raise ValueError("Unrecognized GitHub download URL")
            links[name] = url
            for delay in (0, 3, 10, 30):
                time.sleep(delay)
                try:
                    # This request has no Authorization header, cookies, or authenticated opener.
                    with urlopen(url, timeout=180) as stream, (folder / name).open("wb") as out:
                        if stream.status != 200 or stream.headers.get_content_type() == "text/html":
                            raise ValueError("Not a public file")
                        shutil.copyfileobj(stream, out)
                    break
                except OSError:
                    if delay == 30:
                        raise
        records = check_files(folder, version)
        verify_assets(release["assets"], records)
    print("Anonymous download verified", records)
    return links, records


def replace_block(text, content, version):
    if text.count(START) != 1 or text.count(END) != 1:
        raise ValueError("Missing or ambiguous download section")
    prefix, section = text.split(START)
    current, tail = section.split(END)
    old = re.search(r"<!-- version (" + VERSION + r") -->", current)
    if old and parse_version(old[1]) > parse_version(version):
        return text
    return prefix + START + f"\n<!-- version {version} -->\n{content}\n" + END + tail


def writeback(sha, version, links, records, run):
    names = filenames(version)
    page = f"{WEB}/releases/tag/v{version}"
    summary = f"已发布 [v{version} · Windows x64 未签名体验版]({page})，三个附件已匿名下载并核对 SHA-256。"
    source = f"[构建提交]({WEB}/commit/{sha}) · [工作流]({WEB}/actions/runs/{run})"
    downloads = " · ".join(f"[{label}]({links[name]})" for label, name in zip(
        ["下载安装版", "下载免安装版", "校验文件"], names))
    checksums = "\n".join(f"- {name}，{info['size']} 字节，SHA-256 为 " + chr(96) +
                          info["digest"][7:] + chr(96) for name, info in records.items())
    blocks = {"README.md": summary + "\n\n" + downloads + f" · [全部版本]({WEB}/releases)",
              "STATUS.md": summary + " " + source,
              "docs/Windows桌面版.md": summary + " " + source + "\n\n" + checksums,
              "docs/Windows自动发布.md": summary + " " + source}
    for retry in range(4):
        head = api("git/ref/heads/main")["object"]["sha"]
        latest = api("git/commits/" + head)
        items = []
        for path, content in blocks.items():
            file = api("contents/" + quote(path) + "?ref=" + head)
            text = base64.b64decode(file["content"]).decode()
            updated = replace_block(text, content, version)
            if text != updated:
                items.append(dict(path=path, mode="100644", type="blob", content=updated))
        if not items:
            return
        tree = api("git/trees", "POST", dict(base_tree=latest["tree"]["sha"], tree=items))
        commit = api("git/commits", "POST", dict(message=f"更新 v{version} 的已验证下载链接",
                                               tree=tree["sha"], parents=[head]))
        try:
            api("git/refs/heads/main", "PATCH", dict(sha=commit["sha"], force=False))
        except HTTPError as err:
            if err.code in (409, 422) and retry < 3:
                continue
            raise
        if api("git/ref/heads/main")["object"]["sha"] != commit["sha"]:
            continue
        print("Verified main documentation commit", commit["sha"])
        return
    raise RuntimeError("main changed during publication, retry the writeback")


def publish(item, folder):
    sha, version = item["sha"], item["version"]
    if not re.fullmatch(SHA, sha) or parse_version(version) <= (0, 12, 0) or git("rev-parse", "HEAD") != sha:
        raise ValueError("Unexpected release identity")
    if any(os.environ.get(key, "").strip().lower() == "true" for key in ("DRY_RUN", "REQUIRE_SIGNATURE")):
        raise ValueError("Publishing disabled or code signing required")
    tag = "v" + version
    target = tag_target(tag)
    if target not in (None, sha):
        raise ValueError("Tag already points to another commit")
    releases = list(pages("releases"))
    matches = [r for r in releases if r["tag_name"] == tag]
    if len(matches) > 1:
        raise ValueError("Ambiguous release")
    release = matches[0] if matches else None
    if release:
        check_owner(release, sha)
    if not release or release["draft"]:
        records = check_files(folder, version)
        if release is None:
            if item["status"] != "build":
                raise ValueError("Release disappeared during recovery")
            body = note(sha, version, releases, item["run"], item["attempt"])
            release = api("releases", "POST", dict(tag_name=tag, target_commitish=sha, draft=True,
                          name=f"知阶 ZhiStep {tag} · Windows 体验版", body=body, prerelease=True, make_latest="false"))
        check_owner(release, sha)
        # Recheck after the draft was created. Never try to move a new or existing ref.
        if release["tag_name"] != tag or not release["draft"]:
            raise ValueError("Unexpected draft")
        ensure_tag(tag, sha)
        release = upload(release, folder, records)
    marker = check_owner(release, sha)
    confirm_tag(tag, sha)
    links, records = anonymous(release, version)
    if any(not r["draft"] and re.fullmatch("v" + VERSION, r["tag_name"]) and
           parse_version(r["tag_name"][1:]) > parse_version(version) for r in pages("releases")):
        return
    writeback(sha, version, links, records, marker[2])


if __name__ == "__main__":
    import sys
    if os.environ["GITHUB_REPOSITORY"] != REPO or os.environ["GITHUB_REF"] != "refs/heads/main":
        raise SystemExit("Release jobs only run on trusted main")
    if sys.argv[1:] == ["plan"]:
        decision()
    elif sys.argv[1:] == ["publish"]:
        publish(json.loads(os.environ["ITEM"]), Path("stage"))
    else:
        raise SystemExit("Expected plan or publish")
