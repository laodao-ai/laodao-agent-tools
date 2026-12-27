"""几次使用合起来看：参考文件读过几次，自带脚本和说明里写的命令成了几次，同一件事反复跑了几轮。

每次使用先取出要数的事实，再合起来。这里不认任何一家 Agent 的格式。
"""
import fnmatch
import os
import re

import checkup_common as common
import checkup_find as find
import checkup_markdown as markdown
import checkup_records as records
import checkup_shell as shell

# 用过这么多次，才说「每次都读」「从来没读」。
FEWEST_USES = 3
# 在这么多次使用里失败过，才说命令跑不通。
FEWEST_FAILED_USES = 2
# 用过的次数不到这个数，这几条规则不会报。算参考分时，不到就算没查。
USES_NEEDED = {"run-reference-use": FEWEST_USES, "run-command-fails": FEWEST_FAILED_USES}
# 一次使用里跑了这么多轮，才列出来。
MANY_ROUNDS = 3
NOT_REFERENCES = ("evals", "tests", "test", "scripts", "assets")
NOT_REFERENCE_RE = re.compile(r"^(licen[sc]e|notice|copying|readme|changelog|third[-_]?party)", re.I)
# 这些命令以非 0 退出是正常的回答，不是失败。
ANSWERS_BY_EXIT_CODE = shell.SEARCHERS | {"diff", "cmp", "test", "["}
CHECK_RE = re.compile(r"(?:^|[-_:/.])(?:tests?|lint|check|verify|validate|typecheck|build|pytest|tsc|vet)(?:$|[-_:/.])", re.I)
# 看状态、看内容、打印和控制流程的命令，跑几遍都不算反复验证。
NOT_ROUNDS = set(shell.READERS) | shell.COUNTERS | shell.CLOSERS | ANSWERS_BY_EXIT_CODE | {
    "git", "cd", "ls", "find", "pwd", "echo", "printf", "sleep", "true", "set", "wait", "kill", "export", "mkdir", "rm", "cp", "mv", "touch"}
PROGRAM_RE = re.compile(r"[A-Za-z][\w.+-]*$")
ASSIGNMENT_RE = re.compile(r"[A-Za-z_]\w*\+?=")


# ── 说明里写的 ──────────────────────────────────────────

def reference_files(target):
    """干活时可能要读的参考文件。脚本、模板、评测和给人看的文档不算。"""
    return sorted(path for path in target.files if path != "SKILL.md" and "/." not in "/" + path
                  and path.split("/")[0] not in NOT_REFERENCES and path.lower().endswith((".md", ".txt", ".rst"))
                  and not NOT_REFERENCE_RE.match(os.path.basename(path)))


def documented_commands(target):
    """说明里写的命令：{(程序, 参数…): 位置}。占位符之后的不要。只有程序名、没有参数的不算，分不清是不是命令。"""
    found = {}
    for path in ["SKILL.md"] + reference_files(target):
        try:
            with open(os.path.join(target.directory, path), encoding="utf-8") as handle:
                text = handle.read()
        except (OSError, UnicodeDecodeError):
            continue
        for number, line in markdown.code_lines(text):
            line = re.sub(r"<[^<>\n]+>|\[[^\[\]\n]+\]|…|\.\.\.", shell.UNKNOWN, line)
            try:
                commands = shell.analyze(line, "/").commands
            except (shell.ParseFailure, RecursionError):
                continue
            for command in commands:
                words = words_of(command)
                known = next((index for index, word in enumerate(words) if shell.UNKNOWN in word), len(words))
                if known >= 2 and PROGRAM_RE.match(words[0]) and words[0] not in ANSWERS_BY_EXIT_CODE:
                    found.setdefault(tuple(words[:known]), common.place(path, number))
    return found


def words_of(command):
    """一条命令的各个词。开头的赋值和套在外面的 sudo、env 去掉，看不出值的部分用占位符。"""
    words = ["".join(text if kind == "plain" else shell.UNKNOWN for text, kind in word) for word in command.words]
    while words and (ASSIGNMENT_RE.match(words[0]) or words[0] in shell.KEYWORDS | shell.WRAPPERS):
        words = words[1:]
    return [os.path.basename(words[0])] + words[1:] if words else []


def matches(documented, words):
    """跑的命令是不是照说明里这一条写的：程序相同，说明里的参数按先后都在。"""
    if words[:1] != list(documented[:1]):
        return False
    rest = iter(words[1:])
    return all(any(word == other for other in rest) for word in documented[1:])


# ── 一次使用 ───────────────────────────────────────────

def facts_of(run, use, documented):
    """一次使用里要数的事实。用完就可以放掉整份记录。"""
    facts = {
        "agent": run["agent"], "started": run["started"],
        "read": sorted(path for path, entry in use.reads.items() if any(how["extent"] != "搜索" for how in entry["how"])),
        "unclear": bool(use.unclear or run["agents_sent"]),
        "scripts": [dict(entry, retried=was_retried(entry)) for entry in use.scripts.values()],
        "commands": [], "seen": 0, "known": 0, "rounds": [],
        "image_rounds": len(run["image_rounds"]["rounds"]),
    }
    done = {}
    for order, (call, command, words, own) in enumerate(commands_in(use)):
        status = status_of(call, command)
        facts["seen"] += 1
        facts["known"] += status is not None
        for one in documented:
            if own is None and matches(one, words):
                facts["commands"].append({"command": one, "status": status, "record_line": call.line})
        key = own or same_thing(words)
        if key:
            done.setdefault(key, []).append(call)
    changes = [call.line for call in use.record.calls.values()
               if call.kind == records.WRITE or call.analysis and call.analysis.writes_something]
    for key, calls in done.items():
        lines = sorted({call.line for call in calls})
        if len(lines) >= MANY_ROUNDS:
            idle = sum(not any(before <= line < after for line in changes) for before, after in zip(lines, lines[1:]))
            facts["rounds"].append({"what": key, "times": len(lines), "without_change": idle})
    return facts


def was_retried(entry):
    """失败以后，同一次使用里又跑了它。"""
    codes = [run["exit_code"] for run in entry["runs"]]
    return any(code for code in codes[:-1])


def commands_in(use):
    """逐条命令：(调用, 命令, 各个词, 自带脚本的路径或 None)。"""
    for call in use.record.calls.values():
        if not call.analysis:
            continue
        own = {}
        for action in call.analysis.actions:
            path = use.inside(action.path) if action.op == "exec" else None
            if path:
                own[id(action.command)] = path
        for command in call.analysis.commands:
            words = words_of(command)
            if words:
                yield call, command, words, own.get(id(command))


def status_of(call, command):
    if call.failed is None or call.background:
        return None
    return shell.exit_status(call.analysis.commands, command, not call.failed, call.exit_code, call.output)


def same_thing(words):
    """检查类的命令，参数不同也算同一件事，取开头几个词。别的命令要整条一样才算。"""
    if words[0] in NOT_ROUNDS:
        return None
    head = [word for word in words[:4] if not word.startswith("-") and shell.UNKNOWN not in word]
    if any(CHECK_RE.search(os.path.basename(word)) for word in head):
        return " ".join(head[:3])
    # 代码从标准输入传进去的，每次内容不一样。
    if shell.UNKNOWN in "".join(words) or "-" in words or len(words) < 2:
        return None
    return " ".join(words)


# ── 合起来 ────────────────────────────────────────────

def summarize(target, facts, documented):
    """facts 是 facts_of 的结果，都是同一个 Skill 的。"""
    return {
        "uses": len(facts), "agents": agent_counts(facts),
        "unclear_uses": sum(one["unclear"] for one in facts),
        "references": references(target, facts) if target.directory else None,
        "scripts": scripts(facts), "commands": commands(facts, documented),
        "repeated": repeated(facts),
    }


def agent_counts(facts):
    counts = {}
    for one in facts:
        entry = counts.setdefault(one["agent"], {"uses": 0, "commands": 0, "known": 0})
        entry["uses"] += 1
        entry["commands"] += one["seen"]
        entry["known"] += one["known"]
    return counts


def references(target, facts):
    rows = []
    for path in reference_files(target):
        read = [one for one in facts if any(path == name or fnmatch.fnmatch(path, name) for name in one["read"])]
        unclear = sum(one["unclear"] for one in facts if one not in read)
        rows.append({"path": path, "read_in": len(read), "maybe_in": unclear})
    return sorted(rows, key=lambda row: (-row["read_in"], row["path"]))


def scripts(facts):
    rows = {}
    for one in facts:
        for entry in one["scripts"]:
            row = rows.setdefault(entry["path"], {"path": entry["path"], "uses": 0, "times": 0, "succeeded": 0, "failed": 0,
                                                  "unknown": 0, "failed_in": 0, "retried_in": 0, "exit_codes": []})
            row["uses"] += 1
            row["times"] += entry["times"]
            row["succeeded"] += entry["exit_zero"]
            row["failed"] += entry["exit_nonzero"]
            row["unknown"] += entry["exit_unknown"]
            row["failed_in"] += bool(entry["exit_nonzero"])
            row["retried_in"] += entry["retried"]
            row["exit_codes"] = sorted(set(row["exit_codes"]) | {run["exit_code"] for run in entry["runs"] if run["exit_code"]})
    return sorted(rows.values(), key=lambda row: (-row["failed"], row["path"]))


def commands(facts, documented):
    rows = {}
    for one in facts:
        for item in one["commands"]:
            row = rows.setdefault(item["command"], {
                "command": " ".join(item["command"]), "place": documented[item["command"]],
                "times": 0, "succeeded": 0, "failed": 0, "unknown": 0, "failed_in": 0})
            row["times"] += 1
            row["unknown" if item["status"] is None else "failed" if item["status"] else "succeeded"] += 1
        for command in {item["command"] for item in one["commands"] if item["status"]}:
            rows[command]["failed_in"] += 1
    return sorted(rows.values(), key=lambda row: (-row["failed"], row["command"]))


def repeated(facts):
    rows = {}
    for one in facts:
        found = list(one["rounds"])
        if one["image_rounds"] >= MANY_ROUNDS:
            found.append({"what": "看图片和截图", "times": one["image_rounds"], "without_change": None})
        for item in found:
            row = rows.setdefault(item["what"], {"what": item["what"], "uses": 0, "most": 0, "without_change": item["without_change"]})
            row["uses"] += 1
            row["most"] = max(row["most"], item["times"])
            if item["without_change"] is not None and row["uses"] > 1:
                row["without_change"] += item["without_change"]
    return sorted(rows.values(), key=lambda row: (-row["uses"], -row["most"], row["what"]))


# ── 问题 ─────────────────────────────────────────────

def add_findings(report, summary):
    uses = summary["uses"]
    if summary["references"] and uses >= FEWEST_USES:
        always = [row["path"] for row in summary["references"] if row["read_in"] == uses]
        never = [row for row in summary["references"] if not row["read_in"]]
        if always:
            report.add_finding("run-reference-use", "每次都读", "用了 %d 次，每次都读了：%s。看要不要并进 SKILL.md" % (
                uses, find.some(always)), file=always[0], evidence=common.OBSERVED, files=always)
        # 有几次看不出读没读的，不说一次也没读。
        sure = [row["path"] for row in never if not row["maybe_in"]]
        if sure:
            report.add_finding("run-reference-use", "从来没读", "用了 %d 次，一次也没读：%s。也可能是还没碰到用得上的情况" % (
                uses, find.some(sure)), file=sure[0], evidence=common.OBSERVED, disposition=common.TO_VERIFY, files=sure)
    for row in summary["scripts"]:
        if row["failed_in"] >= FEWEST_FAILED_USES and row["failed"] >= row["succeeded"]:
            report.add_finding(
                "run-command-fails", row["path"], "自带脚本 %s 跑了 %d 次，失败 %d 次，退出码 %s，其中 %d 次使用里失败后又重跑。"
                "先看它打印了什么：可能是用错了，也可能是查出了问题" % (
                    row["path"], row["times"], row["failed"], "、".join(map(str, row["exit_codes"])), row["retried_in"]),
                file=row["path"], evidence=common.OBSERVED, disposition=common.TO_VERIFY)
    for row in summary["commands"]:
        if row["failed_in"] >= FEWEST_FAILED_USES and not row["succeeded"]:
            path, _, line = row["place"].rpartition(":")
            report.add_finding(
                "run-command-fails", row["command"], "说明里写的 `%s`，跑了 %d 次，看得出结果的 %d 次全都失败" % (
                    row["command"], row["times"], row["failed"]), file=path, line=int(line), evidence=common.OBSERVED)


# ── 给人看 ────────────────────────────────────────────

def text(summary, title):
    if not summary or summary["uses"] < 2:
        return []
    uses = summary["uses"]
    lines = ["", "%s（%d 次：%s）" % (title, uses, "，".join(
        "%s %d" % (agent, entry["uses"]) for agent, entry in summary["agents"].items()))]
    if uses < FEWEST_USES:
        lines.append("  次数太少，只列数，不下结论。")
    lines += references_text(summary) + scripts_text(summary) + commands_text(summary) + repeated_text(summary)
    for agent, entry in summary["agents"].items():
        if entry["commands"] and entry["known"] * 2 < entry["commands"]:
            lines.append("  %s 的 %d 条命令里，看得出成没成功的只有 %d 条，失败可能数少了" % (agent, entry["commands"], entry["known"]))
    return lines


def references_text(summary):
    rows = summary["references"]
    if rows is None:
        return ["  参考文件：只给了名字，不知道有哪些"]
    if not rows:
        return ["  参考文件：没有"]
    lines = ["  参考文件，几次使用里读过："]
    lines += ["    - %s：%d 次%s" % (row["path"], row["read_in"], "，另有 %d 次看不出" % row["maybe_in"] if row["maybe_in"] else "")
              for row in rows]
    return lines


def scripts_text(summary):
    if not summary["scripts"]:
        return ["  自带脚本：没有跑过"]
    return ["  自带脚本："] + ["    - %s：%d 次使用里跑了 %d 次，成功 %d，失败 %d%s，看不出 %d" % (
        row["path"], row["uses"], row["times"], row["succeeded"], row["failed"],
        "（%d 次使用里失败后又重跑）" % row["retried_in"] if row["retried_in"] else "", row["unknown"]) for row in summary["scripts"]]


def commands_text(summary):
    if not summary["commands"]:
        return ["  说明里写的命令：没有对上记录里的"]
    failed = [row for row in summary["commands"] if row["failed"]]
    lines = ["  说明里写的命令，记录里跑过 %d 条：" % len(summary["commands"])]
    lines += ["    - `%s`（%s）：跑了 %d 次，成功 %d，失败 %d，看不出 %d" % (
        row["command"], row["place"], row["times"], row["succeeded"], row["failed"], row["unknown"]) for row in failed]
    return lines + (["    - %s没看到失败" % ("其余的" if failed else "")] if len(failed) < len(summary["commands"]) else [])


def repeated_text(summary):
    if not summary["repeated"]:
        return ["  同一次使用里反复做 %d 轮以上的：没有" % MANY_ROUNDS]
    lines = ["  同一次使用里反复做 %d 轮以上的，算不算多余要看原因：" % MANY_ROUNDS]
    for row in summary["repeated"][:12]:
        idle = "" if not row["without_change"] else "，其中 %d 轮和上一轮之间没看到改过文件" % row["without_change"]
        lines.append("    - %s：%d 次使用里有，最多一次 %d 轮%s" % (
            records.excerpt(row["what"].replace(shell.UNKNOWN, "?"), length=100), row["uses"], row["most"], idle))
    return lines
