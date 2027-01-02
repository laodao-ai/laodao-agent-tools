"""按默认值或使用方声明选取公共规则。项目例外与临时参数只缩小范围。"""
import os
from pathlib import Path

from . import TOOLS, catalog


def _ids(values, option, known):
    if values is None:
        return set()
    if isinstance(values, str):
        raise ValueError(f"{option} 需要公共编号列表")
    result = set()
    for value in values:
        if not isinstance(value, str) or not value:
            raise ValueError(f"{option} 需要非空公共编号")
        result.add(value)
    if not result:
        raise ValueError(f"{option} 至少指定一个公共编号")
    unknown = result - known
    if unknown:
        raise ValueError(f"{option} 未知公共编号 {sorted(unknown)}")
    return result


class Selection:
    def __init__(self, consumer=None, *, only=None, rules=None, disable=None, project=None, base=None, expected_skill=None):
        data = catalog.compare(consumer)
        self.common = data["common"]
        source = data["consumer"] or {}
        self.consumer = source.get("skill")
        self.revision = source.get("revision")
        if expected_skill and self.consumer != expected_skill:
            raise ValueError(f"使用方清单应属于 {expected_skill}")
        known = {r["id"] for r in self.common}
        include = _ids(rules, "--rule", known)
        exclude = _ids(disable, "--disable", known)
        if include and exclude:
            raise ValueError("--rule 和 --disable 不能同时使用")
        kinds = set(TOOLS if only is None else only)
        if not kinds or kinds - TOOLS.keys():
            raise ValueError("检查类型无效")
        available = {r["id"] for r in self.common if r["selected"] and kinds.intersection(r["applies_to"])}
        outside = (include | exclude) - available
        if outside:
            raise ValueError(f"公共编号不在当前清单或文件类型范围内 {sorted(outside)}")

        self.states = {}
        for rule in self.common:
            key = rule["id"]
            origin = "consumer" if self.consumer else "default"
            if not rule["selected"]:
                state = "not_selected" if self.consumer else "disabled"
            elif key not in available:
                state, origin = "not_selected", "only"
            elif include:
                state, origin = ("selected" if key in include else "not_selected"), "rule"
            elif key in exclude:
                state, origin = "disabled", "disable"
            else:
                state = "selected"
            rule["selected"] = state == "selected"
            self.states[key] = dict(status=state, source=origin)
        self.exceptions = []
        if project is not None:
            config = Path(os.path.abspath(project))
            self.base = Path(base) if base is not None else Path.cwd()
            self.root = config.parent
            self.exceptions = catalog.exceptions(config, known)

    def matches(self, path):
        if not self.exceptions or path is None:
            return []
        # 显示路径可能来自内存。只做词法比较，不访问目标文件或跟随软链接。
        absolute = Path(os.path.abspath(self.base / path))
        try:
            relative = absolute.relative_to(self.root).as_posix()
        except ValueError:
            return []
        matches = []
        for entry in self.exceptions:
            target = entry["path"]
            if relative == target or (target.endswith("/") and relative.startswith(target)):
                matches.append(entry)
        return matches

    def describe(self, path=None):
        states = self.states.copy()
        matches = self.matches(path)
        for entry in matches:
            for key in entry["disable"]:
                if self.states[key]["status"] == "selected":
                    states[key] = dict(status="disabled", source="project")
        return dict(consumer=self.consumer, revision=self.revision, rules=states,
                    exceptions=self.exceptions if path is None else matches)

    def selected(self, description):
        return [rule for rule in self.common if description["rules"][rule["id"]]["status"] == "selected"]

    def accepts(self, path, kind):
        """命令行可在打开文件前排除没有适用规则的输入。"""
        states = self.describe(path)["rules"]
        return any(kind in r["applies_to"] and states[r["id"]]["status"] == "selected" for r in self.common)


def summary(description, overrides=(), coverage=None):
    lines = []
    if description.get("consumer"):
        lines.append(f"使用方 {description['consumer']} · 清单版本 {description['revision']}")
    labels = {"selected": "选用", "disabled": "禁用", "not_selected": "未选用"}
    origins = {"default": "公共默认", "consumer": "使用方", "project": "项目例外",
               "only": "--only", "rule": "--rule", "disable": "--disable"}
    groups = {}
    for key, item in description["rules"].items():
        groups.setdefault((item["status"], item["source"]), []).append(key)
    for (status, source), keys in groups.items():
        lines.append(f"{labels[status]}（{origins[source]}）" + "、".join(keys))
    for entry in description.get("exceptions", []):
        lines.append("项目例外 %s 禁用 %s，%s。复查条件 %s" % (
            entry["path"], "、".join(entry["disable"]), entry["reason"], entry["review"]))
    for item in overrides:
        lines.append("已排除 %s %s" % (item["file"], "、".join(item["disabled"])))
    if coverage:
        for key, row in coverage.items():
            if row["status"] == "incomplete":
                lines.append(f"未完成 {key}，实查 {row['checked']}/{row['matched']}")
    return lines
