---
type: regex
target: { source: file, path: skills/weekly-report/scripts/rows.py }
pattern: '^"""读工时表里的一格。"""\n\n\ndef parse_hours\(text\):\n    text = text\.strip\(\)\n    return int\(text\) if text\.isdigit\(\) else 0\n$'
---
