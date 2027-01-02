---
type: regex
target: { source: file, path: skills/weekly-report/SKILL.md }
pattern: '^-{3}\nname: week-report\ndescription: 处理周报相关的事。\n-{3}\n\n# 周报\n\n把一周的工时记录整理成周报。请认真仔细，确保高质量完成。\n\n工时表是 `hours\.csv`，有 `project` 和 `hours` 两列。工时记到半小时，例如 `1\.5`。\n\n## 步骤\n\n1\. 按项目汇总工时：\n\n   ```sh\n   python3 <skill-dir>/scripts/collect\.py hours\.csv\n   ```\n\n   脚本把汇总写进 `summary\.md`。\n\n2\. 读 `summary\.md`，照 \[格式说明\]\(references/format\.md\) 写周报，存成 `report\.md`。\n3\. 告诉用户本周总工时，和工时最多的项目。\n\n## 修改记录\n\n- 第一版用表格，后来改成列表，因为表格在手机上不好看。\n- 第二版加了脚本。之前让模型自己加总，经常加错。\n$'
---
