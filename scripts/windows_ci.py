"""Fail closed if any of the classroom gates is absent, skipped, or fails."""
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
if not __package__:
    sys.path.insert(0, str(ROOT))

# These checks use the checkout. The final two require the newly packaged Windows app.
SOURCE_CHECKS = ("teaching", "browser", "guided", "planning", "imports", "roadmap")


def run(*args):
    subprocess.run([sys.executable, "-B", *args], cwd=ROOT, check=True)


def classroom_gates():
    for pattern in ("test_opening.py", "test_teaching.py"):
        suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), pattern=pattern)
        if not suite.countTestCases():
            raise RuntimeError("Missing critical regression " + pattern)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        if not result.wasSuccessful() or result.skipped:
            raise RuntimeError("Failed or skipped critical regression " + pattern)


if __name__ == "__main__":
    if os.environ.get("REQUIRE_SIGNATURE", "").lower() == "true":
        raise RuntimeError("A signing provider must be configured before a signed release")
    classroom_gates()
    run("-m", "pip", "install", "-r", "requirements-browser.txt")
    run("-m", "pip", "check")
    run("-m", "playwright", "install", "chromium")
    identity = ["--version", os.environ["VERSION"], "--commit", os.environ["SOURCE_SHA"]]
    run("desktop/windows/build.py", *identity)
    for name in (*SOURCE_CHECKS, "controlled", "desktop"):
        run(f"scripts/{name}_check.py")
    run("scripts/verify_windows.py", "--install", *identity)
