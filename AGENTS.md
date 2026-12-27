# Second Brain

本地个人工作台。Markdown 保存资料，Python 3.10+ 和 SQLite FTS5 提供检索与本机服务，前端使用原生 ES 模块。

## 用户交给你这个仓库时

- 首次配置或追加来源，按[配置指引](.agents/skills/second-brain-setup/SKILL.md)操作。已明确要做什么就直接进入对应分支。
- 只想试用时运行 `python3 start.py demo`。Windows 把 `python3` 换成 `py -3`。只想了解设计时读[架构说明](docs/architecture.md)。
- 让几家 AI 共用记忆按[这份说明](docs/memory.md)接，先讲清哪些内容会给 AI。
- [接入来源](docs/sources.md)与[整理要点](docs/briefing.md)分别验证。说明实际读到了哪些栏目、哪一天，以及是否有已启用的定时任务。

## 数据与开发

- `vault/` 或 `BRAIN_VAULT` 指向个人库，`.demo/` 只放虚构示例。仅访问用户选定的来源。单篇笔记或单条答复用文件导入，无需启用整个应用的对话读取。
- 保留原件和已有配置。不要提交个人资料、启动链接、凭据、索引或本机日志。测试写入使用独立临时库和合成资料。
- 修改阅读器或命令后按 [README](README.md#开发) 运行相应测试。用 `python3 start.py --demo check` 验证示例库。新增命令或更改默认行为时同步对应指南。
