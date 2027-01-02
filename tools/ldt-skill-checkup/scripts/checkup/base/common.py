"""几个脚本共用的部分：规则数据、问题和检查范围的格式、退出码。"""
import json
import os
import sys
import traceback

from checkup.base import assessment

EXIT_OK = 0
EXIT_MUST_FIX = 1
EXIT_INCOMPLETE = 2

MUST_FIX = "严重"
SUGGEST = "一般"
TO_VERIFY = "待验证"
DISPOSITIONS = (MUST_FIX, SUGGEST, TO_VERIFY)

BY_SCRIPT = "脚本查"
BY_MODEL = "模型判断"
CHECKED_BY = (BY_SCRIPT, BY_MODEL)

FILE_FACT = "文件事实"
INFERRED = "推断"

SCRIPT_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RULES_PATH = os.path.join(os.path.dirname(SCRIPT_DIR), "references", "rules.json")

STATUS_TEXT = {
    EXIT_OK: "查完，没有严重问题",
    EXIT_MUST_FIX: "查完，有严重问题",
    EXIT_INCOMPLETE: "没查完，不能算通过",
}


def run(main):
    """没料到的错误也要返回 2。Python 缺省返回 1，和「有严重问题」分不开。"""
    try:
        return main()
    except Exception as exc:
        where = traceback.extract_tb(exc.__traceback__)[-1]
        print("没查完：出了没料到的错误，%s：%s（%s 第 %d 行）" % (
            type(exc).__name__, " ".join(str(exc).split()), os.path.basename(where.filename), where.lineno), file=sys.stderr)
        return EXIT_INCOMPLETE


def _load(name):
    with open(RULES_PATH, encoding="utf-8") as handle:
        return json.load(handle)[name]


def load_rules():
    """{规则编号: 规则}。"""
    return {rule["id"]: rule for rule in _load("rules")}


def load_blocks():
    """报告里的六块，每块有哪几项见 rules.json 开头的 about。"""
    return _load("blocks")


class Report:
    """收集一次检查的问题和检查范围，最后算出退出码。"""

    def __init__(self, tool):
        self.tool = tool
        self.rules = load_rules()
        self.findings = []
        self.completed = []
        self.unverified = []
        self.not_checked = []
        self._id_counts = {}

    def add_finding(self, rule_id, subject, message, file=None, line=None,
                    impact=None, evidence=FILE_FACT, disposition=None, **extra):
        """subject 是问题的对象，例如字段名、链接目标。标识由规则、文件和对象组成，不含行号。"""
        rule = self.rules[rule_id]
        disposition = disposition or rule["disposition"]
        if evidence == INFERRED and disposition == MUST_FIX:
            raise ValueError("推断得出的问题不能标严重：%s" % rule_id)
        base = "%s|%s|%s" % (rule_id, file or "", subject)
        count = self._id_counts.get(base, 0) + 1
        self._id_counts[base] = count
        finding = {
            "id": base if count == 1 else "%s|%d" % (base, count),
            "rule": rule_id,
            "rule_title": rule["title"],
            "block": rule["block"],
            "point": rule["point"],
            "disposition": disposition,
            "evidence": evidence,
            "message": message,
            "impact": impact or rule["impact"],
            "file": file,
            "line": line,
            "basis": rule["basis"],
            "sources": rule["sources"],
        }
        finding.update(extra)
        self.findings.append(finding)

    def add_completed(self, check, detail, **extra):
        self.completed.append(dict({"check": check, "detail": detail}, **extra))

    def add_unverified(self, check, reason, file=None, line=None, blocks_pass=False):
        """blocks_pass 为真：这一项没查完，整次检查不能算通过。为假：只是单处判不出来。"""
        self.unverified.append({"check": check, "file": file, "line": line,
                                "reason": reason, "blocks_pass": blocks_pass})

    def add_not_checked(self, item, reason):
        self.not_checked.append({"item": item, "reason": reason})

    def exit_code(self):
        if any(item["blocks_pass"] for item in self.unverified):
            return EXIT_INCOMPLETE
        if any(item["disposition"] == MUST_FIX for item in self.findings):
            return EXIT_MUST_FIX
        return EXIT_OK

    def sorted_findings(self):
        order = {name: index for index, name in enumerate(DISPOSITIONS)}
        return sorted(self.findings, key=lambda f: (
            order[f["disposition"]], not f.get("goes_into_output", False),
            f["rule"], f["file"] or "", f["line"] or 0))

    def as_dict(self, **sections):
        code = self.exit_code()
        findings = self.sorted_findings()
        result = {
            "tool": self.tool,
            "format_version": 2,
            "exit_code": code,
            "status": STATUS_TEXT[code],
            "counts": {name: sum(f["disposition"] == name for f in findings) for name in DISPOSITIONS},
        }
        result.update(sections)
        result["findings"] = findings
        result["scope"] = {"completed": self.completed, "unverified": self.unverified,
                           "not_checked": self.not_checked}
        return result


def place(file, line, column=None):
    if not file:
        return ""
    if line and column:
        return "%s:%d:%d" % (file, line, column)
    return "%s:%d" % (file, line) if line else file


def findings_text(result):
    lines = []
    for name in DISPOSITIONS:
        chosen = [f for f in result["findings"] if f["disposition"] == name]
        lines += ["", "%s（%d）" % (name, len(chosen))]
        if not chosen:
            lines.append("- 查过，没有")
        for f in chosen:
            label = "[%s] " % f["lint_id"] if f.get("lint_id", f["rule"]) != f["rule"] else ""
            where = place(f["file"], f["line"], f.get("column"))
            lines.append("- %s  %s%s" % (where or "整个目录", label, f["message"]))
            lines.append("  影响：%s" % f["impact"])
            lines.append("  属于：%s / %s；规则：%s（%s）；证据：%s；依据：%s" % (
                f["block"], f["point"], f["rule_title"], f["rule"], f["evidence"], f["basis"]))
    return lines


def scope_text(result):
    scope = result["scope"]
    lines = ["", "查完的"]
    lines += ["- %s：%s" % (item["check"], item["detail"]) for item in scope["completed"]] or ["- 没有"]
    lines += ["", "未核验"]
    for item in scope["unverified"]:
        mark = "（因此不能算通过）" if item["blocks_pass"] else ""
        where = place(item["file"], item["line"])
        lines.append("- %s%s：%s%s" % (item["check"], " " + where if where else "", item["reason"], mark))
    if not scope["unverified"]:
        lines.append("- 没有")
    lines += ["", "没查的"]
    lines += ["- %s：%s" % (item["item"], item["reason"]) for item in scope["not_checked"]]
    return lines


def print_text(lines):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    print("\n".join(lines))


def print_result(result, output_format, text_lines):
    if output_format == "json":
        if result.get("tool") in assessment.TOOLS:
            result["assessment"] = assessment.from_tool(result)
        print_text([json.dumps(result, ensure_ascii=False, indent=2)])
    else:
        print_text(text_lines)
