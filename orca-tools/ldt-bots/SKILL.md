---
name: ldt-bots
description: 在仓库维护 Orca Bot 定义，创建和绑定本机实例、同步角色与 Skill、比较设置、检查安装或按需试用。用户要查看各 Bot 状态、更新使用某个 Skill 的 Bot 或取回本机角色时用。只要求多模型讨论时用 ldt-discuss。
license: Apache-2.0
---

# 管理 Orca Bot

从本 Skill 真实目录定位 `scripts/bots.py`。下面的 `<脚本>` 和 `<项目>` 用绝对路径，例中的 `reviewer` 替换为目标定义目录名。Python 3.9 以上。作者只查状态就只读。创建定义、创建实例、同步文件、修改设置和付费试用分别照授权范围执行。

## 查看和维护

```sh
python3 -I -B "<脚本>" --project "<项目>" list
python3 -I -B "<脚本>" --project "<项目>" status --json
python3 -I -B "<脚本>" --project "<项目>" create reviewer --role "方案评审" --agent codex --purpose "核对方案的依据与风险。"
python3 -I -B "<脚本>" --project "<项目>" check reviewer
python3 -I -B "<脚本>" --project "<项目>" pack reviewer
```

- `list` 看仓库，`status` 查全部或指定目录名。用 `status --skill <名字> --json` 找到直接和间接依赖该 Skill 的 Bot。批量更新逐个核对实例、预览和同步，不能把一个实例的冲突确认用于其他实例。
- `create` 只新增仓库定义。显示名可不填，按作者要求维护角色、材料范围、交付和 Never。配置格式、Skill 运行依赖和旧版兼容见[配置说明](references/settings.md)。改完用 `check`。按需 `pack`，只含角色、Worker 模型配置和运行文件。Orca 设置单独应用。

## 创建与绑定

需要连接 Orca 时按本机 `orca-cli` 指南操作。没有可用 Bot Chat、CLI 不支持某项设置、或需要确认界面加载时，按[界面操作](references/gui.md)使用 Computer Use 处理。创建时先查重，用作者选定的显示名。不要自行建主目录、写 bot.json 或改应用数据库。

```sh
python3 -I -B "<脚本>" --project "<项目>" offer reviewer --name "<显示名>" --bot "<显示名>"
python3 -I -B "<脚本>" --project "<项目>" bind reviewer --bot "<显示名>"
python3 -I -B "<脚本>" --project "<项目>" unbind reviewer --bot "<原绑定名或 ID>"
```

- 已有其他 Bot Chat 可用 `offer` 发起创建卡片。等待作者接受，查到实例再绑定。第一个 Bot 从界面创建。
- 绑定只写本机记录，允许一个定义对应多个实例。按 ID 找原实例，改名后用新显示名操作。失效、同名重建或路径变化时停下核实，先解除原绑定再绑定新实例。解绑不删本机文件、Bot 或历史。

## 文件和设置

```sh
python3 -I -B "<脚本>" --project "<项目>" sync reviewer --bot "<显示名>"
python3 -I -B "<脚本>" --project "<项目>" pull reviewer --bot "<显示名>"
python3 -I -B "<脚本>" --project "<项目>" configure reviewer --bot "<显示名>"
```

- 以上连接 Orca 的写操作和绑定操作默认只预览。实际执行在同一命令加 `--apply`。只处理明确指定的目标。
- `sync` 从仓库到本机，`pull` 只取回 SOUL.md，先排除私人信息。需要正文才加 `--diff`。首次内容不同或目标变过时，先说明差异。只有作者确认覆盖全部差异时才能用同方向的 `--accept <版本码>`，部分同意时先合并。不能绕过 Never 保护。写完再次预览，报告备份位置和未完成项。
- `configure` 只处理能核实的差异。缺读数时按界面说明用 `--observed`。仅本人发起的目标 Bot Chat 才用 `--bot-chat` 设 Worker 分工和任务跟踪。要求关闭巡视时才加 `--disable-look-around`。没有可写项不等于配置全部符合。中途中断先核对回执和实际状态。

## 验证

```sh
python3 -I -B "<脚本>" --project "<项目>" verify reviewer --level static
python3 -I -B "<脚本>" --project "<项目>" verify reviewer --json
```

默认核对安装和型号目录，不发送消息。仅静态时不连接 Orca。需要主持者、Worker、完整流程或恢复试用时读[试用方法](references/trials.md)。分开报告文件一致、界面识别、实际运行和未验证项。
