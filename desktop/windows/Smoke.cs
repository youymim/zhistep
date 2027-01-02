// A test-only harness loads the actual distribution assembly in its own app domain.
using System;
using System.IO;
using System.Reflection;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.WinForms;

internal static class Smoke
{
    internal static async Task WaitFor(WebView2 view, string expression)
    {
        for (int i = 0; i < 200; ++i) {
            if (view.CoreWebView2 != null && await view.CoreWebView2.ExecuteScriptAsync(expression) == "true") return;
            await Task.Delay(100);
        }
        throw new Exception("Timed out during " + expression);
    }

    static async Task CheckBooks(Form window, WebView2 view)
    {
        // Substitute only the dialog result. All I/O, validation, IPC, and indexing use shipped code.
        var picker = window.GetType().GetField("pickBooks", BindingFlags.NonPublic | BindingFlags.Instance);
        if (picker == null) throw new Exception("Native book selection is missing");
        var folder = Directory.CreateDirectory(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "PrivateShelf-自测"));
        string book = Path.Combine(folder.FullName, "语法 & 100%.md");
        string other = Path.Combine(folder.FullName, "附录.txt");
        string large = Path.Combine(folder.FullName, "超限.txt");
        File.WriteAllText(book, "首段标记\n\n" + new string('文', 465000) + "\n\n末尾核验");
        File.WriteAllText(other, "另一份自写的材料。");
        using (var file = File.Create(large)) file.SetLength(8 * 1024 * 1024 + 1);
        var core = view.CoreWebView2;
        await core.ExecuteScriptAsync("location.hash='library'");
        await WaitFor(view, "window.__zhiNativeBooks && !!document.querySelector('#bookFile')");
        await core.ExecuteScriptAsync(@"
            window.bookCheck={parts:[],leak:false,denied:0};
            bookCheck.read=ticket=>{
              bookCheck.probe=crypto.randomUUID();
              chrome.webview.postMessage('book-read:'+bookCheck.probe+':'+ticket+':0:');
            };
            chrome.webview.addEventListener('message',({data})=>{
              if (JSON.stringify(data).includes('PrivateShelf-')) bookCheck.leak=true;
              if (data.data?.upload) bookCheck.parts.push(data.data.offset);
              if (data.data?.[0]?.ticket) bookCheck.ticket=data.data[0].ticket;
              if (Array.isArray(data.data) && !data.data.length) bookCheck.cancelled=true;
              if (data.id===bookCheck.probe && data.status===400) bookCheck.denied++;
            });");
        const string click = "document.querySelector('#bookFile').click()";
        picker.SetValue(window, (Func<string[]>)(() => Array.Empty<string>()));
        await core.ExecuteScriptAsync(click);
        await WaitFor(view, "bookCheck.cancelled && document.querySelector('#notice').hidden");
        await core.ExecuteScriptAsync("bookCheck.read('PrivateShelf-自测/附录.txt')");
        await WaitFor(view, "bookCheck.denied===1 && !bookCheck.leak");
        picker.SetValue(window, (Func<string[]>)(() => new[]{book, large}));
        await core.ExecuteScriptAsync(click);
        await WaitFor(view, "!document.querySelector('#notice').hidden && !bookCheck.parts.length");
        using (File.Open(book, FileMode.Open, FileAccess.ReadWrite, FileShare.None)) { }
        await core.ExecuteScriptAsync("document.querySelector('[data-do=dismiss]').click()");
        picker.SetValue(window, (Func<string[]>)(() => new[]{book, other}));
        await core.ExecuteScriptAsync(@"
            const stopEarly=new MutationObserver(()=>{
              const stop=document.querySelector('[data-book=stop]');
              if (stop) { stopEarly.disconnect(); stop.click(); bookCheck.stopped=true; }
            });
            stopEarly.observe(document.querySelector('#bookTransfer'),{childList:true});");
        await core.ExecuteScriptAsync(click);
        await WaitFor(view, "bookCheck.stopped && !document.querySelector('#bookTransfer').childElementCount");
        await core.ExecuteScriptAsync("bookCheck.read(bookCheck.ticket)");
        await WaitFor(view, "bookCheck.denied===2 && bookCheck.parts.length<3 && !document.querySelector('[data-entry]')");
        using (File.Open(book, FileMode.Open, FileAccess.ReadWrite, FileShare.None)) { }
        using (File.Open(other, FileMode.Open, FileAccess.ReadWrite, FileShare.None)) { }
        if (Directory.GetFiles(Path.Combine("test-profile", "data", "book-cache")).Length != 0)
            throw new Exception("Cancelled transfer left cached bytes");
        await core.ExecuteScriptAsync("bookCheck.parts=[];" + click);
        await WaitFor(view, "document.querySelectorAll('#libraryItems [data-do=source]').length===2");
        await WaitFor(view, "bookCheck.parts.length===4 && bookCheck.parts[0]===655360 && !bookCheck.leak");
        using (File.Open(book, FileMode.Open, FileAccess.ReadWrite, FileShare.None)) { }
        await core.ExecuteScriptAsync("bookCheck.read(bookCheck.ticket)");
        await WaitFor(view, "bookCheck.denied===3 && !bookCheck.leak");
        // Shorten the idle interval for this one check without changing the production default.
        const BindingFlags fields = BindingFlags.Instance | BindingFlags.NonPublic;
        object selected = window.GetType().GetField("books", fields).GetValue(window);
        var expiry = (Timer)selected.GetType().GetField("expiry", fields).GetValue(selected);
        int interval = expiry.Interval;
        expiry.Interval = 100;
        await core.ExecuteScriptAsync("bookCheck.ticket=null; chrome.webview.postMessage('book-pick:'+crypto.randomUUID())");
        await WaitFor(view, "!!bookCheck.ticket");
        for (int i=0; i<50 && expiry.Enabled; i++) await Task.Delay(50);
        expiry.Interval = interval;
        await core.ExecuteScriptAsync("bookCheck.read(bookCheck.ticket)");
        await WaitFor(view, "bookCheck.denied===4 && !bookCheck.leak");
        using (File.Open(book, FileMode.Open, FileAccess.ReadWrite, FileShare.None)) { }
        await core.ExecuteScriptAsync(@"
            const drop=new DataTransfer();
            drop.items.add(new File(['拖放测试正文。'],'拖放.txt'));
            document.dispatchEvent(new DragEvent('drop',{dataTransfer:drop,cancelable:true}));");
        await WaitFor(view, "document.querySelector('#libraryItems').textContent.includes('拖放.txt')");
        await core.ExecuteScriptAsync(
            "[...document.querySelectorAll('#libraryItems [data-do=source]')].find(b=>b.textContent.includes('语法 & 100%.md')).click()");
        await WaitFor(view, "!!document.querySelector('#P1') && document.body.textContent.includes('末尾核验')");
        Console.WriteLine("PASS native books (synthetic chooser), limits, cancel/cleanup, chunks, denied path, ticket expiry, drag and drop");
    }

    static async Task Exercise(Form window, WebView2 view, bool restore)
    {
        string selector = restore ? "[data-do=open]" : "[data-do=start][data-value=python]";
        await WaitFor(view, $"!!document.querySelector('{selector}') && !!document.querySelector('[data-do=settings]')");
        await view.CoreWebView2.ExecuteScriptAsync("document.querySelector('[data-do=settings]').click()");
        await WaitFor(view, "document.querySelector('dialog[open] #apiKey')?.type === 'password'");
        await view.CoreWebView2.ExecuteScriptAsync("document.querySelector('dialog [data-do=close]').click()");
        await WaitFor(view, "!document.querySelector('dialog').open");
        await view.CoreWebView2.ExecuteScriptAsync($"document.querySelector('{selector}').click()");
        await WaitFor(view, "!!document.querySelector('#draft')");
        if (restore) {
            await WaitFor(view, "document.querySelector('#draft').value === '本机测试草稿'");
            await WaitFor(view, "document.querySelector('.record.assist strong')?.innerText === '答疑'");
            await CheckBooks(window, view);
        } else {
            await view.CoreWebView2.ExecuteScriptAsync(
                "const start=document.querySelector('#draft');start.value='先画箭头';start.dispatchEvent(new Event('input',{bubbles:true}))");
            await view.CoreWebView2.ExecuteScriptAsync("document.querySelector('[data-do=ask]').click()");
            await WaitFor(view, "!!document.querySelector('dialog[open] [data-do=example]')");
            await view.CoreWebView2.ExecuteScriptAsync("document.querySelector('dialog [data-do=example]').click()");
            await WaitFor(view, "document.querySelector('.record.assist strong')?.innerText === '答疑'");
            await WaitFor(view, "document.querySelector('#draft').value === '先画箭头'");
            await view.CoreWebView2.ExecuteScriptAsync(
                "const box=document.querySelector('#draft');box.value='本机测试草稿';box.dispatchEvent(new Event('input',{bubbles:true}))");
        }
    }

    [STAThread]
    static void Main(string[] args) => Run(args, Exercise);

    internal static void Run(string[] args, Func<Form, WebView2, bool, Task> exercise)
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        string root = AppDomain.CurrentDomain.BaseDirectory;
        var assembly = Assembly.LoadFrom(Path.Combine(root, "ZhiStep.exe"));
        var type = assembly.GetType("ClassroomWindow", true);
        string profile = Path.Combine(root, "test-profile");
        var field = type.GetField("Profile", BindingFlags.Static | BindingFlags.NonPublic);
        field.SetValue(null, profile);
        if ((string)field.GetValue(null) != profile) throw new Exception("Failed to isolate profile");
        using (var window = (Form)Activator.CreateInstance(type, true)) {
            window.Opacity = 0;
            window.ShowInTaskbar = false;
            var view = (WebView2)type.GetField("view", BindingFlags.Instance | BindingFlags.NonPublic).GetValue(window);
            window.Shown += async (sender, e) => {
                try {
                    await exercise(window, view, args.Length != 0);
                    Console.WriteLine("WebView2 " + view.CoreWebView2.Environment.BrowserVersionString);
                } catch (Exception error) {
                    Console.Error.WriteLine(error.Message);
                    Environment.ExitCode = 1;
                }
                window.Close();
            };
            Application.Run(window);
        }
    }
}
