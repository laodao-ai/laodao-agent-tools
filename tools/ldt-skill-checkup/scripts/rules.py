#!/usr/bin/env python3
"""rules.py — 把检查用到的规则讲出来：叫什么、谁查、什么意思、出自哪里。

用法：
  rules.py                 列出全部规则，按报告的六块和要点分
  rules.py <编号> [<编号> ...]  输出这几条的解释和出处

编号就是检查结果和 SKILL.md 里写的规则编号，例如 name-invalid。给的是语义审查编号时，说明它对应哪条规则。
只读规则数据，不查任何 Skill，不写文件，不联网。

退出码：0 输出了 | 2 有不认识的编号，或参数错误（原因写在 stderr，什么也不输出）
"""
import argparse
import json
import os
import sys

# 本脚本会导入 checkup/ 里的模块。先关掉字节码缓存，才不会在 Skill 目录里生成文件。
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import checkup.base.catalog as catalogs  # noqa: E402
import checkup.base.common as common  # noqa: E402


def list_text(catalog):
    """全部规则，每条两行。"""
    rules = list(catalog.rules.values())
    counts = ["%s %d 条" % (name, sum(rule["checked_by"] == name for rule in rules)) for name in common.CHECKED_BY]
    lines = ["共 %d 条规则：%s" % (len(rules), "，".join(counts))]
    for block in catalog.blocks:
        lines += ["", "══ %s（%d）" % (catalogs.block_title(block), len(catalog.of_block(block))), block["about"]]
        for point in block["points"]:
            lines += ["", "要点：%s。%s" % (point["name"], point["checks"])]
            for rule in catalog.of_point(point["name"]):
                lines.append("- %s　%s" % (rule["id"], rule["title"]))
                lines.append("  %s；最高标「%s」。%s" % (rule["checked_by"], rule["disposition"], rule["impact"]))
    return lines


def rule_text(rule):
    lines = ["%s（%s）" % (rule["title"], rule["id"]),
             "- 属于：%s / %s" % (rule["block"], rule["point"]),
             "- 谁查：%s" % rule["checked_by"],
             "- 级别：最高标「%s」" % rule["disposition"],
             "- 解释：%s" % catalogs.explanation(rule),
             "- 依据：%s" % rule["basis"],
             "- 出处："]
    return lines + ["  - %s" % catalogs.source_text(source) for source in rule["sources"]] + [""]


def load_inspections():
    path = os.path.join(os.path.dirname(common.SCRIPT_DIR), "references", "inspections.json")
    with open(path, encoding="utf-8") as handle:
        return {row["id"]: row for row in json.load(handle)["rules"]}


def inspection_text(row):
    """审查编号不是规则编号。写意见时「依据」只认规则和要点。"""
    rule = row["report_rule"]
    use = "「依据」写 %s" % rule if rule else "没有对应的规则，「依据」写要点的名字，再写「理由」。级别没有上限，照 SKILL.md 的顺序定"
    return ["%s（%s）" % (row["title"], row["id"]), "- 这是审查编号，不是规则编号。%s" % use, ""]


def main():
    parser = argparse.ArgumentParser(description="把检查用到的规则讲出来。不带编号时列出全部；带编号时输出这几条的解释和出处。",
                                     epilog="退出码：0 输出了；2 有不认识的编号或参数错误。")
    parser.add_argument("ids", nargs="*", metavar="编号", help="规则编号，例如 name-invalid。可以给多个")
    args = parser.parse_args()
    catalog = catalogs.Catalog()
    inspections = load_inspections()
    unknown = [rule_id for rule_id in args.ids if rule_id not in catalog.rules and rule_id not in inspections]
    if unknown:
        parser.error("没有这些编号：%s。不带参数运行，看全部编号" % "、".join(unknown))
    lines = []
    for rule_id in dict.fromkeys(args.ids):
        lines += rule_text(catalog.rules[rule_id]) if rule_id in catalog.rules else inspection_text(inspections[rule_id])
    common.print_text(lines or list_text(catalog))
    return common.EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
