"""Exercise real WebView2 in an invisible test build with an isolated local profile."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build/windows"
SRC = ROOT / "desktop/windows"

# Keep navigation, permissions, worker protocol, UI and close handling identical.
# The test entry point does not use the production single-instance mutex.
DRIVER = r"""
internal sealed partial class ClassroomWindow
{
    protected override bool ShowWithoutActivation { get { return true; } }

    async Task WaitFor(string expression)
    {
        for (int i=0; i<150; ++i) {
            if (loaded && await view.CoreWebView2.ExecuteScriptAsync(expression) == "true") return;
            await Task.Delay(100);
        }
        throw new Exception("Timed out during " + expression);
    }

    async void Exercise(bool restore)
    {
        try {
            await WaitFor("!!document.querySelector('[data-do=continue]')");
            await view.CoreWebView2.ExecuteScriptAsync("document.querySelector('[data-do=continue]').click()");
            await WaitFor("!!document.querySelector('#draft')");
            if (restore) {
                await WaitFor("document.querySelector('#draft').value === '本机测试草稿'");
            } else {
                await view.CoreWebView2.ExecuteScriptAsync(
                    "const box=document.querySelector('#draft');box.value='本机测试草稿';box.dispatchEvent(new Event('input',{bubbles:true}))");
            }
            Console.WriteLine("WebView2 " + view.CoreWebView2.Environment.BrowserVersionString);
            Close();
        } catch (Exception error) {
            Console.Error.WriteLine(error.Message);
            Environment.ExitCode = 1;
            Close();
        }
    }

    [STAThread]
    static void Smoke(string[] args)
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        using (var window = new ClassroomWindow { Opacity=0, ShowInTaskbar=false }) {
            window.Shown += (sender, e) => window.Exercise(args.Length != 0);
            Application.Run(window);
        }
    }
}
"""


def check(folder):
    app = folder / "app"
    shutil.copytree(BUILD / "ZhiStep", app)
    source = (SRC / "ZhiStep.cs").read_text(encoding="utf-8")
    field = 'Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "ZhiStep"'
    if source.count(field) != 1:
        raise RuntimeError("Check profile isolation before running this test")
    source = source.replace(field, 'Root, "test-profile"')
    source = source.replace("sealed class ClassroomWindow", "sealed partial class ClassroomWindow")
    source = source.replace("static void Main()", "static void ProductionEntry()")
    driver = folder / "test.cs"
    driver.write_text(source + DRIVER.replace("static void Smoke(", "static void Main("), encoding="utf-8")
    refs = BUILD / "microsoft.netframework.referenceassemblies.net48/build/.NETFramework/v4.8"
    compiler = BUILD / "microsoft.net.compilers.toolset/tasks/netcore/bincore/csc.dll"
    libs = [refs / f"{n}.dll" for n in ("mscorlib","System","System.Core","System.Windows.Forms","System.Drawing")]
    libs += [app / f"Microsoft.Web.WebView2.{n}.dll" for n in ("Core","WinForms")]
    exe = app / "Smoke.exe"
    subprocess.run(["dotnet",compiler,"-nologo","-target:exe","-platform:x64","-noconfig","-nostdlib+",
                    "-codepage:65001", *[f"-r:{p}" for p in libs], f"-out:{exe}",
                    f"-win32manifest:{SRC / 'app.manifest'}",driver],check=True)
    env = {k:v for k,v in os.environ.items() if not k.startswith(("AI_PROVIDER","DEEPSEEK_","WEBVIEW2_"))}
    for args in ([], ["restore"]):
        subprocess.run([exe,*args],env=env,cwd=app,timeout=45,check=True,creationflags=subprocess.CREATE_NO_WINDOW)
        if not (app/"test-profile/data/classroom.sqlite3").exists():
            raise RuntimeError("The isolated database was not created")
    time.sleep(2)  # allow the WebView2 profile to close
    print("PASS native WebView2: launch, local RPC, close flush, second launch and draft restore")


if __name__ == "__main__":
    if os.name != "nt":
        raise SystemExit("Windows required")
    with tempfile.TemporaryDirectory(prefix="zhistep-smoke-") as tmp:
        check(Path(tmp))
