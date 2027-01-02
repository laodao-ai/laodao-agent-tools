"""评测证据的来源和比较条件。只对照已提供的数据，不求值被查题目的表达式。"""
from collections import defaultdict
from itertools import combinations
import hashlib
import json
from pathlib import Path

from checkup.base import secrets

SKILL = Path(__file__).resolve().parents[3]
BANK = {"evals-no-near-miss", "eval-names-skill", "eval-answer-in-prompt", "eval-grader-too-loose"}
RESULTS = {"uneven-across-agents", "no-comparison", "eval-no-difference", "eval-both-zero", "eval-unstable"}


CONDITION_FIELDS = {"file", "host", "environment", "inputs", "criteria", "tools", "model", "version"}


def digest(data):
    encoded = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def conditions(path, files):
    """file 只匹配命令行已选结果。条件文件不能授权读取另一个目录或结果。"""
    from checkup.base.assessment import unique

    if not path:
        return {}
    source = Path(path)
    if secrets.is_secret_file(path) or not source.is_file():
        raise ValueError("评测条件须为可读的普通 JSON 文件")
    data = json.loads(source.read_text(encoding="utf-8"), object_pairs_hook=unique)
    if (not isinstance(data, dict) or type(data.get("schema_version")) is not int or data["schema_version"] != 1
            or not isinstance(data.get("results"), list)):
        raise ValueError("评测条件须指定 schema_version 1 和 results 列表")
    selected = {Path(p).resolve(): p for p in files}
    result = {}
    for row in data["results"]:
        if not isinstance(row, dict) or not isinstance(row.get("file"), str):
            raise ValueError("每份评测条件须写 file")
        file = selected.get((source.parent / row["file"]).resolve())
        if not file or file in result:
            raise ValueError("评测条件重复或未对应到选定的结果")
        if set(row) - CONDITION_FIELDS:
            raise ValueError("评测条件含未知字段，只能写 " + "、".join(sorted(CONDITION_FIELDS)))
        for name, value in row.items():
            if name == "tools":
                if not isinstance(value, list) or not all(isinstance(t, str) and t.strip() for t in value):
                    raise ValueError("tools 应为工具名列表")
            elif not isinstance(value, str) or not value.strip() or not value.isprintable():
                raise ValueError(f"评测条件 {name} 缺少有效标识")
        result[file] = row
    return result


def same_task(case, result, context, version):
    """题目和判据用摘要比对，不转抄原文、工具参数或标准答案。"""
    attrs = {key: digest(context[key]) if key in context else None for key in ("environment", "inputs", "criteria")}
    attrs["tools"] = digest(sorted(set(context["tools"]))) if "tools" in context else None
    attrs["version"] = version or context.get("version")
    attrs["model"] = result["model"] or context.get("model")
    attrs["prompt"] = case["prompt_id"]
    attrs["graders"] = case["grader_id"]
    for field, value in case["run_conditions"].items():
        attrs["run." + field] = value
    return attrs


def compare_hosts(results, contexts, version):
    grouped = defaultdict(list)
    for i, result in enumerate(results):
        context = contexts.get(result["file"], {})
        if (version and context.get("version", version) != version or
                result["model"] and context.get("model", result["model"]) != result["model"]):
            raise ValueError("条件中的版本或模型和已提供的材料不一致")
        if not context.get("host"):
            continue
        for j, case in enumerate(result["cases"]):
            attrs = same_task(case, result, context, version)
            score = case["with"]["score"]
            if (case["comparison"] in ("incompatible", "grader_error", "ungraded")
                    or case["only_checks_trigger"] or case["should_not_use"]
                    or result["partial"] or case["with"]["graded"] != case["with"]["runs"]):
                score = None
            grouped[case["name"]].append((context["host"], f"#/results/{i}/cases/{j}", attrs, score))
    pairs = []
    for rows in grouped.values():
        for (a, left, x, score), (b, right, y, other) in combinations(rows, 2):
            if a == b:
                continue
            keys = sorted(x.keys() | y.keys())
            missing = [key for key in keys if not x.get(key) or not y.get(key)]
            changed = [key for key in keys if key not in missing and x[key] != y[key]]
            if None in (score, other):
                missing.append("score")
            valid = not (missing or changed)
            pairs.append(dict(hosts=[a, b], locations=[left, right], missing=missing, changed=changed,
                              comparable=valid, delta=score - other if valid else None))
    return pairs


def review(results, contexts, version):
    pairs = compare_hosts(results, contexts, version)
    refs = {key: [] for key in RESULTS}
    refs["uneven-across-agents"] = [f"#/eval_review/hosts/{i}" for i in range(len(pairs))]
    for i, result in enumerate(results):
        for j, case in enumerate(result["cases"]):
            ref = f"#/results/{i}/cases/{j}"
            refs["no-comparison"].append(ref)
            if case["without"]:
                refs["eval-both-zero"].append(ref)
                if case["usable"]:
                    refs["eval-no-difference"].append(ref)
            if any(arm and arm["runs"] > 1 for arm in (case["with"], case["without"])) or case["split_votes"]:
                refs["eval-unstable"].append(ref)
    from checkup.base.assessment import unique

    catalog = json.loads((SKILL / "references/inspections.json").read_text(encoding="utf-8"), object_pairs_hook=unique)
    if type(catalog["schema_version"]) is not int or catalog["schema_version"] != 1:
        raise ValueError("评测清单版本不符")
    checks = {}
    for rule in catalog["rules"]:
        key = rule["id"]
        if key in refs and rule["method"] == "评测":
            fields = {k: rule[k] for k in ("title", "trigger", "report_rule", "evidence", "limit")}
            checks[key] = dict(fields, signals=refs[key], status="pending" if refs[key] else "not_applicable")
    return dict(schema_version=1, checks=checks, hosts=pairs)


def project(data, scope, checks):
    """只给报告传递证据位置和计数。静态线索和分差都不能直接证明任务成功。"""
    review = data["eval_review"]
    bank = data["tool"] == "check.py"
    if (type(review["schema_version"]) is not int or review["schema_version"] != 1
            or review["checks"].keys() != (BANK if bank else RESULTS)):
        raise ValueError("评测检查版本或编号不符")
    for key, row in review["checks"].items():
        if row["status"] not in ("pending", "incomplete", "not_applicable"):
            raise ValueError("评测检查状态不符")
        if bank:
            for index in row["signals"]:
                if type(index) is not int or index < 0 or review["observations"][index]["id"] != key:
                    raise ValueError("题库观察位置不符")
        state = "completed" if row["status"] == "pending" else row["status"]
        checks.append(dict(id=key, method="eval", status=state, conclusion="insufficient",
                           locations=[f"#/eval_review/checks/{key}"]))
    scope["eval_sha256"] = digest([review, data.get("results")])
    if bank:
        scope["eval_bank"] = dict(cases=len(review["cases"]), observations=len(review["observations"]),
                                  unknown=len(review["unknown"]))
    else:
        cases = [case for item in data["results"] for case in item["cases"]]
        scope["eval_counts"] = dict(zero=sum(c["comparison"] == "both_zero" for c in cases),
                                    failed=sum(c["comparison"] == "grader_error" for c in cases),
                                    varying=sum(bool(c["score_changes"]) for c in cases),
                                    votes=sum(len(c["split_votes"]) for c in cases),
                                    hosts=sum(pair["comparable"] for pair in review["hosts"]))
