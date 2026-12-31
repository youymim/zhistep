using System;
using System.Collections.Generic;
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

// Local handles never leave the host. A ticket permits one sequential pass over a
// user-selected file, with exactly the same append limits as classroom/books.py.
internal sealed class SelectedBooks : IDisposable
{
    const int Chunk = 640 * 1024;
    static readonly Dictionary<string, int> LimitMiB = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase) {
        {".txt", 8}, {".md", 8}, {".markdown", 8}, {".docx", 32}, {".pdf", 1024}
    };
    readonly Dictionary<Guid, FileStream> files = new Dictionary<Guid, FileStream>();
    readonly System.Windows.Forms.Timer expiry = new System.Windows.Forms.Timer { Interval = 600000 };

    public SelectedBooks() { expiry.Tick += (s,e) => Clear(); }

    public void Close(Guid ticket)
    {
        if (files.TryGetValue(ticket, out var file)) {
            files.Remove(ticket);
            file.Dispose();
        }
        if (files.Count == 0) expiry.Stop();
    }

    public void Clear()
    {
        expiry.Stop();
        foreach (var file in files.Values) file.Dispose();
        files.Clear();
    }

    public void Dispose() { Clear(); expiry.Dispose(); }

    static FileStream Open(string path)
    {
        // Exclude UNC/device paths, alternate streams, mapped network drives and links.
        if (path.Length < 4 || path[1] != ':' || path[2] != '\\' || path.IndexOf(':', 2) >= 0 ||
            !LimitMiB.TryGetValue(Path.GetExtension(path), out int limit))
            throw new InvalidDataException();
        DriveType drive = new DriveInfo(path).DriveType;
        if (drive != DriveType.Fixed && drive != DriveType.Removable &&
            drive != DriveType.CDRom && drive != DriveType.Ram)
            throw new InvalidDataException();
        for (var dir = Path.GetDirectoryName(path); dir != null; dir = Path.GetDirectoryName(dir))
            if ((File.GetAttributes(dir) & FileAttributes.ReparsePoint) != 0) throw new InvalidDataException();
        if ((File.GetAttributes(path) & (FileAttributes.ReparsePoint | FileAttributes.Directory | FileAttributes.Device)) != 0)
            throw new InvalidDataException();
        var file = File.Open(path, FileMode.Open, FileAccess.Read, FileShare.Read);
        try {
            if (!file.CanSeek || file.Length == 0 || file.Length > limit * 1024L * 1024)
                throw new InvalidDataException();
            return file;
        } catch {
            file.Dispose();
            throw;
        }
    }

    public string Register(string[] paths)
    {
        Clear();
        if (paths.Length > 32) throw new InvalidDataException();
        var result = new List<string>();
        try {
            foreach (string path in paths) {
                Guid ticket = Guid.NewGuid();
                FileStream file = files[ticket] = Open(path);
                string name = Uri.EscapeDataString(Path.GetFileName(path));
                result.Add($"{{\"ticket\":\"{ticket}\",\"name\":\"{name}\",\"size\":{file.Length}}}");
            }
            if (files.Count != 0) expiry.Start();
            return "[" + String.Join(",", result) + "]";
        } catch {
            Clear();
            throw;
        }
    }

    public async Task Append(TextWriter worker, Guid id, Guid ticket, int offset, string upload)
    {
        if (!files.TryGetValue(ticket, out var file) || offset != file.Position || offset >= file.Length)
            throw new InvalidDataException();
        string key = "null";
        if (offset != 0 || upload != "") {
            if (offset == 0 || !Guid.TryParseExact(upload, "D", out Guid uid)) throw new InvalidDataException();
            key = $"\"{uid}\"";
        }
        expiry.Stop();
        expiry.Start();
        // No file bytes or base64 pass through the WebView. The worker receives an
        // ordinary books.append and sends its offset acknowledgement directly to JS.
        await Task.Run(() => {
            var buffer = new byte[Chunk];
            int count = file.Read(buffer, 0, buffer.Length);
            if (count == 0) throw new EndOfStreamException();
            string data = Convert.ToBase64String(buffer, 0, count);
            worker.WriteLine($"{{\"id\":\"{id}\",\"path\":\"books\",\"cmd\":{{\"op\":\"append\"," +
                $"\"offset\":{offset},\"upload\":{key},\"content\":\"{data}\"}}}}");
        });
        if (files.ContainsKey(ticket) && file.Position == file.Length) Close(ticket);
    }
}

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
    TextWriter requests;
    readonly SelectedBooks books = new SelectedBooks();
    readonly Func<string[]> pickBooks;
    bool bookBusy;
    TaskCompletionSource<bool> closing;
    bool exiting, loaded;

    ClassroomWindow()
    {
        pickBooks = ChooseBooks;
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
            await core.AddScriptToExecuteOnDocumentCreatedAsync("window.__zhiNativeBooks = true;");
            if (exiting) return;
            core.SetVirtualHostNameToFolderMapping("zhistep.example", Path.Combine(Root, "ui"),
                CoreWebView2HostResourceAccessKind.Deny);
            core.NavigationStarting += (s,e) => {
                if (!e.Uri.StartsWith(Origin + "/", StringComparison.Ordinal)) e.Cancel = true;
                else books.Clear();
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
        } catch (Exception) {
            Fail("无法启动知阶，请检查安装文件、WebView2 和本地数据目录。");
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
        requests = TextWriter.Synchronized(new StreamWriter(worker.StandardInput.BaseStream, new UTF8Encoding(false)) {
            AutoFlush = true
        });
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

    string[] ChooseBooks()
    {
        using (var dialog = new OpenFileDialog {
            Title = "选择本机教材（一次最多 32 份）", Multiselect = true, CheckFileExists = true,
            RestoreDirectory = true, DereferenceLinks = false,
            Filter = "教材 (*.txt;*.md;*.markdown;*.docx;*.pdf)|*.txt;*.md;*.markdown;*.docx;*.pdf"
        }) {
            return dialog.ShowDialog(this) == DialogResult.OK ? dialog.FileNames : Array.Empty<string>();
        }
    }

    async void BookMessage(string message)
    {
        string[] fields = message.Split(':');
        if (fields.Length < 2 || !Guid.TryParseExact(fields[1], "D", out Guid id)) return;
        if (fields[0] == "book-close" && fields.Length == 2) { books.Close(id); return; }
        string error = "读取已中断，请重新选择本机教材。";
        if (!bookBusy && closing == null) {
            bookBusy = true;
            try {
                if (fields[0] == "book-pick" && fields.Length == 2) {
                    error = "请选择最多 32 份本机教材，检查文件大小、格式及读取权限。网络目录和链接请先另存到本机。";
                    string data = books.Register(pickBooks());
                    view.CoreWebView2.PostWebMessageAsJson($"{{\"id\":\"{id}\",\"status\":200,\"data\":{data}}}");
                    return;
                }
                if (fields[0] == "book-read" && fields.Length == 5 &&
                    Guid.TryParseExact(fields[2], "D", out Guid ticket) && int.TryParse(fields[3], out int offset)) {
                    await books.Append(requests, id, ticket, offset, fields[4]);
                    return;
                }
            } catch (Exception) {
                // Dialog and filesystem exceptions may include the full local path.
            } finally { bookBusy = false; }
        }
        if (!exiting) view.CoreWebView2.PostWebMessageAsJson(
            $"{{\"id\":\"{id}\",\"status\":400,\"data\":{{\"error\":\"{error}\"}}}}");
    }

    void Receive(object sender, CoreWebView2WebMessageReceivedEventArgs e)
    {
        if (exiting || !e.Source.StartsWith(Origin + "/", StringComparison.Ordinal)) return;
        var json = e.WebMessageAsJson;
        if (json.Length < 200 && json.StartsWith("\"book-", StringComparison.Ordinal)) {
            string message = e.TryGetWebMessageAsString();
            // Open the modal dialog after returning from the WebView2 event.
            OnUI(() => BookMessage(message));
            return;
        }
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
        books.Dispose();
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
