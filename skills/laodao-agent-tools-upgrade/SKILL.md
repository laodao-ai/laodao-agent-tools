---
name: laodao-agent-tools-upgrade
description: 升级 laodao-agent-tools（laodao-skill-checkup 就在里面），同步到 Claude Code 和 Codex。用户要「升级 laodao-agent-tools」「更新 laodao-skill-checkup」「重装 laodao-agent-tools」时用。
license: Apache-2.0
---

# laodao-agent-tools-upgrade

把本机的 laodao-agent-tools 源码仓库更新到最新版，再装到 `~/.claude/skills` 和 `~/.agents/skills`。

`<skill-dir>` 是本文件所在目录。用绝对路径运行，不要先 `cd` 进去：Windows 上会占住目录，换不进新版。

```sh
python3 <skill-dir>/scripts/upgrade.py [--repo <源码仓库>]
```

- 仓库缺省是 `~/.skills/laodao-agent-tools`，没有就用脚本自身所在的那一份。不看当前目录。
- 仓库要过三项核对，`--repo` 指定的也一样：
  - 有 `.git` 和 `setup.sh`。
  - 有 `skills/laodao-agent-tools-upgrade/SKILL.md`。
  - `origin` 是公开仓 `laodao-ai/laodao-agent-tools`。
- `origin` 不符时脚本停下，不 fetch，不执行 `setup.sh`，也不再找别的仓库。开发仓会被拒绝，升级只针对公开仓。
- 这时把脚本给出的 clone 命令转告用户。不替用户改远端地址，也不移走或删除原目录，那可能是用户的工作仓。
- 仓库有没提交的改动、不在 `main` 上、或者和远端分叉时，脚本停下，什么也不改。把原因告诉用户，由用户处理。不替用户 stash、reset 或切分支，那可能丢掉改动。
- 找不到仓库时，脚本会打印安装命令。用户同意了再装。
- 有同名的 Skill 没装上时，脚本会列出来。那是别处装的，挪不挪由用户定。

做完告诉用户：从哪一版到哪一版，更新了什么（脚本打印了发布说明，挑和用户有关的说），哪些没装上。新版要新开一个会话才会载入。
