# 用运行评测验证检查结论

用 Claude Code 自带的 `claude plugin eval`，要 2.1.269 以上。它把一句用户的话发给全新的会话，跑几次，按评分器打分，再不装 Skill 跑同样的次数作对照。

每次运行都是真实的模型调用，算用户的用量。跑之前告诉用户题数、次数、模型和费用上限。

## 目录

- 必须守的
- 能验什么
- 目录和题
- 触发题用真说过的话
- 评分器
- 命令
- macOS 上沙箱里的 git
- 结果文件
- 读结果

## 必须守的

- 加 `--no-publish`。用户在自己终端里跑，缺省会把报告发布到 claude.ai。
- 加 `--max-cost-usd`。
- 在副本上跑。题目要放在 Skill 目录里，结果缺省也写进去。用 `--output-dir` 把结果放到 Skill 目录外。
- `--trust-plugin` 和 `--scaffold` 会以用户身份执行 Skill 自带的钩子和题里的脚本。只用在自己写的题和用户信任的 Skill 上。
- 现场仓库不配真实的远端。

## 能验什么

| 检查结论 | 怎么看 |
|---|---|
| 该触发没触发 | `tool_used: Skill` 评分器过了几次 |
| 有没有它都一样 | 有、无两组的分差，再对着看两组的产物 |
| 某一段可以删 | 有无对照证明不了。要拿原版和删减版两个副本，用同一套题各跑一次 `--ablation none`，再比 |
| 这句是不是有意这样写 | 验不了 |

评分标准从被查 Skill 自己写的要求里取。

## 目录和题

单个 Skill 目录可以直接当目标，不用加 `plugin.json`。

```
<Skill 副本>/
├── SKILL.md
└── evals/<题名>/
    ├── prompt.md
    ├── case.yaml       只有要准备现场时才需要
    ├── fixture.sh
    └── graders/<评分器名>.md
```

`prompt.md`，正文就是用户的话，照用户平时的说法写，不点 Skill 的名：

```markdown
---
max_turns: 30
timeout_seconds: 300
allowed_tools: [Read, Glob, Grep, Skill, Bash, Write, Edit]
---

帮我提交
```

`case.yaml`：

```yaml
schema_version: "1.1"
name: <题名>
context:
  scaffold_script: fixture.sh
```

- `max_turns` 缺省是 10，用满算运行出错。`runs` 是每组跑几次，缺省 3。
- 评分器的模式里要匹配 `---` 时写 `-{3}`。直接写会被当成 frontmatter 的结尾，整道题载入失败，别的题照跑。
- 每题至少一个评分器，否则载入失败。frontmatter 里有不认识的字段也会报错。
- 现场脚本在空的工作目录里运行，限 120 秒，要在命令行加 `--scaffold` 才执行。它拿不到用户的 git 身份，要在脚本里 `git config user.name` 和 `user.email`。
- 要考长会话中途的触发，在 `context` 下写 `history_file: <文件>.jsonl`，题面就接在那段会话后面说。会话文件放在题的目录里，用编的，不用真记录。目标写的是路径时，这种题缺省不跑对照组，要对照就加 `--ablation with-without`。
- 不让模型用某个自带工具，写 `disallowed_tools: [Agent]`，要 2.1.299 以上。只在 `allowed_tools` 里不写 `Agent`，模型还是能用它。
- 写好以后跑一次 `check.py`，它看得出题面点了名、答案漏在题面里、评分器什么都能过。

## 触发题用真说过的话

自己编的题面往往比平时说话完整，触发率会偏高。`runs.py` 的 `--missed <词>` 加 `--drafts <输出目录>`，把找到的用户原话整理成候选，写进用户指定的目录。

候选是没脱敏的原话。你挑出该触发的，去掉人名、项目名、路径，说法照原样，给用户逐条看过、同意了，才写进题库。用词像、其实不该用它的，留作反例。

## 评分器

| type | 查什么 | 主要字段 |
|---|---|---|
| `regex` | 文本里有没有某个模式，JavaScript 语法 | `pattern`、`flags`、`match: not_contains`、`target` |
| `tool_used` | 某个工具调用了几次 | `tool`、`input_match`、`min`、`max` |
| `tool_order` | 两个工具的先后 | `before`、`after` |
| `file_exists` | 模型有没有新建某个文件 | `path`、`exists` |
| `llm` | 裁判模型按正文里的标准投三票，两票过 | `focus`；正文写明什么算 PASS、什么算 FAIL |
| `baseline` | 和一份参考记录比 | `baseline_file` |

没有自定义脚本的评分器。

`target` 和 `focus` 缺省只看最后一条回复。要看文件内容，写 `{ source: file, path: <相对工作目录的路径> }`。写 `files` 只能得到新建文件的路径列表，没有内容。

判断有没有触发：

```markdown
---
type: tool_used
tool: Skill
input_match: '"skill"\s*:\s*"(?:[\w-]+:)?<Skill 名>"'
---
```

- 有无对照时，这个评分器只作指示，不计入分数。加了 `--ablation none` 就计入，所以两种模式的分数不能直接比。
- 一道题只有这一个评分器时，它会计入分数。没装 Skill 的那组必然是 0，分差没有意义。每题再配一个看产物的评分器。
- 「不该触发」的题写 `min: 0`、`max: 0`、`arm: both`。
- 长的产物用 `regex` 查文件内容，`llm` 只判短的。裁判要读的越长，几次判的越不一样。
- `file_exists` 只认运行中新建的文件，现场原有的、只是改过的都不算。

看提交信息，读 `.git/COMMIT_EDITMSG`。它只有最后一次提交的内容。现场脚本自己的提交也会留下这个文件，脚本末尾要删掉它，否则模型没提交也能得分。

## 命令

```sh
claude plugin eval <Skill 副本> --runs 3 --model <模型> -j 3 --scaffold --trust-plugin \
  --no-publish --max-cost-usd <上限> --keep-temp --output-dir <结果目录> \
  --allow-tools Bash Write Edit
```

- `PATH` 里有当前用户读不了的目录时，授权了 Bash 的题一次也跑不了，报 `EACCES`。运行评测时从 `PATH` 里去掉它们。
- 目标写在 `--allow-tools` 前面，否则会被当成工具名。
- 会用到的 `Bash`、`Write`、`Edit`，题里写了还不够，命令行也要授权。
- `--model` 写用户平时用的那个。用户设置里的缺省模型不会带进来。
- 先用 `--case <题名> --runs 1 --ablation none` 试一次。现场或评分器有错，这一次就看得出。
- 用 Opus 跑小的 git 任务，每次约 0.1 到 0.15 美元、十几秒。三道题、两组、各 3 次共 18 次，约 2.2 美元，`-j 3` 时约 80 秒。裁判的费用可以忽略。

## macOS 上沙箱里的 git

授权了 Bash，命令就在系统沙箱里跑，不能联网。Mac 上只有 Apple 自带的 git 时，`git` 在沙箱里报 `xcode-select: Failed to locate 'git'`。模型有时会自己绕过去，有时直接放弃，结果不能用。

解决办法是在用户主目录下建一个目录，放一个名为 `git` 的可执行脚本，运行评测时把这个目录加到 `PATH` 最前面：

```sh
#!/bin/sh
exec /Library/Developer/CommandLineTools/usr/bin/git "$@"
```

放在 `/tmp` 下无效，沙箱不放行。直接把 `CommandLineTools/usr/bin` 加进 `PATH` 也无效。

## 结果文件

- `<结果目录>/aggregate-result.json`：每次运行在 `cases[].arms.with[]` 和 `cases[].arms.without[]`，里面有 `graders`、`error`、`turns`、`durationSeconds`、`costUsd`。
- `<结果目录>/report.html`：同一份数据的网页版。
- `llm` 评分器会把它看的原文存在 `evidence`。`regex` 不存原文，所以看产物的题配一个 `llm` 评分器，方便事后核对。
- 加了 `--keep-temp`，每次运行的过程在 `tracePath`。会话记录在同一个保留目录的 `config/projects/*/*.jsonl`，可以交给 `runs.py` 分析。保留目录里有用户的账号信息，不外传。
- 退出码 1 多数时候只是有题没到 `--threshold`，缺省是 1.0。退出码 2 是费用到了上限，或者登录凭证被拒，结果不全。

## 读结果

先用 `evals.py <结果目录>` 读一遍，它列出每道题的分数、触发次数、用时和花费的差别，以及哪些题的分数不能用。下面几条要自己看。

- **两组都是 0、分差是 0，先查现场坏没坏。** 产物不存在时，评分器写 `grader threw`，而运行的 `error` 仍是空的。
- **因接口错误结束的运行记 0 分，没有评分。** 例如用量到了上限。原因在运行的 `error` 里，修好再跑，不算 Skill 的分数。
- **裁判会判错，两组都要核对。** 没过的、三票不一致的，对着原回复看一遍，`evals.py` 会列出三票不一致的。判错在没它的那组，会把 Skill 的用处算大。错得多就换 `--judge-model sonnet` 重跑，把标准写到格式不影响判断。
- **分数低先看原文。** 几个评分器常因同一个原因一起不过。例如标题、正文、正文质量都要求中文，只因为写了英文就丢掉三项，格式其实是对的。
- **还要看评分器没管的行为。** 对照两组的过程，看有没有多做的事，例如自己新建分支。
- **触发次数是乐观的估计。** 评测里只有这一个 Skill 和自带的几个，又是会话的第一句话。用户那里有几十个 Skill 争，也常在长会话中途说。评测里全触发，不能推翻运行记录里的漏触发。
- **3 次分不清高低。** 实际触发率只有六成时，3 次全触发的机会也有两成。要估触发率，用 `--runs` 加到 10 次以上。
- **没装 Skill 的那组不等于用户平时不用它的样子。** 用户的 `CLAUDE.md`、设置、记忆、别的 Skill 都不载入。用户在 `CLAUDE.md` 里写了「用中文」，评测里的对照组不知道。
- **现场的样子会改变结论。** 仓库里有同样风格的历史时，模型照着历史写，有没有 Skill 分数一样。换成没有历史的仓库，差别才出来。这类题两种现场各出一道。
