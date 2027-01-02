"""这次检查了多少项：五种检查方式各有几项，查了、不适用、没查各几项。只数附进来的检查结果。"""
import json
import os

from checkup.base import common
from checkup.report import score

COLUMNS = ("检查方式", "共几项", "查了", "不适用", "没查")
CHECKED, NOT_APPLICABLE, UNCHECKED = COLUMNS[2:]
KEYS = {CHECKED: "checked", NOT_APPLICABLE: "not_applicable", UNCHECKED: "unchecked"}
RELATION = "检查项查出的问题归到规则上，分数只看规则。"
NO_RESULTS = "这次没有附检查结果，不列检查了多少项。"
# 两项脚本检查在 check.py 的结果里各叫什么。
SCRIPT_CHECKS = {"script-writes-bytecode": "字节码缓存", "comments-in-output": "进产物的注释"}
# 读了文件头里哪个字段的值才查得了。没读懂的字段，靠它的检查项没查到。
FIELD_CHECKS = {
    "name": ("name-missing", "name-length", "name-charset", "name-hyphen", "name-dir-mismatch"),
    "description": ("description-missing", "description-length", "description-truncated"),
    "when_to_use": ("description-truncated",), "compatibility": ("compatibility-length",),
    "metadata": ("metadata-type",), "allowed-tools": ("allowed-tools-type",)}
# 取材料的结果，越靠前越说明有东西可看。记录的分析和查漏各附一份时，同一项取靠前的。
MATERIAL = ("completed", "incomplete", "not_applicable", "not_selected")


def catalog(name):
    with open(os.path.join(os.path.dirname(common.SCRIPT_DIR), "references", name), encoding="utf-8") as handle:
        return json.load(handle)["rules"]


def lint_state(files, rule):
    if files is None or rule["targets"] and files["target"] not in rule["targets"]:
        return UNCHECKED
    # 文件头没读出来时，靠它的各项都没有查到，只有查出了问题的那一项算查了。
    unread = "开放规范" not in files["completed"] or "frontmatter-missing" in files["found"]
    if unread and {"skill-frontmatter", "skill-body"} & set(rule["applies_to"]) and rule["id"] not in files["found"]:
        return UNCHECKED
    # 跳过的字段可能写错了 YAML，说不准整个文件头合不合法。
    skipped = files["skipped_fields"]
    if skipped and rule["id"] == "frontmatter-invalid" or any(rule["id"] in FIELD_CHECKS.get(name, ()) for name in skipped):
        return UNCHECKED
    return CHECKED


def script_state(files, key):
    has = files and files["has_scripts" if key == "script-writes-bytecode" else "has_outputs"]
    if has is None or SCRIPT_CHECKS[key] in files["unfinished"]:
        return UNCHECKED
    return CHECKED if has else NOT_APPLICABLE


def all_verified(report, inputs):
    """附进来的每次使用都列在报告里，核验结果都写了通过或失败。"""
    outcomes = [run.fields.get("核验结果") for run in report.runs]
    loaded = sum(data["scope"].get("loaded_segments", 0) for data in inputs)
    return len(outcomes) >= loaded > 0 and set(outcomes) <= {"通过", "失败"}


def material(inputs):
    """{检查编号: 有没有材料可看}，只有使用记录和评测的。completed 只说明材料取到了，结论要由报告写。"""
    found = {}
    for check in (check for data in inputs for check in data["checks"] if check.get("method") in ("record", "eval")):
        found[check["id"]] = min(found.get(check["id"], MATERIAL[-1]), check["status"], key=MATERIAL.index)
    return found


def accounted(report, rule, verified):
    """报告有没有交代这一项。除了写逐项判断，这几种也算：有同名规则的，看规则的状态；
    意见或「脚本报了、不用改的」里写了编号；所属规则有实际出现过的意见；每次使用都核验过产物。"""
    key, owner = rule["id"], rule["report_rule"]
    return (key in report.judgments or key == owner or report.mentions(key)
            or any(item.happened for item in report.items_of_rule(owner))
            or key == "outcome-verified" and verified)


def unanswered(report, inputs):
    """附了材料、报告没有交代的检查项。"""
    found, verified = material(inputs), all_verified(report, inputs)
    return [rule for rule in catalog("inspections.json")
            if found.get(rule["id"]) == "completed" and not accounted(report, rule, verified)]


def reviewed_state(report, key, owner, status):
    """使用记录和评测里没写逐项判断的一项。有材料又没交代的，合并判断时已经报错，走不到这里。"""
    if status != "completed":
        return NOT_APPLICABLE if status == "not_applicable" else UNCHECKED
    state = score.rule_state(report, report.catalog.rules[key]) if key == owner else None
    return {score.UNCHECKED: UNCHECKED, score.NOT_APPLICABLE: NOT_APPLICABLE}.get(state, CHECKED)


def count(report, inputs, judgments):
    """inputs 是这一版能用的检查结果。judgments 是逐项判断，语义计划里没答的也在内。"""
    files, found = report.files_checked, material(inputs)
    judged = {row["id"]: {"completed": CHECKED, "not_applicable": NOT_APPLICABLE}.get(row["status"], UNCHECKED) for row in judgments}
    states = {"Lint": [lint_state(files, rule) for rule in catalog("lint.json")], "脚本": [], "语义": [], "使用记录": [], "评测": []}
    for rule in catalog("inspections.json"):
        key, method = rule["id"], rule["method"]
        if method == "脚本":
            state = script_state(files, key)
        elif method == "语义":
            state = judged.get(key, UNCHECKED)
        else:
            state = judged.get(key) or reviewed_state(report, key, rule["report_rule"], found.get(key))
        states["使用记录" if method == "记录" else method].append(state)
    return dict(rows=[dict(method=name, total=len(each), **{KEYS[state]: each.count(state) for state in KEYS}) for name, each in states.items()])


def table(counted):
    """每种方式一行，末行合计。列的先后和 COLUMNS 一样。"""
    rows = [[row["method"], row["total"]] + [row[key] for key in KEYS.values()] for row in counted["rows"]]
    return rows + [["合计"] + [sum(column) for column in list(zip(*rows))[1:]]]
