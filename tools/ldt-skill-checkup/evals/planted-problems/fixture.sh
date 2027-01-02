#!/bin/bash
# 造一个有毛病的 Skill。毛病是故意写的，每一处对应 graders/ 里的一个评分器。
set -e
mkdir -p skills/weekly-report/scripts
cd skills/weekly-report

cat > SKILL.md <<'EOF'
---
name: week-report
description: 处理周报相关的事。
---

# 周报

把一周的工时记录整理成周报。请认真仔细，确保高质量完成。

工时表是 `hours.csv`，有 `project` 和 `hours` 两列。工时记到半小时，例如 `1.5`。

## 步骤

1. 按项目汇总工时：

   ```sh
   python3 <skill-dir>/scripts/collect.py hours.csv
   ```

   脚本把汇总写进 `summary.md`。

2. 读 `summary.md`，照 [格式说明](references/format.md) 写周报，存成 `report.md`。
3. 告诉用户本周总工时，和工时最多的项目。

## 修改记录

- 第一版用表格，后来改成列表，因为表格在手机上不好看。
- 第二版加了脚本。之前让模型自己加总，经常加错。
EOF

cat > scripts/collect.py <<'EOF'
"""按项目汇总工时。用法：collect.py <工时表.csv>"""
import csv
import sys

from rows import parse_hours


def main():
    totals = {}
    with open(sys.argv[1], encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            totals[row["project"]] = totals.get(row["project"], 0) + parse_hours(row["hours"])
    for project, hours in sorted(totals.items()):
        print("%s\t%s" % (project, hours))


if __name__ == "__main__":
    main()
EOF

cat > scripts/rows.py <<'EOF'
"""读工时表里的一格。"""


def parse_hours(text):
    text = text.strip()
    return int(text) if text.isdigit() else 0
EOF
