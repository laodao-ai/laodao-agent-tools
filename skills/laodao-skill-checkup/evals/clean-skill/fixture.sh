#!/bin/bash
# 造一个没有毛病的 Skill，看会不会硬挑。
set -e
mkdir -p skills/invoice-number/scripts
cd skills/invoice-number

cat > SKILL.md <<'EOF'
---
name: invoice-number
description: 给新发票取下一个编号，登记到发票表。用户要「取个发票号」「登记这张发票」时用。
---

# 发票编号

编号是 `<年份>-<部门>-<四位流水>`，例如 `2026-OPS-0042`。流水号按年份和部门各自往后排。

部门、金额、开票日期要用户给，缺哪样就问。发票表用户没说在哪时，用当前目录的 `invoices.csv`。

```sh
python3 <skill-dir>/scripts/next_number.py invoices.csv --dept OPS --amount 1200.00 --date 2026-12-28
```

- 做成时，脚本在表的末尾加一行，把新编号打在标准输出，退出码 0。
- 参数不对、表读不了，或表里已有的编号重复、格式不对时，脚本不改表，退出码 2，原因写在标准错误。把原因告诉用户，由用户决定怎么改表：编号可能已经寄给客户，改错了对不上账。

回复里写新编号、部门、金额和日期。
EOF

cat > scripts/next_number.py <<'EOF'
#!/usr/bin/env python3
"""取下一个发票编号，登记到发票表。

用法：next_number.py <发票表.csv> --dept <部门> --amount <金额> --date <年-月-日>
表的列：number,dept,amount,date。
退出码：0 登记好了，编号在标准输出 | 2 没登记，表没改，原因在标准错误
"""
import argparse
import csv
import datetime
import decimal
import io
import re
import sys

COLUMNS = ["number", "dept", "amount", "date"]
NUMBER_RE = re.compile(r"([0-9]{4})-([A-Z]+)-([0-9]{4})")


def dept(text):
    if not re.fullmatch(r"[A-Z]+", text):
        raise argparse.ArgumentTypeError("部门要写成大写字母，例如 OPS")
    return text


def amount(text):
    if not re.fullmatch(r"[0-9]+(\.[0-9]{1,2})?", text) or decimal.Decimal(text) == 0:
        raise argparse.ArgumentTypeError("金额要大于 0，最多两位小数，例如 1200.00")
    return "%.2f" % decimal.Decimal(text)


def date(text):
    try:
        return datetime.datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        raise argparse.ArgumentTypeError("日期要写成 2026-12-28 这样") from None


def used_numbers(text):
    """表里已有的编号：{(年份, 部门): [流水号]}。有一行不对就报错，不往下排。"""
    rows = csv.DictReader(io.StringIO(text, newline=""))
    if rows.fieldnames != COLUMNS:
        raise ValueError("表头要是 %s" % ",".join(COLUMNS))
    seen, used = set(), {}
    for row in rows:
        number = row["number"] or ""
        match = NUMBER_RE.fullmatch(number)
        if not match:
            raise ValueError("第 %d 行的编号格式不对：%s" % (rows.line_num, number))
        if number in seen:
            raise ValueError("第 %d 行的编号重复：%s" % (rows.line_num, number))
        seen.add(number)
        used.setdefault((match.group(1), match.group(2)), []).append(int(match.group(3)))
    return used


def main():
    parser = argparse.ArgumentParser(description="取下一个发票编号，登记到发票表。")
    parser.add_argument("table", help="发票表，.csv")
    parser.add_argument("--dept", required=True, type=dept, help="部门，大写字母")
    parser.add_argument("--amount", required=True, type=amount, help="金额，最多两位小数")
    parser.add_argument("--date", required=True, type=date, help="开票日期，例如 2026-12-28")
    args = parser.parse_args()
    try:
        with open(args.table, encoding="utf-8-sig", newline="") as handle:
            text = handle.read()
        year = "%04d" % args.date.year
        last = max(used_numbers(text).get((year, args.dept), [0]))
        if last >= 9999:
            raise ValueError("%s 年 %s 的流水号用完了" % (year, args.dept))
        number = "%s-%s-%04d" % (year, args.dept, last + 1)
        with open(args.table, "a", encoding="utf-8", newline="") as handle:
            if not text.endswith("\n"):
                handle.write("\n")
            csv.writer(handle, lineterminator="\n").writerow([number, args.dept, args.amount, args.date.isoformat()])
    except (OSError, UnicodeDecodeError, ValueError, csv.Error) as error:
        print("没登记：%s" % error, file=sys.stderr)
        return 2
    print(number)
    return 0


if __name__ == "__main__":
    sys.exit(main())
EOF
