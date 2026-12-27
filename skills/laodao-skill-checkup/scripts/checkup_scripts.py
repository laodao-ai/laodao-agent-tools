"""查自带脚本在 Agent 手里能不能跑：会不会停下来等键盘输入，说明里写的参数脚本认不认。只读代码，不执行。"""
import re

import checkup_common as common
import checkup_markdown as markdown

SHELL_SUFFIXES = (".sh", ".bash", ".zsh")
JS_SUFFIXES = (".js", ".mjs", ".cjs", ".ts")
SHELL_WAIT_RE = re.compile(r"(?:^|[;&|({!]|\b(?:then|do|else|if|while|until))\s*(?:read\s+(?:-\w+\s+)*-\w*p\b|read\b[^\n|;]*<\s*/dev/tty)")
JS_WAIT_RE = re.compile(r"(?:\bfrom\s+|\brequire\(\s*|\bimport\(\s*)[\"'](?:inquirer|@inquirer/[\w-]+|prompts|enquirer|@clack/prompts)[\"']"
                        r"|\b(?:rl|readline|reader)\.question\(")
# 先看是不是终端、不是就走别的路的，不会停在那里。
CHECKS_TERMINAL_RE = re.compile(r"\bisatty\b|\bisTTY\b|\[\s+!?\s*-t\s+[01]\s")

CALL_RE = re.compile(r"(?<![\w.-])([\w.-]+\.py)\b[\"']?((?:\s[^|;&)#`\n]*)?)")
OPTION_RE = re.compile(r"(?<![\w-])--[A-Za-z][\w-]*")


def waiting_lines(suffix, text, facts):
    """停下来等键盘输入的行号。facts 是 Python 脚本的 ScriptFacts，别的脚本是 None。"""
    if CHECKS_TERMINAL_RE.search(text):
        return []
    if facts is not None:
        return facts.prompts
    pattern = SHELL_WAIT_RE if suffix in SHELL_SUFFIXES else JS_WAIT_RE if suffix in JS_SUFFIXES else None
    if pattern is None:
        return []
    return [number for number, line in enumerate(text.split("\n"), 1)
            if not line.lstrip().startswith(("#", "//", "*")) and pattern.search(line)]


def check_waits(report, scripts, facts):
    """scripts 是 [(路径, 后缀, 内容)]，只有干活时会直接跑的。文件名写着 template 的要复制出去改了才跑，不查。"""
    checked = [item for item in scripts if "template" not in item[0].split("/")[-1].lower()]
    for path, suffix, text in checked:
        lines = waiting_lines(suffix, text, facts.get(path))
        if lines:
            report.add_finding(
                "script-waits-for-input", "等输入", "第 %s 行停下来等键盘输入。看说明是让 Agent 运行它，还是只给人在终端里用" % (
                    "、".join(map(str, lines[:5]))), file=path, line=lines[0], lines=lines)
    report.add_completed("脚本等不等输入", "%d 个 Python、shell 和 JavaScript 脚本" % len(checked))


def documented_options(documents):
    """说明里的命令给 Python 脚本写了哪些参数：[(位置, 脚本的文件名, 参数)]。"""
    found = []
    for path, text in documents.items():
        for number, line in markdown.code_lines(text):
            if ".py" not in line:
                continue
            # $(…) 里是另一条命令；单独的 -- 后面是交给别的程序的。
            line = re.sub(r"\$\([^()]*\)", " ", line)
            for match in CALL_RE.finditer(line):
                given = re.split(r"\s--(?=\s|$)", match.group(2))[0]
                found += [(common.place(path, number), match.group(1), option) for option in OPTION_RE.findall(given)]
    return found


def check_options(report, documents, facts):
    """只查用 argparse 的 Python 脚本。参数可能定义在别的模块里，所以在全部自带脚本里找。"""
    known = {text for script in facts.values() for _, text in script.strings if text.startswith("--")} | {"--help"}
    missing, checked = {}, 0
    for place, name, option in documented_options(documents):
        scripts = [path for path in facts if path.split("/")[-1] == name]
        if len(scripts) != 1 or not facts[scripts[0]].fixed_options():
            continue
        checked += 1
        # argparse 认参数的简写，也会给开关参数配上 --no- 的写法。
        if not any(one.startswith(option) for one in known) and "--" + option[len("--no-"):] not in known:
            missing.setdefault((scripts[0], option), []).append(place)
    for (script, option), places in missing.items():
        path, _, line = places[0].rpartition(":")
        report.add_finding("undefined-option", "%s %s" % (script, option), "说明里给 %s 写了参数 %s，自带脚本里都没有它。共 %d 处：%s" % (
            script, option, len(places), "、".join(places[:4]) + ("等" if len(places) > 4 else "")),
            file=path, line=int(line), places=places)
    report.add_completed("说明里写的参数", "%d 处，只对得上用 argparse 的 Python 脚本" % checked)
