# 知阶桌面版 0.12.0 · Windows x64

这是本机单用户课堂的独立桌面窗口。安装包自带 CPython 和依赖，学习时无需运行命令、打开浏览器或启动网页服务。桌面版与网页端共用课堂界面和教学规则，默认离线，资料课可[配置 DeepSeek](环境与授权.md)。

## 安装或免安装

- 安装版。运行 ZhiStep-0.12.0-Windows-x64-Setup.exe。安装到当前用户的应用目录，创建桌面和开始菜单快捷方式。以后双击「知阶」。关闭主窗口会请求保存答题草稿并停止课堂进程。若出现保存警告，选择暂不退出可返回检查。
- 免安装版。把 ZhiStep-0.12.0-Windows-x64-Portable.zip 完整解压到固定文件夹，打开 ZhiStep.exe。请保留同目录的 DLL、ui、runtime。安装版和免安装版共用同一份学习数据。
- 环境。面向 64 位 Windows 10/11，依赖 .NET Framework 4.8 或以上和 [Microsoft Edge WebView2 Evergreen Runtime](https://developer.microsoft.com/microsoft-edge/webview2/#download)。Windows 11 通常已带 WebView2。缺少运行时请按提示从微软安装。
- 这一版没有代码签名，Windows 可能显示发布者未知。仅使用来源可信的文件，勿关闭系统安全保护。可用 PowerShell 的 Get-FileHash 对照下方 SHA-256。
- 安装包和便携包为单独交付的构建产物。GitHub 的 Download ZIP 仅含源码，启动知阶.bat 继续作为网页版入口。

## 升级和备份

升级前退出知阶并复制 `%LOCALAPPDATA%\ZhiStep\data` 到私有备份位置。已有 0.2.0 或后续版本时也可以先在「使用帮助」里点「备份本机数据」。然后运行新版安装包，或把便携包解压到新文件夹。启动时保留原课堂并按需新增计划和用时表。恢复备份前先退出，另存现有数据目录，复制所选备份到空 data 目录，命名为 classroom.sqlite3。备份含原文和作答，需单独保管及清除。

## 模型和资料

首页点「接入 DeepSeek」，按提示在控制台创建密钥。桌面版默认只在本次运行使用。勾选加密保存后，用当前 Windows 账户的 DPAPI 保护密钥，保存至 `%LOCALAPPDATA%\ZhiStep\data\deepseek.key`。不要复制或分享这个文件。SQLite 备份不包含它。卸载保留数据目录，如需清除已保存的密钥，先在「模型设置」中断开连接。

依次导入课程后，点「多门课一起规划」。有具体求职方向时可以写一句话。核对将发送的正文和费用，在「求职路线」点「分析全文并规划」。分析结果随课堂保存在本机。每章可打开「分析依据」核对原文，旧版的章首节选不会当作全文分析。也可在单份资料里直接点「DeepSeek 自动上课」。详见 [使用步骤](../README.md)、[大文件导入](大文件导入.md) 和 [学习计划](学习计划.md)。

## 学习记录

桌面版保存在 `%LOCALAPPDATA%\ZhiStep\data\classroom.sqlite3`。按 Win+R，输入 `%LOCALAPPDATA%\ZhiStep` 即可查看。升级和卸载保留此目录。安装文件在 `%LOCALAPPDATA%\Programs\ZhiStep`。卸载可用系统的「已安装的应用」。

从网页版迁移时，请先退出两个版本并备份数据。旧版数据库位于原项目的 `data\classroom.sqlite3`。仅当桌面版还没有学习记录时，才将旧库复制到上面的桌面版 data 目录。若目录不存在可以新建。若已经有同名数据库，先单独备份，再在确认空库后移走该空库。不要覆盖有用的记录，当前版本不自动合并两个数据库。

## 开发和再构建

- 外壳在 desktop/windows/ZhiStep.cs，使用 WinForms 与 WebView2。虚拟域名 zhistep.example 映射到随包静态资源，限制外部导航和弹窗。没有 HTTP 监听器。桌面请求经 classroom/static/desktop.js、WebView2 消息和进程标准输入输出进入 classroom/desktop.py。只允许 home、run、source、planner、roadmap、action、model 和本机 pdf 预览八个入口。密钥经 model 独立传递，不写入课堂数据库。仅在主动点击控制台链接时，允许用系统浏览器打开 DeepSeek 密钥页面。
- 依赖锁定为 Windows x64 CPython 3.12.10 嵌入版，WebView2 SDK 1.0.3650.58，.NET Framework 4.8 参考程序集 1.0.3，Roslyn 4.12.0。Windows wheel 的散列保存在 desktop/windows/wheels.sha256。修改 requirements.lock 后重新下载并核验 Windows wheel，审查同步更新清单。
- 下面的命令用于开发。构建机需 Python 3.12、dotnet 8 运行时、ImageMagick 7 的 magick、NSIS 3.11 的 makensis，并使其可从 PATH 运行。首次构建需要访问 python.org、NuGet 和 PyPI。只从审查过的干净工作区构建。开发时不要向 classroom、examples、schemas、prompts 中放入个人数据。
- 构建产物位于 dist。脚本会重建 build/windows/ZhiStep。测试用户无需安装任何构建工具。

```sh
python3.12 scripts/setup.py
.venv/bin/python -m pip install -r requirements-browser.txt
.venv/bin/python -m playwright install chromium
.venv/bin/python desktop/windows/build.py
.venv/bin/python scripts/desktop_check.py
.venv/bin/python scripts/browser_check.py
.venv/bin/python scripts/guided_check.py
.venv/bin/python scripts/roadmap_check.py
.venv/bin/python scripts/imports_check.py
.venv/bin/python scripts/planning_check.py
.venv/bin/python scripts/controlled_check.py
```

Windows 下在项目根目录复用已有环境。构建前确认打包目录没有个人文件，构建工具已在 PATH。桌面和受控模型脚本需要先完成构建，使用合成响应，不读取密钥或调用供应商。

```powershell
.\.venv\Scripts\python.exe check.py
.\.venv\Scripts\python.exe -m unittest discover -s tests
.\.venv\Scripts\python.exe desktop/windows/build.py
.\.venv\Scripts\python.exe scripts/browser_check.py
.\.venv\Scripts\python.exe scripts/guided_check.py
.\.venv\Scripts\python.exe scripts/roadmap_check.py
.\.venv\Scripts\python.exe scripts/imports_check.py
.\.venv\Scripts\python.exe scripts/planning_check.py
.\.venv\Scripts\python.exe scripts/desktop_check.py
.\.venv\Scripts\python.exe scripts/controlled_check.py
.\.venv\Scripts\python.exe scripts/native_check.py
```

原生自动检查在完成构建的同一台 Windows 机器上运行，复用 build/windows 中的编译器、引用程序集和应用。只在临时目录编译带测试入口的隐藏窗口，测试配置与正式用户目录隔离。另可运行 `.\.venv\Scripts\python.exe scripts/upgrade_check.py 上一版解压目录\ZhiStep`，仅使用可信的 0.6.0 或更新版本。脚本让旧包生成合成数据库和备份，分别用新包检查记录及续课。

## 验证范围

0.12.0 在 Linux 上交叉构建 Windows x64 程序。校验了锁定的 Python、编译器、WebView2 和 wheel 文件。将安装程序解包，与免安装版、构建目录逐项对比，831 个应用文件一致。使用 Linux Python 3.12 运行包内应用代码，Chromium 模拟 WebView2 消息，验证课堂和关闭前保存。以 0.11.0 源码生成的隔离数据库和备份验证升级，覆盖原答、锁定、草稿、提示、续课与复测。

本版没有在真实 Windows 上执行安装、卸载或启动原生窗口。Windows DPAPI 只用替身测试文件流程。未调用真实付费模型。安装包未签名。

本次构建 SHA-256

```text
481e9431f5d80f320c570f2bf4eb640b81db71a333cb71f630fdc0171174576b  ZhiStep-0.12.0-Windows-x64-Setup.exe
7bede95a76b9631265dc6f5b295632486981865bd0310e84ed802c7a94714662  ZhiStep-0.12.0-Windows-x64-Portable.zip
```
