"""Prepare the pinned environment. --launch is the interactive desktop path."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parents[1]
PYTHON = "Scripts/python.exe" if os.name == "nt" else "bin/python"
CHECK = "import sys; sys.exit(sys.version_info[:2] != (3, 12))"


def compatible(exe):
    try:
        return exe.is_file() and subprocess.run(
            [str(exe), "-c", CHECK], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        ).returncode == 0
    except OSError:
        return False


def environment(launch):
    folder = ROOT / ".venv"
    if folder.exists() and not compatible(folder / PYTHON):
        if not launch:
            sys.exit("Use a fresh .venv for Python 3.12. The existing folder was left intact.")
        print("原有 .venv 不可用，保留原目录，改用独立的 3.12 环境。")
        folder = ROOT / ".venv-zhistep-312"
    exe = folder / PYTHON
    if not exe.exists():
        print("正在创建知阶的本地运行环境…")
        venv.create(folder, with_pip=True)
    if not compatible(exe):
        sys.exit(f"无法使用 {folder}。请先将该环境目录改名备份，再试一次。请保留 data 文件夹。")
    return exe


def install(exe, launch):
    pip = [str(exe), "-m", "pip"]
    install_cmd = pip + ["install", "--disable-pip-version-check", "-r", "requirements.lock"]
    # When all locked packages are present, even pip must stay off the network.
    if launch and subprocess.run(
        install_cmd + ["--no-index", "--quiet"], cwd=ROOT,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    ).returncode == 0:
        return
    print("正在安装或更新依赖，首次下载可能需要几分钟…")
    subprocess.run(install_cmd, cwd=ROOT, check=True)
    subprocess.run(pip + ["check"], cwd=ROOT, check=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--launch", action="store_true", help="Open the classroom instead of developer tests")
    launch = parser.parse_args().launch
    if sys.version_info[:2] != (3, 12):
        sys.exit("Use Python 3.12. Windows: py -3.12 scripts/setup.py")
    exe = environment(launch)
    install(exe, launch)
    if launch:
        return subprocess.call([str(exe), "run.py", "--open-browser"], cwd=ROOT)
    for args in (["check.py"], ["-m", "unittest", "discover", "-s", "tests"]):
        subprocess.run([str(exe), "-B", *args], cwd=ROOT, check=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
    except (subprocess.CalledProcessError, OSError) as error:
        sys.exit(f"环境准备失败，请检查网络和目录写入权限。\n{error}")
