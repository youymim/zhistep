"""Build job only. Compare the extracted release payloads and test both in temporary profiles."""
import argparse
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from zipfile import ZipFile

from release_files import check_files, digest, filenames
from upgrade_check import exercise
from native_check import check
from native_opening_check import check as check_opening

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "build/windows/ZhiStep"
BASELINE = "42ec582d97f331e0658911ac322bf4da5bb2dc6f"


def inventory(app):
    files = {}
    for item in app.rglob("*"):
        if item.is_symlink() or item.suffix.lower() in (
            ".pem", ".key", ".pfx", ".db", ".sqlite3", ".sqlite", ".pdf", ".docx", ".log", ".pyc"
        ) or item.name.lower() in {".env", "rates.json", "backups", "data.sqlite"}:
            raise ValueError("Unexpected file in application")
        if item.is_file():
            files[item.relative_to(app).as_posix()] = digest(item)
    return files


def upgrade_from_source(folder, app):
    # Keep the baseline's Python sources intact. Run them with the locked embedded runtime.
    old = folder / "baseline"
    shutil.copytree(app / "runtime", old / "runtime", ignore=shutil.ignore_patterns("app"))
    content = subprocess.check_output(["git", "archive", "--format=zip", BASELINE, "--",
                                       "classroom", "contracts.py", "appeals.py", "examples",
                                       "prompts", "schemas"], cwd=ROOT)
    with ZipFile(io.BytesIO(content)) as archive:
        archive.extractall(old / "runtime/app")
    exercise(old, app, folder)


def verify(output, version, commit, folder, install):
    files = filenames(version)
    check_files(output, version)
    stamp = json.loads((APP / "runtime/app/classroom/_build.json").read_text(encoding="utf-8"))
    if stamp != {"version": version, "commit": commit}:
        raise ValueError("Payload identity mismatch")
    required = {"runtime/python.exe", "runtime/python312.zip", "ui/index.html", "ZhiStep.exe",
                "runtime/app/classroom/desktop.py", "WebView2Loader.dll"}
    reference = inventory(APP)
    staged = inventory(APP / "ui/static")
    if not required.issubset(reference) or staged != inventory(APP / "runtime/app/classroom/static"):
        raise ValueError("Missing runtime or mismatched UI")
    if staged != inventory(ROOT / "classroom/static"):
        if not commit.endswith("-dev"):
            raise ValueError("Source UI changed after build")
        print("Development snapshot only. UI changed since build, rebuild before release.")
    setup = output / files[0]
    portable = folder / "ZhiStep"
    installed = folder / "installed"
    with ZipFile(output / files[1]) as archive:
        if sorted(archive.namelist()) != sorted("ZhiStep/" + name for name in reference):
            raise ValueError("Unexpected ZIP entries")
        archive.extractall(folder)
    if inventory(portable) != reference:
        raise ValueError("Portable payload differs from staging")
    if install:
        if os.name != "nt" or installed.exists():
            raise RuntimeError("A new, isolated Windows directory is required")
        # /D= must be last and unquoted, even if the temporary path has spaces.
        subprocess.run(f'"{setup}" /S /ISOLATED /D={installed}', check=True, timeout=120)
    else:
        subprocess.run(["7z", "x", "-y", "-bd", "-o" + str(installed), str(setup)], check=True)
    payload = inventory(installed)
    if install:
        del payload["Uninstall.exe"]
    else:
        payload = {k: v for k, v in payload.items() if not k.startswith(("$PLUGINSDIR/", "Uninstall.exe"))}
    if payload != reference:
        raise ValueError("NSIS payload differs from staging")
    print(f"PASS {len(reference)} files match, v{version} {commit}", flush=True)
    if not install:
        return
    for app, channel in [(installed, "安装版"), (portable, "免安装版")]:
        script = "from classroom.version import *; import json; print(json.dumps([VERSION, COMMIT, CHANNEL]))"
        raw = subprocess.check_output([app / "runtime/python.exe", "-B", "-X", "utf8", "-c", script], cwd=app)
        if json.loads(raw) != [version, commit, channel]:
            raise ValueError("About page metadata mismatch")
        info = subprocess.check_output(["powershell.exe", "-NoProfile", "-Command",
            "(Get-Item -LiteralPath './ZhiStep.exe').VersionInfo.ProductVersion"], cwd=app, text=True)
        if info.strip() != version + "+" + commit:
            raise ValueError("EXE version does not match payload")
        check(folder / channel, app)
        check_opening(folder / channel / "opening", app)
    upgrade_from_source(folder, installed)
    uninstall = installed / "Uninstall.exe"
    subprocess.run(f'"{uninstall}" /S /ISOLATED _?={installed}', check=True, timeout=60)
    if any((installed / name).exists() for name in required):
        raise ValueError("Uninstall left application files behind")
    print("PASS isolated install, upgrade from 0.12.0, restore and uninstall")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--install", action="store_true")
    parser.add_argument("--version")
    parser.add_argument("--commit")
    args = parser.parse_args()
    stamp = json.loads((APP / "runtime/app/classroom/_build.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="zhistep-") as tmp:
        verify(ROOT / "dist", args.version or stamp["version"], args.commit or stamp["commit"],
               Path(tmp), args.install)
