# 知阶当前进度

**阶段一已实现，日常开发统一使用 main 分支。** 已构建 [Windows x64 桌面版](docs/Windows桌面版.md) 0.1.0 安装包和免安装包，独立窗口、内置 Python、本机存档。Windows 网页版完整解压后双击 `启动知阶.bat`，优先复用本地 3.12 或调用 Python 安装管理器。Linux 在根目录执行 `python3.12 scripts/setup.py` 和 `.venv/bin/python run.py`，访问 http://127.0.0.1:8765/ 。Windows 命令见 [README](README.md)。仅本机模拟，无需密钥。

**已完成**　Python 列表三题、C++ 争议示例、函数复测。支持分级提示、预置追问、补答、看答案、跳过、本机人工复核、暂停与恢复、脱敏摘要、资料分段预览与删除。资料只供预览，不生成课程。服务端保存题目快照与学习记录。

**开发入口**　桌面端在 desktop/windows/、classroom/desktop.py 和 classroom/static/desktop.js。`classroom/lessons.py` 管理示例和匹配，`engine.py` 管理事件、证据和公开字段，`server.py` 管理同源接口和 SQLite，`materials.py` 切段，`classroom/static/` 提供界面。原始 prompts、schemas、examples、教学测试与 appeals.py 保留。新对话先检查 git 分支与最近提交。

**验证**　Linux Python 3.12 全新安装、原有 check.py、23 项单元测试及 Chromium 端到端均通过，含关闭进程恢复、异常重试、答案隔离与 320 至 1440 像素布局检查。详见 [阶段一验收](docs/阶段一验收.md)。已验证启动器 Python 流程及 win_amd64 的依赖包下载。桌面安装包载荷和模拟 WebView2 消息的端到端测试通过。未实测 Windows 安装和双击、手机真机或真实模型，模拟器只匹配预置案例。

**交接**　用户已初步体验并同意进入第二阶段。[完整开发提示词](docs/phase-2.md) 已纳入仓库。原 `work` 的四次提交已合入 `main`，开发说明、下载链接和提示词已统一指向主分支。check.py 与 23 项单元测试通过。当前可运行版本仍为阶段一模拟课堂。Windows 真机恢复与真人两日试学可并行验证，暂无完整验收结论。

**唯一下一步**　在本地 Codex 保留未同步改动，切换到 `main` 并同步 `origin/main`，按里程碑一打通选段、备课、作答、反馈和续课。先用自写样本验证，真实付费测试需要明确授权和预算。
