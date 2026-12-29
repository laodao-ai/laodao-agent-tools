# laodao-agent-tools

检查 Agent 工程做得怎么样的一组工具。现在有一个：`laodao-skill-checkup`，评估一个 Agent Skill 的质量，出一份报告。另有 `laodao-agent-tools-upgrade`，用来升级。

报告说清三件事：哪些做得不好、怎么改、先改什么；哪些做得好；哪些没查。每条意见都指到原文的行号，写明依据哪条规则。

![评估报告的首屏：总评、意见数和 19 个要点的状态](docs/images/skill-checkup-overview.png)

点开一条意见，看到原文、后果、证据和改法：

![一条意见展开后的样子](docs/images/skill-checkup-item.png)

完整的样子见 [`docs/examples/`](docs/examples/)：一个合成的小 Skill，和它的报告（[Markdown](docs/examples/sort-list.md)、[HTML](docs/examples/sort-list.html)，HTML 下载后用浏览器打开）。

## 查什么

分六块。前四块是四级，一级一级做到；后两块每一级都要顾到。

| 块 | 看什么 |
|---|---|
| 第一级 写清楚 | 合规范，名字和描述写清做什么、什么时候用，没有空话和用不上的内容 |
| 第二级 定松紧 | 常规任务给方向，容易出错的步骤写具体，禁令有理由 |
| 第三级 交脚本守边界 | 每次必须一致的事交给脚本，脚本不读源码就会用、算出来是对的，不往自己目录里写 |
| 第四级 能验证 | 有题考过，题分得出好坏，该用时用上了，结果不用返工，花得值 |
| 安全 | 有没有隐藏字符和写死的密钥，会不会瞒着用户、执行下载来的东西、碰凭据、放行全部命令 |
| 可移植 | 换一家 Agent 会不会失效 |

一共 35 条规则，17 条由脚本查，18 条由模型判断。30 条给出公开资料的网址和原文，另外 5 条是本工具从使用中归纳的，规则里写明了。

## 安装

要有 Python 3.9 以上，只用标准库，不用装别的包。三种装法选一种。

### 克隆仓库，跑 setup.sh

Claude Code 和 Codex 一次装好，以后能用一句话升级：

```sh
git clone https://github.com/laodao-ai/laodao-agent-tools.git ~/.skills/laodao-agent-tools
bash ~/.skills/laodao-agent-tools/setup.sh
```

它在 `~/.claude/skills` 和 `~/.agents/skills` 里建软链接，指回这个仓库。Windows 上在 Git Bash 里跑，改为复制。已经有同名的 Skill 时不覆盖，会列出来。

升级时对 Agent 说「升级 laodao-agent-tools」。它更新这个仓库，重新装一遍，告诉你这次改了什么。仓库里有你自己的改动时，它停下来，不动你的东西。

### 拷贝一个目录

不改任何设置。把 `skills/laodao-skill-checkup/` 拷到 Agent 找 Skill 的地方：

```sh
git clone https://github.com/laodao-ai/laodao-agent-tools.git

# Claude Code：只在某个项目里用
mkdir -p <你的项目>/.claude/skills
cp -R laodao-agent-tools/skills/laodao-skill-checkup <你的项目>/.claude/skills/

# Codex：只在某个项目里用
mkdir -p <你的项目>/.agents/skills
cp -R laodao-agent-tools/skills/laodao-skill-checkup <你的项目>/.agents/skills/
```

想在所有项目里用，把 `<你的项目>` 换成 `~`。

### 按插件装

会在 Agent 的设置里记下这个插件，以后可以跟着更新。

Claude Code，2.1.275 以上，在对话里输入：

```
/plugin install laodao-agent-tools --marketplace laodao-ai/laodao-agent-tools
```

Codex，先在终端里加上这个来源，再到插件目录里选它安装：

```sh
codex plugin marketplace add laodao-ai/laodao-agent-tools
```

Codex 0.180.0 上装得上，还没在会话里实际用过。有问题就换成前两种办法。

## 怎么用

对 Agent 说：

- 「检查一下 `path/to/my-skill` 这个 Skill」
- 「`my-skill` 为什么这么慢？」
- 「评估 `skills/` 下的这些 Skill」

它跑脚本、读文件、逐条判断，本机有这个 Skill 的使用记录、或者你给了跑过的评测结果时，也一起看。最后给你总评、结论和两个文件的路径：Markdown 报告和 HTML 页面。

在页面上划选文字可以写意见，复制后粘回对话，它照着改报告。

详细用法见 [使用说明](docs/skill-checkup.md)。

## 不做什么

- 只出报告，不改被查的 Skill。
- 检查时不联网。
- 不执行被查 Skill 里的脚本。
- 不做完整的安全扫描。没发现，不等于安全。

## 许可证

[Apache-2.0](LICENSE)
