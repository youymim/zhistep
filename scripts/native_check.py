"""Exercise real WebView2 using the shipped assembly with an isolated local profile."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build/windows"
SRC = ROOT / "desktop/windows"


def check(folder, payload=BUILD / "ZhiStep", *, driver=None, prepare=None, verify=None):
    app = folder / "app"
    shutil.copytree(payload, app)
    if prepare:
        prepare(app)
    sources = [SRC / "Smoke.cs"]
    if driver:
        sources.extend([driver, f"-main:{driver.stem}"])
    refs = BUILD / "microsoft.netframework.referenceassemblies.net48/build/.NETFramework/v4.8"
    compiler = BUILD / "microsoft.net.compilers.toolset/tasks/netcore/bincore/csc.dll"
    libs = [refs / f"{n}.dll" for n in ("mscorlib","System","System.Core","System.Windows.Forms","System.Drawing")]
    libs += [app / f"Microsoft.Web.WebView2.{n}.dll" for n in ("Core","WinForms")]
    exe = app / "Smoke.exe"
    subprocess.run(["dotnet",compiler,"-nologo","-target:exe","-platform:x64","-noconfig","-nostdlib+",
                    "-codepage:65001", *[f"-r:{p}" for p in libs], f"-out:{exe}",
                    f"-win32manifest:{BUILD / 'app.manifest'}",*sources],check=True)
    env = {k:v for k,v in os.environ.items()
           if not k.startswith(("AI_PROVIDER","DEEPSEEK_","WEBVIEW2_","ZHISTEP_"))}
    if driver:
        env["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = (
            '--disable-background-networking --no-proxy-server --host-resolver-rules="MAP * ~NOTFOUND"')
    for args in ([], ["restore"]):
        try:
            proc = subprocess.run([exe, *args], env=env, cwd=app, timeout=60,
                                  capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            print(proc.stdout.decode(errors="replace"))
            if proc.returncode:
                raise RuntimeError(proc.stderr.decode(errors="replace"))
        finally:
            time.sleep(3)  # WebView2 may keep the profile open briefly.
        if not (app/"test-profile/data/classroom.sqlite3").exists():
            raise RuntimeError("The isolated database was not created")
        if verify:
            verify(app, bool(args))
    if not driver:
        print("PASS native WebView2: model settings, local demo question, close flush, restart, reply and draft restore")


if __name__ == "__main__":
    if os.name != "nt":
        raise SystemExit("Windows required")
    with tempfile.TemporaryDirectory(prefix="zhistep-smoke-") as tmp:
        parser = argparse.ArgumentParser()
        parser.add_argument("--app", type=Path, default=BUILD / "ZhiStep")
        check(Path(tmp), parser.parse_args().app)
