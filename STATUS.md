# 知阶当前进度

**阶段一已实现，继续使用 work 分支。** Windows 完整解压后双击 `启动知阶.bat`，优先复用本地 3.12 或调用 Python 安装管理器。Linux 在根目录执行 `python3.12 scripts/setup.py` 和 `.venv/bin/python run.py`，访问 http://127.0.0.1:8765/ 。Windows 命令见 [README](README.md)。仅本机模拟，无需密钥。

**已完成**　Python 列表三题、C++ 争议示例、函数复测。支持分级提示、预置追问、补答、看答案、跳过、本机人工复核、暂停与恢复、脱敏摘要、资料分段预览与删除。资料只供预览，不生成课程。服务端保存题目快照与学习记录。

**开发入口**　`classroom/lessons.py` 管理示例和匹配，`engine.py` 管理事件、证据和公开字段，`server.py` 管理同源接口和 SQLite，`materials.py` 切段，`classroom/static/` 提供界面。原始 prompts、schemas、examples、教学测试与 appeals.py 保留。新对话先检查 git 分支与最近提交。

**验证**　Linux Python 3.12 全新安装、原有 check.py、20 项单元测试及 Chromium 端到端均通过，含关闭进程恢复、异常重试、答案隔离与 320 至 1440 像素布局检查。详见 [阶段一验收](docs/阶段一验收.md)。已验证启动器 Python 流程及 win_amd64 的依赖包下载。未实测 Windows 双击、手机真机或真实模型，模拟器只匹配预置案例。

**唯一下一步**　做一次真人两日试学，验证首题的理由追问能否帮助学习者在次日独立完成未见过的函数题。尚未进入阶段二。
