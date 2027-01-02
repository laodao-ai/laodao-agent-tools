"""核对当前会话写的逐项判断及其引用：语义检查的，使用记录和评测的。这里不根据关键字或检查计划推定结论。"""
from collections import defaultdict

from checkup.base import semantic
from checkup.report import cite, rich, source, tally

OUTCOMES = {
    "发现问题": ("completed", "finding"),
    "未发现问题": ("completed", "clear"),
    "证据不足": ("incomplete", "insufficient"),
    "不适用": ("not_applicable", "insufficient"),
}
# 检查清单里的 method，和结果里写的。
METHODS = {"记录": "record", "评测": "eval"}


def require(ok, message):
    if not ok:
        raise source.SourceError(message)


def current(report, files, path):
    require(path in files, f"语义审查位置不在本次可读范围内：{path}")
    text = "\n".join(report.files.lines(path)) + "\n"
    require(semantic.fingerprint(text) == files[path], f"{path} 已改变，请重新生成语义审查计划")


def attach(report, data):
    """保存原始计划的摘要。待审状态由报告中的逐项判断接替，静态缺口仍须保留。"""
    require(data["target"]["version"], "合并语义审查时请给 check.py 指定与源稿相同的 --target-version")
    report.semantic_plan = data.pop("semantic_plan")
    report.semantic_files = data.pop("semantic_files")
    # 被引脚本可能已改而入口未变。只核对入口和作者明确引用过的原文。
    cited = {c.path for item in report.items for c in item.cites}
    cited.update(path for good in report.good for path, _, _ in good.places)
    for path in sorted({cite.SKILL_FILE} | cited.intersection(report.semantic_files)):
        current(report, report.semantic_files, path)
    static = data["scope"]["semantic_plan"]
    data["status"] = static["static_status"]
    data["conclusion"] = static["static_conclusion"]


def locations(report, raw, planned):
    """planned 是真时，这一项来自语义计划，文件要和出计划时一样。"""
    places = []
    for ref in source.split_places(raw):
        path, start, end = cite.parse_place(ref)
        if planned:
            current(report, report.semantic_files, path)
        report.files.place(ref)
        location = dict(file=path, start=start, end=end)
        if location not in places:
            places.append(location)
    return places


def referenced_issue(report, key, owner, fields):
    """同一条意见可以解释多种检查；合并前使用的短名也能引用。"""
    name = rich.ref_name(fields.get("意见", ""))
    item = next((i for i in report.items if name in i.names), None)
    require(item, f"{key} 发现问题时须引用已存在的意见短名")
    require(not owner or owner in item.rules, f"{key} 的意见依据应包含 {owner}")
    return item


def decide(report, key, owner, fields, trigger=None):
    """trigger 是语义计划里写的适用条件。使用记录和评测的没有，依据在记录或成绩里，位置和反例可以不写。"""
    verdict = fields.get("结论")
    require(verdict in OUTCOMES, f"{key} 结论应为{'、'.join(OUTCOMES)}之一")
    status, outcome = OUTCOMES[verdict]
    reason = fields["判断"]
    counter = fields.get("反例")
    places = locations(report, fields.get("位置", ""), planned=trigger is not None)
    if trigger and status == "completed":
        require(places and counter and reason != counter, f"{key} 给出结论前须写位置、判断和不同的反例")
        if trigger == "集合":
            require(any(name in reason for name in report.semantic_plan["context"]["peers"]),
                    f"{key} 须在判断中指明对照的候选名称")
    issue = None
    if outcome == "finding":
        item = referenced_issue(report, key, owner, fields)
        require(not trigger or any(c.path == p["file"] and c.start <= p["end"] and p["start"] <= c.end
                                   for c in item.cites for p in places), f"{key} 的位置与所引意见没有交集")
        issue = item.number
    else:
        require("意见" not in fields, f"{key} 没有判定问题，不能关联意见")
    return dict(status=status, conclusion=outcome, verdict=verdict, reason=reason, answered=True,
                counterexample=counter, locations=places, issue=issue)


def why_not_here(report, rule, material):
    """这个编号为什么不能写判断，能写时是空的。rule 是它在检查清单里的一项，没有这个编号时是 None。"""
    if rule is None or rule["method"] not in ("语义", *METHODS):
        return "不是要你判断的检查编号"
    if rule["method"] in METHODS:
        if material.get(rule["id"]) == "completed":
            return ""
        return "没有附它的结果，或结果里没有可看的材料" + (
            f"。evals.py 的结果要是本版的、跑完的、有有效评分；没有有效对照时，「{source.RESULTS}」写「没有」" if rule["method"] == "评测" else "")
    if report.semantic_plan is None:
        return "要用 --evidence 附上生成语义计划的 check.py 结果"
    return "" if report.semantic_plan["checks"][rule["id"]]["status"] == "pending" else "不在本次语义审查范围内"


def reconcile(report, inputs):
    """inputs 是这一版能用的检查结果。返回语义计划的每一项，和写了判断的使用记录、评测检查。有错一次列全。"""
    rules = {rule["id"]: rule for rule in tally.catalog("inspections.json")}
    material = tally.material(inputs)
    plan = report.semantic_plan["checks"] if report.semantic_plan else {}
    problems, rows = [], []
    for key in report.judgments:
        why = why_not_here(report, rules.get(key), material)
        if why:
            problems.append(f"{key} {why}")

    def judge(row, trigger=None):
        key = row["id"]
        try:
            row.update(decide(report, key, row["report_rule"], report.judgments[key], trigger))
        except (source.SourceError, cite.CiteError) as error:
            text = str(error)
            problems.append(text if text.startswith(key) else f"{key}：{text}")

    for key, spec in plan.items():
        row = dict(id=key, method="semantic", report_rule=spec["report_rule"], signals=spec["signals"],
                   locations=[], issue=None, counterexample=None, reason=spec["reason"], conclusion="insufficient",
                   answered=False)
        if key in report.judgments:
            judge(row, spec["trigger"])
        elif spec["status"] == "pending":
            row.update(status="incomplete", verdict="未审")
        else:
            row.update(status=spec["status"], verdict="未选用" if spec["status"] == "not_selected" else "不适用")
        rows.append(row)
    for key in report.judgments:
        if material.get(key) == "completed":
            row = dict(id=key, method=METHODS[rules[key]["method"]], report_rule=rules[key]["report_rule"])
            judge(row)
            rows.append(row)
    unanswered = tally.unanswered(report, inputs)
    problems += [f"{rule['id']}（{rule['title']}）：附了材料，没写判断" for rule in unanswered]
    hint = [f"没写判断的，在「{source.JUDGMENTS}」里各补一项。拿不准就写「证据不足」，写明缺什么。"] if unanswered else []
    require(not problems, "\n".join(["逐项判断有 %d 处不对：" % len(problems)] + ["- " + text for text in problems] + hint))

    settle_rules(report, rows)
    if plan and report.head.get("试用建议") == "可直接使用":
        semantic_rows = [row for row in rows if row["method"] == "semantic"]
        require(any(r["status"] == "completed" for r in semantic_rows), "没有已审的语义项目，不能判可直接使用")
        require(not any(r["status"] == "incomplete" for r in semantic_rows), "仍有语义问题未核实，不能判可直接使用")
    return rows


def settle_rules(report, rows):
    """判断怎样影响报告规则。使用记录和评测的，只有检查和规则同名时才算：
    例如记录里看不出有没有往 Skill 目录写，不妨碍读脚本得出的结论。"""
    by_rule = defaultdict(list)
    for row in rows:
        if row["report_rule"] and (row["method"] == "semantic" or row["id"] == row["report_rule"]):
            by_rule[row["report_rule"]].append(row)
    # 一条报告规则可能有几个核对条件。只完成其中一项，不能给另一个尚未核实的条件加分。
    for rule, group in by_rule.items():
        applicable = [row for row in group if row["status"] != "not_applicable"]
        # 一道能比的题都没有时，评测的判断只说明原因，不能让规则少算一条。
        only_reasons = source.RESULTS not in report.materials and all(row["method"] == "eval" for row in group)
        if not applicable and not only_reasons:
            reasons = dict.fromkeys(row["reason"].rstrip("。") + "。" for row in group)
            report.not_applicable.setdefault(rule, "".join(reasons))
        if rule in report.not_applicable and not report.items_of_rule(rule):
            continue
        if any(row["status"] != "completed" for row in applicable):
            report.unreviewed_rules.add(rule)
            name = report.catalog.rules[rule]["point"]
            report.unchecked.setdefault(name, "有关的检查未选用、未审或证据不足，详见逐项判断。")
        if (report.items_of_rule(rule) and applicable
                and all(row["conclusion"] == "clear" for row in applicable)):
            raise source.SourceError(f"逐项判断与 {rule} 意见冲突，请核对依据")


def summary(rows):
    selected = [r for r in rows if r.get("method") == "semantic"]
    if not selected:
        return []
    completed = sum(r["status"] == "completed" for r in selected)
    unresolved = sum(r["status"] == "incomplete" for r in selected)
    lines = [f"语义审查　已审 {completed} 项，未审或证据不足 {unresolved} 项，其余未选用或不适用。"]
    pending = [row["id"] for row in selected if row["verdict"] == "未审"]
    if pending:
        lines.append("待核对　" + "、".join(pending))
    return lines


def details(rows):
    """逐项判断。条数多，放在报告后面，不和结论混在一起，也不打在终端上。"""
    lines = []
    for row in rows:
        if not row.get("answered"):
            continue
        text = f"{row['id']}（{row['verdict']}）"
        if row["issue"]:
            text += " 见意见 " + row["issue"]
        if row["locations"]:
            text += "　" + "、".join(f"{p['file']}:{p['start']}" +
                                     (f"-{p['end']}" if p["end"] != p["start"] else "") for p in row["locations"])
        text += "　" + row["reason"]
        if row["counterexample"]:
            text += "　反例　" + row["counterexample"]
        lines.append(text)
    return lines
