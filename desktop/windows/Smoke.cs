// A test-only harness loads the actual distribution assembly in its own app domain.
using System;
using System.IO;
using System.Reflection;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.WinForms;

internal static class Smoke
{
    static async Task WaitFor(WebView2 view, string expression)
    {
        for (int i = 0; i < 200; ++i) {
            if (view.CoreWebView2 != null && await view.CoreWebView2.ExecuteScriptAsync(expression) == "true") return;
            await Task.Delay(100);
        }
        throw new Exception("Timed out during " + expression);
    }

    static async void Exercise(Form window, WebView2 view, bool restore)
    {
        try {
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
            Console.WriteLine("WebView2 " + view.CoreWebView2.Environment.BrowserVersionString);
            window.Close();
        } catch (Exception error) {
            Console.Error.WriteLine(error.Message);
            Environment.ExitCode = 1;
            window.Close();
        }
    }

    [STAThread]
    static void Main(string[] args)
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
            window.Shown += (sender, e) => Exercise(window, view, args.Length != 0);
            Application.Run(window);
        }
    }
}
