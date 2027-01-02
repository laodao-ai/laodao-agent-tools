# 配置和同步规则

每个定义放在项目的 `bots/<目录名>/` 下。角色说明用 `SOUL.md`，第一行标题写职责，首段写一句话用途，创建卡片会使用首个非标题行。保留已有的 `## Never` 限制。仓库的 `settings.json` 由本工具读取，不能用它替换 Orca 管理的文件。

```json
{
  "name": null,
  "agent": "claude",
  "model": null,
  "effort": null,
  "code_work": "workers",
  "questions": "needs-you",
  "permissions": "ask",
  "memory_upkeep": false,
  "who_can_ask": "owner",
  "look_around": false,
  "workers": ["codex", "claude", "antigravity"],
  "skills": ["review-notes"]
}
```

- `name` 可为 null。已有本机绑定时优先按 Bot ID 找目标。旧定义仍可以按 `name` 匹配。绑定和上次同步摘要分别在项目 `.runs/bots/bindings/` 和 `.runs/bots/state/` 下，不提交。
- `agent` 是主持者在 Orca 中的 Agent ID。`model` 和 `effort` 为 null 时不传。切换 Agent 会清除原有模型和选项。改模型前查本机 `orca agent models --agent <id>`。
- `code_work` 可填 `self`、`workers`、`default`，`questions` 可填 `chat`、`needs-you`、`default`，表示任务和问题展示在哪里。default 跟随全机设置，null 表示不管理。
- `permissions` 的值是 `ask`、`accept-edits`、`approve-for-me` 或 `full`。单独核对并按授权从界面设置。`who_can_ask` 仅支持 owner 或 null。巡视与记忆维护用布尔值或 null。
- `workers` 用列表仅检查安装。需要固定模型时改用以 Agent ID 为键的对象，每个值包含字符串字段 `model` 和 `effort`。打包与同步会在 Bot 主目录生成 `ldt-workers.json`。参与派工的 Skill 必须读取该文件，模型出现在可选目录中不保证能运行。
- `skills` 按名字列出。依次查定义自己的 `skills/`、项目 `tools/`、`orca-tools/`、`workflow/skills/`、`.agents/skills/`、`.claude/skills/`。选定源目录后只读其 `runtime.json` 声明的普通文件，拒绝符号链接和循环依赖。示例：

```json
{"files":["SKILL.md","checklist.md"],"requires":[]}
```

`files` 必须包含 Skill 入口。`requires` 写所依赖的其他 Skill 名。公共库用 `lib/` 开头的文件路径，Skill 内没有时从项目根目录取。没有运行清单的 Skill 仍可用旧格式，例如 `"skills":{"review-notes":["SKILL.md","checklist.md"]}`。检查清单不含私人资料。

## 同步范围和恢复

- 只支持本机 Orca 返回的唯一同名 Bot 主目录。显示名不一定是目录名。列表截断、路径异常或入口为链接时停下。没有实例也可以离线维护和打包。
- `sync` 和 `pull` 只处理文件。比较时检查 `.runs/bots/state/` 中上次同步的文件摘要。目标未改时可以更新。无记录时，对现有不同内容一律提示冲突。换电脑或清空运行记录会回到首次比较。
- `--accept` 与方向、位置和本次比较的内容绑定。变化后重新预览。目标的 Never 限制必须原样保留，大小写不同的 Never 标题也识别。脚本检查文本，不判断语义是否被别处削弱。
- 项目应忽略 `/.runs/`。每次有文件改动时先备份被替换的文件，并在 `changes.json` 列出新增项。脚本打印备份目录。需要恢复时核对两边现状和备份，按作者授权恢复相关文件，再重新比较。不会自动删除新增项。未列入清单的 Skill、记忆、托管文件和会话不要动。
- Python 3.9 以上。脚本退出码 0 表示命令完成，预览即使列出冲突也可能返回 0。1 表示校验或执行未完成，2 表示参数错误。
