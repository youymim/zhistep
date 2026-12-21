"""Create a project-local Python environment, install locked dependencies, and check it."""
import os
from pathlib import Path
import subprocess
import sys
import venv

root = Path(__file__).resolve().parents[1]
if sys.version_info[:2] != (3, 12):
    sys.exit("Use Python 3.12. Windows: py -3.12 scripts/setup.py")
env = root / ".venv"
exe = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
if not exe.exists():
    venv.create(env, with_pip=True)
def run(*args):
    subprocess.run([str(exe), *args], cwd=root, check=True)
run("-c", "import sys; assert sys.version_info[:2]==(3,12), 'Use a fresh .venv for Python 3.12'")
run("-m","pip","install","--disable-pip-version-check","-r","requirements.lock")
run("-m","pip","check")
run("-B","check.py")
run("-B", "-m", "unittest", "discover", "-s", "tests")
