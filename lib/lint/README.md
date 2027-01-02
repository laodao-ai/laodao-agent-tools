# LDT Lint

用同一套规则检查 Markdown、严格 JSON、YAML、Python、sh 和 Bash。可在任意目录运行，文件名不需要符合本仓布局。外部程序只接收标准输入。检查不安装工具、不执行项目代码、不自动加载项目配置或插件、不写回源文件。

规则目录、版本比较和升级做法只在开发仓的 maintenance/ 里，不随包发布。

[按需安装](#安装和加载范围) · [离线初始化](#离线初始化) · [选择或禁用规则](#选择或禁用规则) · [项目例外](#按路径排除公共规则) · [公共与专项对照](#查看规则和选用关系) · [预览工具调用](#预览工具调用) · [核对实际覆盖](#核对实际覆盖) · [单独升级](#单独升级一个或几个组件)

## 开始使用

在工具包仓库的根目录执行。其他项目可使用 `lint.py` 的绝对路径，或将 `lint.py` 与完整的 `ldt_lint/` 一起复制到同一目录。

```sh
# 只查 JSON，不用初始化
python3 -I -B lib/lint/lint.py check --only json lib/lint/ldt_lint/rules.json

# 例如只准备 Python 检查器
python3 -I -B lib/lint/lint.py init --only python
python3 -I -B lib/lint/lint.py doctor --tool ruff
python3 -I -B lib/lint/lint.py check --only python lib/lint tools/ldt-issues

# 需要全部四个外部工具时执行。只有 init 可能联网
python3 -I -B lib/lint/lint.py init
python3 -I -B lib/lint/lint.py doctor

# 检查任意文件和目录
python3 -I -B lib/lint/lint.py check README.md lib/lint tools/ldt-issues
python3 -I -B lib/lint/lint.py check --only json --only yaml --format json tools/ldt-issues
```

严格 JSON 需要 Python 3.9 以上，无额外依赖。外部组件需要 Python 3.10 以上及 `venv`。宿主 pip 支持指定目标解释器时，直接安装到空虚拟环境。否则由 `venv` 通过 `ensurepip` 准备 pip。无需另外安装 Node、uv、pre-commit 或系统 ShellCheck。已在 macOS arm64、Python 3.14 实测，其他系统和架构未验证。没有匹配的 wheel 时初始化失败，不回退到源码构建。

## 选择或禁用规则

可以只关闭一条或几条公共规则，保留同一工具的其他检查。先确定例外要影响哪些文件和使用方。

| 需要的范围 | 做法 | 生效范围 |
|---|---|---|
| 只忽略某一处 | 在源文件中用工具支持的行内指令，见下表 | 只影响该指令指定的原生检查。其他检查器仍可报告同一处问题 |
| 本次仅选或排除几条 | `--rule` 或 `--disable` 后接公共编号，各自可重复，不能混用 | 只影响本次调用，不修改清单 |
| 为项目指定例外 | `--project <例外文件>` | 显式传入，按相对路径排除公共规则 |
| 本次只查某几类文件 | `check --only python --only yaml` | 只选文件类型，仍执行这些类型中已启用的规则 |
| 本次不启动外部程序 | `check --tools off` | 保留已启用的本地 JSON 检查 |
| 改变公共默认选择 | 在 [ldt_lint/rules.json](ldt_lint/rules.json) 将对应项的 `enabled` 设为 `false` | 影响沿用默认值的调用方。显式声明 `use` 的 Skill 保持自己的选择 |
| 使用某个 Skill 选用的公共规则 | `--consumer <Skill 目录>/references/lint.json` | 按 `use` 选择公共编号，不调用该 Skill 的专项检查 |

### 临时选择一条或多条

```sh
# 保留语法检查，本次跳过 Ruff 的 F821
python3 -I -B lib/lint/lint.py check --disable python.undefined-name -- tools/ldt-issues

# 只选两条公共规则。命令行用公共编号，不用原生编号
python3 -I -B lib/lint/lint.py check --rule json.syntax --rule json.duplicate-key -- lib/lint/ldt_lint/rules.json

# 按使用方清单检查，临时排除两条
python3 -I -B lib/lint/lint.py check --consumer tools/ldt-skill-checkup/references/lint.json \
  --disable python.undefined-name --disable shell.unquoted-expansion -- tools/ldt-issues
```

先按公共默认值或使用方的 `use` 确定范围，再按 `--only`、`--rule` 或 `--disable` 缩小，最后应用项目例外。命令行不能重新启用清单未选的项，也不能取消项目例外。未知编号、超出选择范围的编号或冲突参数返回 2。

### 按路径排除公共规则

以下示例假定例外文件名为 `lint-exceptions.json`。文件名可自定，程序只读取显式传入的受信文件。

```json
{
  "schema_version": 1,
  "exceptions": [
    {
      "path": "examples/",
      "disable": ["json.duplicate-key"],
      "reason": "示例故意包含重复键",
      "review": "移除反例后撤销"
    }
  ]
}
```

`path` 相对例外文件所在目录。末尾的 `/` 表示整个子目录，否则精确匹配文件。上例会排除 `examples/a.json` 的重复键检查，仍查该文件的语法，`examples-old/a.json` 不受影响。多条命中时合并排除项。路径不接受绝对路径、`..`、反斜杠或通配符。`reason` 和 `review` 都要填写，随选择结果输出。

```sh
python3 -I -B lib/lint/lint.py plan --project lint-exceptions.json --path examples/a.json --only json
python3 -I -B lib/lint/lint.py check --project lint-exceptions.json --only json -- examples/ src/
```

`plan --path` 只模拟该路径命中的例外，不打开文件或推断文件类型。相对路径和 `check` 的输入一样，以当前工作目录为准。用 `--only` 限定预览的文件类型。省略 `--path` 时列出所有例外和应用例外前的选择。例外只排除指定规则，不能指定要读取的目录或要执行的程序。

### 只忽略某一处

行内使用原生编号。下列写法在本仓锁定的工具版本上验证过。

| 工具 | 写法 | 作用范围 |
|---|---|---|
| Ruff | `print(injected)  # noqa: F821` | 只忽略这一行的未定义名称 |
| rumdl | 在链接上一行写 `<!-- rumdl-disable-next-line MD042 -->` | 只忽略下一行的空链接目标 |
| yamllint | 在重复键所在行末加 `# yamllint disable-line rule:key-duplicates` | 只忽略这一行的重复键 |
| ShellCheck | 在脚本正文中、目标命令上一行写 `# shellcheck disable=SC2086` | 作用于下一条命令。放在首条命令之前可能作用于整个脚本 |

一段 Markdown 需要例外时，在前后分别写 `<!-- rumdl-disable MD042 -->` 和 `<!-- rumdl-enable MD042 -->`。YAML 可用 `# yamllint disable rule:key-duplicates` 和 `# yamllint enable rule:key-duplicates`。严格 JSON 不支持注释。行内指令不能保证跳过解析错误。

### 按条目调整公共默认值

以关闭 Ruff 的 `F821`、保留 Python 语法检查为例。

1. 用 `rules --format json` 查原生编号，确认 `F821` 对应的公共编号是 `python.undefined-name`。查不到的原生编号尚未接入公共库，无需禁用。
2. 在公共清单的 `rules` 数组中找到 `id` 为 `python.undefined-name` 的对象，只把它的 `enabled` 改为 `false`，保留 `python.syntax` 的 `true`。关闭多条时逐项设置，恢复时改回 `true`。
3. 运行 `rules` 确认默认选择，再用不带 `--consumer` 的 `plan` 查看实际生成的参数。此时 Ruff 的计划仍包含 `python.syntax`，已不选 `F821`。

```sh
python3 -I -B lib/lint/lint.py rules --format json
# 调整公共清单后，核对默认选择和原生参数
python3 -I -B lib/lint/lint.py rules
python3 -I -B lib/lint/lint.py plan
```

在隔离副本中用两份文件复验。启用 `F821` 时两份文件都应报错。只关闭 `F821` 后，第一份不再报告未定义名称，第二份仍报告 `invalid-syntax`。需要先初始化 Ruff 所在的工具环境。

```sh
sample=$(mktemp -d)
printf 'print(missing)\n' > "$sample/name.py"
printf 'if True\n    pass\n' > "$sample/syntax.py"
python3 -I -B lib/lint/lint.py check --only python -- "$sample"
```

两次检查的退出码都是 1，因为第二份文件仍有语法错误。按文件和规则号核对差异。

禁用的最小单位是一个公共编号。例如 `shell.parse-error` 对应级别为 `error` 的 SC1000 至 SC1999 整组，不能通过这个开关单独排除 `SC1073`。关闭某类文件的最后一项规则后，这类文件会列入 `skipped`。独立命令实际检查零个文件时返回 2。

## 查看规则和选用关系

`rules` 用 Python 标准库读取[公共清单](ldt_lint/rules.json)，默认输出 Markdown 表格。只有显式传入 `--consumer` 才读取指定的使用方清单。无需 `init`，不会启动检查器、执行清单中的函数或查找项目配置。

```sh
# 公共库独立使用
python3 -I -B lib/lint/lint.py rules

# 对照一个使用方，其他 Skill 换成各自的清单路径
python3 -I -B lib/lint/lint.py rules --consumer tools/ldt-skill-checkup/references/lint.json
python3 -I -B lib/lint/lint.py rules --consumer tools/ldt-skill-checkup/references/lint.json --format json
```

第一张表列出全部公共项，第二张表列出指定 Skill 的专项检查、启用条件、证据性质、输出和报告参考。公共库能检查独立 YAML，Markdown 文件头仍由使用方解析，表中标为「输入不同」。一项公共检查与专项检查部分重叠时，表后列出各自能查什么。

- JSON 的 `common` 保留公共编号、工具原生编号、默认开关 `enabled`、本次选用结果 `selected` 和反向关联 `related`。不带 `--consumer` 时，`selected` 等于 `enabled`。带上它时，`selected` 取决于使用方的 `use`，可以与公共默认值不同。
- `consumer` 为使用方清单，单查公共库时为 `null`。`use` 明列选用的公共编号，未选用的项仍可见。`rules[].coverage` 逐项给出公共编号、关系和条件。两份清单都有取证说明 `evidence`、边界 `limit`、应报与不应报的 `cases.hit` 和 `cases.miss`。
- `rules` 展示清单声明。`plan` 和 `check` 采用同一套选择逻辑，都支持 `--consumer`、`--project` 和临时过滤参数。格式、引用或版本有误时返回 2，不回退到公共默认值。

Python 调用可用 `from ldt_lint import catalog`，再调用 `catalog.compare()` 或 `catalog.compare(path)`。

## 预览工具调用

`plan` 列出公共规则对应的参数、解析器诊断、输出过滤和本地回调。显示的是锁定版本。命令不启动检查器，实际安装的版本用 `doctor` 核对。

```sh
python3 -I -B lib/lint/lint.py plan
python3 -I -B lib/lint/lint.py plan --consumer tools/ldt-skill-checkup/references/lint.json --format json
```

`check` 和 `plan` 共用[转换程序](ldt_lint/adapters/__init__.py)。每次检查只读一次随库提供的公共清单。清单可以选择已支持的映射，无法指定命令、程序路径或插件。未支持的映射、重复的工具编号或不兼容的版本会导致检查未完成。

| 工具 | 运行方式 | 例外 |
|---|---|---|
| rumdl | 用 `--enable` 指定 MD042 | 同一行有多个目标时分别保留行列 |
| Ruff | 用 `--select` 指定 F821 | `invalid-syntax` 由解析器返回。只查语法时用 `--config 'lint.select = []'` |
| yamllint | 用 `-d` 传入内联配置 | 只查语法时用 `{rules: {}}`，需要重复键检查时启用 `key-duplicates` |
| ShellCheck | 按输入选择 sh 或 Bash，读取 JSON 后过滤 | 保留 SC2086 和级别为 error 的 SC1xxx。仅命中其他规则时原始退出码可以为 1 |
| 严格 JSON | 标准库 `json.loads` | 重复键和非法数字分别使用 `object_pairs_hook` 和 `parse_constant` |

某项检查依赖解析成功，即使没选语法检查，遇到阻止解析的错误也会标记未完成。能取得的已选诊断和工具原始退出码仍保留。没有启用规则的文件类型列为跳过。

## 安装和加载范围

**按需安装，按文件和选用规则启动。** `init`、`doctor` 和 `lock` 都接受 `--only` 或 `--tool`。前者按文件类型选，后者按工具名选。各自可重复，不能混用，重复的选择只处理一次。省略时处理四个外部组件。选择只对当前命令有效。

| 文件类型 `--only` | 工具名 `--tool` | 安装和核对的包 |
|---|---|---|
| `python` | `ruff` | ruff |
| `markdown` | `rumdl` | rumdl |
| `yaml` | `yamllint` | yamllint、pathspec、PyYAML |
| `shell` | `shellcheck` | shellcheck-py |
| `json` | `json` | 使用标准库，显式初始化也不创建环境 |

```sh
python3 -I -B lib/lint/lint.py init --only markdown --only python
python3 -I -B lib/lint/lint.py doctor --tool rumdl --tool ruff --format json
python3 -I -B lib/lint/lint.py check --only markdown --only python -- README.md tools/ldt-issues
```

只装了部分组件时，`doctor` 不带选择参数会检查全部，缺少任一外部组件就返回 2。用 `doctor --only python` 单独核对 Ruff。检查含多类文件的目录时，尚未安装的组件仍按 `--tools required|auto|off` 处理。仅准备 Ruff 不会自动把以后检查的输入限制为 Python。

| 操作 | 实际行为 |
|---|---|
| `init` | 逐个安装或复用独立环境。一个组件失败时继续处理其余组件，保留成功项，整体返回 2 |
| `doctor` | 只核对所选组件的包版本、就绪标记和程序实际版本，不安装、不检查项目文件 |
| `lock` | 向标准输出写出所选组件的安装清单，包含间接依赖和全部 wheel 摘要。只选 JSON 时输出为空 |
| `rules`、`plan` | 只读清单或转换参数，不探测外部检查器 |
| `check --only json` | 只用 Python 标准库，不需要初始化，不启动外部程序 |
| `check --only python` | 有匹配文件才探测 Ruff。一次检查只探测一次版本，每份文件分别交给 Ruff，不启动另外三个程序 |
| `check` | 根据实际文件类型选择程序。可重复指定 `--only`，例如 `--only markdown --only yaml` |

命令启动时读取一份完整依赖锁。总锁本身损坏时返回 2。实际使用某个外部工具时，只核对该组件的包元数据和程序版本。例如 PyYAML 缺失会阻止 YAML 检查，仍可单独运行 Ruff。外部检查器通过子进程运行，不常驻。

### 旧环境和迁移

在 `doctor --format json` 中查看 `tools.<工具名>`。每项的 `layout` 指明实际查找方式，`environment` 为目录，`packages` 和 `lock_sha256` 为该组件要求的包版本与锁摘要。顶层 `environment` 仅在所选工具共用同一路径时给出，其他情况为 `null`。

- `component` 是独立目录。缓存存在却损坏时报告失败，不用旧环境掩盖问题。
- 以前的独立目录名带 Python 版本和完整平台名，例如 `cpython-3.14.6-macosx-11.0-arm64-ruff-<摘要>`。系统、芯片和摘要对得上就接着用，不用重装。损坏时运行 `init` 会另建一份，原目录保留。
- `legacy` 是与当前完整锁匹配的旧共用目录。独立目录不存在时，`doctor` 和 `check` 可只读复用，同样不看 Python 版本。显式执行 `init` 会为所选工具建立独立环境，首次迁移可能需要重新下载。原目录保留。
- `stdlib` 是本地 JSON 检查，不使用外部缓存。

升级组件前，可用支持按组件安装的 CLI 和当前完整锁执行一次 `init`，把常用工具迁移到独立目录。切换完整锁后，新版本不查其他整锁的旧环境。已经迁移的组件按各自摘要复用。

## 检查范围

| `--only` | 文件与规则 | 工具 |
|---|---|---|
| `markdown` | .md、.markdown 空链接目标 MD042 | [rumdl](https://github.com/rvben/rumdl) 0.4.5 |
| `json` | .json 语法、同一对象重复键、NaN 和 Infinity。跳过 .vscode、tsconfig 和 jsconfig 系列 | [标准库 json](ldt_lint/strict_json.py) |
| `yaml` | .yml、.yaml 语法、重复键 | [yamllint](https://github.com/adrienverge/yamllint) 1.38.0 |
| `python` | .py、.pyi 语法和未定义名称 F821 | [Ruff](https://github.com/astral-sh/ruff) 0.17.8 |
| `shell` | 按首行声明识别 sh 和 Bash，也认 .bash。检查 SC2086 和解析错误。未加引号需要核对是否有意拆词 | [ShellCheck](https://github.com/koalaman/shellcheck) 0.11.0，通过 shellcheck-py 0.11.0.1 安装 |

目录扫描排除常见依赖、构建、缓存目录，跳过链接、特殊文件和已知凭据名。无扩展名时按首行解释器识别。Zsh、缺解释器的 .sh 和方言冲突列为跳过。列出的项目配置只作提示，不合并也不修改。源码行内的忽略指令仍按各工具的规则处理。

- `--tools required` 是命令行默认值。所选文件需要的程序缺失时返回 2。
- `--tools auto` 使用已初始化的环境。未安装的程序标为 missing。已存在的环境不完整、版本不符、超时或输出异常仍返回 2。
- `--tools off` 只做标准库检查。无论哪种模式，独立命令没有实际检查任何文件时都返回 2。

退出码 `0` 表示实查范围内没有命中，`1` 表示命中选定的规则，`2` 表示未完成，已发现的问题仍保留。JSON 的 `tools` 记录各程序的版本、匹配数、实查数和原始退出码，`diagnostics` 保留文件、行列和规则，`skipped`、`errors` 和 `ignored_configs` 说明缺口。ShellCheck 可能因未选用的规则返回 1，汇总时按选中规则的结果判断。

在每条诊断中用 `rule_id` 查询公共清单，用 `tool`、`code` 和 `version` 核对原生来源。例如 `shell.parse-error` 对应的实际编号可以是 `SC1073`。原生级别 `severity` 和位置 `line`、`column` 未提供时保留 `null`。

### 核对实际覆盖

用 `--format json` 查看以下字段。Skill 调用结果中的对应字段位于 `lint.common` 下。

| 字段 | 用途 |
|---|---|
| `selection` | 使用方及修订号、全局选择和例外声明。`rules` 按公共编号记录状态和来源。与同参数、不带 `--path` 的预览一致 |
| `overrides` | 实际命中例外的文件及排除的公共编号 |
| `coverage` | 每项的匹配文件数 `matched`、实查数 `checked`、例外数 `excluded`、不可读数 `unreadable` 和归并前诊断数 `diagnostics` |

每条规则的状态区分 `not_selected` 未选用、`disabled` 禁用、`not_applicable` 没有适用输入、`not_checked` 工具未运行、`incomplete` 未查完、`clean` 已查无发现和 `findings` 已查有发现。原生行内忽略不一定返回诊断，无法据此计数。

工具启动成功也可能只查完部分规则。例如 JSON 遇到首个重复键就停止解码，重复键会报告，未能查完的其他项标为 `incomplete`，汇总状态为 `partial`。若语法错误阻止解析而对应语法项未选用，或适用文件不可读，则整体返回 2。

## 其他程序怎样调用

把含 `ldt_lint/` 的受信目录放在 Python 导入路径中。调用者决定哪些文件可以读，传入显示路径和文本。不可读时传 `None`。库不根据显示路径重新打开文件。用 `roots` 指定被查项目的实际根目录，阻止选用该目录里的工具环境。

可选参数 `consumer` 和 `project` 接受清单路径与例外文件路径，`rules` 和 `disable` 接受公共编号列表。显示路径相对于其他目录时，用 `base` 指定该目录，供匹配项目例外。使用方可以传入 `expected_skill` 校验清单所属的 Skill。

```python
from ldt_lint import checks

result = checks.check(
    [("app/settings.json", '{"port": 80, "port": 81}')],
    only=["json"],
    mode="required",
    roots=["."],
)
assert result["diagnostics"][0]["code"] == "duplicate-key"
```

## 环境和版本

- 规则版本在 [`RULESET_VERSION`](ldt_lint/__init__.py)，配置、检查实现和测试以同一 Git 提交为准。[转换程序](ldt_lint/adapters/__init__.py)生成调用参数，[engines.py](ldt_lint/engines.py)执行外部程序并读取诊断。
- [requirements.lock](ldt_lint/requirements.lock) 锁定全部六个包和安装包 SHA-256，另两个是 PyYAML 和 pathspec。初始化只安装通过摘要核对的 wheel。
- 独立环境目录是 `~/.cache/ldt-lint/<系统>-<芯片>-<工具名>-<组件锁摘要前 16 位>`，例如 `darwin-arm64-ruff-ad97f93ff291a4ba`。可以用绝对路径 `LDT_LINT_HOME` 指定受信缓存根目录。检查不用 PATH 中的同名程序。换 Python 版本后继续用原来的环境，当初安装用的 Python 卸载了也可以：Ruff、rumdl 和 ShellCheck 是编译好的程序，yamllint 由当前 Python 载入。Python 只查最低版本，安装和运行 yamllint 都要 3.10 以上。
- [组件依赖表](ldt_lint/environment.py)只列包名。总锁提供版本和 SHA-256。组件锁按包名及摘要排序，统一换行后计算摘要。
- 安装成功后才写入就绪标记。失败目录保留为 `.failed-…`，可以重试。已有环境被手工更改时，换到新的 `LDT_LINT_HOME` 再初始化。不要把环境建在被查项目里。

### 单独升级一个或几个组件

使用者跟随项目提供的锁文件。例如项目升级 Ruff 后，运行 `doctor --tool ruff`，提示未初始化时运行 `init --tool ruff`。不要在缓存环境里执行 `pip install -U`。

## 离线初始化

联网机器和目标机器使用相同平台、架构和 Python 版本。在联网机器先导出所需组件的锁并下载 wheel，连同公共库和原完整锁一起交给目标机器。不要直接搬动已建好的虚拟环境，启动脚本记录了绝对路径。

```sh
# 联网机器，只准备 Python 和 YAML
python3 -I -B lib/lint/lint.py lock --only python --only yaml > /path/to/selected.lock
python3 -I -B -m pip download --only-binary=:all: --require-hashes \
  -r /path/to/selected.lock -d /path/to/wheels

# 目标机器
python3 -I -B lib/lint/lint.py init --only python --only yaml --wheel-dir /path/to/wheels
python3 -I -B lib/lint/lint.py doctor --only python --only yaml
```

需要整套离线环境时，上述 `lock`、`init`、`doctor` 都省略 `--only`。导出的子集只供准备 wheel，不替换仓内总锁。
