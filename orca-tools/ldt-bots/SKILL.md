---
name: ldt-bots
description: 在项目的 bots/ 中新建和维护 Orca Bot 的角色、配置和 Skill 清单，打包、比较和同步已有 Bot，或在 Bot Chat 提议新建实例。用户要改 SOUL.md、更新 Bot 能力、从本机取回角色说明时用。只想让 Bot 讨论或派工时不用。
license: Apache-2.0
---

# 维护 Orca Bot 定义

从本 Skill 真实目录定位 `scripts/bots.py`。下面的 `<脚本>` 和 `<项目>` 用绝对路径。项目是保存定义的仓库。按作者指定的范围操作，创建仓库定义、创建 Orca 实例、同步文件和应用设置是四件独立的事。

## 管理仓库

```sh
python3 -I -B "<脚本>" --project "<项目>" list
python3 -I -B "<脚本>" --project "<项目>" create reviewer --role "方案评审" --agent codex --purpose "评审作者指定的方案，说明证据与风险。"
python3 -I -B "<脚本>" --project "<项目>" check reviewer
python3 -I -B "<脚本>" --project "<项目>" pack reviewer
```

- 先用 `list` 找到定义。例中的 `reviewer` 是目录名，使用时替换成目标目录名。目录按职责命名，改显示名不用改目录。只在作者定名后加 `--name` 或填 `settings.json` 的 `name`。未定名时保留 `null`，所有连接 Orca 的操作都会停止。
- 新建用 `create`，只新增目录，不覆盖旧定义。根据作者意图补写 `SOUL.md` 的职责、材料边界、权限和交付。维护已有定义先读原文和配置，保留作者的限制与 `## Never`。只改本次要求的部分。
- 角色使用哪些 Skill、调用哪些 Worker 写入清单，见[配置和同步规则](references/settings.md)。提出改动时区分主持 Agent 与 Worker，不能把临时参与者直接建成常驻 Bot。
- 改完执行 `check`，核对每个入口、依赖和文件。需要可复制目录才用 `pack`。包里只有 `SOUL.md` 和清单列出的 Skill 文件。仓库的 `settings.json` 不进包，Agent 和运行设置由 `configure` 另行应用。不把实际角色、记忆和运行记录放进本 Skill。

## 和 Orca 交互

按本机 `orca-cli` 指南核对 CLI 和当前 Bot。所有下列命令默认只预览，先看目标、方向、差异和影响。只查询时到这里停止。

```sh
python3 -I -B "<脚本>" --project "<项目>" offer reviewer
python3 -I -B "<脚本>" --project "<项目>" sync reviewer
python3 -I -B "<脚本>" --project "<项目>" pull reviewer
python3 -I -B "<脚本>" --project "<项目>" configure reviewer
```

| 请求 | 选择的操作 |
|---|---|
| 在 Orca 新建实例 | 已有 Bot 的 Chat 里用 `offer` 提出创建卡片，等作者接受。没有 Bot 时从 Bots → + → New bot 建第一个。不要自己写 bot.json 或创建主目录 |
| 将仓库定义同步到本机 | `sync` 只写角色和清单文件。不会清理已移出清单的文件 |
| 把本机修改带回仓库 | `pull` 只取回 SOUL.md，先核对是否有私人内容。Skill 代码和设置不能自动倒灌 |
| 修改本机 Agent、模型或工作方式 | `configure` 逐条调用官方 CLI。作者要求关闭 Look around 时才加 `--disable-look-around` |
| 询问差异 | 先按方向预览，确需正文对比且有权限时加 `--diff`。只向作者转述相关差异 |

实际执行需要本次操作已获授权，在对应命令后加 `--bot "已核对的显示名" --apply`。没有实例或名称不唯一时停止，不自行替换目标。角色和配置的变动分开报告，创建卡片发出不代表创建成功。

**冲突处理。** 首次已有不同内容、目标被单改或双方都改过时，先保留两边，说明差异和代价。只有作者确认了用来源覆盖哪些差异，才可用同一方向预览返回的 `--accept <版本码>`。该码覆盖本次所有列出的差异，只同意一部分时先合并再预览。不能用它绕过 Never 保护。目标多出的限制要先并入来源。

写入后重新预览文件，检查是否一致，报告备份位置和未完成项。CLI 设置只报告已收到成功回执的操作。中途失败先核对已生效的文件和设置，再决定如何继续，不自动重派或回滚。
