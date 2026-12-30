using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

[assembly: AssemblyTitle("知阶")]
[assembly: AssemblyProduct("知阶 ZhiStep")]
[assembly: AssemblyVersion("@VERSION@.0")]
[assembly: AssemblyInformationalVersion("@VERSION@+@COMMIT@")]

internal sealed class ClassroomWindow : Form
{
    const string Origin = "https://zhistep.example";
    const string Title = "知阶 · ZhiStep";
    static readonly string Root = AppDomain.CurrentDomain.BaseDirectory;
    static readonly string Profile = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "ZhiStep");
    readonly WebView2 view = new WebView2 { Dock = DockStyle.Fill, Visible = false };
    readonly Label splash = new Label {
        Text = "知阶   ·   正在打开课堂…", TextAlign = ContentAlignment.MiddleCenter,
        ForeColor = Color.FromArgb(33,93,236), Dock = DockStyle.Fill,
        Font = new Font("Microsoft YaHei UI", 14)
    };
    Process worker;
    StreamWriter requests;
    TaskCompletionSource<bool> closing;
    bool exiting, loaded;

    ClassroomWindow()
    {
        Text = Title;
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        BackColor = Color.FromArgb(248,250,253);
        StartPosition = FormStartPosition.CenterScreen;
        var bounds = Screen.PrimaryScreen.WorkingArea;
        MinimumSize = new Size(Math.Min(680, bounds.Width), Math.Min(500, bounds.Height));
        Size = new Size(Math.Min(1350, bounds.Width * 9 / 10), Math.Min(920, bounds.Height * 9 / 10));
        Controls.Add(splash);
        Controls.Add(view);
        Shown += Initialize;
        FormClosing += BeforeClose;
        FormClosed += (s,e) => StopWorker();
    }

    async void Initialize(object sender, EventArgs args)
    {
        try {
            Directory.CreateDirectory(Path.Combine(Profile, "data"));
            if (!File.Exists(Path.Combine(Root, "ui", "index.html")) ||
                !File.Exists(Path.Combine(Root, "runtime", "python.exe")))
                throw new FileNotFoundException("请完整解压或重新安装知阶，不能单独移动 EXE 文件。");
            var env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(Profile, "WebView"));
            if (exiting) return;
            // Initialize even if the control is still under the loading label.
            view.Visible = true;
            await view.EnsureCoreWebView2Async(env);
            if (exiting) return;
            var core = view.CoreWebView2;
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.AreDefaultContextMenusEnabled = false;
            core.Settings.AreHostObjectsAllowed = false;
            core.Settings.IsStatusBarEnabled = false;
            core.Settings.IsZoomControlEnabled = true;
            core.Settings.IsWebMessageEnabled = true;
            core.SetVirtualHostNameToFolderMapping("zhistep.example", Path.Combine(Root, "ui"),
                CoreWebView2HostResourceAccessKind.Deny);
            core.NavigationStarting += (s,e) => {
                if (!e.Uri.StartsWith(Origin + "/", StringComparison.Ordinal)) e.Cancel = true;
            };
            core.NewWindowRequested += (s,e) => {
                e.Handled = true;
                const string keys = "https://platform.deepseek.com/api_keys";
                if (e.IsUserInitiated && e.Uri == keys) {
                    try { Process.Start(keys); }
                    catch (System.ComponentModel.Win32Exception) {
                        MessageBox.Show("请在浏览器中打开 " + keys, Title);
                    }
                }
            };
            core.PermissionRequested += (s,e) => e.State = CoreWebView2PermissionState.Deny;
            core.NavigationCompleted += (s,e) => {
                if (exiting) return;
                if (!e.IsSuccess) { Fail("课堂界面未能加载，请检查安装文件是否完整。"); return; }
                loaded = true;
                splash.Hide();
                view.BringToFront();
                view.Focus();
            };
            core.WebMessageReceived += Receive;
            StartWorker();
            core.Navigate(Origin + "/index.html");
        } catch (WebView2RuntimeNotFoundException) {
            if (MessageBox.Show("需要 Microsoft Edge WebView2 运行时。要打开微软官方下载页吗？安装后请重新启动知阶。",
                Title, MessageBoxButtons.YesNo, MessageBoxIcon.Information) == DialogResult.Yes)
                Process.Start("https://developer.microsoft.com/microsoft-edge/webview2/#download");
            exiting = true;
            Close();
        } catch (Exception ex) {
            Fail("无法启动知阶，请检查安装文件、WebView2 和本地数据目录。\n" + ex.Message);
        }
    }

    void StartWorker()
    {
        var dir = Path.Combine(Root, "runtime");
        var start = new ProcessStartInfo(Path.Combine(dir, "python.exe"), "-B -u -X utf8 -m classroom.desktop") {
            UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = dir,
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8
        };
        start.EnvironmentVariables["ZHISTEP_DB"] = Path.Combine(Profile, "data", "classroom.sqlite3");
        worker = Process.Start(start);
        requests = new StreamWriter(worker.StandardInput.BaseStream, new UTF8Encoding(false)) {
            AutoFlush = true
        };
        worker.OutputDataReceived += (s,e) => {
            if (e.Data != null) OnUI(() => view.CoreWebView2.PostWebMessageAsJson(e.Data));
        };
        worker.ErrorDataReceived += (s,e) => { }; // Keep user content out of logs.
        worker.Exited += (s,e) => OnUI(() => Fail("本地课堂进程已停止。请关闭后重开知阶，若仍失败请重新安装。"));
        worker.EnableRaisingEvents = true;
        worker.BeginErrorReadLine();
        worker.BeginOutputReadLine();
    }

    void OnUI(Action callback)
    {
        try { BeginInvoke((Action)(() => { if (!exiting && !IsDisposed) callback(); })); }
        catch (InvalidOperationException) { /* Window was closed. */ }
    }

    void Receive(object sender, CoreWebView2WebMessageReceivedEventArgs e)
    {
        if (exiting || !e.Source.StartsWith(Origin + "/", StringComparison.Ordinal)) return;
        var json = e.WebMessageAsJson;
        if (json == "\"saved\"" || json == "\"save-failed\"") {
            closing?.TrySetResult(json == "\"saved\"");
            return;
        }
        // WebMessageAsJson may include formatting. Use a single line for each request.
        try { requests.WriteLine(json.Replace("\n","").Replace("\r","")); }
        catch (IOException) { Fail("本地课堂已断开，请重新启动知阶。"); }
    }

    async void BeforeClose(object sender, FormClosingEventArgs e)
    {
        if (exiting || !loaded || e.CloseReason == CloseReason.WindowsShutDown) {
            exiting = true;
            return;
        }
        e.Cancel = true;
        if (closing != null) return;
        closing = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        bool saved = false;
        try {
            view.Enabled = false;
            view.CoreWebView2.PostWebMessageAsString("prepare-close");
            var answer = closing.Task;
            saved = await Task.WhenAny(answer, Task.Delay(4500)) == answer && answer.Result;
        } catch (Exception) { }
        if (exiting) return;
        if (!saved && MessageBox.Show("最后的草稿可能还没保存。仍要退出吗？", Title,
            MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) != DialogResult.Yes) {
            closing = null;
            view.Enabled = true;
            return;
        }
        exiting = true;
        BeginInvoke((Action)Close);
    }

    void Fail(string message)
    {
        if (exiting) return;
        exiting = true;
        BeginInvoke((Action)(() => { MessageBox.Show(this, message, Title, MessageBoxButtons.OK, MessageBoxIcon.Error); Close(); }));
    }

    void StopWorker()
    {
        if (worker == null) return;
        try {
            requests?.Dispose();
            if (!worker.WaitForExit(2000)) worker.Kill();
        } catch (InvalidOperationException) { }
          catch (IOException) { }
        finally { worker.Dispose(); }
    }

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    static extern IntPtr FindWindow(string cls, string title);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr window, int cmd);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr window);

    [STAThread]
    static void Main()
    {
        bool first;
        using (var mutex = new Mutex(true, @"Local\ZhiStep.Classroom.1", out first)) {
            if (!first) {
                var old = FindWindow(null, Title);
                if (old != IntPtr.Zero) { ShowWindow(old, 9); SetForegroundWindow(old); }
                return;
            }
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using (var window = new ClassroomWindow()) Application.Run(window);
        }
    }
}
