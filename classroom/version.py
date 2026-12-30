"""Source baseline and the identity embedded in each Windows payload."""
import json
from pathlib import Path
import re
import subprocess

BASE_VERSION = "0.12.1"


def identity():
    here = Path(__file__).resolve()
    stamp = here.with_name("_build.json")
    if stamp.is_file():
        info = json.loads(stamp.read_text(encoding="utf-8"))
        channel = "安装版" if (here.parents[3] / "Uninstall.exe").is_file() else "免安装版"
        return info["version"], info["commit"], channel
    commit = "本地源码"
    root = here.parents[1]
    if (root / ".git").exists():
        try:
            value = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root,
                                            stderr=subprocess.DEVNULL, timeout=3, text=True).strip()
            if re.fullmatch("[a-f0-9]{40}", value):
                commit = value
        except (OSError, subprocess.SubprocessError):
            pass
    return BASE_VERSION, commit, "网页开发版"


VERSION, COMMIT, CHANNEL = identity()
