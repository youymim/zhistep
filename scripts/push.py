"""Push one reviewed, committed branch to ZhiStep. Never stages, commits or forces."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
if not __package__:
    sys.path.insert(0, str(ROOT))

from scripts.release_windows import REPO, app_change
from scripts.setup import PYTHON, compatible
from scripts.windows_ci import SOURCE_CHECKS


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, encoding="utf-8").strip()


def checkout():
    urls = git("remote", "get-url", "--push", "--all", "origin").splitlines()
    allowed = {p + REPO + s for p in ("https://github.com/", "git@github.com:", "ssh://git@github.com/")
               for s in ("", ".git")}
    if len(urls) != 1 or urls[0] not in allowed:
        sys.exit("Check origin: expected the single GitHub destination youymim/zhistep.")
    branch = git("branch", "--show-current")
    if not branch:
        sys.exit("Select a named task branch first.")
    if git("status", "--porcelain"):
        sys.exit("Working tree has uncommitted files. Review the scope before pushing.")
    return urls[0], branch, git("rev-parse", "HEAD")


def preflight():
    exe = ROOT / ".venv" / PYTHON
    if not compatible(exe):
        sys.exit("Prepare a Python 3.12 .venv with scripts/setup.py before pushing.")
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("DEEPSEEK_", "ZHISTEP_"))
           and k.upper() not in {"AI_PROVIDER", "GH_TOKEN", "GITHUB_TOKEN", "PYTHONOPTIMIZE", "PYTHONPATH"}}
    # Keep the temporary profile away from any saved desktop key or learning records.
    with TemporaryDirectory() as tmp:
        env.update(AI_PROVIDER="offline", ZHISTEP_DB=str(Path(tmp) / "checks.sqlite3"),
                   PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
        checks = [("-m", "pip", "check"), ("check.py",), ("-m", "unittest", "discover", "-s", "tests")]
        checks.extend((f"scripts/{name}_check.py",) for name in SOURCE_CHECKS)
        for args in checks:
            print("Checking", *args, flush=True)
            subprocess.run([str(exe), "-B", *args], cwd=ROOT, env=env, check=True)


def push():
    url, branch, commit = checkout()
    ref = "refs/heads/" + branch
    if branch == "main":
        # Use the actual push boundary. A documentation commit can follow unpushed code.
        before = git("ls-remote", "--exit-code", url, ref).split()
        if len(before) != 2 or before[1] != ref:
            sys.exit("Cannot verify origin/main.")
        git("merge-base", "--is-ancestor", before[0], commit)
        paths = git("diff", "--name-only", "-z", "--no-renames", before[0], commit)
        if app_change(filter(None, paths.split("\0"))):
            preflight()
        if checkout() != (url, branch, commit) or git("ls-remote", "--exit-code", url, ref).split() != before:
            sys.exit("Checkout or remote changed during checks. Review main before retrying.")
    git("push", "origin", commit + ":" + ref)
    remote = git("ls-remote", "--exit-code", url, ref).split()
    if remote != [commit, ref]:
        sys.exit("Could not verify the pushed commit. Inspect the remote branch before retrying.")
    print(f"Verified {branch}: https://github.com/{REPO}/commit/{commit}")


if __name__ == "__main__":
    push()
