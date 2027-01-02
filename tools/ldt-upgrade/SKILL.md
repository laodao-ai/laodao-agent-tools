---
name: ldt-upgrade
description: 升级 laodao-agent-toolkit（原名 laodao-agent-tools，ldt-skill-checkup 等 ldt- 开头的 Skill 都在里面），同步到 Claude Code 和 Codex，并更新当前项目里装的那份。用户要「升级 laodao-agent-toolkit」「更新 ldt-skill-checkup」「重装 laodao-agent-toolkit」时用。
license: Apache-2.0
---

# ldt-upgrade

把本机的 laodao-agent-toolkit 源码仓库更新到最新版，依次更新两处：

1. **全局**：`~/.claude/skills` 和 `~/.agents/skills`。刷新已经装着的，`ldt-init` 和 `ldt-upgrade` 总会装。
2. **当前项目**：从当前目录往上第一个装有本工具副本的目录。只更新它已经装的，不提交。没有就跳过。

项目里加装或去掉 Skill 用 `ldt-init`。

`<skill-dir>` 是本文件所在目录。在用户的项目目录里用绝对路径运行，不要先 `cd` 到 `<skill-dir>`：会找不到当前项目，Windows 上还会占住目录，换不进新版。

```sh
python3 <skill-dir>/scripts/upgrade.py [--repo <源码仓库>] [--all-projects | --no-project]
```

- 用户只要升级全局时加 `--no-project`，不碰任何项目。
- 脚本会列出还是旧版的别的项目。用户同意一起更新，才加 `--all-projects` 再跑。副本目录里有没提交改动的项目会跳过，列出来。
- 仓库缺省是 `~/.skills/laodao-agent-toolkit`，再找改名前的 `~/.skills/laodao-agent-tools`，都没有就用脚本自身所在的那一份。选仓库不看当前目录。
- 仓库要过三项核对，`--repo` 指定的也一样：
  - 有 `.git` 和 `setup.sh`。
  - 有 `tools/ldt-upgrade/SKILL.md`，或旧布局的 `skills/ldt-upgrade/SKILL.md`、`skills/laodao-agent-tools-upgrade/SKILL.md`。
  - `origin` 是公开仓 `laodao-ai/laodao-agent-toolkit`，或改名前的 `laodao-ai/laodao-agent-tools`。
- `origin` 不符时脚本停下，不 fetch，不执行 `setup.sh`，也不再找别的仓库。开发仓会被拒绝，升级只针对公开仓。
- 这时把脚本给出的 clone 命令转告用户。不替用户改远端地址，也不移走或删除原目录，那可能是用户的工作仓。
- 仓库有没提交的改动、不在 `main` 上、或者和远端分叉时，脚本停下，什么也不改。把原因告诉用户，由用户处理。不替用户 stash、reset 或切分支，那可能丢掉改动。
- 找不到仓库时，脚本会打印安装命令。用户同意了再装。
- 有同名的 Skill 没装上时，脚本会列出来。那是别处装的，挪不挪由用户定。
- 副本被用户改过时，脚本不覆盖，会列出来。用户要放弃那些改动，才跑 `bash <源码仓库>/setup.sh --project <项目目录> --force`。

做完告诉用户：从哪一版到哪一版，更新了什么（脚本打印了发布说明，挑和用户有关的说），哪些没装上。更新了项目的，说明改了哪个项目的哪几个 Skill，改动还没提交。新版要新开一个会话才会载入。
