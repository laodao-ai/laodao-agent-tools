---
name: ldt-issues
description: 在项目的 .ldt/issues 中登记、核实、查询、关联、关闭或重开 Bug 和 Todo。需要跟踪跨任务遗留问题或框架与派生项目的关联时使用。用户点名 GitHub Issues 等外部服务时沿用指定服务。
license: Apache-2.0
---

# LDT Issues

从本文件的真实目录定位 `scripts/issues.py`，用绝对路径调用。命令不依赖当前工作目录中的脚本。需要参数、迁移或派生仓约定时读同目录的 [README.md](README.md)。

```sh
python3 -I -B "<issues.py>" --root "<项目目录>" --json list --all
```

- 新建前按来源、组件、标题和复现条件核对已有问题，包括已关闭项。相似标题只提供候选。用 `add --kind bug` 或 `add --kind todo` 登记，`--title` 写摘要，正文写实际影响、预期和复验办法，避免抄入私有日志。
- 查看用 `show`，向用户展示命令返回的短编号，如 `B-550e8400`、`T-5f87e2e0`。写入前核对当前项目与问题来源，修改时用完整 UUID 和 `--if-match` 带上刚读取的 `revision`。新工作区先确认是普通克隆还是独立派生，再用 `init` 绑定。继承的问题只读，本项目单独登记影响并用 `link` 关联。
- 处理前对照当前版本核实，用 `update` 记录结论。逐项复验后才能以 `fixed` 或 `done` 关闭并附依据。上游关闭不代表下游通过。误报、不做或重复要说明理由。重开时保留原 UUID。
- 用 `check` 核对台账。报告编号、处理结果和未验证项。登记问题不授权改业务代码、提交或发布。
