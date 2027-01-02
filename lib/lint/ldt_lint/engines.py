"""用标准输入检查一份文本。只返回位置和规则，不带出原文和子进程的报错内容。"""
import json
import os
from pathlib import Path
import re
import subprocess

from . import adapters, catalog, environment, strict_json


MESSAGES = {
    "MD042": "Markdown 链接目标为空",
    "F821": "Python 引用了未定义的名称",
    "invalid-syntax": "Python 语法错误",
    "key-duplicates": "YAML 映射内有重复键",
    "syntax": "YAML 语法错误",
    "SC2086": "变量展开未加双引号，需核对是否有意拆词或匹配文件名",
}
YAML_LINE = re.compile(r"stdin:([0-9]+):([0-9]+): \[error\] .* \((key-duplicates|syntax)\)")


class PartialResult(RuntimeError):
    """工具给出了有效诊断，但语法错误阻止了完整检查。"""

    def __init__(self, reason, status, diagnostics):
        super().__init__(reason)
        self.status = status
        self.diagnostics = diagnostics


def _run(tool, executable, args, text="", code=None):
    executable = Path(executable)
    if tool not in environment.VERSIONS or not executable.is_absolute():
        raise RuntimeError("需要已知工具的绝对路径")
    # yamllint 即使给了 -d 也会从工作目录向上找配置。用受信的文件系统根目录运行。
    root = executable.anchor
    env = {"HOME": root, "PATH": os.defpath, "PYTHONUTF8": "1", "PYTHONNOUSERSITE": "1",
           "PYTHONDONTWRITEBYTECODE": "1"}
    if os.name == "nt":
        env["SystemRoot"] = os.environ["SystemRoot"]
    try:
        done = subprocess.run([*environment.launch(tool, executable, code), *args], input=text, encoding="utf-8", capture_output=True,
                              timeout=10, cwd=root, env=env)
    except subprocess.TimeoutExpired:
        raise RuntimeError("%s 运行超时" % tool) from None
    except (OSError, ValueError, subprocess.SubprocessError):
        raise RuntimeError("%s 无法启动或读取结果" % tool) from None
    if done.stderr.strip() or done.returncode not in (0, 1):
        raise RuntimeError("%s 运行异常，退出码 %d" % (tool, done.returncode))
    return done.returncode, done.stdout


def version(tool, executable):
    status, output = _run(tool, executable, ["--version"])
    prefix = "version:" if tool == "shellcheck" else tool
    match = re.search(r"^%s ([0-9]+\.[0-9]+\.[0-9]+)$" % prefix, output, re.M)
    if status or not match:
        raise RuntimeError("%s 没有返回可识别的版本" % tool)
    return match.group(1)


def _position(value):
    if value is not None and (type(value) is not int or value < 1):
        raise ValueError
    return value


def _native(tool, row):
    """提取原生编号、位置和级别，不转发工具可能带出的文件名或原文。"""
    if tool == "yamllint":
        match = YAML_LINE.fullmatch(row)
        if not match:
            raise ValueError
        return match[3], int(match[1]), int(match[2]), "error"
    if tool == "rumdl":
        return row["rule"], row.get("line"), row.get("column"), row.get("severity")
    if tool == "ruff":
        location = row.get("location")
        if location is None:
            return row["code"], None, None, row.get("severity")
        return row["code"], location.get("row"), location.get("column"), row.get("severity")
    code = row["code"]
    if type(code) is not int or not 1000 <= code <= 9999 or row["level"] not in ("error", "warning", "info", "style"):
        raise ValueError
    return f"SC{code}", row.get("line"), row.get("column"), row["level"]


def _parse(plan, output, status):
    if plan.tool == "yamllint":
        rows = output.splitlines()
    else:
        rows = json.loads(output, object_pairs_hook=strict_json.unique_keys, parse_constant=strict_json.reject_constant)
    if not isinstance(rows, list) or bool(rows) != bool(status):
        raise ValueError

    diagnostics = []
    incomplete = None
    for row in rows:
        code, line, column, severity = _native(plan.tool, row)
        if severity not in (None, "error", "warning", "info", "style"):
            raise ValueError
        line, column = _position(line), _position(column)
        try:
            rule_id = plan.resolve(code, severity)
        except RuntimeError as exc:
            # 语法错误可以出现在有效发现之前或之后，仍须读完其余诊断。
            incomplete = str(exc)
            continue
        if rule_id is not None:
            diagnostics.append(dict(rule_id=rule_id, code=code, line=line, column=column, severity=severity,
                                    message=MESSAGES.get(code, "ShellCheck 解析脚本或指令时发现错误")))
    if incomplete:
        raise PartialResult(incomplete, status, diagnostics)
    return diagnostics


def check(tool, executable, text, dialect=None, *, plan=None):
    """按选用规则生成调用。ShellCheck 只命中其他规则时可返回 (1, [])。"""
    if plan is None:
        plan = adapters.compile_rules(catalog.compare()["common"]).get(tool)
    if plan is None or plan.tool != tool or tool not in environment.VERSIONS:
        raise RuntimeError("检查器未登记或与规则不符")
    status, output = _run(tool, executable, plan.arguments(dialect), text)
    try:
        return status, _parse(plan, output, status)
    except (AttributeError, KeyError, ValueError, TypeError, RecursionError):
        raise RuntimeError("%s 的诊断与退出码不符或格式无法识别" % tool) from None
