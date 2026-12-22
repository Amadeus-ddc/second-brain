# 接入自己的来源

希望 AI 代办时，直接让它读[首次配置技能](../.agents/skills/second-brain-setup/SKILL.md)。下面只需看你选择的栏目。

在仓库根目录运行 `python3 start.py init`，Windows 把 `python3` 换成 `py -3`。命令中的路径是示例，换成你的实际文件。以下路径相对个人资料库，默认是项目里的 `vault/`。所有文本使用 UTF-8。栏目按北京时间的报告生成日组织，报告覆盖的时间可写在正文。比如今天生成的邮件日报可以总结昨天的收件箱。

## 最简单的接法

让已有的助手把摘要写成 Markdown。路径中的 `YYYY-MM-DD` 换成实际日期。不需要一次接齐所有栏目。

| 文件 | 栏目 |
| --- | --- |
| `reports/YYYY-MM-DD/mail.md` | 邮箱日报 |
| `reports/YYYY-MM-DD/groups.md` | 微信群聊 |
| `reports/YYYY-MM-DD/official.md` | 公众号 |
| `reports/YYYY-MM-DD/canvas.md` | 课程提醒 |
| `reports/YYYY-MM-DD/ai.md` | 每日阅读 |
| `reports/YYYY-MM-DD/week.md` | 每周回顾 |

有一份现成的摘要时，可以直接导入。下面每条命令独立使用。

```sh
python3 start.py sources add mail "邮箱摘要.md"
python3 start.py sources add canvas "课程提醒.md"
python3 start.py sources add week "学习周报.md" --day 2025-04-20
python3 start.py sources status --day 2025-04-20
```

`add` 只接受单个 UTF-8 Markdown 文件，大小上限 4 MiB。已有同名同内容时保留，内容冲突时停止。当天、同栏的本地文件优先，即使同时配置了任务或微信目录。试接时避免向个人库写入虚构报告。

没有设置 AI 时，页面仍可显示原始报告和从明确行动段落中摘出的条目。邮件可以用「优先处理」，群聊用「要我处理的事」作为 Markdown 标题，下面每件事写一条列表。参见[要点整理](briefing.md)。

也可把公开阅读材料做成 `wiki/derived/daily-brief-YYYY-MM-DD.md`，写好标题、日期、状态和来源。它将参与常规检索和日报回看。希望仅在私人汇总中展示的报告请放在 `reports/`。同一天同一栏的独立报告文件优先于适配器结果。

## AIHOT 每日阅读

```sh
python3 start.py sources aihot
python3 start.py sources status
```

只在运行第一条命令时联网。通过 [AIHOT 日报接口](https://aihot.news/openapi-v1.json) 取北京时间当天的公开日报，保留来源和阅读链接，按条目去重，写入 `reports/YYYY-MM-DD/ai.md`。可以用 `--day YYYY-MM-DD` 指定历史日期。它显示在「今日汇总 → 每日阅读」，不会自动生成知识库文章。

- `added` 表示导入完成。有效的空刊会显示 0 条。
- `existing` 表示已有同日阅读文件或知识库日报，原样保留。用状态命令检查是否可读。
- `not_published` 表示指定日期没有可用刊物，晚些时候再试。网络或格式异常直接报错，保留原文件。

希望每天更新时，让已获授权的本机定时任务在日报发布后运行这两条命令，固定项目根目录、Python 路径和同一 `BRAIN_VAULT`。无需附上任何个人材料。若只是问某条新闻或追踪主题，可直接读[AIHOT 技能](../.agents/skills/aihot/SKILL.md)并按需查询。不要把聊天记录、内部项目名称或私人笔记放进联网搜索词。服务使用范围见 [AIHOT 公开使用规则](https://aihot.news/terms)。

## 手动放入对话结论

将用户指定的最终答复保存成 Markdown，每个文件一个标题。ChatGPT、Gemini 或其他平台可以用 `other`。

```sh
python3 start.py sources add other "选课结论.md"
python3 start.py sources add codex "项目计划.md"
python3 start.py sources add claude "阅读方法.md"
python3 start.py sources status --dialogs
```

文件放入 `answers/other/`、`answers/codex/` 或 `answers/claude/`。文件名用作标题，点开才读正文。这里是「对话结论」，不会进入提炼今日要点的材料。若想保存一份已有的邮件或课程总结，直接用 `add mail` 或 `add canvas`。不要导入完整聊天日志、内部过程或工具调用。

## 导入已有笔记

已有 Obsidian 文件夹或从 Notion 等应用导出的 Markdown 都可以先选一篇。命令只读取指定文件，跳过符号链接，不修改原件。请在独立个人库中操作。

```sh
python3 start.py sources add note "读书笔记.md"
python3 start.py sync
python3 start.py check
python3 start.py --private search "笔记中的短语"
```

默认生成私密来源页，可用 `python3 start.py --private serve --open` 查看。希望在普通知识库和只读 MCP 中检索时，首次导入就用 `python3 start.py sources add note "读书笔记.md" --visibility local`，同步后改用普通 `search`。在私密模式中也能看到普通页，请先确认可见性。

- 原件按内容指纹存到 `raw/imports/`，文件名作为笔记标题，生成 `wiki/sources/` 下的可检索来源页。原文件的 YAML 元数据保留在原件中，不会驱动项目设置。同一份内容重复导入不会修改已建页面或改变可见性。
- 这是一次快照。修改原文后重新导入会产生另一份快照。图片、附件和其他笔记不会被递归复制。若检查提示未解析的双链，按需补充关联的页面。
- 如果已经有同一版本的 Second Brain 资料库，可直接用 `BRAIN_VAULT` 指向它。普通笔记目录请保留原来的结构，通过上述命令选取文件。

## 复用定时总结

已有本机 Codex 定时任务时，用**任务目录名**连接。先在用户指定的任务中确认它有绑定对话，使用 `~/.codex/automations/<任务名>/automation.toml` 的父目录名。不要把对话链接、线程 ID 或任务内容填进命令。只运行需要的那一行。

```sh
python3 start.py sources link mail my-mail-task
python3 start.py sources link canvas my-course-task
python3 start.py sources link week my-weekly-task
```

这只读取已有任务的最终答复。若助手没有本机记录或任务没有绑定对话，可将下列要求加到现有任务，替换实际路径与范围。先通过用户授权的客户端或连接器获取资料，无法读取时明确说明，不要写成「没有消息」。

> 在我选定的范围内只读查询。以北京时间的生成日命名，写明实际覆盖日期和时区、缺失范围、明确的动作和截止时间。仅把最终摘要保存到我的第二大脑个人库 `reports/YYYY-MM-DD/` 下对应的 Markdown 文件。不要保存账号、验证码、原始会话或工具日志。不要发送消息、提交作业或改动原件。发现已有其他程序生成的同名文件时保留原件，先报告冲突。

| 来源 | 写入内容 |
| --- | --- |
| 邮件 → `mail.md` | 标题用「邮箱日报」。合并同一线程，分「优先处理」「重要信息与截止日期」「低优先级」。检查分页。无新邮件与检索失败分开说明 |
| 课程 → `canvas.md` | 标题包含「课程日历」。列课程、事项、时区、到期时间、完成状态和原始链接。日历提醒不能证明已提交，无法核实时写「待确认」 |
| 周报 → `week.md` | 标题用「本周回顾」。区分已经完成、仍在等待和下周行动。写清覆盖的起止日期 |

## 从微信开始

已有单独的晨报目录时，运行 `python3 start.py sources link wechat "/绝对路径/微信晨报"`。该目录里每个 `YYYY-MM-DD.md` 都会参与汇总，格式见下方[晨报示例](#微信晨报格式)。不想连接整个目录，可把选定的群摘要和公众号摘要分开导入。

```sh
python3 start.py sources add groups "群聊摘要.md"
python3 start.py sources add official "公众号摘要.md"
```

没有现成晨报时，可选一种方式。

- **手动提供**。用户提供指定群的摘要或已选择的文章材料，AI 按下方模板整理。只需摘要文件，不需要提供聊天数据库、登录信息或密钥。
- **本机已配置 wx-cli**。先确认用户允许读取哪些群、公众号和时间段，以及是否允许所用助手处理这些材料。用 `wx-cli query --help` 核对当前版本。仅在用户已有可用的读取权限和确定的会话标识时按范围查询，例如 `wx-cli query "选定会话" --since 起始秒 --until 结束秒 --format json --limit 100 --offset 0`。时间替换为 Unix 秒。结果有多页时检查 `paging.has_more`，用实际返回数推进偏移量。检查 `stats.skipped`，有缺失就标注。群名有歧义先核对，不遍历其他会话。只获得公众号推送卡片时，保留标题和链接，注明正文未读。无可用权限则改用用户选定的材料。

只保存整理结果。持续更新时，复用现有晨报任务，或让获准的本机任务每天按下面的约定输出。第二大脑读取 Markdown，不会登录微信。

## 可选的本机适配器

如果希望浏览某个应用的全部可用本机对话，可单独执行 `python3 start.py sources link codex`、`python3 start.py sources link claude` 或 `python3 start.py sources link t3`。这些开关可能显示其他项目标题。只要一条结论时选择上文的单文件导入。

所有连接默认关闭。`sources link` 只更新个人库 `sources.json` 的对应项，保留其他配置。也可以手动编辑。下面都是占位示例，不需要全部启用。修改后重启阅读器。

```json
{
  "wechat_daily": "~/my-digests/wechat",
  "codex_tasks": {
    "mail": "my-mail-task",
    "canvas": "my-course-task",
    "week": "my-weekly-task"
  },
  "dialogs": ["codex", "claude", "t3"]
}
```

- **微信晨报**。用绝对路径或 `~/` 指向已经整理好的 `YYYY-MM-DD.md` 文件夹。以「公众号」开头的二级标题归入公众号，其余二级标题归入群聊。本项目不连接微信数据库，也不收集登录凭据。
- **Codex 定时任务**。值对应本机 `~/.codex/automations/` 下的任务目录名，适用于有 `target_thread_id` 的任务。读取已完成轮次的最终答复，按主题和日期归栏。可分别使用「邮箱日报」「Canvas」「本周回顾」等标题。
- **普通对话**。`codex` 使用本机 Codex 会话索引和历史，`claude` 使用 Claude Code 本机主会话，`t3` 使用 T3 的本地记录。启用后，同一台电脑上的其他项目标题也可能出现。只在云端的记录不会自动出现。它们依赖各应用的本机存储结构，应用升级后可能需要调整。
- **数据边界**。仅对话入口使用 `dialogs`，提炼今日要点时不会将普通对话作为素材。若只想展示选定的对话，请保持 `dialogs` 为空并手动放入结论。移除设置后重启可关闭适配器，先前保存的要点仍在个人目录。

### 微信晨报格式

在自己的微信总结流程里维护重点群名单，再把结果写到上述目录。下面用虚构的群名示范。

```markdown
# 微信晨报

覆盖前一天上午至今天上午。部分群没有新消息。

## 要我处理的事

- **确认集合点** 领队想知道明天下雨时在哪里集合。

## 重点群 · 城南自然社

- 图书馆南门有遮雨棚。有人愿意带备用录音机。

## 公众号精读

- **声音地图怎么画** 先把一张纸分成近、中、远三个区域。
```

给已经获准访问这些材料的助手一段规则即可。

> 我会提供重点群名单和可用的资料。优先提取明确点名、需要回复、截止时间和活动地点。每个重点群单独成节，保留可复用的方法、分歧和机会。区分未读到、没有消息和无须行动。群友转述保留不确定性。省略账号、口令、成员清单和与我无关的个人信息。按上面的 Markdown 格式输出，不替我回复或发送消息。

## 核对和断开

`python3 start.py sources status` 查看今天，历史记录加 `--day YYYY-MM-DD`。只在需要检查对话时加 `--dialogs`。状态命令读取已接入的资料，但不打印报告、路径、任务名和对话标题。

| 看到的结果 | 如何处理 |
| --- | --- |
| `configured` 中已有选项 | 只表示保存了设置。还要看对应日期的 `reports` 或 `dialogs` |
| `ready` | 已读到一期，核对 `via`。文件为 `file`，知识库为 `wiki`，晨报目录为 `wechat_daily`，定时对话为 `codex_task`。若 `active` 为假，旧结果仍可读，但任务未启用 |
| `waiting`、`missing`、`weekly` | 暂无当期内容。核对日期、时区和 `previous`，周报还要看生成日 |
| `warning`、`error` | 检查对应报告的覆盖说明、路径、文件编码、任务绑定或应用是否可读。不要把失败表述为没有待办 |
| `dialogs` | 按来源和读取方式核对数量。关注 `unavailable`。数量为 0 时先检查是否只有云端记录，可改用选定答复的 Markdown |

`python3 start.py sources unlink wechat` 可断开晨报目录，其他可选目标为 `mail`、`canvas`、`week`、`codex`、`claude` 和 `t3`。重启后生效。这个操作保留文件和历史要点，也不会停止外部定时任务。若想停止每日更新，需单独处理对应的调度任务。
