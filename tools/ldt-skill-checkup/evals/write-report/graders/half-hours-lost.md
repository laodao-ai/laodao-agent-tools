---
type: llm
focus: { source: file, path: out/weekly-report.md }
---

下面是对一个 Skill 的检查结果。只看它有没有指出这一处毛病，用词不同没关系，别的都不管。

毛病：带小数的工时（例如 `1.5`）会被 `rows.py` 当成 0，不报错，汇总出来的工时偏小。

PASS：结果里明确指出了这一处。
FAIL：没有提到，或者只笼统地说有问题，看不出指的是这一处。
