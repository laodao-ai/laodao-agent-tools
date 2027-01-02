---
name: ldt-init
description: 配置 laodao-agent-toolkit。给一个项目按情况推荐 ldt- Skill 并装进去，写好 .gitignore 和 AGENTS.md 里的通用约定；或给一台电脑配好 Claude Code、Codex、Antigravity 的全局规则、模型档位和密钥守卫，并查环境。用户要「初始化这个项目」「给项目配上 ldt」「配置这台电脑」「同步全局规则」「更新本机规则」「装上密钥守卫」「别让 AI 读 .env」，要在项目里加装、去掉 ldt- Skill，或问装了哪些、命令为什么被守卫拦下时用。生成 CLAUDE.md 说明代码结构、初始化 Git 仓库或脚手架时不用。
license: Apache-2.0
---

# ldt-init

全局只装本 Skill 和 `ldt-upgrade`，其余的按项目需要装进项目。文件是复制的，随项目提交，别人克隆下来就能用。

`<init.py>` 是本文件真实目录的 `scripts/init.py`，用绝对路径。保留用户的工作目录。

用户说的是这个项目，照下面做。说的是这台电脑、全局规则或换电脑，照 [machine.md](references/machine.md) 做。分不清就问。

## 过程

1. **看现状**，只读：

   ```sh
   python3 -I -B "<init.py>" status --json
   ```

   缺省是当前目录所在的项目，别的项目加 `--project "<目录>"`。用户只问装了什么，说完到这里结束。
2. **推荐。** 先看用户说了要什么，没说就照「推荐哪些」。给一张表：每一项做不做、为什么、会改哪些文件。已经配好的不再列。
3. **用户确认**后才写。用户点名要装某个 Skill 的，就是确认了那一项，不用再问。
4. **执行**，只带确认过的几项：

   ```sh
   python3 -I -B "<init.py>" apply --skills ldt-lint,ldt-issues --gitignore --rules --json
   ```

   想先看会改什么，加 `--dry-run`。
5. **一定给用户一份报告**，用一张表或三段写。依据输出里的 `results`、`left` 和 `notes`，不凭记忆：
   - 做了什么：装了哪些 Skill，改了哪些文件。
   - 没做什么，各写原因：跳过的、失败的、`left` 里的，和第 3 步里用户没选的。
   - 还要用户自己做的：新开会话才会载入，改动要自己提交。不替用户提交。

## 推荐哪些

只推荐用得上的，说得出用在哪。拿不准就不列，告诉用户还有哪些可选。

| 看到什么 | 推荐 |
|---|---|
| 有 Python、Shell、JSON、YAML 或 Markdown 文件 | `ldt-lint` |
| 有代码，多人或多个 Agent 一起改 | `ldt-comment-check` |
| 问题要跨会话跟踪，又没用 GitHub Issues 这类服务 | `ldt-issues` |
| 常写方案、报告给人审 | `ldt-review-page` |
| 常要几家模型独立给意见 | `ldt-agent-run`。材料会发给这几家厂商，要说明 |
| 在 Orca 组织三家相互评审、回应和整合方案 | `ldt-discuss`。说明会跨厂商传递原稿并多轮调用 |
| 在项目里维护和同步 Orca Bot 的角色、配置和 Skill | `ldt-bots`。定义保存在项目里，实际同步前先预览 |
| 项目里放着 Agent Skill | `ldt-skill-checkup` |
| 新项目从需求开始做，或已有 `.ldt/spec.md` | 工作流的四个：`ldt-requirements`、`ldt-top-design`、`ldt-roadmap`、`ldt-spike`。说明还在试用 |
| 有 `.env` 这类文件 | 不是 Skill，是钩子：到[配置这台电脑](references/machine.md#密钥守卫)里装密钥守卫，它对所有项目生效 |

Skill 用到别的 Skill 时，脚本会一起装上，推荐时写明。

## 各项怎么做

- **`.gitignore`**：加 `/.runs/` 和 `/.worktree/`，用途见通用约定。
- **通用约定**：写进 `AGENTS.md` 末尾带标记的一段，全文在 `status` 的 `rules.text`。先读项目现有的规则，意思已经有的，告诉用户重复在哪，由用户决定要不要这一段。和现有规则冲突时，先让用户定。
- **`CLAUDE.md`**：有它又没导入 `AGENTS.md` 时，Claude Code 只读它，读不到通用约定，所以用 `--claude-import` 补一行 `@AGENTS.md`。没有它时不用建，Claude Code 2.1.277 起直接读 `AGENTS.md`，更早的版本才要建。原来的内容不搬。
- **问题台账**：装好 `ldt-issues` 后，用它的 `init --project <名字>` 绑定，名字问用户。
- **模型档位**：只有用户要让这个项目用不同的模型时才写 `.ldt/agents.json`，格式见 `ldt-agent-run` 的「选模型」。
- **装进去的文件会被 `.gitignore` 排除时**，脚本会提醒。告诉用户改哪一行，不自己改原有的规则。

## 更新和去掉

- **更新**：用户要升级时用 `ldt-upgrade`，它先升全局，再更新当前项目。只想把项目更新到本机这一版，用 `apply --skills` 列出已装的。
- **去掉**：`apply --remove <名字>`。别的 Skill 还要用它时，脚本会拒绝并说明。
- **副本被改过的**，脚本不覆盖也不删。告诉用户改了哪个，问清是保留还是放弃改动。放弃并更新，用 `--skills <名字> --force`。放弃并去掉，先这样装回原样，再 `--remove`。
- **项目里的版本比本机新**时，脚本不降级。请用户先用 `ldt-upgrade` 升级全局。

退出码：0 完成；1 有跳过的，逐个说明；2 读写失败；64 参数不对。
