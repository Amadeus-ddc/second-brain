# 接入自己的来源

先运行 `./brain init`。以下路径相对个人资料库，默认是项目里的 `vault/`。所有文本使用 UTF-8。栏目按北京时间的报告生成日组织，报告覆盖的时间可写在正文。比如今天生成的邮件日报可以总结昨天的收件箱。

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

例如今天执行以下命令，刷新汇总页即可看到一份测试邮件。示例用独占创建，已有文件不会被覆盖。

```sh
python3 - <<'PY'
from datetime import datetime, timezone, timedelta
from pathlib import Path
import os
day = datetime.now(timezone(timedelta(hours=8))).date().isoformat()
root = Path(os.getenv("BRAIN_VAULT", "vault")).expanduser()
directory = root / "reports" / day
directory.mkdir(parents=True, exist_ok=True)
with (directory / "mail.md").open("x", encoding="utf-8") as f:
    f.write("## 邮件日报\n\n### 优先处理\n\n- **图书馆** 明天中午前确认活动室。\n")
PY
```

没有设置 AI 时，页面仍可显示原始报告和从明确行动段落中摘出的条目。邮件可以用「优先处理」，群聊用「要我处理的事」作为 Markdown 标题，下面每件事写一条列表。参见[要点整理](briefing.md)。

也可把公开阅读材料做成 `wiki/derived/daily-brief-YYYY-MM-DD.md`，写好标题、日期、状态和来源。它将参与常规检索和日报回看。希望仅在私人汇总中展示的报告请放在 `reports/`。同一天同一栏的独立报告文件优先于适配器结果。

## 手动放入对话结论

单独导出的最终答复可存为 `answers/codex/项目计划.md` 或 `answers/claude/阅读方法.md`。文件名用作标题，修改时间用于排序。列表仅读目录，打开时显示该文件的正文。不要将包含工具调用、隐私或内部过程的完整会话文件放进去。

## 可选的本机适配器

默认关闭。只有确实需要时才在个人库根目录创建 `sources.json`。每项可独立省略，下面的任务标识和路径都是占位示例。修改后重新启动。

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
