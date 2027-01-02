# 老刀 Agent 工程工具包

Laodao Agent Engineering Toolkit，仓库和插件名 `laodao-agent-toolkit`，原名 `laodao-agent-tools`。

一组给 AI 编程 Agent 用的 Skill，共 14 个，名字都以 `ldt-` 开头。支持 Claude Code 和 Codex。分三类：

- **通用工具**：检查、记录、问别的模型、出审阅页。每个都能单独用，任何项目都行。
- **配合 Orca 用的**：组织几家模型多轮讨论，维护 Orca Bot。
- **多 Bot 工作流**：从明确需求到排 roadmap，一步一步把项目定下来，每一步由你批准。

## 有哪些 Skill

### 通用工具（`tools/`）

| Skill | 做什么 | 对 Agent 怎么说 |
|---|---|---|
| [ldt-init](tools/ldt-init/SKILL.md) | 给项目推荐并装好 Skill，写好目录和约定；也能给一台电脑配好三家的全局规则和密钥守卫 | 「初始化这个项目」「配置这台电脑」 |
| [ldt-skill-checkup](tools/ldt-skill-checkup/SKILL.md) | 评估一个 Agent Skill 写得好不好，出一份带原文和依据的报告 | 「检查一下 `path/to/my-skill` 这个 Skill」 |
| [ldt-lint](tools/ldt-lint/SKILL.md) | 检查 Markdown、JSON、YAML、Python 和 Shell 文件 | 「用 ldt-lint 检查 `docs/`」 |
| [ldt-comment-check](tools/ldt-comment-check/SKILL.md) | 找过期的、多余的和漏写的代码注释，只出意见 | 「检查一下这次改动的注释」 |
| [ldt-issues](tools/ldt-issues/README.md) | 在项目的 `.ldt/issues/` 里登记、核实和关闭问题 | 「把这个问题登记下来」 |
| [ldt-agent-run](tools/ldt-agent-run/SKILL.md) | 把同一个问题同时交给 Claude Code、Codex 和 Antigravity，各收一份答案 | 「让几个模型都看看这份方案」 |
| [ldt-review-page](tools/ldt-review-page/SKILL.md) | 把报告或方案做成一页 HTML，可以划选写意见，可以导出 PDF | 「把这份方案做成方便 review 的页面」 |
| [ldt-upgrade](tools/ldt-upgrade/SKILL.md) | 升级全局安装，再更新当前项目 | 「升级 laodao-agent-toolkit」 |

### 钩子（`hooks/`）

钩子不是 Skill，不用对 Agent 说什么，装上就一直生效。由 `ldt-init` 安装，你选了才装。

| 钩子 | 做什么 | 怎么装 |
|---|---|---|
| [密钥守卫](hooks/secret-guard/README.md) | 拦住 Agent 读写 `.env`、登录凭据 `auth.json` 和私钥 | 「配置这台电脑，装上密钥守卫」 |

### 配合 Orca 用的（`orca-tools/`）

[Orca](https://orca.dev) 是同时管理多个 Agent 的桌面应用。没有它时，只能离线准备讨论材料和 Bot 定义。

| Skill | 做什么 | 对 Agent 怎么说 |
|---|---|---|
| [ldt-discuss](orca-tools/ldt-discuss/SKILL.md) | 在 Orca 主持三家互评、回应和整合 | 「让三家讨论这个设计，互相读稿再给我整合方案」 |
| [ldt-bots](orca-tools/ldt-bots/SKILL.md) | 创建、绑定、同步和验证 Orca Bot，检查配置差异 | 「看看这个 Bot 在仓库和本机有什么差别」 |

**这两个还在试用**。已在本机 Orca 中同步 Bot 定义并登记三个独立工作区，尚未验证三家实际派工。

### 多 Bot 工作流（`workflow/`）

按先后用。每一步写好文档、出一份报告，你批准后才进下一步。文档都在项目的 `.ldt/` 里。

| 顺序 | Skill | 做什么 | 写出什么 |
|---|---|---|---|
| 1 | [ldt-requirements](workflow/skills/ldt-requirements/SKILL.md) | 和你谈清做什么、不做什么 | `spec.md` |
| 2 | [ldt-top-design](workflow/skills/ldt-top-design/SKILL.md) | 三家模型各做一份，比较后分好模块、定下技术路线 | `design.md` |
| 3 | [ldt-roadmap](workflow/skills/ldt-roadmap/SKILL.md) | 排先后，定每一项怎么做，之后跟踪进度 | `roadmap.md` |
| 4 | [ldt-spike](workflow/skills/ldt-spike/SKILL.md) | 把没把握的事先试出结论 | `tasks/<编号>/` |

文档的格式和规则见[模板说明](workflow/templates/README.md)。

**工作流还在试用。** 这四步只在一个项目上走过，`ldt-spike` 只做完一项。写代码和验收还没有专门的 Skill。以后格式可能会变。

## 安装

需要 Git、Python 3.9 以上和 Bash。Windows 在 Git Bash 里跑。

### 1. 每台电脑装一次

```sh
git clone https://github.com/laodao-ai/laodao-agent-toolkit.git ~/.skills/laodao-agent-toolkit
bash ~/.skills/laodao-agent-toolkit/setup.sh
```

全局只装两个入口：`ldt-init` 和 `ldt-upgrade`。Claude Code 和 Codex 一次装好，装到 `~/.claude/skills` 和 `~/.agents/skills`。已经有同名的 Skill 时不覆盖，会列出来。

### 2. 每个项目初始化一次

在项目里开一个新会话，对 Agent 说「初始化这个项目」。`ldt-init` 先看项目情况，推荐装哪几个 Skill、改哪些文件，你确认后才写：

- 选中的 Skill 复制到项目的 `.claude/skills` 和 `.agents/skills`。
- `.gitignore` 加上 `/.runs/` 和 `/.worktree/`。
- `AGENTS.md` 末尾加一段[通用约定](tools/ldt-init/references/project-rules.md)。

做完会给你一份报告：做了什么，没做什么、为什么，还有什么要你自己做。项目里有 `.env` 时，它会建议你装密钥守卫，那一项在第 3 步里装。

它不提交。你提交以后，别人克隆下来就能用，不用装工具包。以后要加装或去掉，也对它说。

### 3. 配置这台电脑（可选）

对 Agent 说「配置这台电脑」。`ldt-init` 先看现状，你确认后才写，改之前先备份：

- **全局规则**：给 Claude Code、Codex 和 Antigravity 写同一套[规则](tools/ldt-init/references/global-rules/)，包括回复语言、工作流程、安全、验证、写作风格，以及各家自己的派工规则。接在你原有内容的后面，随时能去掉。规则偏作者的习惯，例如始终用简体中文回复，写之前会让你看过。
- **你自己的规则**：不想用自带的，或只想要其中几节，就放在一个自己的目录里，三家从同一份生成。换电脑时克隆下来，再说一次就配好。写法见[说明](tools/ldt-init/references/machine.md#用自己的规则)。
- **密钥守卫**：拦住 Agent 读写 `.env`、Codex 等工具的登录文件 `auth.json` 和私钥。它改各家的全局配置，对所有项目生效，所以安装工具包时不会自动装。Codex 里还要运行 `/hooks` 确认信任。详见[说明](hooks/secret-guard/README.md)。
- **环境**：查三家的命令行、登录和外部检查器能不能用，只查不装。

做完同样给一份报告，包括备份在哪、哪些还没配。

### 升级

在项目里说「升级 laodao-agent-toolkit」。它先升全局，再更新这个项目里已经装的 Skill，告诉你这次改了什么。

- 别的项目还是旧版的，会列出来。说「都更新」，就逐个更新。
- 你改过的副本不覆盖，有没提交改动的项目会跳过，都会列出来。
- 更新后的文件要你自己提交。

### 别的装法

**想在所有项目里都能用**，把名字写在后面，装到全局。`--all` 装全部：

```sh
bash ~/.skills/laodao-agent-toolkit/setup.sh ldt-skill-checkup ldt-agent-run
```

**不经过对话，直接装进一个项目**：

```sh
bash ~/.skills/laodao-agent-toolkit/setup.sh --project <你的项目> ldt-lint ldt-issues
```

**按插件装**，14 个一起装到全局，不能只选几个。Claude Code 2.1.275 以上，在对话里输入：

```
/plugin install laodao-agent-toolkit --marketplace laodao-ai/laodao-agent-toolkit
```

Codex，在终端里运行：

```sh
codex plugin marketplace add laodao-ai/laodao-agent-toolkit
codex plugin add laodao-agent-toolkit@laodao-agent-toolkit
```

### 从 laodao-agent-tools 升级

| 以前怎么装的 | 现在怎么做 |
|---|---|
| `setup.sh` | 说「升级 laodao-agent-tools」。原来的克隆目录和远端地址不用改。检查工具会留在全局，另外装上 `ldt-init` |
| 插件 | 先卸掉旧名插件，再装新名的 |
| 手工拷贝 | 把旧目录移走，再用 `setup.sh` 装 |

检查工具原名 `laodao-skill-checkup`，现在叫 `ldt-skill-checkup`。如果新名字已被别的 Skill 占用，安装会停在那一处，返回 1，并尽量保留旧版。把占用的移走，再跑一次 `setup.sh`。

## 用之前要知道的

| Skill | 要先准备 | 会影响什么 |
|---|---|---|
| ldt-agent-run、ldt-top-design | 登录 `claude`、`codex`、`agy`，至少两家 | 材料会发给这几家厂商，用掉各家的额度 |
| ldt-bots | 离线可建定义和打包。同步需要本机 Orca | 写入前预览差异，备份放在项目的 `.runs/`，不复制记忆和身份 |
| ldt-discuss | 在 Orca 协调会话里用，三家都要登录 | 议题和各家原稿会交叉发送，多轮调用消耗各家额度。可以只准备材料，不派工 |
| 密钥守卫 | 无。不支持 Windows | 改各家 Agent 的全局配置，所有项目都生效。它防误读，不是安全边界 |
| ldt-review-page | 检查页面和导出 PDF 要有 Chrome、Edge 或 Chromium | 只写你指定的页面 |
| ldt-lint、ldt-skill-checkup | 基础检查不用准备。外部检查器要 Python 3.10 以上，[初始化一次](docs/skill-checkup.md#初始化可选工具) | 初始化时才下载，平时不联网 |
| 工作流的四个 | `ldt-top-design` 见第一行 | 在项目里建 `.ldt/`，要提交。原始输出放 `.runs/`，不提交 |

## ldt-skill-checkup

报告说清三件事：哪些做得不好、怎么改、先改什么；哪些做得好；哪些没查。每条意见都指到原文的行号，写明依据哪条规则。

![评估报告的首屏：总评、意见数和 19 个要点的状态](docs/images/skill-checkup-overview.png)

点开一条意见，看到原文、后果、证据和改法：

![一条意见展开后的样子](docs/images/skill-checkup-item.png)

完整的样子见 [`docs/examples/`](docs/examples/)：一个合成的小 Skill，和它的报告（[Markdown](docs/examples/sort-list.md)、[HTML](docs/examples/sort-list.html)，HTML 下载后用浏览器打开）。

一共 34 条规则，14 条由脚本查，20 条由模型判断。29 条给出公开资料的网址和原文，另外 5 条是本工具从使用中归纳的，规则里写明了。

它只出报告，不改被查的 Skill，不联网，也不执行被查 Skill 里的脚本。它不是完整的安全扫描，没发现不等于安全。详细用法见[使用说明](docs/skill-checkup.md)。

## 验证到哪里

- macOS 上测过安装、升级和各个工具的脚本。Linux 和 Windows 没有在真机上跑过。
- `ldt-init` 在 Claude Code 和 Codex 里各走过一遍：推荐、确认、写入、再跑一次没有变化。
- Codex 0.180.0 上，用插件装过，点名和自然说法都能用上 `ldt-skill-checkup`。其余的只确认过能被发现，没有逐个在插件会话里用过。
- `ldt-init` 生成的全局规则，在 macOS 上让 Claude Code、Codex 和 Antigravity 各开新会话确认过，都读得到。
- 密钥守卫在 Claude Code 里用假密钥确认过，拦得住 `.env`、私钥和登录用的 `auth.json`。其余各家见[它的说明](hooks/secret-guard/README.md#支持的-agent)。
- `ldt-init` 装守卫和结束时给报告，只跑过自动化测试，没有在真实对话里走过。
- `ldt-discuss` 和 `ldt-bots` 已在本机 Orca 中验证角色与 Skill 同步、界面识别和离线任务准备。三家真实派工尚未验证。
- v0.8.0 从公开仓装过：全新安装、从 v0.7.0 升级、Claude Code 插件和 Codex 插件。从 v0.6.1 升级在 v0.7.0 时验证过。

产品版本看发布标签和两份插件清单。单个 Skill 的 `metadata.version` 只作说明。

## 许可证

[Apache-2.0](LICENSE)
