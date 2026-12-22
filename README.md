<div align="center">
  <img src="tools/mempalace/web/mark.svg" alt="" width="64">
  <h1>第二大脑 · Second Brain</h1>
  <p>早晨看一页待办，过几周也能找回当初做决定的依据。</p>
  <p><a href="#给-ai-助手的操作说明">交给 AI</a>　·　<a href="#三分钟试用">开始试用</a>　·　<a href="docs/architecture.md">架构与数据流</a>　·　<a href="docs/sources.md">接入自己的来源</a>　·　<a href="docs/briefing.md">自动整理要点</a></p>
</div>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/night.jpg">
  <img src="docs/desk.jpg" alt="书桌里的河岸声音地图示例，展示项目、阅读和日报">
</picture>

一个以本地 Markdown 为基础的个人工作台。把散落在不同地方的日报、项目笔记和对话结论放在一起读。笔记可以直接用文本编辑器或 Obsidian 打开，索引由 SQLite 在本机生成。

**Local-first personal knowledge desk.** Read a daily brief, trace decisions to their sources, and resume a project from dated notes. Try `python3 start.py demo` with Python 3.10+. The demo uses fictional data. No account or model key is required. The interface and guides are in Simplified Chinese.

## 给 AI 助手的操作说明

**第一次用？** 把下面这句话连同链接发给能操作你电脑的 AI。

> 帮我配置 https://github.com/Amadeus-ddc/second-brain 。请先读仓库里的首次配置技能，问我想接哪些资料。已有的日报、对话和笔记尽量复用。只接我选的内容，先跑通一次，告诉我在哪里看、以后会不会自动更新。

**接手的 AI 请先读 [首次配置技能](.agents/skills/second-brain-setup/SKILL.md)**。没有技能加载器也可以直接读这个 Markdown。只收到仓库链接时，先问用户想试用、配置自己的资料，还是[了解架构](docs/architecture.md)。目标明确就直接开始。不要把示例中的六个栏目当作用户已经接好的服务。

| 用户想看什么 | AI 可以怎么帮忙 |
| --- | --- |
| 先看看效果 | [跑虚构示例](#三分钟试用)，无需账号 |
| AIHOT 资讯 | 运行 `python3 start.py sources aihot`，将当期日报放入「每日阅读」。问实时新闻也可用[随仓库提供的技能](.agents/skills/aihot/SKILL.md) |
| 微信群和公众号 | 复用[现有晨报](docs/sources.md#从微信开始)，或用用户已授权的工具整理指定来源 |
| 邮件、课程和周报 | 连接[已有定时总结](docs/sources.md#复用定时总结)，或让现有助手把结果写到个人库 |
| 其他 AI 的回答 | [只导入选中的结论](docs/sources.md#手动放入对话结论)，也可自选接入本机 Codex、Claude Code 或 T3 |
| 已有知识库 | 先[导入一篇笔记](docs/sources.md#导入已有笔记)，验证能搜到，再按需扩展 |

只有 AIHOT 日报可直接匿名获取。其他栏目要有自己的来源。个人库运行 `python3 start.py sources status` 可查[接入情况](docs/sources.md#核对和断开)。**导入一期不会新建定时任务。** Windows 将 `python3` 换成 `py -3`。

## 三分钟试用

需要 Python 3.10 或更新版本，带 venv 和 SQLite FTS5。首次运行若缺少 PyYAML，会在项目的 `.venv` 中安装。之后基础阅读和搜索可以离线使用。

### macOS / Linux

```sh
git clone https://github.com/Amadeus-ddc/second-brain.git
cd second-brain
./brain demo
```

### Windows 或不使用 Git

[下载源码 ZIP](https://github.com/Amadeus-ddc/second-brain/archive/refs/heads/main.zip)，解压后在项目目录运行。Windows 也可以双击 `demo.cmd`，macOS 可用 `试用示例.command`。

```powershell
py -3 start.py demo
```

浏览器会打开一个只监听本机的页面。保留终端，结束时按 Ctrl+C。首次打开需要联网安装依赖时，请等安装完成。下载版若没有可执行权限，在 macOS 或 Linux 上用 `python3 start.py demo`。

AI 可先运行 `python3 start.py --demo check` 和 `python3 start.py --demo briefing status`，核对 `ok`、`current` 为真且 `items` 大于 0。只有远程沙箱时，给出对应系统的本机步骤，说明实际验证范围。不要转发含临时凭据的启动链接。

### 先试这三件事

1. 在「今日汇总」看第一条。图书馆的邮件和领队的群消息被整理成一次行动，点击底下两个来源可以分别核对。
2. 打开「书桌」里的「河岸声音地图」。看为什么五站改成三站，再把下一步加入待办。
3. 搜索「芦苇湾」，阅读原文并写一条随手记。切到「对话结论」，查看两份示例答复。

演示库按日期生成在 `.demo/`，里面的文字和截图均为虚构示例。它与个人库分开，试用时不会扫描本机助手的聊天记录。

![今日汇总，按优先级展示行动、核实事项和来源链接](docs/morning.jpg)

## 换成自己的资料

停掉演示服务后，运行 `./brain open`，Windows 用 `py -3 start.py open`。它会创建独立的 `vault/`。如果希望数据放在源码目录之外，可以先设置环境变量 `BRAIN_VAULT` 指向一个新的空目录。

| 想做的事 | 第一步 |
| --- | --- |
| 随手记一件事 | 在应用右上角点「随手记」。草稿保存在 `vault/inbox/markdown/` |
| 把笔记加入检索 | 在 `vault/wiki/topics/` 添加[带元数据的 Markdown](docs/architecture.md#写一篇笔记)，运行 `./brain sync` |
| 汇总邮件、群聊、公众号、课程、阅读和周报 | 把现有总结写入 `vault/reports/YYYY-MM-DD/`，见[来源约定](docs/sources.md) |
| 查 Codex 或 Claude 的回答 | 放入导出的 Markdown，或在本机明确开启对应的[可选适配器](docs/sources.md#可选的本机适配器) |
| 让自己的 AI 每天提炼重点 | 复制[定时任务提示词](docs/briefing.md)，也可以自己编写归纳程序 |
| 用其他工具查资料 | 配置[只读 MCP](docs/architecture.md#只读-mcp) 或直接使用命令行 |

邮箱、微信和课程系统的登录、采集、模型调用与定时器由使用者自行选择。项目不附带作者的账号或自动化任务。

## 常用命令

```sh
./brain --demo search "声音地图"
./brain --demo resume field-notes
./brain --demo timeline
./brain --demo briefing status
./brain --demo check
```

去掉 `--demo` 后作用于个人库。Windows 把 `./brain` 替换为 `py -3 start.py` 即可。macOS 13 及以上可用 Xcode 命令行工具自行构建启动器，先跑通 `./brain open`，再执行 `bash tools/mempalace/macos/build.sh`。将生成的应用留在项目根目录。

## 隐私和备份

- 默认不连外部应用。个人版启动后首页可直接显示私人材料，共享屏幕前可点「收起」。切换首页可以取消「启动时先看汇总」。
- 常规入口不展示私人日记。私人模式、报告入口、只读模式和它们的限制见[数据边界](docs/architecture.md#数据边界)。
- `vault/`、`.demo/`、模型和本地状态均被 Git 忽略。**整个资料库按私人数据保管**，包括隐藏目录、临时索引和备份。请勿将使用后的项目目录整体打包发给别人。
- 没有默认的云同步或加密存储。选择外部 AI 处理报告时，相关内容会交给该服务。

## 开发

```sh
python3 -m pip install -r tools/mempalace/requirements.txt
python3 -m unittest discover -s tools/mempalace/tests -v
node --test tools/mempalace/tests/test_web.mjs
```

建议在独立虚拟环境中运行测试。前端是浏览器原生 ES 模块，无打包步骤，只有前端测试用到 Node.js。欢迎用合成样例提交 Issue 和 PR，避免贴出真实日志、启动链接、私信或带账号信息的截图。

本项目采用 [MIT License](LICENSE)。随附的 [AIHOT 技能](.agents/skills/aihot/SKILL.md) 由 Virxact 提供，保留[原始 MIT 许可证](.agents/skills/aihot/LICENSE)。服务和资讯内容另见 [AIHOT 使用规则](https://aihot.news/terms)。
