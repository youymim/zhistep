"""Cross-build the x64 Windows app with dotnet 8, ImageMagick 7 and NSIS 3."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import urllib.request
from zipfile import ZipFile, ZIP_DEFLATED

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BUILD = ROOT / "build" / "windows"
OUT = ROOT / "dist"
SOURCE = runpy.run_path(str(ROOT / "classroom/version.py"))
APP = BUILD / "ZhiStep"
PY = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
NUGET = "https://api.nuget.org/v3-flatcontainer"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fetch(path, url, checksum):
    if not path.exists():
        print("Downloading", path.name, flush=True)
        tmp = path.with_suffix(".part")
        urllib.request.urlretrieve(url, tmp)
        if sha(tmp) != checksum:
            raise ValueError(f"Checksum mismatch for {tmp.name}")
        tmp.replace(path)
    if sha(path) != checksum:
        raise ValueError(f"Checksum mismatch for {path.name}")
    return path


def nuget(cache, name, version, checksum):
    package = fetch(cache / (name + ".zip"), f"{NUGET}/{name}/{version}/{name}.{version}.nupkg", checksum)
    target = BUILD / name
    with ZipFile(package) as archive:
        archive.extractall(target)
    return target


def windows_wheels(wheels, runtime):
    records = [line.split() for line in (HERE / "wheels.sha256").read_text().splitlines()]
    locked = (ROOT / "requirements.lock").read_text().strip().splitlines()
    pins = {tuple(line.split(";", 1)[0].strip().lower().replace("-", "_").split("==")) for line in locked}
    if pins != {tuple(name.lower().split("-")[:2]) for _, name in records}:
        raise ValueError("Update wheels.sha256 to match requirements.lock")
    if not all((wheels / name).is_file() for _, name in records):
        # The Linux resolver omits Windows-only markers. Use the already pinned set.
        subprocess.run([sys.executable, "-m", "pip", "download", "--only-binary=:all:", "--no-deps",
                        "--platform", "win_amd64", "--python-version", "3.12", "--implementation", "cp",
                        "--abi", "cp312", "-d", str(wheels), *sorted("==".join(p) for p in pins)], check=True)
    for digest, name in records:
        wheel = wheels / name
        if sha(wheel) != digest:
            raise ValueError(f"Checksum mismatch for {name}")
        with ZipFile(wheel) as archive:
            archive.extractall(runtime / "packages")


def copy_sources(backend):
    extensions = {"classroom": {".py"}, "classroom/static": {".js", ".html", ".css", ".svg"},
                  "prompts": {".txt", ".json"}, "schemas": {".json"}, "examples": {".json"}}
    paths = ["contracts.py", "appeals.py", "schemas", "examples", "classroom", "prompts"]
    command = ["git", "-c", "core.quotepath=false", "ls-files", "-z"]
    if not args.commit:
        command += ["--cached", "--others", "--exclude-standard"]
    entries = subprocess.check_output([*command, "--", *paths], cwd=ROOT).decode("utf-8").split("\0")
    for name in filter(None, entries):
        path = ROOT / name
        if path.is_symlink() or not path.resolve().is_relative_to(ROOT):
            raise ValueError("External file in build inputs")
        group = path.parent.relative_to(ROOT).as_posix()
        if name not in paths[:2] and path.suffix not in extensions.get(group, set()):
            raise ValueError("Unexpected runtime file: " + name)
        content = path.read_bytes()
        if re.search(rb"(?i)\bsk-[A-Za-z0-9_-]{24,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|SQLite format 3", content):
            raise ValueError("Sensitive content in runtime inputs")
        dest = backend / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)


def payload(cache, wheels, web):
    runtime = APP / "runtime"
    runtime.mkdir(parents=True)
    with ZipFile(fetch(cache / "py.zip", PY, "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3")) as py:
        py.extractall(runtime)
    (runtime / "python312._pth").write_text("python312.zip\n.\npackages\napp\n", encoding="ascii")
    windows_wheels(wheels, runtime)
    backend = runtime / "app"
    copy_sources(backend)
    stamp = dict(version=VERSION, commit=COMMIT)
    (backend / "classroom/_build.json").write_text(json.dumps(stamp), encoding="utf-8")
    # The virtual web origin exposes only static UI files, never app data or Python code.
    shutil.copytree(backend / "classroom/static", APP / "ui/static")
    page = (APP / "ui/static/index.html").read_text(encoding="utf-8")
    csp = "default-src 'self'; connect-src 'none'; object-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'none'"
    page = page.replace("<head>", f'<head>\n    <meta http-equiv="Content-Security-Policy" content="{csp}">')
    (APP / "ui/index.html").write_text(page, encoding="utf-8")
    for name in ["Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll"]:
        shutil.copy2(web / "lib/net462" / name, APP)
    shutil.copy2(web / "runtimes/win-x64/native/WebView2Loader.dll", APP)
    for name in ["LICENSE.txt", "NOTICE.txt"]:
        shutil.copy2(web / name, APP / ("WebView2-" + name))


def compile_app(cache, web):
    for name in ("ZhiStep.cs", "app.manifest"):
        src = (HERE / name).read_text(encoding="utf-8")
        if "@VERSION@" not in src:
            raise ValueError("Missing version marker")
        (BUILD / name).write_text(src.replace("@VERSION@", VERSION).replace("@COMMIT@", COMMIT), encoding="utf-8")
    refs = nuget(cache, "microsoft.netframework.referenceassemblies.net48", "1.0.3",
                  "8a7e348538e7eb91351696911689f49e3d4f63f8bab517432bbe159b8b1104a2") / "build/.NETFramework/v4.8"
    csc = nuget(cache, "microsoft.net.compilers.toolset", "4.12.0",
                 "fe24ef31a6ffcb7c49383d2fd362763dee291ad9b9d98cc0c19ef80203b99ebc") / "tasks/netcore/bincore/csc.dll"
    paths = re.findall(r'<path d="([^"]+)" fill="(#[0-9a-f]+)"', (ROOT / "classroom/static/logo.svg").read_text())
    if len(paths) != 4:
        raise ValueError("Check the updated icon paths")
    draw = "translate 38,35 scale 11,11 " + " ".join(f"fill '{fill}' path '{path}'" for path, fill in paths)
    icon = BUILD / "ZhiStep.ico"
    subprocess.run(["magick", "-size", "512x512", "xc:none", "-fill", "#f2f7ff", "-draw",
                    "roundrectangle 4,4 508,508 118,118", "-draw", draw, "-depth", "8", "-define",
                    "icon:auto-resize=256,128,64,48,32,24,16", str(icon)], check=True)
    assemblies = [refs / f"{a}.dll" for a in ("mscorlib", "System", "System.Core", "System.Drawing", "System.Windows.Forms")]
    assemblies.extend(web / "lib/net462" / f"Microsoft.Web.WebView2.{name}.dll" for name in ("Core","WinForms"))
    subprocess.run(["dotnet", str(csc), "-target:winexe", "-platform:x64", "-optimize+", "-noconfig",
                    "-nostdlib+", "-deterministic", "-codepage:65001", *[f"-r:{a}" for a in assemblies],
                    f"-win32icon:{icon}", f"-win32manifest:{BUILD / 'app.manifest'}",
                    f"-out:{APP / 'ZhiStep.exe'}", str(BUILD / "ZhiStep.cs")], check=True)
    return icon


def package(icon):
    remove = BUILD / "remove.nsh"
    files = sorted(APP.rglob("*"), key=lambda x: len(x.parts), reverse=True)
    lines = []
    with ZipFile(OUT / (NAME + "-Portable.zip"), "w", ZIP_DEFLATED) as z:
        for item in files:
            rel = item.relative_to(APP)
            win = str(rel).replace("/", "\\").replace("$", "$$")
            if item.is_file():
                z.write(item, "ZhiStep/" + rel.as_posix())
            lines.append(('Delete' if item.is_file() else 'RMDir') + ' "$INSTDIR\\' + win + '"')
    remove.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
    output = OUT / (NAME + "-Setup.exe")
    flag = "/" if os.name == "nt" else "-"
    subprocess.run(["makensis", flag+"V2", flag+"INPUTCHARSET", "UTF8", flag+f"DVERSION={VERSION}",
                    flag+f"DAPPICON={icon}",
                    flag+f"DPAYLOAD={APP}", flag+f"DREMOVE_FILES={remove}", flag+f"DOUTPUT={output}",
                    str(HERE / "setup.nsi")], check=True)
    packages = [output, OUT / (NAME + "-Portable.zip")]
    with (OUT / "SHA256SUMS.txt").open("w", encoding="ascii", newline="\n") as sums:
        for item in packages:
            digest = sha(item)
            print(item.name, item.stat().st_size, digest)
            sums.write(f"{digest}  {item.name}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", type=Path, default=ROOT / "build/downloads")
    parser.add_argument("--wheels", type=Path, default=ROOT / "build/wheels")
    parser.add_argument("--version", default=SOURCE["BASE_VERSION"])
    parser.add_argument("--commit", help="Release mode requires a clean checkout of this full SHA")
    args = parser.parse_args()
    VERSION, COMMIT = args.version, SOURCE["COMMIT"]
    if not re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", VERSION):
        parser.error("Invalid version")
    if tuple(map(int, VERSION.split("."))) < tuple(map(int, SOURCE["BASE_VERSION"].split("."))):
        parser.error("Cannot build below the source baseline")
    if args.commit:
        if args.commit != COMMIT or not re.fullmatch("[0-9a-f]{40}", COMMIT):
            parser.error("Release checkout does not match the requested SHA")
        if subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT):
            parser.error("Release checkout is dirty")
        if OUT.exists() and any(OUT.iterdir()):
            parser.error("Release output directory must be empty")
    elif subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT):
        COMMIT += "-dev"
    NAME = f"ZhiStep-{VERSION}-Windows-x64"
    for folder in (args.cache, args.wheels, OUT):
        folder.mkdir(exist_ok=True, parents=True)
    if APP.exists():
        if APP.resolve() != APP or APP.parent.resolve() != ROOT / "build/windows":
            raise RuntimeError("Unsafe output path")
        shutil.rmtree(APP)
    sdk = nuget(args.cache, "microsoft.web.webview2", "1.0.3650.58",
                "911a472128c82ac8baa0c486c23342cc9dd6e7dc50d754e676726642ca065c60")
    payload(args.cache, args.wheels, sdk)
    package(compile_app(args.cache, sdk))
