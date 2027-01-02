// Compiled with Smoke.cs only for the isolated, offline P15 regression.
using System;
using System.IO;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using static Smoke;

internal static class OpeningSmoke
{
    [STAThread]
    static void Main(string[] args) => Run(args, Exercise);

    static async Task Click(WebView2 view, string selector)
    {
        // A range change can replace the whole preview before the click handler
        // has finished scrolling it. The original button is re-enabled in finally.
        await WaitFor(view, $"!findOne('#app').inert && !!findOne('{selector}:enabled')");
        var accepted = await view.CoreWebView2.ExecuteScriptAsync(
            $"window.clicked=findOne('{selector}'); clicked.click(); clicked.disabled");
        if (accepted != "true") throw new Exception("Click was ignored: " + selector);
        await WaitFor(view, "!clicked.disabled && !findOne('#app').inert");
    }

    static async Task Exercise(Form window, WebView2 view, bool restore)
    {
        bool confirmed = false, external = false;
        view.CoreWebView2InitializationCompleted += (sender, args) => {
            if (!args.IsSuccess) return;
            var browser = view.CoreWebView2;
            browser.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All);
            browser.WebResourceRequested += (s, e) => {
                if (e.Request.Uri.StartsWith("https://zhistep.example/", StringComparison.Ordinal)) return;
                external = true;
                e.Response = browser.Environment.CreateWebResourceResponse(Stream.Null, 403, "Offline", "");
            };
            browser.Settings.AreDefaultScriptDialogsEnabled = false;
            browser.ScriptDialogOpening += (s, e) => {
                if (e.Kind == CoreWebView2ScriptDialogKind.Confirm && e.Message.Contains("查询模型列表")) {
                    confirmed = true;
                    e.Accept();
                }
            };
        };
        await WaitFor(view, "window.__zhiNativeBooks && !!document.querySelector('main [data-do=library]')");
        var core = view.CoreWebView2;
        await core.ExecuteScriptAsync("window.fixture=" + File.ReadAllText("inputs.json") + @";
            window.findOne = selector => document.querySelector(selector);
            window.leak = false;
            chrome.webview.addEventListener('message', ({data}) => {
                const text = JSON.stringify(data);
                if (text.includes(fixture.key) || /三十个或等价表述|""private""|""criteria""/.test(text)) leak = true;
            });");
        if (restore) {
            await WaitFor(view, "findOne('.mode.connected') && findOne('[data-do=open]')?.innerText.includes('继续上课')");
            await Click(view, "[data-do=open]");
        } else {
            await Click(view, "[data-do=settings]");
            await WaitFor(view, "findOne('dialog[open] #apiKey')?.type==='password' && !!findOne('#rememberKey')");
            await core.ExecuteScriptAsync(@"
                findOne('#apiKey').value=fixture.key;
                findOne('#rememberKey').checked=true");
            await Click(view, "[data-do=connectModel]");
            await WaitFor(view, "findOne('#modelResult')?.innerText.includes('模型列表可用')");
            if (!confirmed) throw new Exception("Missing model list confirmation");
            await Click(view, "dialog [data-do=close]");
            await WaitFor(view, "!findOne('dialog').open && !!findOne('.mode.connected')");
            await Click(view, "main [data-do=library]");
            await WaitFor(view, "!!findOne('#material')");
            await core.ExecuteScriptAsync(@"
                findOne('#filename').value='网络连接.md';
                findOne('#material').value=fixture.book");
            await Click(view, "[data-do=import]");
            await Click(view, "#P15 [data-do=onlySpan]");
            await WaitFor(view, "findOne('#first')?.value==='15' && findOne('#last')?.value==='15'");
            await Click(view, "[data-do=autoStudy]");
            await WaitFor(view, "findOne('dialog[open]')?.innerText.includes('15–15') && !!findOne('[data-do=startSection]')");
            File.WriteAllText("consent", "");
            await Click(view, "[data-do=startSection]");
        }
        await WaitFor(view, @"findOne('main').innerText.includes('第一道题还没生成成功')
            && findOne('main').innerText.includes('未提供的来源')
            && !findOne('main [data-do=teach], #draft') && findOne('#notice').hidden
            && findOne('[data-do=proceed]:enabled')?.innerText.includes('重试这一步')");
        if (restore) {
            File.WriteAllText("retry", "");
            await Click(view, "[data-do=proceed]");
            await WaitFor(view, @"!!findOne('#draft') && findOne('#thread .question')?.innerText===fixture.exercise
                && document.querySelectorAll('#thread .question').length===1 && findOne('.corner')?.innerText.includes('本次')");
        }
        if (external) throw new Exception("External WebView2 request blocked");
        if (await core.ExecuteScriptAsync("!leak") != "true")
            throw new Exception("Private answer or key in WebView2 reply");
    }
}
