"""把公共清单的选用项转换成受限参数、本地回调和输出过滤条件。"""
from dataclasses import dataclass
import platform

from .. import RULESET_VERSION, environment, selection, strict_json


# 只允许已经验证过输入方式和输出格式的映射。工具目录中新增的规则不会自动生效。
SUPPORTED = {
    "rumdl": {"rule": {"MD042"}},
    "ruff": {"rule": {"F821"}, "parser": {"invalid-syntax"}},
    "yamllint": {"rule": {"key-duplicates"}, "parser": {"syntax"}},
    "json": {"local": {"syntax", "duplicate-key", "invalid-number"}},
    "shellcheck": {"filter": {"SC2086", "SC1xxx"}},
}


@dataclass
class Plan:
    tool: str
    rules: dict  # 原生编号或过滤组 → 公共规则编号

    def arguments(self, dialect=None):
        """参数只从已登记的映射生成，最后一个参数固定为标准输入。"""
        codes = [code for code in self.rules if code in SUPPORTED[self.tool].get("rule", ())]
        if self.tool == "rumdl":
            return ["check", "--no-config", "--no-cache", "--enable", ",".join(codes), "--output-format", "json", "-"]
        if self.tool == "ruff":
            select = ["--select", ",".join(codes)] if codes else ["--config", "lint.select = []"]
            return ["check", "--isolated", "--no-cache", "--no-fix", *select, "--output-format", "json", "-"]
        if self.tool == "yamllint":
            config = ", ".join(code + ": enable" for code in codes)
            return ["-d", "{rules: {" + config + "}}", "-f", "parsable", "-"]
        if self.tool == "shellcheck":
            if dialect not in ("sh", "bash"):
                raise RuntimeError("ShellCheck 需要明确指定 sh 或 bash")
            # 不跟读 source，不用 --include，以免丢失解析错误。
            return ["--norc", "--format=json", "--shell=" + dialect, "-"]
        raise RuntimeError("本地检查不生成外部命令")

    def resolve(self, code, severity):
        """已选规则返回公共编号。只允许过滤已知可忽略的输出。"""
        if self.tool == "shellcheck":
            if code.startswith("SC1") and severity == "error":
                code = "SC1xxx"
            elif code != "SC2086":
                return None
        if code in self.rules:
            return self.rules[code]
        if code in ("syntax", "invalid-syntax", "SC1xxx", "invalid-number"):
            raise RuntimeError(f"{self.tool} 未选用的语法或数值错误使输入无法解析")
        if self.tool == "shellcheck":
            return None
        raise ValueError("检查器返回了未选择的规则")

    def check_json(self, text):
        found = strict_json.check(text, codes=self.rules)
        return [dict(item, rule_id=self.resolve(item["code"], None), severity=None) for item in found]


def compile_rules(common):
    """每个工具只生成一份计划。同一原生检查有不同归属时拒绝覆盖。"""
    plans = {}
    for rule in common:
        if not rule["selected"]:
            continue
        provider = rule["provider"]
        tool, kind, code = provider["tool"], provider["kind"], provider["code"]
        level = "error" if code == "SC1xxx" else None
        if code not in SUPPORTED.get(tool, {}).get(kind, ()) or provider.get("level") != level:
            raise ValueError(f"{rule['id']} 的工具映射或过滤条件未受支持")
        plan = plans.setdefault(tool, Plan(tool, {}))
        if code in plan.rules:
            raise ValueError(f"{tool}/{code} 同时映射到 {plan.rules[code]} 和 {rule['id']}")
        plan.rules[code] = rule["id"]
    return plans


def preview(consumer=None, *, only=None, rules=None, disable=None, project=None, path=None, base=None):
    """只展示预期版本和调用形式，不探测工具，也不读取目标文件。"""
    environment.require_lock()
    chosen = selection.Selection(consumer, only=only, rules=rules, disable=disable, project=project, base=base)
    description = chosen.describe(path)
    active = chosen.selected(description)
    plans = compile_rules(active)
    tools = {}
    for name, plan in plans.items():
        mappings = [dict(id=r["id"], **r["provider"]) for r in active if r["provider"]["tool"] == name]
        if name == "json":
            callbacks = list(strict_json.callbacks(plan.rules))
            tools[name] = dict(rules=mappings, expected=platform.python_version(), callbacks=callbacks)
        else:
            dialects = ("sh", "bash") if name == "shellcheck" else ("default",)
            tools[name] = dict(rules=mappings, expected=environment.VERSIONS[name],
                               arguments={key: plan.arguments(key) for key in dialects})
    return dict(ruleset=RULESET_VERSION, consumer=chosen.consumer, revision=chosen.revision,
                selection=description, path=str(path) if path is not None else None, tools=tools, exit_code=0)
