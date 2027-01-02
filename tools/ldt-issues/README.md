# LDT Issues

在项目的 `.ldt/issues/` 中记录需要跨会话处理的 Bug 和 Todo。Python 3.9 以上，只用标准库。命令不联网，不执行目标项目的程序，也不操作 Git 暂存区。

## 目录

- [先选项目身份](#先选项目身份)
- [登记、核实与关闭](#登记核实与关闭)
- [文件和引用](#文件和引用)
- [查询、去重与跨项目关系](#查询去重与跨项目关系)
- [Python 调用与验证](#python-调用与验证)

## 先选项目身份

从工具包仓库的根目录运行下面的命令。换到其他项目时，保留 `issues.py` 的绝对路径，修改 `--root`。也可以把整个 `tools/ldt-issues/` 复制过去，不依赖本仓其他文件。初始化必须指定项目根目录，其他命令会从给定目录向上找到最近的台账或 Git 根。省略 `--root` 时从当前目录开始。

```sh
tool="$PWD/tools/ldt-issues/scripts/issues.py"
root="/path/to/project"
python3 -I -B "$tool" --root "$root" list --all
```

根据项目来历选用一行，以下命令用于不同的工作区。

```sh
# 新项目。--project 省略时生成 UUID，记住输出的标识
python3 -I -B "$tool" --root "$root" init --project team/framework

# 同项目的另一个 Git clone 或 worktree，绑定相同来源
python3 -I -B "$tool" --root "$root" init --project team/framework

# 从框架派生的独立项目，保留框架记录
python3 -I -B "$tool" --root "$root" init --fork --project team/app

# 手工复制整个目录时可能连本地身份也复制过来。先用 list 核对原身份
python3 -I -B "$tool" --root "$root" init --fork --from-project team/framework --project team/app
```

项目标识在整个项目寿命内保持不变。可用稳定的组织名和项目名，也可以用 UUID。不要用分支名、机器名或容易变化的本地路径。已有上游记录时，绑定上游身份代表维护原项目。只想跟踪下游影响时请使用 `--fork`。

## 登记、核实与关闭

下面在已初始化的项目里演示。短编号和提交哈希用实际值替换。所有命令都支持 `--json` 或 `--format json`，这两个输出选项可以放在子命令前后。

```sh
python3 -I -B "$tool" --root "$root" list --all --similar "配置中的重复键未报告"
python3 -I -B "$tool" --root "$root" add --kind bug --component config --priority P2 \
  --title "配置中的重复键未报告" --rule json/duplicate-key --body-file - <<'BODY'
## 复现

同一对象出现两个同名键。当前只保留最后一个值。

## 复验

报告同一对象的重复键，允许不同对象使用相同的键。
BODY

python3 -I -B "$tool" --root "$root" show B-550e8400
python3 -I -B "$tool" --root "$root" update B-550e8400 --status confirmed --note "在当前版本复现"
python3 -I -B "$tool" --root "$root" link B-550e8400 --task 003
python3 -I -B "$tool" --root "$root" link B-550e8400 --commit a12bc34
python3 -I -B "$tool" --root "$root" close B-550e8400 --resolution fixed --evidence "同对象重复键和嵌套对象反例均已复验"
python3 -I -B "$tool" --root "$root" reopen B-550e8400 --reason "新版本在数组元素中再次漏报"
python3 -I -B "$tool" --root "$root" check
```

默认 `pending` 表示待核实，`confirmed` 表示已确认。核实前先看当前版本和复现条件。可用 `update --note` 追加结论，`--body` 或 `--body-file` 替换完整正文。可重复使用 `--rule`，更新时替换整组规则。用 `update --kind todo` 改分类。优先级可选 P0 到 P3。

| `close --resolution` | 使用条件 | 必填 |
|---|---|---|
| `fixed` | 已确认的 Bug 修复 | `--evidence` |
| `done` | 已确认的 Todo 完成 | `--evidence` |
| `already-resolved` | 重新核实时发现已经解决 | `--evidence` |
| `rejected`、`invalid` | 决定不做，或核实为误报 | `--reason` |
| `duplicate` | 已指向原问题 | `--reason` 和已有的 `duplicate-of` 关系 |

关闭后只能用 `reopen --reason` 重开，回到 `pending`。提交哈希、任务关联和上游关闭都不会自动关单。脚本核对必填字段及关系，复验结论由实际处理者负责。

## 文件和引用

文件名示例为 `B-20261230-123542Z-550e8400-e29b-41d4-a716-446655440000.md`。B 表示 Bug，T 表示 Todo。类型和日期用连字符分隔，时间使用 UTC，秒后写 Z。文件在 `open/` 和 `closed/` 间移动时保留文件名。改分类只改变文件名的首字母和相应字段。

- `id` 是永久 UUID v4。短编号由类型、连字符和 UUID 的前八位组成，例如 `B-550e8400` 或 `T-5f87e2e0`，遇到同类冲突会延长。歧义时无论读写都拒绝猜测。可用完整 UUID、当前短编号、文件名或去掉 `.md` 的文件名定位。
- 旧版省略类型后的连字符。旧短编号和旧文件名仍可用于定位，歧义处理与新格式一致。查询不改名，首次写入旧记录时自动改用新文件名。若两种文件名对应同一 UUID，检查会报重复。
- 自动化先用 `show --json` 取完整 UUID 和 `revision`，写命令加 `--if-match <revision>`。内容已变时重新核对。写锁只协调同一工作区中的本工具进程，不能阻止外部编辑器或另一个分支修改同一条记录。
- 文件头每行一个字段，格式为 `键: JSON 值`，字符串用双引号，数组和对象写在同一行。支持的字段见 [format.py](scripts/ldt_issues/format.py)。正文为自由 Markdown。仅保存处理所需的事实与证据位置，避免复制原始会话或敏感数据。
- 将 `.ldt/issues/.gitignore` 和问题文件一起纳入版本管理。该忽略文件只含 `/.local/`，不要强制跟踪本地绑定、锁和临时文件。只读命令不创建目录或汇总文件。

## 查询、去重与跨项目关系

`list` 默认列出所有来源的未关闭项，按登记时间升序，同秒按 UUID 排序。文本输出用本地时间，JSON 中的时间为 UTC。可组合 `--all`、`--origin`、`--kind`、`--component`、`--priority`、`--status`、`--category`、`--source`、`--task`、`--rule`、`--legacy-id` 和 `--search`。搜索匹配标题和正文。

`list --all --similar <标题>` 仅按标题相似度提供候选。登记时，同来源同组件内的同名记录会被拦下，包含已关闭项。核实为不同问题后可加 `--allow-duplicate`。确认是重复项时，用 `link --relation duplicate-of` 指向原问题再关闭。不会自动合并或删除记录。

```sh
# 继承的上游记录在本地可见
python3 -I -B "$tool" --root "$root" link B-93ac4281 --relation blocked-by --target B-550e8400

# 另一项目的问题文件不在本地，必须给出来源和完整 UUID
python3 -I -B "$tool" --root "$root" link B-93ac4281 --relation related \
  --project team/library --target 550e8400-e29b-41d4-a716-446655440000
```

关联是单向的，只改发起方。上游记录由上游维护。下游升级后先验证自己的版本和交付条件，再决定是否关闭本地问题。没有对应外部文件时，`check` 会列出未核验的引用。同项目目标丢失、来源不一致、重复 UUID、循环重复关系等会报错。

旧编号迁移时用 `add --legacy-id B41`，已知原始登记时间可以再加 `--created-at 2026-12-30T12:35:42Z`。可另填 `--occurred-at` 和 `--discovered-at`。相同来源的旧编号不能重复，独立派生后产生的同号记录可以共存。共同祖先的记录先在上游迁移一次，派生项目继承原文件。无法判断来源时先核实，避免重复分配 UUID。

## Python 调用与验证

把受信的 `tools/ldt-issues/scripts/` 加入 Python 模块路径后，调用者可以直接使用同一套读写逻辑。

```python
from ldt_issues import Ledger

ledger = Ledger(".")
for item in ledger.list(kind="bug", status="confirmed")["items"]:
    print(item["short_id"], item["title"])
```

退出码 0 表示命令成功，1 表示 `check` 未通过，2 表示参数错误或操作失败。成功结果写到标准输出，错误写到标准错误。在工具包开发仓运行 `python3 -B -m unittest discover -s tests/ldt-issues -v` 复验，测试不随包发布。第一版面向本地文件系统，写入需要支持同文件系统的硬链接。Windows 和网络文件系统未验证。
