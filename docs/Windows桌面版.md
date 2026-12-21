# 知阶桌面版 0.1.0 · Windows x64

这是本机单用户模拟课堂的独立桌面窗口。安装包自带 CPython 和依赖，学习时无需运行命令、打开浏览器或启动网页服务。桌面版与网页端共用课堂界面和教学规则，均未接入付费模型。

## 安装或免安装

- 安装版。运行 ZhiStep-0.1.0-Windows-x64-Setup.exe。安装到当前用户的应用目录，创建桌面和开始菜单快捷方式。以后双击「知阶」。关闭主窗口会请求保存答题草稿并停止课堂进程。若出现保存警告，选择暂不退出可返回检查。
- 免安装版。把 ZhiStep-0.1.0-Windows-x64-Portable.zip 完整解压到固定文件夹，打开 ZhiStep.exe。请保留同目录的 DLL、ui、runtime。安装版和免安装版共用同一份学习数据。
- 环境。面向 64 位 Windows 10/11，依赖 .NET Framework 4.8 或以上和 [Microsoft Edge WebView2 Evergreen Runtime](https://developer.microsoft.com/microsoft-edge/webview2/#download)。Windows 11 通常已带 WebView2。缺少运行时请按提示从微软安装。
- 这一版没有代码签名，Windows 可能显示发布者未知。仅使用来源可信的文件，勿关闭系统安全保护。可用 PowerShell 的 Get-FileHash 对照下方 SHA-256。
- 安装包和便携包为单独交付的构建产物。GitHub 的 Download ZIP 仅含源码，启动知阶.bat 继续作为网页版入口。

## 学习记录

桌面版保存在 `%LOCALAPPDATA%\ZhiStep\data\classroom.sqlite3`。按 Win+R，输入 `%LOCALAPPDATA%\ZhiStep` 即可查看。升级和卸载保留此目录。安装文件在 `%LOCALAPPDATA%\Programs\ZhiStep`。卸载可用系统的「已安装的应用」。

从网页版迁移时，请先退出两个版本并备份数据。旧版数据库位于原项目的 `data\classroom.sqlite3`。仅当桌面版还没有学习记录时，才将旧库复制到上面的桌面版 data 目录。若目录不存在可以新建。若已经有同名数据库，先单独备份，再在确认空库后移走该空库。不要覆盖有用的记录，当前版本不自动合并两个数据库。

## 开发和再构建

- 外壳在 desktop/windows/ZhiStep.cs，使用 WinForms 与 WebView2。虚拟域名 zhistep.example 映射到随包静态资源，限制外部导航和弹窗。没有 HTTP 监听器。桌面请求经 classroom/static/desktop.js、WebView2 消息和进程标准输入输出进入 classroom/desktop.py。只允许 home、run、source、action 四个入口。
- 依赖锁定为 Windows x64 CPython 3.12.10 嵌入版，WebView2 SDK 1.0.3650.58，.NET Framework 4.8 参考程序集 1.0.3，Roslyn 4.12.0。Windows wheel 的散列保存在 desktop/windows/wheels.sha256。修改 requirements.lock 后重新下载并核验 Windows wheel，审查同步更新清单。
- 下面的命令用于开发。构建机需 Python 3.12、dotnet 8 运行时、ImageMagick 7 的 magick、NSIS 3.11 的 makensis，并使其可从 PATH 运行。首次构建需要访问 python.org、NuGet 和 PyPI。只从审查过的干净工作区构建。开发时不要向 classroom、examples、schemas 中放入个人数据。
- 构建产物位于 dist。脚本会重建 build/windows/ZhiStep。测试用户无需安装任何构建工具。

```sh
python3.12 scripts/setup.py
.venv/bin/python -m pip install -r requirements-browser.txt
.venv/bin/python -m playwright install chromium
.venv/bin/python desktop/windows/build.py
.venv/bin/python scripts/desktop_check.py
.venv/bin/python scripts/browser_check.py
```

## 验证范围

Linux 上交叉编译了 x64 Windows 图形程序和 Unicode NSIS 安装包。23 项单元测试、原有网页端 Chromium 验收、打包后界面与课堂进程的通信检查通过。桌面检查使用 Chromium 模拟 WebView2 消息传输，运行打包目录中的真实业务代码并用临时数据库验证退出前保存、重开、批改和进程结束。解压安装包逐一对比了 713 个载荷文件。未在原生 Windows 上执行安装、卸载、快捷方式、WebView2 控件或嵌入的 Windows Python。正式分发前应做 Windows 真机验证，尤其是中文用户名下的首次启动、输入草稿后立即关闭、快捷方式二次打开、资料导入与导出、卸载保留记录。

本次构建 SHA-256（重建时安装包元数据和文件时间可能变化）

```text
4d3690cce99db20ed50ccef35e258fe15bbd5849aff90d9a6f9dae27ee461f13  ZhiStep-0.1.0-Windows-x64-Setup.exe
ff200510fdd47b9f260ea6ff1ea1fe3151477a2a2f49205b531f3e042060f136  ZhiStep-0.1.0-Windows-x64-Portable.zip
```
