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

把下面这句话发给能操作你电脑的 AI 即可。

> 请按 https://github.com/Amadeus-ddc/second-brain 的 README 帮我在本机跑通示例，打开今日汇总，带我看一条要点和它的来源。先别接入我的私人资料。

**如果你是接手仓库的 AI**，只收到链接时，先用一句话说明它能做什么，问用户想试用、接入资料还是了解架构。目标已明确就直接开始。只想了解架构时，读[架构图和源码入口](docs/architecture.md)，沿着「报告 → 要点 → 原文」讲一个例子，无需安装。

1. **准备环境。** 复用已有仓库，或克隆到新目录。进入含 `start.py` 的根目录，确认 Python 3.10+。下文用 `python3`，Windows 换成 `py -3`。启动器会按需在项目内安装 PyYAML，试用无需模型密钥。
2. **验证示例。** 运行 `python3 start.py --demo check`，确认 `ok` 为 `true`。再运行 `python3 start.py --demo briefing status`，确认 `current` 为 `true` 且 `items` 大于 0。仅提示缺少可选语义模型时，全文检索仍可用。
3. **打开首页。** 在用户电脑上运行 `python3 start.py demo`，保持进程运行。引导用户点开第一条要点下的「邮箱日报」和「微信群聊」，看看两条消息如何合成一个待办。
4. **按需接入个人资料。** 用户明确要求使用自己的资料时，停止示例，核对 `BRAIN_VAULT` 或默认的 `vault/`，运行 `python3 start.py open`。按[来源指南](docs/sources.md)接入指定的报告，核对日期和栏目，再按需[配置每日要点](docs/briefing.md)。不要自行扫描聊天记录、覆盖已有资料或把私人内容上传到外部服务。

告诉用户实际验证了什么、下次怎么打开、如何用 Ctrl+C 停止服务。若无法操作用户电脑，按其系统给出[本机试用步骤](#三分钟试用)。不要公开端口或转发含临时凭据的启动链接。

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

公开版自带阅读器和整理接口。它读取已经生成的报告。邮件、微信和课程系统的登录、采集、模型调用与定时器由使用者自行选择。没有绑定作者的邮箱、群聊、自动化任务或云端服务。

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

[MIT License](LICENSE)
