"""按版本读取随库提供的公共清单。只有显式对照时才读取使用方清单。"""
import json
from pathlib import Path
import re

from . import RULESET_VERSION, TOOLS, strict_json


COMMON = Path(__file__).resolve().with_name("rules.json")
BASE_FIELDS = {"id", "title", "applies_to", "on_match", "evidence", "limit", "cases"}
PUBLIC_FIELDS = BASE_FIELDS | {"provider", "enabled"}
LOCAL_FIELDS = BASE_FIELDS | {"checker", "report_rule", "basis", "targets", "coverage"}
RELATIONS = {"direct": "直接复用", "partial": "部分覆盖", "different-input": "输入不同"}
OUTPUTS = {"finding": "发现", "clue": "复核", "both": "发现或复核"}


def _fields(obj, fields, where, optional=()):
    if not isinstance(obj, dict):
        raise ValueError(f"{where} 应为对象")
    invalid = (fields ^ obj.keys()).difference(optional)
    if invalid:
        raise ValueError(f"{where} 缺失或多余的字段 {sorted(invalid)}")


def _text(value, where):
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise ValueError(f"{where} 应为非空单行文本")


def _name(value, where):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*", value):
        raise ValueError(f"{where} 编号无效")


def _names(values, where):
    if not isinstance(values, list):
        raise ValueError(f"{where} 应为数组")
    for value in values:
        _name(value, where)
    if len(set(values)) != len(values):
        raise ValueError(f"{where} 有重复编号")


def _read(path, fields, *, records="rules"):
    if not path.is_file():
        raise ValueError(f"清单不是普通文件或不存在 {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=strict_json.unique_keys,
                          parse_constant=strict_json.reject_constant)
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"{path} 不是有效的 UTF-8 JSON 或含重复键") from exc
    _fields(data, fields | {"schema_version", records}, path)
    if type(data["schema_version"]) is not int or data["schema_version"] != 1:
        raise ValueError(f"{path} 不支持的 schema_version")
    if not isinstance(data[records], list):
        raise ValueError(f"{path} {records} 应为数组")
    return data


def _rules(data, fields):
    seen = set()
    for index, rule in enumerate(data["rules"]):
        where = f"rules[{index}]"
        _fields(rule, fields, where)
        key = rule["id"]
        _name(key, where)
        if key in seen:
            raise ValueError(f"重复规则编号 {key}")
        seen.add(key)
        for field in ("title", "evidence", "limit"):
            _text(rule[field], f"{key}.{field}")
        _names(rule["applies_to"], f"{key}.applies_to")
        if not rule["applies_to"]:
            raise ValueError(f"{key} 缺少适用范围")
        _fields(rule["cases"], {"hit", "miss"}, f"{key}.cases")
        for sample in rule["cases"].values():
            if not isinstance(sample, str) or not sample.strip():
                raise ValueError(f"{key} 缺少正例或反例")
            sample.encode("utf-8")
        yield rule


def _common():
    data = _read(COMMON, {"ruleset_version"})
    if data["ruleset_version"] != RULESET_VERSION:
        raise ValueError(f"公共清单 ruleset_version 与程序 {RULESET_VERSION} 不一致")
    rules = {}
    for rule in _rules(data, PUBLIC_FIELDS):
        key = rule["id"]
        if type(rule["enabled"]) is not bool or rule["on_match"] != "report":
            raise ValueError(f"{key} 启用状态或处置方式无效")
        provider = rule["provider"]
        _fields(provider, {"tool", "kind", "code"}, f"{key}.provider", optional=("level",))
        tool, kind, code = provider["tool"], provider["kind"], provider["code"]
        if any(scope not in TOOLS or TOOLS[scope] != tool for scope in rule["applies_to"]):
            raise ValueError(f"{key} 检查器与适用范围不符")
        if kind not in ("rule", "parser", "filter", "local") or (kind == "local") != (tool == "json"):
            raise ValueError(f"{key} 检查器类型无效")
        _text(code, f"{key}.provider.code")
        if "level" in provider and (kind != "filter" or provider["level"] != "error"):
            raise ValueError(f"{key} 过滤条件无效")
        rules[key] = dict(rule, selected=rule["enabled"], related=[])
    if not rules:
        raise ValueError("公共清单为空")
    return rules


def _consumer(path, common):
    data = _read(path, {"skill", "revision", "requires_ruleset", "scope", "use"})
    _name(data["skill"], "skill")
    _text(data["scope"], "scope")
    if type(data["revision"]) is not int or data["revision"] < 1:
        raise ValueError("revision 应为正整数")
    if data["requires_ruleset"] != RULESET_VERSION.split(".")[0] + ".x":
        raise ValueError(f"requires_ruleset 与公共规则集 {RULESET_VERSION} 不兼容")
    _names(data["use"], "use")
    use = set(data["use"])
    if use - common.keys():
        raise ValueError(f"use 引用了未知公共编号 {sorted(use - common.keys())}")
    for key, item in common.items():
        item["selected"] = key in use

    for rule in _rules(data, LOCAL_FIELDS):
        key = rule["id"]
        if not isinstance(rule["checker"], str) or not re.fullmatch(r"[a-z][a-z0-9_]*", rule["checker"]):
            raise ValueError(f"{key} checker 应为函数名")
        _text(rule["on_match"], f"{key}.on_match")
        if rule["basis"] not in ("fact", "clue") or rule["on_match"] not in OUTPUTS:
            raise ValueError(f"{key} 证据或输出类型无效")
        if rule["report_rule"] is not None:
            _name(rule["report_rule"], f"{key}.report_rule")
        _names(rule["targets"], f"{key}.targets")
        if not isinstance(rule["coverage"], list):
            raise ValueError(f"{key}.coverage 应为数组")
        seen = set()
        for link in rule["coverage"]:
            _fields(link, {"common", "relation", "condition"}, f"{key}.coverage")
            ref, relation = link["common"], link["relation"]
            _name(ref, f"{key}.coverage.common")
            _text(relation, f"{key}.coverage.relation")
            _text(link["condition"], f"{key}.coverage.condition")
            if ref not in common or relation not in RELATIONS:
                raise ValueError(f"{key} 的公共编号或覆盖关系无效 {ref}")
            if ref not in use and relation == "direct":
                raise ValueError(f"{key} 引用了未选用的公共规则 {ref}")
            if ref in seen:
                raise ValueError(f"{key} 对 {ref} 重复声明了覆盖关系")
            seen.add(ref)
            common[ref]["related"].append(dict(id=key, relation=relation))
    return data


def exceptions(path, known):
    """路径相对显式配置文件所在目录。尾斜杠表示整个目录，其他路径精确匹配。"""
    rows = _read(path, set(), records="exceptions")["exceptions"]
    for index, item in enumerate(rows):
        where = f"exceptions[{index}]"
        _fields(item, {"path", "disable", "reason", "review"}, where)
        for field in ("path", "reason", "review"):
            _text(item[field], f"{where}.{field}")
        target = item["path"]
        if (any(char in target for char in "\\:*?[]") or target != target.strip() or
                any(part in ("", ".", "..") for part in target.removesuffix("/").split("/"))):
            raise ValueError(f"{where}.path 需要相对文件名或以 / 结尾的目录名，不接受通配符")
        _names(item["disable"], f"{where}.disable")
        unknown = set(item["disable"]) - known
        if not item["disable"] or unknown:
            raise ValueError(f"{where}.disable 为空或含未知公共编号 {sorted(unknown)}")
    return rows


def compare(consumer=None):
    """返回全部公共项及双向对照。仅展示声明，未探测环境或运行检查器。"""
    common = _common()
    data = _consumer(Path(consumer), common) if consumer is not None else None
    return dict(schema_version=1, ruleset=RULESET_VERSION, common=list(common.values()), consumer=data, exit_code=0)


def _cell(value):
    return value.replace("\\", "\\\\").replace("|", "\\|")


def table(result):
    """默认输出可直接保存为 Markdown 的对照表。"""
    data = result["consumer"]
    common = result["common"]
    selected = sum(rule["selected"] for rule in common)
    lines = [f"## 公共规则集 {result['ruleset']} · 选用 {selected}/{len(common)} 项"]
    if data:
        lines.extend(["", f"{data['skill']} · 专项清单第 {data['revision']} 版", "", data["scope"]])
    lines.extend(["", "以下为选用声明，实际覆盖范围以检查结果为准。", "",
                  "| 公共编号 | 工具/编号 | 检查内容 | 选用 |", "|---|---|---|---|"])
    for rule in common:
        p = rule["provider"]
        source = f"{p['tool']}/{p['code']}" + (" " + p["level"] if "level" in p else "")
        state = "未选用"
        if rule["selected"]:
            state = "直接复用" if data else "默认启用"
            if rule["related"]:
                state = "选用，见专项对照"
        lines.append(f"| {rule['id']} | {_cell(source)} | {_cell(rule['title'])} | {state} |")
    if data:
        selected_ids = set(data["use"])
        lines.extend(["", f"## 专项检查 · {len(data['rules'])} 项", "",
                      "| 专项编号 | 检查内容 | 启用条件 | 依据 | 输出 | 报告参考 | 公共对照 |",
                      "|---|---|---|---|---|---|---|"])
        notes = []
        for rule in data["rules"]:
            targets = "、".join(rule["targets"]) or "默认"
            basis = "事实" if rule["basis"] == "fact" else "线索"
            refs = []
            for link in rule["coverage"]:
                relation = RELATIONS[link["relation"]] if link["common"] in selected_ids else "未选用"
                refs.append(f"{relation} {link['common']}")
                notes.append(f"- {rule['id']} / {link['common']}　{link['condition']}")
            lines.append(f"| {rule['id']} | {_cell(rule['title'])} | {targets} | {basis} | {OUTPUTS[rule['on_match']]} "
                         f"| {rule['report_rule'] or '无'} | {'、'.join(refs) or '专项独有'} |")
        if notes:
            lines.extend(["", "## 覆盖边界", "", *notes])
    return "\n".join(lines)
