"""Push one reviewed, committed branch to ZhiStep. Never stages, commits or forces."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
REPO = "youymim/zhistep"

def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, encoding="utf-8").strip()

def push():
    urls = git("remote","get-url","--push","--all","origin").splitlines()
    allowed = {p+REPO+s for p in ("https://github.com/","git@github.com:","ssh://git@github.com/") for s in ("",".git")}
    if len(urls)!=1 or urls[0] not in allowed:
        sys.exit("Check origin: expected the single GitHub destination youymim/zhistep.")
    branch=git("branch","--show-current")
    if not branch:
        sys.exit("Select a named task branch first.")
    if git("status","--porcelain"):
        sys.exit("Working tree has uncommitted files. Review the scope before pushing.")
    ref="refs/heads/"+branch
    commit=git("rev-parse","HEAD")
    git("push","origin",commit+":"+ref)
    remote=git("ls-remote","--exit-code",urls[0],ref).split()
    if remote!=[commit,ref]:
        sys.exit("Could not verify the pushed commit. Inspect the remote branch before retrying.")
    print(f"Verified {branch}: https://github.com/{REPO}/commit/{commit}")

if __name__=='__main__':
    push()
