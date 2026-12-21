# 知阶 · ZhiStep

**学一点，练一步。** 把教材变成可以随时停下、追问、练习和复习的文字课堂。先从计算机求职准备开始。

当前版本提供开发起点、环境脚本和教学验收包。Web 课堂尚待开发。最新进度见 [STATUS.md](STATUS.md)。

## 第一次交给 Codex

在 Codex 中选择已同步的本仓库，或在电脑上打开解压后含 AGENTS.md 的根目录。仓库已有这些文件时无需再次附 ZIP。发送下面一句。

> 请按 AGENTS.md 和 STATUS.md，直接完成知阶的阶段一。做成能在电脑浏览器实际使用的本地示范课，完成测试、更新交接文档，提交并推送到 GitHub，给我提交链接。暂不接收费 API，不公开部署。

## 换对话继续

打开上次交付的仓库分支。未合并的分支可能领先于 main。发送这句话即可。

> 继续知阶，读取仓库当前进度，完成下一项，测试后更新记录并推送 GitHub。

## 恢复开发环境

准备 Python 3.12 和 Git。在项目根目录执行一条命令，脚本会创建或复用 .venv、安装锁定依赖、检查依赖并运行测试。

Windows PowerShell

```powershell
py -3.12 scripts/setup.py
```

Linux 或 macOS

```sh
python3.12 scripts/setup.py
```

## 按需阅读

| 要做什么 | 入口 |
|---|---|
| 跨对话续做 | [开发规则](AGENTS.md) · [当前进度](STATUS.md) · [长期决策](docs/决策.md) |
| 开发课堂 | [开发任务书](GPT-开发任务书.md) |
| 环境、GitHub 同步和密钥 | [环境与授权](docs/环境与授权.md) |
| 直接体验 DeepSeek | [试讲提示词](DeepSeek-试讲-v1.1.txt) · [复盘与复测](试讲复盘与复测.md) |
| 调整教学规则和检查模型表现 | [试讲与验收](docs/试讲与验收.md) · prompts/ · schemas/ · examples/ · tests/ |
