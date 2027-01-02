# 知阶桌面版 · Windows x64

<!-- zhistep-downloads -->
<!-- version 0.12.7 -->
已发布 [v0.12.7 · Windows x64 未签名体验版](https://github.com/youymim/zhistep/releases/tag/v0.12.7)，三个附件已匿名下载并核对 SHA-256。 [构建提交](https://github.com/youymim/zhistep/commit/5ae5c6f25d303f54fae3615995765d98b98462ab) · [工作流](https://github.com/youymim/zhistep/actions/runs/53259997883)

- ZhiStep-0.12.7-Windows-x64-Setup.exe，12978633 字节，SHA-256 为 `cba64be7cb28b02161ad8dcd894abc8c9af661069052f71ecf0ca73234dc24f8`
- ZhiStep-0.12.7-Windows-x64-Portable.zip，16148463 字节，SHA-256 为 `4b2a4f020731ca4061e90722ae48a82e1e43b77cb44d64143852ea5e8694ace2`
- SHA256SUMS.txt，209 字节，SHA-256 为 `816a5cdf2a3261610f651cee5622425ba147a1d046b27753154a36a5ba1310f4`
<!-- /zhistep-downloads -->

这是本机单用户课堂的独立桌面窗口。安装包自带 CPython 和依赖，学习时无需运行命令、打开浏览器或启动网页服务。桌面版与网页端共用课堂界面和教学规则，默认离线，资料课可[配置 DeepSeek](环境与授权.md)。

## 安装或免安装

- 安装版。运行以 `-Windows-x64-Setup.exe` 结尾的文件。安装到当前用户的应用目录，创建桌面和开始菜单快捷方式。以后双击「知阶」。关闭主窗口会请求保存答题草稿并停止课堂进程。若出现保存警告，选择暂不退出可返回检查。
- 免安装版。把以 `-Windows-x64-Portable.zip` 结尾的文件完整解压到固定文件夹，打开 ZhiStep.exe。请保留同目录的 DLL、ui、runtime。安装版和免安装版共用同一份学习数据。
- 环境。面向 64 位 Windows 10/11，依赖 .NET Framework 4.8 或以上和 [Microsoft Edge WebView2 Evergreen Runtime](https://developer.microsoft.com/microsoft-edge/webview2/#download)。Windows 11 通常已带 WebView2。缺少运行时请按提示从微软安装。
- 这一版没有代码签名，Windows 可能显示发布者未知。仅使用来源可信的文件，勿关闭系统安全保护。可用 PowerShell 的 Get-FileHash 对照下载区的 SHA-256。
- 安装包和便携包为单独交付的构建产物。GitHub 的 Download ZIP 仅含源码，启动知阶.bat 继续作为网页版入口。

## 升级和备份

**从界面恢复**　关闭其他打开的知阶窗口，完成或暂停导入和联网请求。从首页打开「使用帮助」→「从本机备份恢复」，按保存时间选择一份知阶生成的本机备份。核对资料和课堂数量后再确认。只恢复自己保管的可信备份。

恢复会整体替换当前学习记录、资料、计划和用量记录。程序先创建并验证当前库的副本，再在事务中恢复，发现异常时撤销更改。如要撤回本次恢复，选择刚才自动保存的副本即可。恢复后的联网课需要重新授权，未完成的导入会暂停，缓存已清除时需要重新选择原文件。学习库不含 API 密钥、外部教材原件或导入临时文件。

升级前退出知阶并复制 `%LOCALAPPDATA%\ZhiStep\data` 到私有备份位置。已有 0.2.0 或后续版本时也可以先在「使用帮助」里点「备份本机数据」。然后运行新版安装包，或把便携包解压到新文件夹。首次打开有旧课堂的未迁移库时，先在数据目录的 `backups/zhistep-before-v1-<sha256>.sqlite3` 保存经完整性检查的快照。备份失败会中止升级，请检查空间和目录权限后重试。同一份快照可以重复恢复，备份需自行保管。恢复备份前先退出，另存现有数据目录，复制所选备份到空 data 目录，命名为 classroom.sqlite3。备份含原文和作答，需单独保管及清除。

**回滚**　先另存新库和电脑上的备份，退出新版，恢复更新前的数据库副本并启动匹配版本。新版本产生的记录只保留在另存的副本中。切勿直接用旧程序写入升级后的数据库。

## 模型和资料

首页点「接入 DeepSeek」，按提示在控制台创建密钥。桌面版默认只在本次运行使用。勾选加密保存后，用当前 Windows 账户的 DPAPI 保护密钥，保存至 `%LOCALAPPDATA%\ZhiStep\data\deepseek.key`。不要复制或分享这个文件。SQLite 备份不包含它。卸载保留数据目录，如需清除已保存的密钥，先在「模型设置」中断开连接。

依次导入课程后，点「多门课一起规划」。有具体求职方向时可以写一句话。核对将发送的正文和费用，在「求职路线」点「分析全文并规划」。分析结果随课堂保存在本机。每章可打开「分析依据」核对原文，旧版的章首节选不会当作全文分析。也可在单份资料里点「开始上课」并确认本门课的发送范围。详见 [使用步骤](../README.md)、[大文件导入](大文件导入.md) 和 [学习计划](学习计划.md)。

## 学习记录

桌面版保存在 `%LOCALAPPDATA%\ZhiStep\data\classroom.sqlite3`。按 Win+R，输入 `%LOCALAPPDATA%\ZhiStep` 即可查看。升级和卸载保留此目录。安装文件在 `%LOCALAPPDATA%\Programs\ZhiStep`。卸载可用系统的「已安装的应用」。

从网页版迁移时，请先退出两个版本并备份数据。旧版数据库位于原项目的 `data\classroom.sqlite3`。仅当桌面版还没有学习记录时，才将旧库复制到上面的桌面版 data 目录。若目录不存在可以新建。若已经有同名数据库，先单独备份，再在确认空库后移走该空库。不要覆盖有用的记录，当前版本不自动合并两个数据库。

## 开发和再构建

- 外壳在 desktop/windows/ZhiStep.cs，使用 WinForms 与 WebView2。虚拟域名 zhistep.example 映射到随包静态资源，限制外部导航和弹窗。没有 HTTP 监听器。桌面请求经 classroom/static/desktop.js、WebView2 消息和进程标准输入输出进入 classroom/desktop.py。入口采用白名单，包含课堂、模型配置、本机 PDF 预览和书籍分批导入。密钥经 model 独立传递，不写入课堂数据库。仅在主动点击控制台链接时，允许用系统浏览器打开 DeepSeek 密钥页面。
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
.\.venv\Scripts\python.exe scripts/native_opening_check.py
```

首题回归使用隔离的 WebView2 和临时程序副本。只在副本中代替 HTTPS 连接，禁止课堂进程联网。通过窗口接入测试用字符串、选择合成教材的 P15 并确认范围。两次错误引用均被拒绝，重启后只重试首题。检查题数、原计划、调用阶段和窗口可见内容。`verify_windows.py --install` 会分别检查安装版和便携版。单独复查时可给 `native_opening_check.py` 传入 `--app` 和解压后的程序目录。

## 验证与复现

发布工作流从课堂源码基准和远端分配记录确定版本，向构建脚本传入 --version 与 --commit。构建器核对检出的完整提交、干净工作树和空 dist，并生成 EXE、清单、NSIS、安装信息和关于页的统一版本。开发中未提交的快照会带 -dev 标记。不要以开发快照代替发布版。

在相同 Windows 构建环境运行以下命令。第一条使用 7-Zip 解开 NSIS。第二条使用临时路径和静默安装参数，不创建快捷方式或注册卸载项。仅对本机刚生成且可信的包运行安装检查。

```powershell
.\.venv\Scripts\python.exe scripts/verify_windows.py
.\.venv\Scripts\python.exe scripts/verify_windows.py --install
.\.venv\Scripts\python.exe scripts/teaching_check.py
```

检查安装版、便携版与构建目录的完整文件表、SHA-256、版本和嵌入运行环境。隔离驱动加载两份包内的原生程序集，在临时用户目录中检验首页入口、密钥遮罩、演示课答疑、关窗和重启后的草稿与答疑记录。单实例入口和正式用户目录不参与测试。另以固定的 0.12.0 源码和锁定的嵌入运行时生成合成数据库与备份，验证升级后的原答、提示、锁定、草稿、续课与复测。也可运行 scripts/upgrade_check.py 并传入可信的前版解压目录。付费接口及真人试学单独记录，详见[验收表](最终用户验收.md)。
