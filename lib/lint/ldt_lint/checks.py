"""按文件类型检查调用方传入的文本，不到目标目录查找程序、配置或依赖。"""
from dataclasses import dataclass
import os
from pathlib import Path
import platform
import re
import shlex

from . import RULESET_VERSION, TOOLS, adapters, engines, environment, selection


SUFFIXES = {".md": "markdown", ".markdown": "markdown", ".py": "python", ".pyi": "python",
            ".json": "json", ".yaml": "yaml", ".yml": "yaml", ".sh": "shell", ".bash": "shell", ".zsh": "shell"}
MODES = ("auto", "required", "off")


@dataclass(frozen=True)
class Unreadable:
    """无扩展名脚本可能只有解释器行可读，仍须保留已知文件类型。"""
    kind: str


def interpreter(text):
    if not text.startswith("#!"):
        return None
    try:
        command = shlex.split(text[2:].split("\n", 1)[0])
    except ValueError:
        return "unknown"
    if command and Path(command[0]).name == "env":
        command = command[1:]
        if command and command[0] == "-S":
            command = command[1:]
    return Path(command[0]).name if command else "unknown"


def classify(path, text):
    """返回类型、Shell 方言和不能按该类型检查的原因。没有可用类型时不推断方言。"""
    file = Path(path)
    suffix = file.suffix.lower()
    kind = SUFFIXES.get(suffix)
    if kind == "json" and (".vscode" in file.parts or re.fullmatch(r"[jt]sconfig(?:\..+)?\.json", file.name)):
        return kind, None, "可能使用 JSONC"
    if kind == "shell" or not suffix:
        program = interpreter(text)
        if not suffix and program not in ("bash", "sh", "zsh"):
            return ("python" if re.fullmatch(r"python[0-9.]*", program or "") else None), None, None
        if suffix == ".zsh" or program == "zsh":
            return "shell", None, "未启用 Zsh 检查"
        if suffix == ".bash" and program not in (None, "bash"):
            return "shell", None, "扩展名与解释器冲突"
        dialect = program or ("bash" if suffix == ".bash" else None)
        if dialect not in ("sh", "bash"):
            return "shell", None, "没有可确认的 sh 或 Bash 解释器"
        return "shell", dialect, None
    return kind, None, None


def probe(tool, roots=()):
    """返回可执行路径与版本检查结果。传入的目录只用于拒绝目标自带程序。"""
    expected = environment.VERSIONS[tool]
    state = dict(expected=expected, version=None)
    try:
        folder, layout = environment.location(tool)
        state["layout"] = layout
        if any(folder.is_relative_to(root) or folder.resolve().is_relative_to(root) for root in roots):
            raise ValueError("工具环境位于待查目录内")
        program = environment.executable(tool)
        if program is None:
            if os.path.lexists(folder):
                return None, dict(state, status="failed", reason=f"环境不完整或包版本与锁不符，请运行 doctor --tool {tool} 核对")
            return None, dict(state, status="missing", reason=f"尚未初始化，运行 init --tool {tool} 可安装")
        if not program.resolve().is_relative_to(folder):
            raise ValueError("工具指向环境外")
        state["version"] = engines.version(tool, program)
    except (RuntimeError, ValueError, OSError) as exc:
        return None, dict(state, status="failed", reason=str(exc))
    if state["version"] != expected:
        return None, dict(state, status="mismatch", reason="版本与锁文件不符")
    return program, dict(state, status="ready")


def _coverage_status(row, state, tool):
    if state["status"] != "selected":
        return state["status"]
    if not row["matched"]:
        return "disabled" if row["excluded"] else "not_applicable"
    if row["unreadable"]:
        return "incomplete"
    if tool["status"] in ("missing", "disabled"):
        return "not_checked"
    if row["checked"] < row["matched"]:
        return "incomplete"
    return "findings" if row["diagnostics"] else "clean"


def check(documents, *, mode="required", only=None, roots=(), consumer=None, rules=None, disable=None,
          project=None, base=None, expected_skill=None):
    """documents 为 (显示路径, 文本或 None) 序列，或按选择产生序列的函数。None 表示无法读取。"""
    if mode not in MODES:
        raise ValueError("未知的外部工具模式")
    roots = tuple(Path(root).resolve() for root in roots)
    selected = set(TOOLS if only is None else only)
    if not selected or selected - TOOLS.keys():
        raise ValueError("检查类型无效")
    issues, skipped, errors = [], [], []
    tools, programs, overrides = {}, {}, []
    try:
        environment.require_lock()
        chosen = selection.Selection(consumer, only=selected, rules=rules, disable=disable, project=project,
                                     base=base, expected_skill=expected_skill)
        description = chosen.describe()
        plans = adapters.compile_rules(chosen.selected(description))
    except (OSError, ValueError) as exc:
        errors.append(dict(file="", tool="catalog", reason=f"公共规则选择无效，{exc}"))
        return dict(ruleset=RULESET_VERSION, mode=mode, tools=tools, diagnostics=issues, skipped=skipped,
                    status="incomplete", selection=None, coverage={}, overrides=[], errors=errors, exit_code=2)
    coverage = {r["id"]: dict(tool=r["provider"]["tool"], matched=0, checked=0, excluded=0, unreadable=0, diagnostics=0)
                for r in chosen.common}
    cache = {}
    unreadable = {}
    if callable(documents):
        documents = documents(chosen)
    for path, text in documents:
        if isinstance(text, Unreadable):
            kind, dialect, reason = text.kind, None, None
            text = None
        else:
            kind, dialect, reason = classify(path, text or "")
        if kind not in selected:
            continue
        name = TOOLS[kind]
        if name not in plans:
            skipped.append(dict(file=path, reason="此类文件没有启用的公共规则"))
            continue
        if reason and not (text is None and kind == "shell" and not path.lower().endswith(".zsh")):
            skipped.append(dict(file=path, reason=reason))
            continue
        plan = plans[name]
        if chosen.exceptions:
            scoped = chosen.describe(path)
            disabled = tuple(key for key in plan.rules.values() if scoped["rules"][key]["status"] == "disabled")
            if disabled:
                for key in disabled:
                    coverage[key]["excluded"] += 1
                overrides.append(dict(file=path, disabled=list(disabled)))
                if disabled not in cache:
                    cache[disabled] = adapters.compile_rules(chosen.selected(scoped)).get(name)
                plan = cache[disabled]
                if plan is None:
                    skipped.append(dict(file=path, reason="项目例外已禁用该文件的全部公共规则"))
                    continue
        for key in plan.rules.values():
            coverage[key]["matched"] += 1
        if text is None or "\0" in text:
            for key in plan.rules.values():
                coverage[key]["unreadable"] += 1
            unreadable[name] = unreadable.get(name, 0) + 1
            errors.append(dict(file=path, tool=name, reason="读不了、不是 UTF-8 文本或含 NUL 字符"))
            continue
        if name not in tools:
            if name == "json":
                state = dict(status="ready", version=platform.python_version())
            elif mode == "off":
                state = dict(status="disabled", reason="已关闭外部工具")
            else:
                programs[name], state = probe(name, roots)
            tools[name] = dict(state, matched=0, checked=0, exit_codes=[])
        info = tools[name]
        info["matched"] += 1
        if info["status"] != "ready":
            continue
        try:
            if name == "json":
                found = plan.check_json(text)
                code = int(bool(found))
            else:
                code, found = engines.check(name, programs[name], text, dialect, plan=plan)
        except engines.PartialResult as exc:
            errors.append(dict(file=path, tool=name, reason=str(exc)))
            code, found = exc.status, exc.diagnostics
        except (RuntimeError, OSError, RecursionError) as exc:
            errors.append(dict(file=path, tool=name, reason=str(exc)))
            continue
        else:
            info["checked"] += 1
            # JSON 解码在首个错误处停止。其余工具的解析错误也可能阻断后续检查。
            hits = {item["rule_id"] for item in found}
            stopped = (name == "json" and bool(found)) or any(
                item["code"] in ("invalid-syntax", "syntax") or item["code"].startswith("SC1") for item in found)
            for key in plan.rules.values():
                if not stopped or key in hits:
                    coverage[key]["checked"] += 1
        if code not in info["exit_codes"]:
            info["exit_codes"].append(code)
        for item in found:
            coverage[item["rule_id"]]["diagnostics"] += 1
            issues.append(dict(item, file=path, tool=name, version=info["version"]))
    incomplete = bool(errors)
    for name, count in unreadable.items():
        info = tools.setdefault(name, dict(status="failed", matched=0, checked=0, exit_codes=[]))
        info["matched"] += count
    for info in tools.values():
        if info["status"] == "ready":
            info["status"] = "completed" if info["matched"] == info["checked"] else "failed"
        elif info["status"] != "disabled" and (mode == "required" or info["status"] != "missing"):
            incomplete = True
    for key, row in coverage.items():
        row["status"] = _coverage_status(row, chosen.states[key], tools.get(row["tool"]))
    status = "completed"
    if incomplete:
        status = "incomplete"
    elif not tools:
        status = "not_applicable"
    elif any(r["status"] in ("incomplete", "not_checked") for r in coverage.values()):
        status = "partial" if any(t["checked"] for t in tools.values()) else "not_checked"
    return dict(ruleset=RULESET_VERSION, mode=mode, tools=tools, diagnostics=issues, skipped=skipped,
                selection=description, overrides=overrides, coverage=coverage, status=status,
                errors=errors, exit_code=2 if incomplete else int(bool(issues)))
