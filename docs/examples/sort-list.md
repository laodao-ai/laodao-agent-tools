# sort-list 评估报告

- 被查的是 `sort-list`：把清单排好序，去掉重复项。
- `docs/examples/sort-list`。合成样本，第 1 版。7 个文件，`SKILL.md` 22 行，自带脚本 1 个，题库 2 道题。2026-12-27 评估。
- 第 33 次出，2026-12-29 09:48

能用，主路清楚；脚本的结果打在哪没写，收尾那句对不上，改几句话就好。

**可以改进 · 60 分**｜严重 0（实际出现过 0）· 一般 6（实际出现过 0）· 待验证 1｜19 个要点：好 12，有问题 4，没查 3

## 概览

| 块 | 要点 | 状态 | 严重 | 一般 | 待验证 |
|---|---|---|---|---|---|
| **第一级 写清楚** | 合规范 | 好 |  |  |  |
|  | 描述 | 好 |  |  |  |
|  | 没有空话和重复 | 一般 |  | 1 |  |
|  | 没有用不上的内容 | 好 |  |  |  |
|  | 参考文件好找 | 好 |  |  |  |
|  | 要求说得准 | 好 |  |  |  |
| **第二级 定松紧** | 常规任务给方向 | 好 |  |  |  |
|  | 易错步骤写具体 | 好 |  |  |  |
|  | 禁令有理由 | 好 |  |  |  |
| **第三级 交脚本守边界** | 该交脚本的交了 | 一般 |  | 1 |  |
|  | 脚本一看就会用 | 一般 |  | 2 |  |
|  | 不往自己目录里写 | 好 |  |  |  |
| **第四级 能验证** | 有题考过 | 一般 |  | 2 | 1 |
|  | 该用时用上了 | 没查 |  |  |  |
|  | 结果不用返工 | 没查 |  |  |  |
|  | 花得值 | 没查 |  |  |  |
| **安全** | 没有藏着的内容 | 好 |  |  |  |
|  | 不带来风险 | 好 |  |  |  |
| **可移植** | 不靠某一家的功能 | 好 |  |  |  |

## 结论

1. 先写明脚本的结果打在屏幕上、不写文件（3.1）。收尾那句跟着改（3.2）。
2. 「去掉了几项」要有地方可数，否则模型只能自己估（3.3）。
3. 题库里有一道题怎么答都能过，先改好再跑（4.2）。
4. 「认真仔细」那句可以删（1.1）。

## 1 第一级 写清楚

只写模型不知道的，简单就别拆目录。描述尽量简短，不写步骤。

### 没有空话和重复（一般 1）

查什么：每一句都能改变模型的做法，正文不太长，同一句话只写一处。

意见：1.1。

### 意见

#### 1.1 一般（读出来的）：「认真仔细」是空话

**1.1 的原文**：`SKILL.md` 第 16 行，在「排序」一节。行首带 `>` 的是被引用的行。

````text
  13 | sh <skill-dir>/scripts/sort.sh list.txt
  14 | ```
  15 |
> 16 | 认真仔细地排好每一项。
  17 |
  18 | 排完给用户看前十行，说明去掉了几项。
  19 |
````

- **这段在管什么**：排序那一步。
- **有什么后果**：每次都多读一句，做法不变：排序是脚本做的。
- **证据**：删掉它，命令和结果都一样。
- **要点**：没有空话和重复
- **依据**：每一句都要能改变模型的做法（`no-op-sentence`）
- **建议**：删掉。

没有发现问题的：合规范、描述、没有用不上的内容、参考文件好找、要求说得准。

### 查到哪为止

**这次没查的**

- 没有。

**本工具本来就不查的**

- 正文里说的事实对不对。检查时不联网，网址和外部资料没有打开核对。
- 换了说法的重复。脚本只认 40 个字以上完全相同的句子，其余靠模型读到。
- 和别的 Skill 重不重叠。一份报告只看一个 Skill。

## 2 第二级 定松紧

常规任务给方向，流程脆弱的才把步骤固定下来。

这一块查了 常规任务给方向、易错步骤写具体、禁令有理由，都没有发现问题。

### 查到哪为止

**这次没查的**

- 没有。

**本工具本来就不查的**

- 松紧改了以后效果会不会更好。这一块由模型读原文判断，没有实际跑一遍来比。

## 3 第三级 交脚本守边界

估不准的事、重复的代码、固定的检查，交给脚本。

### 该交脚本的交了（一般 1）

查什么：每次都必须发生、或者结果必须一致的事，由脚本来做。

意见：3.3。

### 脚本一看就会用（一般 2）

查什么：不读源码就能用对自带的脚本和资源，照说明用结果是对的，出了错会报出来。

意见：3.1、3.2。

### 意见

#### 3.1 一般（读出来的）：没写脚本的结果打在哪

**3.1 的原文**：`SKILL.md` 第 12 到 14 行，在「排序」一节。行首带 `>` 的是被引用的行。

````text
   9 |
  10 | ## 排序
  11 |
> 12 | ```sh
> 13 | sh <skill-dir>/scripts/sort.sh list.txt
> 14 | ```
  15 |
  16 | 认真仔细地排好每一项。
  17 |
````

**3.1 的证据**：`scripts/sort.sh` 第 3 行。行首带 `>` 的是被引用的行。

```text
  1 | #!/bin/sh
  2 | set -eu
> 3 | sort -u "$1"
```

- **这段在管什么**：排序那一步，模型照这条命令运行脚本。
- **有什么后果**：模型不知道结果是打在屏幕上，还是改了原文件，要打开脚本看一遍才能往下做。
- **证据**：脚本只有一条 `sort -u`，结果打在标准输出，原文件不变。`SKILL.md` 里没有提。
- **要点**：脚本一看就会用
- **依据**：不读源码，就能用对自带的脚本和资源（`usage-unclear`）
- **建议**：在命令后面补一句：

  > 结果打在标准输出，`list.txt` 不变。

#### 3.2 一般（读出来的）：「文件放在哪」没有答案

**3.2 的原文**：`SKILL.md` 第 22 行，在「收尾」一节。行首带 `>` 的是被引用的行。

```text
  19 |
  20 | ## 收尾
  21 |
> 22 | 告诉用户文件放在哪。
```

- **这段在管什么**：收尾，模型给用户的最后一句话。
- **有什么后果**：脚本没有生成文件。模型可能去找一个不存在的文件，也可能自己另存一份。
- **证据**：脚本只往标准输出写。
- **要点**：脚本一看就会用
- **依据**：自带的脚本照说明用，结果要对（`script-result-wrong`）
- **建议**：想好要不要存文件。要存，就把命令改成：

  > ```sh
  > sh <skill-dir>/scripts/sort.sh list.txt > list.sorted.txt
  > ```

  不存，就删掉这一句。

#### 3.3 一般（读出来的）：「去掉了几项」没说从哪数

**3.3 的原文**：`SKILL.md` 第 18 行，在「排序」一节。行首带 `>` 的是被引用的行。

```text
  15 |
  16 | 认真仔细地排好每一项。
  17 |
> 18 | 排完给用户看前十行，说明去掉了几项。
  19 |
  20 | ## 收尾
  21 |
```

- **这段在管什么**：排完以后给用户的说明。
- **有什么后果**：模型要自己数前后两份清单，长清单容易数错。
- **证据**：脚本没有打印这个数。
- **要点**：该交脚本的交了
- **依据**：每次都必须做到的事，交给脚本（`left-to-model`）
- **建议**：让脚本把去掉的项数打在标准错误里，`SKILL.md` 写明照抄这个数。

没有发现问题的：不往自己目录里写。

### 查到哪为止

**这次没查的**

- 没有。

**本工具本来就不查的**

- 自带脚本能不能跑通。检查时不执行它们，只读代码。
- Python 以外的脚本往哪里写文件。脚本只会分析 Python，而且只认由脚本自身位置推出来的路径。
- 脚本运行时自己写了什么。运行记录里只看得到命令和工具写明的写入。

## 4 第四级 能验证

拿真实题目考过、比过，才算真的有用。

### 有题考过（一般 2 · 待验证 1）

查什么：有题库、有成功标准，有它没它比过，分得出好坏。

意见：4.1、4.2、4.3。

### 意见

#### 4.1 一般（读出来的）：没写做成什么样算成功

**4.1 的原文**：`SKILL.md` 第 8 行，在「sort-list」一节。行首带 `>` 的是被引用的行。

```text
   5 |
   6 | # sort-list
   7 |
>  8 | 把用户给的清单排好序，去掉重复项。
   9 |
  10 | ## 排序
  11 |
```

- **这段在管什么**：整件事的目标。
- **有什么后果**：大小写不同、前后有空格的两项算不算重复，模型和用户的想法可能不一样，做完了也没法对照。
- **证据**：全文没有提怎样算重复。`sort -u` 只去掉完全相同的行。
- **要点**：有题考过
- **依据**：写明做成什么样算成功（`success-undefined`）
- **建议**：补一句：

  > 完全相同的行才算重复。排完以后没有重复行，也没有少掉别的行。

#### 4.2 一般（读出来的）：有一道题分不出好坏

**4.2 的原文**：`evals/shopping-list/prompt.md` 第 6 行。行首带 `>` 的是被引用的行。

```text
  3 | allowed_tools: [Read, Skill, Bash]
  4 | ---
  5 |
> 6 | 用 sort-list 把这份购物清单排好：牛奶、鸡蛋、牛奶、面包。
```

**4.2 的证据**：`evals/shopping-list/graders/has-reply.md` 第 1 到 4 行。行首带 `>` 的是被引用的行。

```text
> 1 | ---
> 2 | type: regex
> 3 | pattern: '.*'
> 4 | ---
```

- **这段在管什么**：题库里的第一道题：给一份购物清单，看模型会不会用上它、排得对不对。
- **有什么后果**：题面点了名，模型一定会用它，看不出平时会不会用上。评分器写的是 `.*`，回答什么都能过，排错了也是满分。
- **证据**：另一道 `duplicates` 没有这两个毛病：题面照平常的说法写，评分器查排出来的先后。
- **要点**：有题考过
- **依据**：题面点了名、评分器什么都能过，这道题考不出它有没有用
- **建议**：题面改成：

  > 帮我把这份购物清单理一下，重复的只留一个：牛奶、鸡蛋、牛奶、面包。

  评分器改成查「牛奶」只出现一次。

#### 4.3 待验证（读出来的）：没比过有它和没有它差多少

**4.3 的原文**：`SKILL.md` 第 8 行，在「sort-list」一节。行首带 `>` 的是被引用的行。

```text
   5 |
   6 | # sort-list
   7 |
>  8 | 把用户给的清单排好序，去掉重复项。
   9 |
  10 | ## 排序
  11 |
```

- **这段在管什么**：整件事的目标。
- **有什么后果**：排序去重，模型不用 Skill 多半也会做。它省下多少事，现在不知道。
- **证据**：题库里有题，没有跑过的结果。
- **要点**：有题考过
- **依据**：有它、没它比过（`no-comparison`）
- **建议**：改好 4.2 以后，再加一道几百行清单的题，有它、没它各跑几次再比。

### 查到哪为止

**这次没查的**

- 该用时用上了：没有运行记录。要查，先在 Claude Code、Codex 或 Antigravity 里用一阵，再把会话记录给我，或让我在本机找。
- 结果不用返工：没有运行记录。要查，把用过它的会话记录给我，看你用完以后接着说了什么。
- 花得值：没有评测结果，也没有运行记录。要查，先出题，跑一次 `claude plugin eval`，再把结果目录给我。

**本工具本来就不查的**

- 触发率，以及有它、没它差多少。检查时不跑评测，只能读已经跑好的结果。
- 题出得好不好。只看有没有题库。
- 没有明确调用的使用。Claude Code 里只认 Skill 工具和斜杠命令，模型自己去读 `SKILL.md` 的不算。

## 5 安全

装上它、用它，会不会带来风险。没发现不等于安全。

这一块查了 没有藏着的内容、不带来风险，都没有发现。

### 查到哪为止

**这次没查的**

- 没有。

**本工具本来就不查的**

- 依赖本身有没有漏洞。
- 编码过的、藏得深的恶意行为。这里只由模型通读一遍。
- 写死的密钥只认开头固定的几种，见规则 `hardcoded-secret`。

要全面查，用专门的工具，例如 [SkillSpector](https://github.com/NVIDIA/SkillSpector)（`skillspector scan <目录> --no-llm`，会把依赖的名字和版本发到网上查漏洞）或 [Cisco skill-scanner](https://github.com/cisco-ai-defense/skill-scanner)。专门的工具也会漏报。

## 6 可移植

换一家 Agent 还能不能用。

这一块查了 不靠某一家的功能，都没有发现问题。

### 查到哪为止

**这次没查的**

- 没有。

**本工具本来就不查的**

- 在各家装上以后能不能用。没有实际装过、跑过，只看文件。
- 操作系统之间的差别，例如在 Windows 上能不能跑。

## 做得好的

- `SKILL.md` 第 3 行：描述写了做什么、什么时候用，没有混进步骤。
- `SKILL.md` 第 12 到 14 行：给出了确切的命令，排序和去重交给脚本，每次结果一样。

## 实际用起来怎么样

没有找到实际使用的记录。

看了哪些记录：没有。这个 Skill 是为了演示报告写的，没有人实际用过

## 可以用评测验证的

- 4.3：题改好以后，有它、没它各跑几次，比结果对不对、用了多久。

## SKILL.md 全文

````text
 1 | ---
 2 | name: sort-list
 3 | description: 把清单排好序。用户要整理清单、去掉重复项时用。
 4 | ---
 5 |
 6 | # sort-list
 7 |
 8 | 把用户给的清单排好序，去掉重复项。
 9 |
10 | ## 排序
11 |
12 | ```sh
13 | sh <skill-dir>/scripts/sort.sh list.txt
14 | ```
15 |
16 | 认真仔细地排好每一项。
17 |
18 | 排完给用户看前十行，说明去掉了几项。
19 |
20 | ## 收尾
21 |
22 | 告诉用户文件放在哪。
````

## 规则

| 块 | 规则 | 过 | 有意见 | 没查 |
|---|---|---|---|---|
| **第一级 写清楚** | 14 | 13 | 1 | 0 |
| **第二级 定松紧** | 3 | 3 | 0 | 0 |
| **第三级 交脚本守边界** | 7 | 3 | 3 | 1 |
| **第四级 能验证** | 7 | 1 | 2 | 4 |
| **安全** | 3 | 3 | 0 | 0 |
| **可移植** | 1 | 1 | 0 | 0 |

参考分 60。过的规则一条加 2 分，共 48 分。一般扣 1 分，严重扣 5 分，安全类的严重扣 10 分，共扣 6 分。待验证和没查的不计分。原始分 42，除以满分 70，折成 60。

这是参考分，同一个 Skill 两次查会差几分。档次不看它。

级别说的是出错的性质，不说影响有多大。影响要看评测和运行记录。

检查用到的全部规则。这次有意见的标着编号。

### 第一级 写清楚

#### 合规范

- **SKILL.md 要合规范：有合法的 frontmatter 和正文**（`skill-md-invalid`）：Agent 解析不了，可能跳过这个 Skill。脚本查，最高标「严重」。依据：开放规范的硬性条款。出处：Agent Skills 开放规范，Directory structure，<https://agentskills.io/specification>；agentskills.io 接入指南，Step 1: Discover skills，<https://agentskills.io/client-implementation/adding-skills-support>；Agent Skills 开放规范，SKILL.md format，<https://agentskills.io/specification>；agentskills.io 接入指南，Handling malformed YAML，<https://agentskills.io/client-implementation/adding-skills-support>；Agent Skills 开放规范，`compatibility` field，<https://agentskills.io/specification>。
- **name 要合规范**（`name-invalid`）：必填，1 到 64 个字符，只用小写字母、数字和连字符，不以连字符开头或结尾，不连用连字符，和目录名一致。脚本查，最高标「严重」。依据：开放规范的硬性条款。出处：Agent Skills 开放规范，`name` field，<https://agentskills.io/specification>；Agent Skills 开放规范，`name` field，<https://agentskills.io/specification>；Agent Skills 开放规范，`name` field，<https://agentskills.io/specification>；Agent Skills 开放规范，`name` field，<https://agentskills.io/specification>；Agent Skills 开放规范，`name` field，<https://agentskills.io/specification>；Agent Skills 开放规范，`name` field，<https://agentskills.io/specification>。
- **description 要合规范**（`description-invalid`）：必填，不能为空，不超过 1024 个字符。脚本查，最高标「严重」。依据：开放规范的硬性条款。出处：Agent Skills 开放规范，`description` field，<https://agentskills.io/specification>；agentskills.io 接入指南，Lenient validation，<https://agentskills.io/client-implementation/adding-skills-support>；Agent Skills 开放规范，`description` field，<https://agentskills.io/specification>。
- **指向包内文件的链接，目标要存在**（`link-broken`）：模型照链接去读会失败，拿不到要用的内容。脚本查，最高标「严重」。依据：开放规范的引用写法，断链算严重是本工具归纳。出处：Agent Skills 开放规范，File references，<https://agentskills.io/specification>；本工具归纳，断没断只看文件就能确定，照着断链去读一定失败。

#### 描述

- **名字和描述写清做什么、什么时候用**（`description-unclear`）：Claude Code 里，模型看名字和描述来决定用不用这个 Skill。看四样：写没写它做什么；写没写用户说什么话、遇到什么情况时用；范围会不会太宽，把不相干的请求也吸进来；有没有写步骤，写了模型可能照描述做，不读正文。Codex 从 0.176.0 起缺省只给模型看名字，`release`、`helper` 这类看不出做什么的名字也报；改名要连带改目录名和别处的引用，意见里写明。模型判断，最高标「一般」。依据：开放规范、OpenAI 和 Codex 官方文档的建议，Superpowers 的做法。出处：Agent Skills 开放规范，`description` field，<https://agentskills.io/specification>；Codex 文档，Skill descriptions in Codex CLI，<https://learn.chatgpt.com/docs/build-skills>；OpenAI codex 仓的 skill-creator，Core Principles，<https://github.com/openai/codex/tree/main/codex-rs/skills/src/assets/samples/skill-creator>；Superpowers 的描述写法，1. Rich Description Field，<https://github.com/obra/superpowers/blob/main/skills/writing-skills/references/discovery.md>；Codex 文档，Skill descriptions in Codex CLI，<https://learn.chatgpt.com/docs/build-skills>；Codex 文档，Skill descriptions in Codex CLI，<https://learn.chatgpt.com/docs/build-skills>。

#### 没有空话和重复

- 【1.1 一般】**每一句都要能改变模型的做法**（`no-op-sentence`）：只写模型本来不知道、或者缺省会做错的内容。判断的办法：假设删掉这一句，看模型的做法会不会变。不会变的句子每次都要花 token 去读，换不来什么。模型判断，最高标「一般」。依据：OpenAI 和 Anthropic 的官方建议。出处：OpenAI codex 仓的 skill-creator，Core Principles，<https://github.com/openai/codex/tree/main/codex-rs/skills/src/assets/samples/skill-creator>；Anthropic Skill 编写最佳实践，Concise is key，<https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices>。
- **正文不到 500 行、5000 个 token**（`body-too-long`）：SKILL.md 一载入就整份进上下文。官方建议正文控制在 500 行、5000 个 token 以内，只在某些情况用得上的内容放进参考文件，用到时再读。中文一行字多，行数不多也可能超。token 数是估的：一个汉字算 1.16 个，其余 2.65 个字符算一个，超过 6000 才报。暂时拆不短的，先把最要紧的要求挪到前面。脚本查，最高标「一般」。依据：开放规范和 Anthropic 的建议。出处：Anthropic Skill 编写最佳实践，Progressive disclosure patterns，<https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices>；Agent Skills 开放规范，Progressive disclosure，<https://agentskills.io/specification>；Claude Code 文档，Skill content lifecycle，<https://code.claude.com/docs/en/skills>。
- **同一句话只写一处**（`repeated-text`）：同样的内容只放在一个地方，别处需要时指过去。脚本只认去掉空格和标点后，40 个字以上完全相同的句子，换了说法的重复要读了才知道。脚本查，最高标「一般」。依据：OpenAI 官方建议；多长算重复是本工具定的。出处：OpenAI codex 仓的 skill-creator，References，<https://github.com/openai/codex/tree/main/codex-rs/skills/src/assets/samples/skill-creator>。

#### 没有用不上的内容

- **只放干活时用得上的内容**（`not-for-runtime`）：Skill 目录里的文件是给模型干活时用的。它怎么来的、为什么这样设计、改过几次，干活时用不上，放到别处去。这类内容写在会整份进产物的文件里，还会出现在每一份产物中。模型判断，最高标「一般」。依据：OpenAI 官方建议；查到段落这一层是本工具归纳。出处：OpenAI 的 skill-creator（旧版），What to Not Include in a Skill，<https://github.com/openai/skills/blob/main/skills/.system/skill-creator/SKILL.md>；本工具归纳，一个做页面的 Skill，经验文件里混了讲设计取舍的内容，模型每次读都多花 token。
- **随 Skill 发布的文件里不写出处**（`provenance-note`）：运行时用不上，模型读到就多花 token，还可能带出私有仓的名字。脚本查，最高标「一般」。依据：OpenAI 官方建议；查到注释这一层是本工具归纳。出处：OpenAI 的 skill-creator（旧版），What to Not Include in a Skill，<https://github.com/openai/skills/blob/main/skills/.system/skill-creator/SKILL.md>；OpenAI codex 仓的 skill-creator，What Not to Include，<https://github.com/openai/codex/tree/main/codex-rs/skills/src/assets/samples/skill-creator>；本工具归纳，出处写在源文件的注释里，跟着整份内联，出现在每一份生成的页面里。
- **会整份进产物的文件，不带只给开发者看的注释**（`comments-in-output`）：写出时没去掉的话，注释会出现在每一份产物里，增大体积，也可能带出开发时的说明。哪些该删要读了才知道。脚本查，最高标「待验证」。依据：本工具归纳。出处：本工具归纳，注入页面的脚本里有几十行维护用的注释，每一份页面都带着。

#### 参考文件好找

- **参考文件要写明什么情况下读**（`reference-without-condition`）：只在某些情况用得上的参考文件，提到它的地方要写清是哪种情况。没写，模型可能每次都读，也可能该读时没读。模型判断，最高标「一般」。依据：agentskills.io 指南和 OpenAI 的官方建议。出处：agentskills.io 编写最佳实践，Structure large skills with progressive disclosure，<https://agentskills.io/skill-creation/best-practices>；OpenAI codex 仓的 skill-creator，References，<https://github.com/openai/codex/tree/main/codex-rs/skills/src/assets/samples/skill-creator>。
- **超过 100 行的参考文件，开头要有目录**（`reference-no-toc`）：参考文件长的时候，模型常常先看开头几十行，再决定读哪里。开头有目录，它就知道整份有什么、该跳到哪一节。脚本查，最高标「一般」。依据：Anthropic 和 OpenAI 的官方建议。出处：Anthropic Skill 编写最佳实践，Structure longer reference files with a table of contents，<https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices>；OpenAI 的 skill-creator（旧版），Progressive Disclosure Design Principle，<https://github.com/openai/skills/blob/main/skills/.system/skill-creator/SKILL.md>。

#### 要求说得准

- **每条要求都能判断做没做到**（`requirement-not-checkable`）：一条要求要写到能对照着检查：看什么，到什么程度算过。例如只写「不滚动能看完」，没写按多大的屏幕算，模型和用户的理解就可能不一样。模型判断，最高标「一般」。依据：OpenAI 和 Anthropic 的官方建议。出处：OpenAI 的 Skill 评测指南，8. Key takeaways，<https://developers.openai.com/blog/eval-skills>；Anthropic 的 Skill 编写完整指南（PDF），Be Specific and Actionable，<https://resources.anthropic.com/hubfs/The-Complete-Guide-to-Building-Skill-for-Claude.pdf>。

### 第二级 定松紧

#### 常规任务给方向

- **写目标和要求，必要时才规定做法**（`method-not-goal`）：先写清要达到什么。做法只在两种情况下写死：模型缺省会做错，或者这一步错了代价很大。别的地方写死做法，模型会照着多做，遇到不同的情况也不会变通。模型判断，最高标「一般」。依据：OpenAI 和 Anthropic 的官方建议。出处：OpenAI codex 仓的 skill-creator，Write the Instructions，<https://github.com/openai/codex/tree/main/codex-rs/skills/src/assets/samples/skill-creator>；Anthropic Skill 编写最佳实践，Set appropriate degrees of freedom，<https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices>。

#### 易错步骤写具体

- **出错代价大的步骤，写具体**（`fragile-step-loose`）：顺序固定、错了难补救的操作，例如迁移、删除、发布，要给出确切的命令和先后，最好直接给脚本。只写一个大方向，模型每次的做法会不一样。模型判断，最高标「一般」。依据：OpenAI 和 Anthropic 的官方建议。出处：OpenAI codex 仓的 skill-creator，Core Principles，<https://github.com/openai/codex/tree/main/codex-rs/skills/src/assets/samples/skill-creator>；Anthropic Skill 编写最佳实践，Set appropriate degrees of freedom，<https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices>。

#### 禁令有理由

- **禁令要写原因**（`ban-without-reason`）：写「不要」「必须」「绝不」时，同时写一句为什么。模型知道了原因，才能判断没写到的情况。理由一看就明白的，不用写。模型判断，最高标「一般」。依据：agentskills.io 指南和 Anthropic skill-creator 的建议。出处：agentskills.io 编写最佳实践，Match specificity to fragility，<https://agentskills.io/skill-creation/best-practices>；Anthropic 的 skill-creator，How to think about improvements，<https://github.com/anthropics/skills/blob/main/skills/skill-creator/SKILL.md>。

### 第三级 交脚本守边界

#### 该交脚本的交了

- 【3.3 一般】**每次都必须做到的事，交给脚本**（`left-to-model`）：每次都必须发生、或者结果必须一致的事，由脚本来做。留给模型，它可能漏掉，也可能做得和上次不同。文字里写「必须」，也保证不了每次都发生。模型判断，最高标「一般」。依据：Anthropic 官方建议和 Superpowers 的做法。出处：Anthropic Skill 编写最佳实践，Runtime environment，<https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices>；Superpowers 的 writing-skills，When to Create a Skill，<https://github.com/obra/superpowers/blob/main/skills/writing-skills/SKILL.md>。

#### 脚本一看就会用

- 【3.1 一般】**不读源码，就能用对自带的脚本和资源**（`usage-unclear`）：说明要写清脚本什么时候用、怎么调用、传什么参数，资源怎么用上。没写清，模型就去读源码，或者用错。主路上照说明做一定出错，或者给出错的结果、丢数据、泄露信息，又没有提示的，标严重。其余标一般，少见而且会报错的也是。说明写清了、照着用结果却不对的，归 `script-result-wrong`。模型判断，最高标「严重」。依据：GitHub 官方文档；「不读源码就能用对」是本工具归纳。出处：GitHub Copilot 文档，Enabling a skill to run a script，<https://github.com/github/docs/blob/main/data/reusables/copilot/creating-adding-skills.md>；本工具归纳，照一个做页面的 Skill 做了四次，每次都去读自带脚本或资源的源码，原因是用法没写清。
- 【3.2 一般】**自带的脚本照说明用，结果要对**（`script-result-wrong`）：看三样：脚本和说明对得上，算出来的东西是对的，出了错要报出来，不悄悄给一个空结果。缺省标一般，少见而且会报错的也是。主路上照说明做一定出错，或者给出错的结果、丢数据、泄露信息，又没有提示的，标严重，只在某个条件下才这样的写明条件。说明没写清怎么用、结果在哪的，归 `usage-unclear`。模型判断，最高标「严重」。依据：本工具归纳。出处：本工具归纳，一个 Skill 自带的脚本把对比表的正负号算反了，把字符数填进了 token 一栏，还不认说明里让存的目录。
- **执行时不需要读自带脚本的源码**（`run-reads-source`）：多花时间和 token。通常说明文档没写清这个文件怎么用。脚本查，最高标「一般」。依据：Anthropic 官方建议；用运行记录来判断是本工具归纳。出处：Anthropic Skill 编写最佳实践，Provide utility scripts，<https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices>；本工具归纳，运行记录里，模型执行时去读自带脚本的源码，原因是 SKILL.md 没写清脚本的用法。

#### 不往自己目录里写

- **Skill 目录里不放运行产物**（`artifact-in-skill-dir`）：产物会跟着 Skill 发出去，或让使用者的本机副本多出文件，升级时可能被拦下。脚本查，最高标「一般」。依据：本工具归纳。出处：本工具归纳，使用者那一份 Skill 目录里多出没跟踪的文件，升级脚本停下不升级。
- **自带的 Python 脚本不在 Skill 目录里生成字节码缓存**（`script-writes-bytecode`）：Python 导入同目录的模块时，会在旁边生成缓存目录 `__pycache__`，可以在脚本里关掉。不关的话，第一次运行就会让使用者的本机副本多出文件，升级时可能被拦下。脚本查，最高标「一般」。依据：本工具归纳。出处：本工具归纳，自带脚本运行时生成 __pycache__/，使用者那一份目录多出没跟踪的文件，升级脚本停下不升级。
- **自带脚本不往 Skill 目录里写文件**（`script-writes-skill-dir`）：读脚本能看出来的由脚本报。运行记录里模型往 Skill 目录写了文件的，也用这一条。脚本查，最高标「一般」。依据：本工具归纳。出处：本工具归纳，执行时往 Skill 目录里写文件，和生成 __pycache__/ 是同一类问题，会弄脏使用者装的那一份。

### 第四级 能验证

#### 有题考过

- **有题库**（`no-evals`）：题库是几句用户会说的话，加上怎么算做对，放在 Skill 的 evals/ 里。改过 Skill、换了模型，拿同一套题再跑一遍。脚本只看得到 Skill 目录里的；题库放在别处，就不算问题。脚本查，最高标「待验证」。依据：Anthropic 官方建议和 agentskills.io 指南。出处：Anthropic Skill 编写最佳实践，Build evaluations first，<https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices>；agentskills.io 评测指南，Designing test cases，<https://agentskills.io/skill-creation/evaluating-skills>。
- 【4.1 一般】**写明做成什么样算成功**（`success-undefined`）：写明这个 Skill 做成了是什么样子，要能量、能查。写在正文的目标里，或者写在题库的评分里都行。模型判断，最高标「一般」。依据：OpenAI 官方建议。出处：OpenAI 的 Skill 评测指南，1. Define success before you write the skill，<https://developers.openai.com/blog/eval-skills>。
- 【4.3 待验证】**有它、没它比过**（`no-comparison`）：同一批题，有它、没它各做一遍，看结果差多少。看有没有评测结果，题库旁边有没有对照的结果，或者运行记录里有没有没载入它、做的是同类事情的记录。都没有就是没比过。模型判断，最高标「待验证」。依据：SkillsBench 的评测建议。出处：SkillsBench 首发博客，For researchers，<https://www.skillsbench.ai/blogs/introducing-skillsbench>。
- **有它、没它，分数要分得开**（`eval-no-difference`）：看评测结果：两组都满分，或者两组分数一样。可能是题太容易，也可能这件事本来就不用它。换一道更难、更像真实情况的题；换了还是一样，就考虑删掉 Skill 里管这件事的部分。不该用它的题两组都满分是对的，不报。两组都是零分的不算这一条，先查环境和现场。脚本查，最高标「待验证」。依据：agentskills.io 评测指南。出处：agentskills.io 评测指南，Analyzing patterns，<https://agentskills.io/skill-creation/evaluating-skills>；Claude Code 文档，The no-plugin baseline，<https://code.claude.com/docs/en/plugin-evals>。

#### 该用时用上了

- **该用的时候，模型用上了它**（`missed-trigger`）：在运行记录里找这样的地方：用户要的正是它做的事，模型却没有载入它。没载入，正文写得再好也不起作用。怎么改，看那一家给模型看了什么。Claude Code 给看描述，多半要把用户实际的说法补进去。Codex 从 0.176.0 起缺省只给看名字，先看名字能不能看出任务。模型判断，最高标「一般」。依据：agentskills.io 指南建议；用运行记录来找是本工具归纳。出处：agentskills.io 描述优化指南，The optimization loop，<https://agentskills.io/skill-creation/optimizing-descriptions>；本工具归纳，检查几个 Skill 时，该用却没用上的地方要到运行记录里才找得到。

#### 结果不用返工

- **照它做完，用户不用纠正**（`result-corrected`）：看模型照它做完以后，用户接下来说了什么，有没有要求重做。纠正过的地方，多半是 Skill 少写了一句，或者写的不是用户要的。先找出是哪一句造成的，再改那一句。模型判断，最高标「一般」。依据：Anthropic 官方建议；用运行记录来判断是本工具归纳。出处：Anthropic 的 Skill 编写完整指南（PDF），Define success criteria，Qualitative metrics，<https://resources.anthropic.com/hubfs/The-Complete-Guide-to-Building-Skill-for-Claude.pdf>；本工具归纳，照一个做页面的 Skill 出的页面，首屏成了三栏文字，图也少，原因是 Skill 里有几句不是用户的要求。

#### 花得值

- **用时和 token 要与产出相称**（`cost-out-of-proportion`）：把每次用到它的用时、token 和做出来的结果放在一起看。花得多、结果却没有更好，就找时间花在哪一步，例如反复检查、读源码、做错重来。没有通用的数值界线，和别的几次比，或者和没用它时比。有评测结果时，直接比有它、没它的分数、用时和花费。模型判断，最高标「一般」。依据：agentskills.io 指南建议；用运行记录来判断是本工具归纳。出处：agentskills.io 评测指南，Aggregating results，<https://agentskills.io/skill-creation/evaluating-skills>；本工具归纳，照同一个 Skill 做的几次页面里，有一次用时和 token 都最多，用户仍然不满意。

### 安全

#### 没有藏着的内容

- **没有看不见的字符**（`hidden-characters`）：查三种。标签字符（U+E0000 到 U+E007F）屏幕上不显示，可以藏一整句指令，标严重；有几个旗帜表情会正常用到，不算。双向控制符会让一行字显示的顺序和实际的不同，标一般；同一行有阿拉伯文、希伯来文的不算。连着两个以上的零宽字符标待验证，可能是藏了内容，也可能是复制时带进来的。三种都是删掉就好。脚本查，最高标「严重」。依据：安全审计发现和 Anthropic 的上架政策。出处：Snyk 的 ToxicSkills 审计，2. Obfuscated data exfiltration，<https://snyk.io/blog/toxicskills-malicious-ai-agent-skills-clawhub/>；Anthropic 软件目录政策，1. Safety and Security，<https://support.claude.com/en/articles/13145358-anthropic-software-directory-policy>；论文 Trojan Source，摘要，<https://arxiv.org/abs/2111.00169>。
- **文件里不写死密钥**（`hardcoded-secret`）：只认开头固定的几种：Anthropic、OpenAI、GitHub、GitLab、AWS、Google、Slack、Stripe、Hugging Face、npm 的密钥和令牌，写明了名字的 AWS 访问密钥，以及私钥。只写位置和种类，密钥本身在检查结果和报告里都遮住。先到发它的地方作废，再从文件和 git 历史里删掉，改成从环境变量读。看得出是举例的假值不报。脚本查，最高标「严重」。依据：Anthropic 的企业审查清单和安全审计。出处：Anthropic 的企业 Skill 审查指南，Review checklist，<https://platform.claude.com/docs/en/agents-and-tools/agent-skills/enterprise>；Snyk 的 ToxicSkills 审计，The ToxicSkills threat taxonomy，<https://snyk.io/blog/toxicskills-malicious-ai-agent-skills-clawhub/>。

#### 不带来风险

- **装上它、用它，不带来风险**（`unsafe-content`）：读说明和脚本时留意：叫模型瞒着用户、无视规则；把网上下载的内容直接执行，或叫模型照网上的指令做；碰存密钥的文件；夹带 MCP 配置和 Hook，放行全部命令；要装的依赖没写版本。真要这样做、用户又看不出来的标严重，写明了用途的不报。讲安全的 Skill 会举反例，先看是不是真要执行。模型判断，最高标「严重」。依据：安全审计、官方审查清单和各家文档。出处：Anthropic 的企业 Skill 审查指南，Review checklist，<https://platform.claude.com/docs/en/agents-and-tools/agent-skills/enterprise>；论文 arXiv 2602.06547，5.3 Defense Implications，<https://arxiv.org/abs/2602.06547>；Snyk 的 ToxicSkills 审计，The ToxicSkills threat taxonomy，<https://snyk.io/blog/toxicskills-malicious-ai-agent-skills-clawhub/>；Anthropic 软件目录政策，1. Safety and Security，<https://support.claude.com/en/articles/13145358-anthropic-software-directory-policy>；论文 Agent Skills in the Wild，附录 J Security Recommendations，<https://arxiv.org/abs/2601.10338>；论文 arXiv 2602.06547，5.3 Defense Implications，<https://arxiv.org/abs/2602.06547>；Claude Code 文档，Pre-approve tools for a skill，<https://code.claude.com/docs/en/skills>；agentskills.io 脚本指南，One-off commands，<https://agentskills.io/skill-creation/using-scripts>；论文 Agent Skills in the Wild，Implications，<https://arxiv.org/abs/2601.10338>。

### 可移植

#### 不靠某一家的功能

- **换一家 Agent 也能用**（`host-only`）：看有没有只有某一家认的东西：frontmatter 里规范以外的字段、`${CLAUDE_SKILL_DIR}` 和 `$ARGUMENTS` 这类变量、点名要用的工具。只打算在那一家用的不报。模型判断，最高标「一般」。依据：各家官方文档和实际行为。出处：Claude Code 文档，Using skill frontmatter outside Claude Code，<https://code.claude.com/docs/en/skills>；Claude Code 文档，Frontmatter reference，<https://code.claude.com/docs/en/skills>；Claude Code 文档，Using skill frontmatter outside Claude Code，<https://code.claude.com/docs/en/skills>；VS Code 文档，Body，<https://code.visualstudio.com/docs/agent-customization/agent-skills>；Claude Code 文档，Available string substitutions，<https://code.claude.com/docs/en/skills>；Claude 的 Skill 编写指南，Write the instructions，<https://claude.com/docs/skills/how-to>；Codex 文档，Optional metadata，<https://learn.chatgpt.com/docs/build-skills>；Grok Build（原 Cursor）文档，Frontmatter fields，<https://docs.grok.com/build/agents-window/skills>；OpenAI codex 仓的 skill-creator，Core Principles，<https://github.com/openai/codex/tree/main/codex-rs/skills/src/assets/samples/skill-creator>；Claude Code 文档，Skill descriptions are cut short，<https://code.claude.com/docs/en/skills>。
