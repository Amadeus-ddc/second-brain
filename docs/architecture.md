# 第二大脑怎样工作

同一件事会出现在多个地方。比如一封信要求确认场地，群里同时有人提议更换集合点。首页只需要一条「确认场地」，但读者应当还能回到两处原文。长期笔记也用同样的原则保留判断和证据。

```mermaid
flowchart TD
    P["选定的 Markdown 笔记"] -->|sources add note| A["原件 raw"]
    A --> B["来源页 wiki/sources"]
    B --> D["编译与检查"]
    B --> C["知识、项目、决策 · Markdown"]
    C --> D
    D --> E[("SQLite · 全文检索与时间线")]
    E --> F["书桌、CLI、只读 MCP"]
    E --> G["知识库日报"]
    Q["AIHOT 公开日报"] -->|sources aihot| H["按日期保存的 reports 文件"]
    H --> I["按生成日组合六个栏目"]
    R["选定的微信晨报目录或 Codex 定时任务"] -->|sources link| I
    G --> I
    I -->|本机摘录| L["今天"]
    I --> J["使用者选择的 AI"]
    J --> K["校验引用与来源版本"]
    K --> L
    M["手动导出的答复或可选对话适配器"] --> N["以前的结论"]
    N --> J
    K --> T["记着的事、项目进展"]
    T --> F
    F --> O["本机阅读状态和手记"]
```

## 数据在哪里

```text
vault/
├── inbox/markdown/        随手记和待整理的候选内容
├── raw/                   保留原始证据
├── wiki/
│   ├── sources/           来源、摘要和原件之间的关系
│   ├── topics/            主题笔记
│   ├── concepts/          概念与项目
│   ├── decisions/         决策及其依据
│   ├── derived/           日报、复盘
│   └── diary/             私人日记
├── reports/               外部报告
├── answers/               手动放入的对话结论
├── sources.json           可选，本机接入设置
├── .second-brain/         阅读进度、收藏、偏好、要点、待办处理记录、记着的事和修改前的版本
└── tmp/mempalace-export/  可重建的索引，包含正文
```

`./brain init` 创建目录和起始页。直接编辑 Markdown 后，`./brain sync` 更新目录并按需重新编译，`./brain check` 检查来源、目录、时间线和索引。编辑项目时保留 Markdown 中的导航标记。

直接放进 `raw/` 的文件不会自动编入知识库。[单篇导入](sources.md#导入已有笔记)会保留一份原件并生成默认私密的来源页。放进 `reports/` 的摘要用于汇总，`answers/` 中的结论在「对话 → 以前的结论」查看。两者都不会进入知识库全文检索。带 `--inbox` 的书桌和 MCP 会另外搜索它们。

## 写一篇笔记

先在 `raw/walk.md` 放入一份原始记录。新建 `wiki/sources/walk.md` 说明出处。

```markdown
---
title: 步道记录
updated: 2025-04-19
status: active
sources: [raw/walk.md]
raw_path: raw/walk.md
---

试走了三站，用时 45 分钟。
```

再把下方内容存入 `wiki/topics/route.md`。

```markdown
---
title: 步道路线
updated: 2025-04-20
status: active
sources: [wiki/sources/walk.md]
---

根据[[sources/walk|步道记录]]，第一次带队可以只走三站。
```

运行 `./brain sync`，再试 `./brain search "步道"`。若只想快速记录想法，应用里的随手记不要求准备来源页。

## 项目与时间线

项目放在 `wiki/concepts/`，在元数据中声明稳定的 `project` 编号，并保留当前摘要和下一步。以下示例复用上面的来源页。

```yaml
---
title: 河岸考察
updated: 2025-04-20
status: active
entity_type: project
project: riverside
summary: 测试一条新手也能走完的路线
next_step: 确认集合点
sources: [wiki/sources/walk.md]
milestones:
  - day: 2025-04-19
    known: 2025-04-20
    kind: 观察
    summary: 三站用时 45 分钟
    evidence: wiki/sources/walk.md
---
```

`day` 是发生日，`known` 是这件事何时可被查证。`./brain resume riverside --as-of 2025-04-19` 不应把后来才得知的信息当成当日已知。决策页放到 `wiki/decisions/`，引用同一个项目编号，写明里程碑及证据。可在演示库的 `wiki/` 中查看完整例子。

## 源码入口

| 功能 | 从这里开始 |
| --- | --- |
| 启动与目录选择 | [start.py](../start.py)、[workspace.py](../tools/mempalace/workspace.py)、[starter.py](../tools/mempalace/starter.py) |
| 文件导入、来源连接与 AIHOT 日报 | [sources.py](../tools/mempalace/sources.py)、[aihot_daily.py](../tools/mempalace/aihot_daily.py) |
| 编译和校验 | [index-vault.py](../tools/mempalace/index-vault.py)、[verify.py](../tools/mempalace/verify.py) |
| 搜索和事件 | [catalog.py](../tools/mempalace/catalog.py)、[reader.py](../tools/mempalace/reader.py) |
| 日期归并与首页要点 | [morning.py](../tools/mempalace/morning.py)、[briefing.py](../tools/mempalace/briefing.py) |
| 读取对话的最终答复 | [local_answers.py](../tools/mempalace/local_answers.py)，许可由 [workspace.py](../tools/mempalace/workspace.py) 的 `Reach` 判断 |
| 待办、记着的事与项目进展 | [agenda.py](../tools/mempalace/agenda.py)、[notes.py](../tools/mempalace/notes.py)、[progress.py](../tools/mempalace/progress.py) |
| 给 AI 的查询工具 | [inbox_tools.py](../tools/mempalace/inbox_tools.py)、[query-adapter.py](../tools/mempalace/query-adapter.py) |
| 手记与版本冲突 | [desk.py](../tools/mempalace/desk.py) |
| 本机 HTTP、前端和启动器 | [local_server.py](../tools/mempalace/local_server.py)、[web](../tools/mempalace/web/)、[macos](../tools/mempalace/macos/) |

检索默认用 SQLite FTS5。缺少语义模型时 `check` 会显示提示，全文检索仍可用。若想试本机向量检索，可在独立环境查看 [可选依赖](../tools/mempalace/requirements-semantic.txt) 和 [模型安装器](../tools/mempalace/install-model.py)。模型权重不随仓库发布。使用前请核对模型来源、许可、依赖和当前平台兼容性。

## 只读 MCP

先运行一次 `./brain init` 和 `./brain check`。在支持 stdio 的客户端中，将下面两个路径替换为自己的绝对路径。建议使用已经装好依赖的 Python。

```json
{
  "mcpServers": {
    "second-brain": {
      "command": "/path/to/python",
      "args": ["/path/to/second-brain/start.py", "mcp-server"]
    }
  }
}
```

这样接只提供知识库查询，不提供日记、外部汇总、记着的事或对话正文。在 `args` 末尾加上 `"--inbox"` 会一并开放后面几项（日记除外），见[共用记忆](memory.md)。客户端能读取可见的资料，请只交给可信客户端。

## 数据边界

- `./brain serve --open` 打开普通书桌。`./brain open` 额外启用汇总入口。启动链接含临时凭据，只在本机使用。不要分享链接、转发端口或对公网部署本地服务。
- `./brain --private serve --open` 打开独立私人窗口。`wiki/diary/` 和标记 `visibility: private` 的页面在普通窗口隐藏。普通笔记中手动复制的私人文字不会自动隐藏。
- `./brain serve --inbox --read-only --open` 禁用书桌编辑，仍可能创建或重建本机索引。私人数据依然存在于磁盘中，界面隐藏不会加密文件。
- `./brain briefing read` 输出私人报告，避免把输出放进调试日志。手记正文和本地状态分开保存，迁移请带上完整资料库和隐藏目录。仅用可信、自己管理的目录作为资料库。
