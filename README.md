# 知阶 · ZhiStep

**学一点，练一步。** 一堂可以随时停下、追问、订正的本地文字课。先读 Python 列表，再去修一个购物车函数。第一阶段完全使用内置的模拟教学，无需账号、密钥或外部模型。

## 在自己的电脑上启动

安装 Python 3.12 和 Git。已在项目目录时跳过克隆和进入目录两行。开发分支为 [work](https://github.com/youymim/zhistep/tree/work)。

Windows PowerShell

```powershell
git clone --branch work https://github.com/youymim/zhistep.git
Set-Location zhistep
py -3.12 scripts/setup.py
.\.venv\Scripts\python.exe run.py
```

Linux 或 macOS

```sh
git clone --branch work https://github.com/youymim/zhistep.git
cd zhistep
python3.12 scripts/setup.py
.venv/bin/python run.py
```

打开 [本机课堂](http://127.0.0.1:8765/)。首次安装依赖需要联网。以后只需运行最后一行，按 Ctrl+C 停止。服务仅监听本机回环地址，同一 Wi-Fi 下的手机不能直接访问电脑。可在浏览器开发者工具里切换到手机宽度。

## 用三分钟试一轮

1. 点 **继续学习**。初次进入 Python 第一题。先试着独立判断，按 Ctrl / ⌘ + Enter 提交，也可以点 **模拟作答 → 只答结果** 看反馈如何追问理由。模拟器仅识别预置案例，无法判断的文字会保留为草稿。
2. 看一级提示，尝试补答，或查看例解后换题。点 **暂停** 再回来，核对题面、草稿、受助和反馈。课堂的 **记录** 可查看分项原话和预览脱敏摘要。
3. 从 **体验示例课** 选 C++，用 **模拟作答 → 有争议的解释 → 有异议** 体验冻结。可添加异议说明，单独记录澄清补答，再在本机自行复核。也可另开一轮 Python 或隔天做函数复测。
4. **导入一段资料** 支持粘贴及 UTF-8 TXT、MD、Markdown。保存后选段号范围。当前只预览自有资料，上课使用内置内容。

学习数据保存在运行服务的电脑上，默认文件为 `data/classroom.sqlite3`。在 **体验示例课 → 我的课堂** 删除单次课堂，在资料库删除某一版本。删除后无法从课堂恢复。下载到电脑的摘要需自行管理。

## 开发和交接

安装脚本会运行依赖检查、原有教学检查与课堂单元测试。浏览器复测命令、结果和限制见 [阶段一验收](docs/阶段一验收.md)。新对话从最近交付分支的 [AGENTS.md](AGENTS.md) 和 [STATUS.md](STATUS.md) 继续。

- [开发任务书](GPT-开发任务书.md) · [长期决策](docs/决策.md) · [环境与授权](docs/环境与授权.md)
- [试讲提示词](DeepSeek-试讲-v1.1.txt) · [试讲复盘与复测](试讲复盘与复测.md) · [教学协议与验收](docs/试讲与验收.md)
