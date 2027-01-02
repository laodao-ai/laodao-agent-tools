# 钩子

钩子是 Agent 在某个时刻自动运行的脚本，例如执行工具之前。不用对 Agent 说什么，装上就一直生效。

| 目录 | 做什么 | 支持 |
|---|---|---|
| [secret-guard/](secret-guard/README.md) | 拦住 Agent 读写 `.env`、登录凭据 `auth.json` 和私钥 | Claude Code、Codex、Antigravity、CodeBuddy、OpenCode、Cursor、Qoder CN |

钩子要写进各家的全局配置，对所有项目生效，所以安装工具包时不装。要用时对 Agent 说「配置这台电脑」，`ldt-init` 列出来，你选了才装。

## 加一个钩子

- 一个钩子一个目录，里面有说明和自己的安装脚本 `scripts/install.py`，支持 `status`、`install`、`uninstall`、`--dry-run` 和 `--json`。
- 再接到 `ldt-init` 的 `machine.py`，让它能列出、安装和报告。
- 不要在本目录放 `hooks.json`。装了插件的 Claude Code 会自动启用它，用户没有机会选。
