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
  "look_around": false,
  "workers": ["codex", "claude", "antigravity"],
  "skills": {
    "review-notes": ["SKILL.md", "checklist.md"]
  }
}
```

- `name` 是作者指定的 Orca 显示名。先在两端核对，脚本不会给实例改名。目录名用小写字母、数字和中间的短横线。
- `agent` 是主持者在 Orca 中的 Agent ID。`model` 和 `effort` 为 null 时不传。切换 Agent 会清除原有模型和选项。改模型前查本机 `orca agent models --agent <id>`。
- `code_work` 可填 `self`、`workers`、`default`。`questions` 可填 `chat`、`needs-you`、`default`。default 表示跟随全机设置。Look around 填 null 保持原样，false 配合单独开关才会关闭。审批模式、记忆整理和访问范围在 Orca 里核对。
- `workers` 列出依赖的 Agent ID，只用于配置时检查安装情况，不启动 Worker。没有依赖就留空列表。
- `skills` 按名字逐一列出运行所需的相对路径，必须包括 SKILL.md。没有 Skill 时写空对象。依次找定义自己的 `skills/`、项目 `tools/`、`orca-tools/`、`workflow/skills/`、`.agents/skills/`、`.claude/skills/`。选定第一个源目录后不混用其他副本。Skill 缺少列出的 `lib/` 依赖时从项目根目录的 `lib/` 取。仅使用普通文件，不跟随软链接。自行检查清单不含凭据、身份和个人资料。

## 同步范围和恢复

- 只支持本机 Orca 返回的唯一同名 Bot 主目录。显示名不一定是目录名。列表截断、路径异常或入口为链接时停下。没有实例也可以离线维护和打包。
- `sync` 和 `pull` 只处理文件。比较时检查 `.runs/bots/state/` 中上次同步的文件摘要。目标未改时可以更新。无记录时，对现有不同内容一律提示冲突。换电脑或清空运行记录会回到首次比较。
- `--accept` 与方向、位置和本次比较的内容绑定。变化后重新预览。目标的 Never 限制必须原样保留，大小写不同的 Never 标题也识别。脚本检查文本，不判断语义是否被别处削弱。
- 项目应忽略 `/.runs/`。每次有文件改动时先备份被替换的文件，并在 `changes.json` 列出新增项。脚本打印备份目录。需要恢复时核对两边现状和备份，按作者授权恢复相关文件，再重新比较。不会自动删除新增项。未列入清单的 Skill、记忆、托管文件和会话不要动。
- Python 3.9 以上。脚本退出码 0 表示命令完成，预览即使列出冲突也可能返回 0。1 表示校验或执行未完成，2 表示参数错误。
