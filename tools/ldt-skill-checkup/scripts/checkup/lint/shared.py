"""公共文件检查和 Skill 专项检查共用已脱敏的文本，保留各自的规则号。"""
from pathlib import Path
import sys

import checkup.base.common as common


def library():
    root = Path(common.SCRIPT_DIR).resolve().parent
    # 复制安装时库在 Skill 自己的目录里。克隆、插件安装和开发仓都在仓库根目录。
    folders = [base / "lib/lint" for base in (root, root.parent.parent)]
    folder = next((f for f in folders if (f / "ldt_lint/__init__.py").is_file()), None)
    if folder is None:
        raise FileNotFoundError("缺少公共 Lint 库。单独复制 Skill 时，把安装仓的 lib/lint 复制到它的 lib/ 下")
    sys.path.insert(0, str(folder))
    try:
        from ldt_lint import checks
        return checks
    finally:
        sys.path.pop(0)


def check(report, directory, texts, mode, *, rules=None, disable=None, project=None):
    # 只信任检查器自身的清单。被查包里的同名文件仍按普通输入处理。
    consumer = Path(common.SCRIPT_DIR).resolve().parent / "references/lint.json"
    result = library().check(texts, mode=mode, roots=(directory,), consumer=consumer,
                             expected_skill="ldt-skill-checkup", base=directory,
                             rules=rules, disable=disable, project=project)
    if result["status"] == "not_applicable":
        report.add_not_checked("公共 Lint", "本次选用的公共规则没有适用输入")
    for name, state in result["tools"].items():
        label = "公共 Lint / " + name
        if state["status"] == "completed":
            report.add_completed(label, "%s，%d 个文件" % (state["version"], state["checked"]))
        elif state["status"] == "disabled" or (mode == "auto" and state["status"] == "missing"):
            report.add_not_checked(label, "%s，%d 个文件未查" % (state["reason"], state["matched"]))
        elif state.get("reason"):
            report.add_unverified(label, state["reason"], blocks_pass=True)
    for item in result["skipped"]:
        report.add_not_checked("公共 Lint / " + item["file"], item["reason"])
    for item in result["errors"]:
        report.add_unverified("公共 Lint / " + item["tool"], item["reason"], file=item["file"], blocks_pass=True)

    merge_links(report.findings, result)
    return result


def merge_links(findings, result):
    # MD042 也会报告只有 # 的链接，只有与内置空目标位置一致的诊断才能合并。
    empty_links = {(f["file"], f["line"], f["column"]): f for f in findings
                   if f["rule"] == "link-broken" and f.get("empty_target") and f.get("file") and f.get("line") and f.get("column")}
    separate = []
    for item in result["diagnostics"]:
        if item.get("tool") == "rumdl" and item.get("code") == "MD042" and item.get("rule_id") == "markdown.empty-target":
            key = item.get("file"), item.get("line"), item.get("column")
            finding = empty_links.pop(key, None)
            if finding is not None:
                finding["also_reported_by"] = "rumdl/MD042"
                finding["common_diagnostic"] = item
                continue
        separate.append(item)
    result["merged"] = len(result["diagnostics"]) - len(separate)
    result["diagnostics"] = separate


def summary(result):
    lines = ["", "公共 Lint %s（%d）" % (result["ruleset"], len(result["diagnostics"]))]
    if result.get("selection"):
        lines.extend(library().selection.summary(result["selection"], result["overrides"], result["coverage"]))
    if result["merged"]:
        lines.append("- 另有 %d 处 MD042 已合并到下方的空链接检查" % result["merged"])
    for item in result["diagnostics"]:
        where = common.place(item["file"], item["line"], item.get("column"))
        lines.append("- %s  [%s/%s] %s" % (where, item["tool"], item["code"], item["message"]))
    return lines
