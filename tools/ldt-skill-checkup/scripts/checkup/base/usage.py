"""把授权范围内的记录映射到检查清单。只给证据位置，不从命令条数或退出码推定任务成败。"""
from collections import Counter
import hashlib
import json
from pathlib import Path

CATALOG = Path(__file__).resolve().parents[3] / "references/inspections.json"
FIELDS = {
    "missed-trigger": (),
    "unwanted-trigger": ("said", "said_before", "commands", "writes", "steps"),
    "run-reference-use": ("said", "files_read", "commands"),
    "run-reads-source": ("said", "source_read_places", "commands"),
    "run-command-fails": ("commands",),
    "run-writes-skill-dir": ("said", "writes", "commands"),
    "outcome-verified": ("said", "steps", "writes", "interrupted"),
    "result-corrected": ("said", "steps", "next_said"),
    "cost-out-of-proportion": ("said", "active_seconds", "waiting_seconds", "tokens", "time_by_activity", "commands"),
}
# 有其中一样才用核对。没看见读操作也可能漏读了资料，所以有请求就要看。
NEEDS_ANY = {
    "run-reference-use": ("said", "files_read", "commands"),
    "run-reads-source": ("source_read_places", "commands"),
    "run-command-fails": ("commands",),
    "run-writes-skill-dir": ("writes", "commands"),
    "result-corrected": ("next_said",),
}
LOAD_STATES = {"loaded": "确认载入", "partial": "仅读取一部分", "unknown": "载入结果未知", "failed": "载入失败"}


def rules():
    from checkup.base.assessment import unique

    catalog = json.loads(CATALOG.read_text(encoding="utf-8"), object_pairs_hook=unique)
    rows = [row for row in catalog["rules"] if row["method"] == "记录"]
    if (catalog["schema_version"] != 1 or len(rows) != len(FIELDS)
            or {row["id"] for row in rows} != FIELDS.keys()):
        raise ValueError("使用记录检查编号与清单不符")
    return rows


def applicable(key, run):
    return key not in NEEDS_ANY or any(run[field] for field in NEEDS_ANY[key])


def signals_for(key, data):
    if key == "missed-trigger":
        if "hits" in data:
            return [f"#/hits/{i}" for i in range(len(data["hits"]))]
        return [f"#/load_events/{i}" for i in range(len(data["load_events"]))]
    refs = []
    for i, run in enumerate(data.get("runs", [])):
        if applicable(key, run):
            # 旧版 runs.py 出的结果没有 said_before，照样能用。
            refs.extend(f"#/runs/{i}/{field}" for field in ("load_status", "this_version", *FIELDS[key]) if field in run)
    return refs


def counts(data):
    # 同一请求可能命中多个关键词。查漏模式只列请求，不与逐次载入混作一个样本。
    events = data.get("load_events", [])
    totals = Counter(event["status"] for event in events)
    if totals.keys() - LOAD_STATES.keys():
        raise ValueError("未知的载入状态")
    result = {status: totals[status] for status in LOAD_STATES}
    runs = data.get("runs", [])
    writes = Counter(item["status"] for run in runs for item in run["writes"])
    commands = [item for run in runs for item in run["commands"]]
    result.update(requests=len(data.get("hits", [])), segments=len(runs),
                  listed_without_load=sum(hit["listed"] is True and hit["load_status"] == "absent"
                                          for hit in data.get("hits", [])),
                  commands=len(commands), commands_failed=sum(c["failed"] is True for c in commands),
                  commands_unknown=sum(c["failed"] is None for c in commands),
                  writes_succeeded=writes["succeeded"], writes_failed=writes["failed"], writes_unknown=writes["unknown"],
                  feedback=sum(bool(run["next_said"]) for run in runs))
    return result


def review(data):
    mode = data["record_scope"]["mode"]
    if mode not in ("specified", "search", "missed") or (mode == "missed") != ("hits" in data):
        raise ValueError("使用记录的范围与材料不符")
    checks = {}
    for spec in rules():
        key = spec["id"]
        selected = mode != "missed" or key == "missed-trigger"
        signals = signals_for(key, data) if selected else []
        status = "pending" if signals else "not_applicable" if selected else "not_selected"
        item = {field: spec[field] for field in ("title", "trigger", "report_rule", "evidence", "limit")}
        checks[key] = dict(item, signals=signals, status=status)
    return dict(schema_version=1, counts=counts(data), checks=checks)


def project(data, scope, checks):
    """报告只保留计数、验证材料的摘要和原始 JSON 索引，不复制用户原话。"""
    expected = review(data)
    if expected != data["record_review"]:
        raise ValueError("记录检查与原始证据不一致")
    runs = data.get("runs", [])
    confirmed = [run for run in runs if run["load_status"] == "loaded"]
    if (sum(run["load_count"] for run in confirmed) != expected["counts"]["loaded"]
            or any((run["record_line"] is not None) != (run["load_status"] == "loaded") for run in runs)):
        raise ValueError("载入状态与记录位置不一致")
    payload = {key: data.get(key) for key in ("runs", "hits", "load_events", "record_scope", "record_review")}
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    scope.update(record_sha256=hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
                 uses=expected["counts"]["loaded"], loaded_segments=len(confirmed),
                 current_uses=sum(r["load_count"] for r in confirmed if r["this_version"] == "是"),
                 record_counts=expected["counts"])
    for key, item in expected["checks"].items():
        # 完成的是取证。授权、意图、交付物和反例还需对照任务判断。
        status = "completed" if item["signals"] else item["status"]
        checks.append(dict(id=key, method="record", status=status, conclusion="insufficient",
                           locations=[f"#/record_review/checks/{key}"]))


def summary(counts, mode):
    if mode == "missed":
        return "查漏命中 {requests} 句请求。还需核实当时是否可用、是否应该自动调用。".format(**counts)
    return ("确认载入 {loaded} 次，载入失败 {failed} 次，局部读取 {partial} 次，载入结果未知 {unknown} 次。"
            "提到它的命令 {commands} 条，其中报错 {commands_failed} 条，结果未知 {commands_unknown} 条。"
            "用写文件的工具往包内写入，成功 {writes_succeeded} 次，失败 {writes_failed} 次，结果未知 {writes_unknown} 次。"
            "交付结果须另行核验。").format(**counts)
