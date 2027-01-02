---
name: ldt-env-guard
description: 安装、卸载或检查 env 文件守卫，它用各家 AI 编程工具的钩子阻止大模型读写 .env 等含密钥的文件。用户要「装上 env 守卫」「别让 AI 读 .env」「看看守卫装好没有」，或问命令为什么被它拦下时用。
license: Apache-2.0
---

# LDT Env Guard

从本文件的真实目录定位 `scripts/install.py`，用绝对路径调用。支持哪些 Agent、拦截范围、注意事项和新增 Agent 的办法见同目录的 [README.md](README.md)。

```sh
python3 -I -B "<install.py>" status --json
python3 -I -B "<install.py>" install --agent claude --dry-run --json
```

## 安装和卸载

安装会改用户的全局配置，影响本机所有项目。用户明确要求安装或卸载时才执行，问情况时只跑 `status`。

1. 跑 `status`，看检测到哪些 Agent、各是什么状态。
2. 用户没说装到哪个 Agent 时先问。要全部时用 `--all`，否则用 `--agent`，可重复。
3. 加 `--dry-run` 预览，把要改的文件和条目告诉用户。README 标为未实测的 Agent，一并说明。
4. 去掉 `--dry-run` 执行。`uninstall` 的参数相同。
5. 再跑 `status` 核对，转达 `notes` 里的提示和备份位置。Codex 要用户自己在 `/hooks` 里确认信任，确认之前守卫不运行。

退出码 1 表示有 Agent 失败，其余的可能已经装好，逐个说明。安装器拒绝修改配置时，把原因告诉用户，不要自己动手改那份配置。

## 解释拦截

拦截说明以「已拦截」开头，写明命中的文件和原因，对照 README 的「拦什么」解释。需要了解格式时读同名的 `.example` 文件，要改值就请用户自己在编辑器里改。不要换写法绕过守卫，也不要为了完成任务卸载它。

认为是误拦时，给出原命令和理由，由用户决定怎么处理。
