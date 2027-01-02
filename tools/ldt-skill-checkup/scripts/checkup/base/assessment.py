"""四个入口共用的评估数据。证据用原始 JSON 内的位置表示，不再复制会话和诊断原文。"""
import hashlib
import json
from pathlib import Path

from checkup.base import secrets

SCHEMA = 1
TOOLS = {"check.py": "文件检查", "runs.py": "使用记录", "evals.py": "评测结果"}
PROGRESS = {"completed": "已完成", "incomplete": "未完成", "not_selected": "未选用", "not_applicable": "不适用"}
OUTCOMES = {"finding": "发现问题", "clear": "未发现问题", "insufficient": "证据不足"}


def assessment(tool, name, version, task, scope, checks, findings, *, sample=None, inputs=None):
    # 一次检查可以同时有已确认的问题和未读到的材料。
    states = {item["status"] for item in checks}
    status = next((s for s in ("incomplete", "completed", "not_selected") if s in states), "not_applicable")
    if findings or any(item["conclusion"] == "finding" for item in checks):
        conclusion = "finding"
    elif status == "completed" and all(item["conclusion"] == "clear" for item in checks if item["status"] == "completed"):
        conclusion = "clear"
    else:
        conclusion = "insufficient"
    return dict(schema_version=SCHEMA, tool=tool, target=dict(name=name, version=version), task=task,
                scope=scope, status=status, conclusion=conclusion, checks=checks, findings=findings,
                sample=sample, inputs=inputs or [])


def from_tool(result):
    tool = result["tool"]
    target = result.get("skill") or {}
    scope = dict(records=None, previous_report=None, evaluation_version=None)
    checks, findings = [], []
    for index, finding in enumerate(result["findings"]):
        findings.append(dict(rule=finding["rule"], locations=[f"#/findings/{index}"],
                             retest=finding.get("lint_id", finding["rule"])))
    if tool == "check.py":
        scope.update(records="none", lint_only=result["lint"]["only"])
        shared = result["lint"].get("common") or {}
        for index, item in enumerate(shared.get("diagnostics", [])):
            findings.append(dict(rule=item["rule_id"], locations=[f"#/lint/common/diagnostics/{index}"],
                                 retest=item["rule_id"]))
        for key, item in shared.get("coverage", {}).items():
            state = item["status"]
            status = {"disabled": "not_selected", "not_selected": "not_selected", "not_applicable": "not_applicable",
                      "findings": "completed", "clean": "completed"}.get(state, "incomplete")
            if state == "not_checked" and shared.get("mode") == "off":
                status = "not_selected"
            outcome = "finding" if item["diagnostics"] else "clear" if state == "clean" else "insufficient"
            checks.append(dict(id=key, status=status, conclusion=outcome, locations=[f"#/lint/common/coverage/{key}"]))
    elif tool == "runs.py":
        records = result["record_scope"]
        scope.update(records=records["mode"], independent=records["independent"],
                     selected_count=records["selected_count"], uses=len(result.get("runs", [])),
                     current_uses=sum(run["this_version"] == "是" for run in result.get("runs", [])))
        if "record_review" in result:
            from checkup.base import usage

            usage.project(result, scope, checks)
    elif tool == "evals.py":
        cases = [case for item in result["results"] for case in item["cases"]]
        scope.update(records="none", result_files=len(result["results"]), cases=len(cases),
                     comparable=sum(case["usable"] is True and bool(case.get("without"))
                                    and bool(case["with"]["graded"]) and bool(case["without"]["graded"])
                                    for case in cases))
    if "eval_review" in result:
        from checkup.base import evaluation

        if tool not in ("evals.py", "check.py") or scope.get("lint_only"):
            raise ValueError("评测审查与证据入口不符")
        evaluation.project(result, scope, checks)
    status = "incomplete" if result["exit_code"] == 2 else "completed"
    if tool == "runs.py" and scope["records"] == "none":
        status = "not_selected"
    # 解析了一份记录或评测，只能说明读到了材料，不能从没有诊断推导任务成功。
    outcome = "finding" if findings else "insufficient"
    if (tool == "check.py" and not findings and status == "completed" and not result["scope"]["unverified"]
            and "eval_review" not in result):
        outcome = "clear"
    checks.insert(0, dict(id=tool, status=status, conclusion=outcome, locations=["#/scope"]))
    for state, name in (("unverified", "incomplete"), ("not_checked", "not_selected")):
        for index, _ in enumerate(result["scope"][state]):
            checks.append(dict(id=f"{state}-{index}", status=name, conclusion="insufficient",
                               locations=[f"#/scope/{state}/{index}"]))
    result_data = assessment(tool, target.get("name"), target.get("version"), TOOLS[tool], scope, checks, findings)
    if "semantic_plan" in result:
        from checkup.base import semantic

        plan, files = result["semantic_plan"], result["semantic_files"]
        semantic.validate(plan, result)
        if tool != "check.py" or files.get("SKILL.md") != plan["context"]["entry_sha256"]:
            raise ValueError("语义审查的入口文件与计划不一致")
        payload = json.dumps([plan, files], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        pending = [key for key, row in plan["checks"].items() if row["status"] == "pending"]
        scope["semantic_plan"] = dict(sha256=hashlib.sha256(payload.encode()).hexdigest(), pending=pending,
                                      static_status=result_data["status"], static_conclusion=result_data["conclusion"])
        # 静态检查可以已完成，待审问题仍不能算通过。报告导入后由逐项的实际判断接替这个状态。
        if pending:
            result_data["status"] = "incomplete"
            if not findings:
                result_data["conclusion"] = "insufficient"
    return result_data


def files_checked(raw):
    """check.py 查到了哪些，用来判断规则适不适用、数检查项。has_scripts 和 has_outputs 是 None 时没查过。"""
    full = not raw["lint"]["only"]
    return dict(target=raw["lint"].get("target"),
                has_scripts=bool(raw["to_read"]["scripts"]) if full else None,
                has_outputs=bool(raw["files_going_into_output"]) if full else None,
                completed=[item["check"] for item in raw["scope"]["completed"]],
                skipped_fields=[name for item in raw["scope"]["completed"] for name in item.get("skipped_fields", [])],
                unfinished=[item["check"] for item in raw["scope"]["unverified"] if item["blocks_pass"]],
                found=[item.get("lint_id") for item in raw["findings"]])


def finding_places(raw):
    """每条发现在哪：[(文件, 行)]，先后和 from_tool 列的发现一样。评测的发现指的是题，不是被查的文件，不给位置。"""
    if raw["tool"] != "check.py":
        return [(None, None)] * len(raw["findings"])
    found = raw["findings"] + (raw["lint"].get("common") or {}).get("diagnostics", [])
    places = [(item.get("file"), item.get("line")) for item in found]
    if any(not isinstance(file, (str, type(None))) or type(line) not in (int, type(None)) for file, line in places):
        raise ValueError("发现的文件或行号格式不符")
    return places


def graded_cases(raw):
    """几道题有有效评分。评分器报错时按没过计分，那样的分数不算。"""
    return sum(bool(case["with"]["graded"]) and case["comparison"] not in ("ungraded", "grader_error")
               for item in raw["results"] for case in item["cases"])


def unique(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("证据文件含重复字段")
    return fields


def read_result(path):
    """只读取显式传入的脚本结果，绝不跟随其中的文件路径。旧格式缺失的信息只记未知。"""
    path = Path(path)
    if not path.is_file() or secrets.is_secret_file(str(path)) or secrets.is_secret_file(str(path.resolve())):
        raise ValueError("证据应为普通 JSON 文件")
    raw = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    if (not isinstance(raw, dict) or type(raw.get("format_version")) is not int
            or raw["format_version"] not in (1, 2) or raw.get("tool") not in TOOLS):
        raise ValueError("不支持的证据格式或入口")
    tool = raw["tool"]
    if tool == "check.py" and "to_read" not in raw and not (raw.get("lint") or {}).get("only"):
        raise ValueError("这份 check.py 结果没有待读清单 to_read，是旧版脚本出的，或没指到具体的 Skill。请用当前的 check.py 重新检查")
    if (tool == "runs.py" and raw.get("record_scope", {}).get("mode") != "none"
            and "commands" not in raw.get("record_review", {}).get("counts", {})):
        raise ValueError("这份使用记录里没有命令原文 commands，是旧版 runs.py 出的。请用当前的 runs.py 重新分析")
    if "assessment" not in raw:
        if "eval_review" in raw:
            raise ValueError("评测审查缺少证据摘要")
        if "semantic_plan" in raw:
            raise ValueError("语义审查缺少计划摘要")
        if "record_review" in raw:
            raise ValueError("使用记录缺少证据摘要")
        legacy = dict(id=tool, status="incomplete", conclusion="insufficient", locations=[])
        return assessment(tool, (raw.get("skill") or {}).get("name"), None, TOOLS[tool], {}, [legacy], [])
    if raw["format_version"] != 2 or type(raw.get("exit_code")) is not int or raw["exit_code"] not in (0, 1, 2):
        raise ValueError("证据版本或退出码不符")
    result = from_tool(raw)
    if raw["assessment"] != result:
        raise ValueError("证据摘要与原始结果不一致，请重新采集")
    if any(not isinstance(x["rule"], str) or not isinstance(x["retest"], str) for x in result["findings"]):
        raise ValueError("证据缺少规则编号")
    result["finding_places"] = finding_places(raw)
    if tool == "check.py":
        result["files_checked"] = files_checked(raw)
    if tool == "evals.py" and "eval_review" in raw:
        result["scope"]["graded_cases"] = graded_cases(raw)
    if "semantic_plan" in raw:
        result["semantic_plan"] = raw["semantic_plan"]
        result["semantic_files"] = raw["semantic_files"]
    if tool == "runs.py" and "record_review" in raw:
        # 只交给合并步骤核对，不能把这些原始记录带进报告。
        result["record_samples"] = raw.get("runs", [])
    return result
