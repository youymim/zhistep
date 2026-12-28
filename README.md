# 知阶 · ZhiStep

**学一点，练一步。** 一堂可以随时停下、追问、订正的本地文字课。先读 Python 列表，再去修一个购物车函数。示例课和离线整数练习无需账号或密钥。资料课也可逐次同意使用 DeepSeek。

## Windows 桌面版

安装版运行 ZhiStep-0.2.0-Windows-x64-Setup.exe，之后双击桌面上的「知阶」。免安装版解压后运行 ZhiStep.exe。两者都自带 Python，使用独立窗口，关闭后结束课堂进程。安装包单独交付，仓库 ZIP 是开发源码。详见 [桌面版安装、数据迁移和构建](docs/Windows桌面版.md)。

## Windows 网页版双击启动

1. [下载 main 分支 ZIP](https://github.com/youymim/zhistep/archive/refs/heads/main.zip)，右键选择「全部解压」。建议解压到当前用户有写入权限的文件夹。
2. 打开含 `run.py` 的文件夹，双击 **启动知阶.bat**。已安装 Python 3.12 或 Python 安装管理器时，无需手敲命令或安装 Git。若系统提示确认安装，请按提示操作。
3. 第一次需要联网安装运行环境。课堂就绪后自动打开浏览器。上课时保留启动窗口，结束时按 Ctrl+C。下次继续双击同一文件。

如果没有 Python 或安装管理器，启动器会给出官方安装入口。安装 [Python 安装管理器](https://www.python.org/downloads/windows/) 后再双击即可。若浏览器未出现，请在窗口显示服务已启动后打开 [本机课堂](http://127.0.0.1:8765/)。出错时请保留窗口中的错误提示。更多说明见 [启动排查](docs/环境与授权.md)。

**已有进度**　新解压目录会使用自己的数据库。先停止旧服务并备份旧文件夹中的 `data`，再将它复制到尚未启动的新目录。不要覆盖已有数据库，无需搬移 .venv。

## 开发者手动启动

安装 Python 3.12 和 Git。已在项目目录时跳过克隆和进入目录两行。开发分支为 [main](https://github.com/youymim/zhistep/tree/main)。

Windows PowerShell

```powershell
git clone --branch main https://github.com/youymim/zhistep.git
Set-Location zhistep
py -3.12 scripts/setup.py
.\.venv\Scripts\python.exe run.py
```

Linux 或 macOS

```sh
git clone --branch main https://github.com/youymim/zhistep.git
cd zhistep
python3.12 scripts/setup.py
.venv/bin/python run.py
```

打开 [本机课堂](http://127.0.0.1:8765/)。首次安装依赖需要联网。以后只需运行最后一行，按 Ctrl+C 停止。服务仅监听本机回环地址，同一 Wi-Fi 下的手机不能直接访问电脑。可在浏览器开发者工具里切换到手机宽度。

## 用三分钟试一轮

1. 点 **继续学习**。初次进入 Python 第一题。先试着独立判断，按 Ctrl / ⌘ + Enter 提交，也可以点 **模拟作答 → 只答结果** 看反馈如何追问理由。模拟器仅识别预置案例，无法判断的文字会保留为草稿。
2. 看一级提示，尝试补答，或查看例解后换题。点 **暂停** 再回来，核对题面、草稿、受助和反馈。课堂的 **记录** 可查看分项原话和预览脱敏摘要。
3. 从 **体验示例课** 选 C++，用 **模拟作答 → 有争议的解释 → 有异议** 体验冻结。可添加异议说明，单独记录澄清补答，再在本机自行复核。也可另开一轮 Python 或隔天做函数复测。
4. **导入一段资料** 支持粘贴及 UTF-8 TXT、MD、Markdown。保存后选段号范围。点 **用选段上课**。导入、预览和创建快照均在本机完成。

### 用自己的片段上课

把以下自写代码粘贴到 **导入一段资料**，保存预览后点 **用选段上课 → 离线备课 → 生成小节计划 → 从这里开始**。

```python
stock = 24
stock -= 7
stock += 2
print(stock)
```

输入「输出为19」，暂停再继续，提交后查看原话。点「有异议 → 请求复核建议」，核对是否保持冻结。离线规则只支持每段一个 Python 整数变量、1–6 次逐行加减更新及最后一次 print，不执行代码。只核对整数或简单表述，不识别任意教材或自由解释，不产生独立能力证据。

**可选 DeepSeek**　首页「模型设置」查看配置和测试入口。设置本机用户环境变量 `AI_PROVIDER=deepseek` 与 `DEEPSEEK_API_KEY` 后重启，默认 `DEEPSEEK_MODEL=deepseek-flash`。不要在对话、教材或源码中填密钥。详见 [环境与授权](docs/环境与授权.md)。选段后填写请求数、预算（美分），创建课堂。可先计划、编辑重排目标，也可选择至多 6 段并直接提问。每次外发前可取消，已发请求取消后仍可能计费。真实教学质量待验证。

学习数据保存在运行服务的电脑上，默认文件为 `data/classroom.sqlite3`。在 **体验示例课 → 我的课堂** 删除单次课堂，在资料库删除某一版本会同时删除其关联课堂、作答和用量。**使用帮助 → 备份本机数据** 可生成经完整性检查的 SQLite 副本。备份和已下载文件需单独保管及删除。**记录 → 本题复核包** 可勾选字段、手工遮盖并预览后下载。不会自动外发。

## 开发和交接

在本地 Codex 打开 `youymim/zhistep` 的 Git 项目目录，日常开发使用 [main 分支](https://github.com/youymim/zhistep/tree/main)。首次克隆和后续同步见 [环境与授权](docs/环境与授权.md)。第二阶段的 [完整开发提示词](docs/phase-2.md) 与代码一起维护。新对话可直接发送以下指令。

> 在本地继续开发知阶。先核对仓库及本地改动，保留未提交和未推送的工作，安全切换到 main 并同步 origin/main。读 AGENTS.md、STATUS.md、docs/phase-2.md，从第一个未完成项继续开发、测试，更新进度并推送 main，核对远程提交。未经授权不调用付费 API。

安装脚本会运行依赖检查、原有教学检查与课堂单元测试。浏览器复测命令、结果和限制见 [阶段一验收](docs/阶段一验收.md)。新对话从 main 的 [AGENTS.md](AGENTS.md) 和 [STATUS.md](STATUS.md) 继续。

- [开发任务书](GPT-开发任务书.md) · [长期决策](docs/决策.md) · [环境与授权](docs/环境与授权.md)
- [试讲提示词](DeepSeek-试讲-v1.1.txt) · [试讲复盘与复测](试讲复盘与复测.md) · [教学协议与验收](docs/试讲与验收.md)
