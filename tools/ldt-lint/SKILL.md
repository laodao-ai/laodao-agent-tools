---
name: ldt-lint
description: 用 LDT Lint 检查指定项目、目录或文件中的 Markdown、JSON、YAML、Python 和 Shell，查询原生和公共规则、对照 Skill 专项清单、解释诊断、核对环境、比较版本和升级影响。评估 Agent Skill 本身时用 ldt-skill-checkup。用户指定项目自己的 lint 命令时沿用该命令。
license: Apache-2.0
---

# LDT Lint

`<lint.py>` 是公共库入口的绝对路径。从本文件的真实目录找：先看 `lib/lint/lint.py`，没有再看 `../../lib/lint/lint.py`。保留用户的工作目录。找不到入口时说明缺少公共库，不在被查项目里搜索同名脚本。

```sh
python3 -I -B "<lint.py>" check --format json -- <文件或目录>...
```

只传用户指定的范围，路径含空格时分别加引号。限定类型时在 `--` 前加 `--only`，可选 `markdown`、`json`、`yaml`、`python`、`shell`，例如 `--only python --only yaml`。

临时只查指定公共编号用 `--rule`，排除用 `--disable`，两者各可重复但不能混用。只在用户指定时传入 `--project "<项目例外文件>"`。按路径排查例外用 `plan --path "<路径>"`，保持其余选择参数一致。详见 `<lint.py>` 同目录 `README.md` 的「选择或禁用规则」。

按文件、行列和规则号解释发现，列出未查范围。退出码 1 表示有发现，2 表示没查完，已有发现仍要报告。检查不改文件。

查公共规则用 `rules`，预览用 `plan`。两者和 `check` 都可加 `--consumer "<Skill 目录>/references/lint.json"` 采用指定 Skill 的公共规则选择。专项检查仍由 Skill 自己执行。核对结果时看 `selection`、`overrides`、`coverage`，说明禁用来源和未查范围。

下面两段要用 `<lint.py>` 同目录的 `maintenance/`，只有工具包的开发仓才有。没有时告诉用户查不了，不另找来源。

查外部工具已有规则时，用 `maintenance/import_rules.py --search "<关键词>"`，可加 `--tool ruff` 等限定范围。按 `common_id` 找可复用的公共规则，核对输入、状态和过滤条件。用 `--check` 离线校验版本化目录和 Schema。普通查询不重新导入。

比较已保存的目录用 `maintenance/compare_rules.py catalog <工具> <旧版本> <新版本>`。比较两份快照用 `diff <基准文件> <候选文件>`。按 `maintenance/README.md` 的「比较版本和影响范围」分别列出目录变化、实测差异、受影响的使用方和待核实项。未采集样本时不要推断行为一致，改名和换号需要人工确认。

查环境用 `doctor`，导出带摘要的依赖清单用 `lock`。缺工具时说明缺口，不自动安装。用户明确要求初始化时才运行 `init`，离线包加 `--wheel-dir "<目录>"`。三个命令都可按文件类型加 `--only python`，或按工具名加 `--tool ruff`，各可重复，不能混用。省略时处理全部四个外部工具。严格 JSON 无需安装。

各组件独立安装。按 `doctor --format json` 里每项的 `layout`、`environment` 和 `packages` 核对实际环境。升级、回退或迁移旧环境前，先读同一公共库的 `README.md`。
