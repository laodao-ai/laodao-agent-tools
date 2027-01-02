#!/usr/bin/env python3
"""runs.py — 从会话记录里看一个 Skill 每次用到时花了多少、做了什么、用户接着说了什么。

用法：
  runs.py <Skill 目录或名字> [<记录> ...] [--independent] [--format json|text]
  runs.py <Skill 目录或名字> --last <几份> [--format json|text]
  runs.py <Skill 目录或名字> --missed <词> [<词> ...] [--format json|text]

只给 Skill 时不查会话，给记录时只分析指定文件。独立复查用 --independent，不能搜索。
--last 在本机找最近几份用过它的记录。--missed 在用户原话里找含这些词的地方，看那一轮有没有用它。
指定宿主记录目录时只在这些目录里找，未指定查找方式时分析最近 3 份。

确认载入后按次分段，到下次载入或用户下一轮请求为止。失败、结果未知、只读片段单列。
提到这个 Skill 的命令只列原文和整条的结果，不解析 Shell，也不数脚本跑了几次。
指定记录只有文件操作时仍保留整份供复核，不计入确认载入。是否做对要核对交付物。

只读记录和 Skill 目录，不写文件，不联网，不执行 Skill 的脚本。引用的内容都截短，像密钥的部分会盖住。

退出码：0 查完或未选用运行记录 | 2 没查完（记录读不了、有坏行，或给定的记录里没用到它），或参数错误（原因写在 stderr）
"""
import argparse
from itertools import groupby
import os
import re
import sys

# 本脚本会导入 checkup/ 里的模块。先关掉字节码缓存，才不会在 Skill 目录里生成文件。
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import checkup.records.agents as agents  # noqa: E402
import checkup.base.common as common  # noqa: E402
import checkup.records.find as find  # noqa: E402
import checkup.base.frontmatter as frontmatter  # noqa: E402
import checkup.base.secrets as secrets  # noqa: E402
import checkup.records.records as records  # noqa: E402
import checkup.base.usage as usage  # noqa: E402

LAST = 3
SAID_BEFORE = 2
STEPS_IN_TEXT = 60
COMMANDS_IN_TEXT = 30
YES, NO, UNKNOWN = "是", "否", "看不出"

ACTIVITIES = (
    ("thinking", "思考"),
    ("writing", "写文件（模型生成内容的时间）"),
    ("commands", "跑命令"),
    ("reading", "读资料"),
    ("images", "看图片和截图"),
    ("reply", "写回复"),
    ("agents", "派子代理"),
    ("other_tools", "其他工具"),
    ("waiting", "等用户或后台消息"),
)


# ── 用时和用量 ─────────────────────────────────────────

def token_totals(record):
    """record 是整份记录或其中一段，里面没有用量时返回 None。某一项没有时，那一项是 None，不填 0。"""
    if not record.has_usage():
        return None

    def total(key):
        values = [item[key] for item in record.usage.values() if key in item]
        return sum(values) if values else None

    parts = {"uncached": total("uncached"), "cache_read": total("cache_read"), "cache_write": total("cache_write")}
    return {"output": total("output"), "input": sum(value or 0 for value in parts.values()), "input_parts": parts}


def time_breakdown(record):
    """把整段时间切成相邻两个事件之间的小段，每段归给后一个事件所属的活动。各类相加等于总用时。
    例外：还有调用没返回时用户插话，这一段归给那次调用。一直没返回的不算，多半是被打断了。"""
    seconds = {name: 0.0 for name, _ in ACTIVITIES}
    timing = {}
    events = record.events
    returned = {id(event.call) for event in events if event.kind == "result"}
    running = []
    for before, event in zip(events, events[1:]):
        if before.kind == "call" and id(before.call) in returned:
            running.append(before.call)
        elif before.kind == "result" and before.call in running:
            running.remove(before.call)
        gap = (event.at - before.at).total_seconds()
        if event.kind == "call":
            activity = event.call.generation_activity()
            timing.setdefault(id(event.call), [0.0, 0.0])[0] += gap
        elif event.kind == "result":
            activity = event.call.run_activity()
            if activity != "waiting":   # 等用户的时间不算这一步慢
                timing.setdefault(id(event.call), [0.0, 0.0])[1] += gap
        elif event.kind == "user" and running:
            activity = running[-1].run_activity()
            if activity != "waiting":
                timing.setdefault(id(running[-1]), [0.0, 0.0])[1] += gap
        else:
            activity = {"thinking": "thinking", "reply": "reply"}.get(event.kind, "waiting")
        seconds[activity] += gap
    total = (events[-1].at - events[0].at).total_seconds() if events else 0.0
    activities = [{"activity": name, "name": label, "seconds": round(seconds[name], 1),
                   "share": round(seconds[name] / total, 3) if total else 0.0}
                  for name, label in ACTIVITIES if seconds[name] > 0]
    activities.sort(key=lambda item: -item["seconds"])
    return total, activities, timing


def image_rounds(record):
    """连着看图算一批，中间一有别的工具调用就算下一批。"""
    rounds = []
    current = None
    for event in record.events:
        at, kind, call = event.at, event.kind, event.call
        is_image = call is not None and call.is_image_read()
        if kind == "call" and is_image:
            if current is None:
                current = {"start": at, "end": at, "count": 0}
                rounds.append(current)
            current["count"] += 1
        elif kind == "call" or kind == "reply":
            current = None
        if current is not None and kind in ("call", "result", "thinking") and (is_image or kind == "thinking"):
            current["end"] = at
    if not rounds:
        return {"rounds": [], "first_to_last_seconds": 0.0}
    start = record.start()
    return {
        "rounds": [{"at_seconds": round((r["start"] - start).total_seconds(), 1), "images": r["count"],
                    "seconds": round((r["end"] - r["start"]).total_seconds(), 1)} for r in rounds],
        "first_to_last_seconds": round((rounds[-1]["end"] - rounds[0]["start"]).total_seconds(), 1),
    }


def step_list(record, timing):
    """这一段里模型一步步做了什么。"""
    start = record.start()
    listed = []
    for step in record.steps:
        item = step.as_dict(start, records.WORDS_LENGTH)
        if step.call:
            generate, run = timing.get(id(step.call), (0.0, 0.0))
            item.update({"tool": step.call.name, "label": step.call.label(), "activity": step.call.generation_activity(),
                         "is_image": step.call.is_image_read(), "failed": step.call.failed,
                         "exit_code": step.call.exit_code,
                         "generate_seconds": round(generate, 1), "run_seconds": round(run, 1)})
        listed.append(item)
    return listed


def shorten(steps, limit):
    """返回 (开头的, 省略了几步, 结尾的)。"""
    if len(steps) <= limit:
        return steps, 0, []
    head = limit * 2 // 3
    return steps[:head], len(steps) - limit, steps[head - limit:]


# ── 每一次使用 ─────────────────────────────────────────

def is_this_version(load, target):
    """返回 (是不是这一版, 凭什么这么说)。

    正文相同也可能只改了脚本。记录里写的路径不授予包外读取权限，
    只在被查目录内核对当时载入的文件是否动过、与目标是否相同。"""
    if load is None or target.directory is None:
        return UNKNOWN, ""
    body = same_body(load, target)
    if body == NO:
        return NO, "正文不同"
    said = "正文相同，" if body == YES else ""
    if load.base and not records.within_directory(target.directory, load.base):
        return UNKNOWN, said + "载入目录不在被查 Skill 范围内，未读取包外文件"
    try:
        loaded = records.working_files(load.base) if load.base else {}
        if "SKILL.md" not in loaded or load.at is None:
            return UNKNOWN, said + "当时载入的目录找不到，别的文件改没改过不知道"
        if records.touched_after(load.base, loaded.values(), load.at):
            return UNKNOWN, said + "当时载入的目录后来动过，别的文件改没改过不知道"
        changed = records.different_files(loaded, records.working_files(target.directory))
    except OSError:
        return UNKNOWN, said + "比较版本时有文件受限或读不了"
    if changed:
        return NO, "%s%d 个文件不同：%s%s" % (said, len(changed), "、".join(changed[:3]), " 等" if len(changed) > 3 else "")
    return YES, "当时载入的文件没动过，和被查目录里的一样"


# 宿主载入正文时会换掉的：参数、自带的变量、先跑一遍再把输出填进来的命令。
REPLACED_ON_LOAD = re.compile(r"\$\d|\$ARGUMENTS|\$\{CLAUDE_|!`")


def same_body(load, target):
    """载入的正文和被查目录里的比。记录里没有正文，或正文里有载入时会被换掉的变量，就看不出。"""
    if not load.text or not target.skill_text:
        return UNKNOWN
    try:
        body = frontmatter.split_document(target.skill_text)[1]
    except frontmatter.Missing:
        return UNKNOWN
    text = load.text
    if load.with_frontmatter:
        # 有的宿主在读出来的内容前面加几行说明，从 frontmatter 开始取。
        try:
            text = frontmatter.split_document(text[max(text.find("---\n"), 0):])[1]
        except frontmatter.Missing:
            pass
    loaded, body = ("\n".join(line.rstrip() for line in text.split("\n")).strip() for text in (text, body))
    # 正文没写参数放哪时，宿主把参数接在末尾。参数可能有好几行。
    if loaded == body or loaded.startswith(body) and re.match(r"\n+ARGUMENTS:", loaded[len(body):]):
        return YES
    return UNKNOWN if load.how == find.BY_READING or REPLACED_ON_LOAD.search(body) else NO


def find_spans(record, use, target):
    """同一行并发载入的调用共享后续步骤，时间和用量只计算一次。"""
    loads = find.uses_in(record, use, target)
    if not loads:
        return [([], record, None)] if use.touched() else []
    groups = [list(group) for _, group in groupby(loads, key=lambda load: load.line)]
    turns = [item for item in record.utterances if item.starts_turn]
    found = []
    for index, group in enumerate(groups):
        load = group[0]
        answer = next((turn for turn in turns if turn.line > load.line), None)
        end = answer.line if answer else float("inf")
        if index + 1 < len(groups) and groups[index + 1][0].line < end:
            end, answer = groups[index + 1][0].line, None
        found.append((group, records.Slice(record, load.line, end), answer))
    return found


def spoken(item):
    return {"record_line": item.line, "who": item.speaker, "text": records.excerpt(item.text, length=records.WORDS_LENGTH)} if item else None


def source_reads(record, use):
    """读源码的位置和当时的请求在哪行。为什么读，要看请求的原话和前后步骤。"""
    places = use.source_places()
    starts = {call.line: call.at for call, _ in use.source_calls.values()}
    for place in places:
        # 有的宿主在命令结束时才写记录，期间的插话不能解释这次读取。
        line, start = place["record_line"], starts[place["record_line"]]
        request = next((item for item in reversed(record.utterances)
                        if item.line <= line and not (start and item.at and item.at > start)), None)
        place["request_line"] = request.line if request else None
    return places


def describe(record, group, part, answer, whole_use, target):
    """一段可独立核对的记录。"""
    load = group[0] if group else None
    use = whole_use if part is record else records.SkillUse(part, target, whole_use.roots)
    total, activities, timing = time_breakdown(part)
    waiting = sum(item["seconds"] for item in activities if item["activity"] == "waiting")
    line = load.line if load else float("inf")
    said = next((item for item in reversed(record.utterances) if item.line <= line), None) if load else next(iter(record.utterances), None)
    earlier = [item for item in reversed(record.utterances) if said and item.line < said.line][:SAID_BEFORE]
    steps = step_list(part, timing)
    this_version, why = is_this_version(load, target)
    if any((other.base, other.text) != (load.base, load.text) for other in group[1:]):
        this_version, why = UNKNOWN, "同一行载入了多份不同或无法比对的内容，无法分别归属后续操作"
    interrupted = [line for line in record.interrupted if part is record or part.first <= line < part.last]
    return {
        "agent": record.agent, "record": record.path, "record_line": load.line if load else None, "started": find.local_time(part.start()),
        "load_status": "loaded" if load else "unconfirmed", "load_count": len(group),
        "how": load.how if load else "仅见文件操作，未确认载入", "this_version": this_version,
        "version_reason": why, "interrupted": bool(interrupted),
        "said": spoken(said), "said_before": [spoken(item) for item in earlier], "next_said": spoken(answer),
        "active_seconds": round(total - waiting, 1) if part.events else None,
        "waiting_seconds": round(waiting, 1) if part.events else None, "time_by_activity": activities,
        "tool_calls": len(part.calls), "tokens": token_totals(part), "missing": record.missing, "models": sorted(record.models),
        "agents_sent": sum(call.kind == records.AGENT for call in part.calls.values()), "images": image_rounds(part),
        "found_at": sorted(use.roots), "files_read": sorted(use.reads.values(), key=lambda entry: entry["path"]),
        "source_read_places": source_reads(record, use), "commands": use.commands,
        "writes": use.writes, "steps": steps,
    }


def analyze(report, target, paths, elsewhere):
    """elsewhere 是 {记录: 算在别的记录里的载入在哪几行}，这几次不再列。"""
    runs, events = [], []
    for path in paths:
        if secrets.is_secret_file(path):
            report.add_unverified("运行记录", "跳过受限文件", file=path, blocks_pass=True)
            continue
        try:
            if agents.is_event_stream(path):
                report.add_unverified("运行记录", "这是命令行输出的过程文件，不是会话记录，用量不全，没有读。"
                                      "评测的会话记录在同一个保留目录的 config/projects/ 下", file=path, blocks_pass=True)
                continue
            reader = agents.reader_of(path)
            if reader and reader.is_old_format(path):
                report.add_unverified("运行记录", "%s 旧格式，读不了" % reader.NAME, file=path, blocks_pass=True)
                continue
            record = reader.read(path) if reader else None
        except OSError as exc:
            report.add_unverified("运行记录", "记录读不了：%s" % exc.strerror, file=path, blocks_pass=True)
            continue
        if record is None or not (record.events or record.calls or record.skill_loads):
            report.add_unverified("运行记录", "认不出是哪家 Agent 的记录，或里面没有会话内容。支持 %s"
                                  % "、".join(item.NAME for item in agents.READERS), file=path, blocks_pass=True)
            continue
        if not record.events:
            report.add_unverified("记录时间", "缺少时间戳，只按行号核对动作，不能计算用时", file=path)
        if record.bad_lines:
            report.add_unverified("运行记录", "有 %d 行解析不了，数字可能偏小" % len(record.bad_lines), file=path, line=record.bad_lines[0], blocks_pass=True)
        whole_use = records.SkillUse(record, target)
        counted = elsewhere.get(path, ())
        loads = [event for event in find.load_events(record, whole_use, target) if event["line"] not in counted]
        events.extend(dict(event, record=path) for event in loads)
        spans = [span for span in find_spans(record, whole_use, target) if not span[0] or span[0][0].line not in counted]
        # 只探看入口片段或尝试载入时，没有可归给该 Skill 的执行段。
        if (loads and not any(event["status"] == "loaded" for event in loads)
                and not whole_use.touched() - {"SKILL.md"}):
            spans = []
        if not spans:
            reason = "没有确认载入" if loads else "记录里没用到"
            report.add_unverified("运行记录", f"{reason} {target.name}", file=path, blocks_pass=True)
        for group, part, answer in spans:
            runs.append(describe(record, group, part, answer, whole_use, target))
        confirmed = sum(len(group) for group, _, _ in spans)
        report.add_completed("运行记录", f"{path}，确认载入 {confirmed} 次，记录片段 {len(spans)} 段")
    report.add_not_checked("脚本运行时自己写了什么", "记录里只看得到命令的原文，和写文件工具写了哪里")
    return runs, events


# ── 给人看 ────────────────────────────────────────────

def wan(number):
    return "记录里没有" if number is None else "%.1f 万" % (number / 10000.0) if number >= 10000 else str(number)


def duration(seconds):
    if seconds is None:
        return "未知"
    return "%d 秒" % round(seconds) if seconds < 120 else "%.1f 分钟" % (seconds / 60)


def step_lines(steps):
    lines = []
    images = []

    def close_images():
        if images:
            names = "、".join(step["label"].split(" ", 1)[-1] for step in images[:4])
            lines.append("    第 %d 秒 [模型] 看图 %d 张：%s%s" % (images[0]["at_seconds"] or 0, len(images), names,
                                                       " 等" if len(images) > 4 else ""))
            images.clear()

    for step in steps:
        if step.get("is_image"):
            images.append(step)
            continue
        close_images()
        lines.append("    第 %d 秒 [%s] %s%s" % (step["at_seconds"] or 0, step["who"], step["what"],
                                              failed_text(step)))
    close_images()
    return lines


def failed_text(step):
    if not step.get("failed"):
        return ""
    return "（退出码 %d）" % step["exit_code"] if step["exit_code"] else "（报错）"


def source_read_text(place):
    files = "、".join("%s（%s）" % (item["path"], item["extent"]) for item in place["files"])
    request = "第 %d 行请求" % place["request_line"] if place["request_line"] else "未见请求"
    return "第 %d 行 %s，%s" % (place["record_line"], files, request)


def command_lines(commands):
    """没见到不等于没执行，所以把怎么找的也写上。"""
    how = "只按文字找，路径藏在变量里的可能漏"
    if not commands:
        return ["- 没见到提到它的命令。%s" % how]
    lines = ["- 提到它的命令 %d 条。%s：" % (len(commands), how)]
    for command in commands[:COMMANDS_IN_TEXT]:
        if command["exit_code"] is not None:
            ended = "退出码 %d" % command["exit_code"]
        else:
            ended = {True: "报错，没写退出码", False: "没报错，没写退出码", None: "结果未知"}[command["failed"]]
        mentions = "、".join(item["path"] + ("（只按文件名认）" if item["matched_by"] == records.BY_NAME else "")
                            for item in command["mentions"])
        lines.append("    第 %d 行，%s%s，提到 %s：%s" % (
            command["record_line"], "后台运行，" if command["background"] else "", ended, mentions,
            command["command"].replace("\n", "\n      ")))
    if len(commands) > COMMANDS_IN_TEXT:
        lines.append("    另有 %d 条没列，--format json 有全部" % (len(commands) - COMMANDS_IN_TEXT))
    return lines


WRITE_LABEL = {"succeeded": "往它的目录里写", "failed": "写入失败", "unknown": "写入结果未知"}


def write_lines(writes):
    if not writes:
        return ["- 用写文件的工具往它的目录里写：没见到"]
    return ["- %s：%s（第 %d 行）" % (WRITE_LABEL[write["status"]], write["path"], write["record_line"]) for write in writes]


def run_text(number, run):
    tokens, images = run["tokens"] or {"output": None, "input": None}, run["images"]["rounds"]
    where = ":%d" % run["record_line"] if run["record_line"] else ""
    how = run["how"]
    if run["load_count"] > 1:
        how += f"（同一行载入 {run['load_count']} 次，共用一段记录）"
    lines = ["", "══ 第 %d 次：%s，%s，%s" % (number, run["started"] or "时间不明", run["agent"], how),
             "- 记录：%s%s" % (run["record"], where),
             "- 是这一版：%s%s。Skill 在 %s" % (run["this_version"], "，" + run["version_reason"] if run["version_reason"] else "", "、".join(run["found_at"]) or "记录里没写"),
             "- 用时 %s，另外等用户 %s；工具调用 %d 次；输出 %s token，读入 %s token；看图 %d 张，分 %d 轮" % (
                 duration(run["active_seconds"]), duration(run["waiting_seconds"]), run["tool_calls"], wan(tokens["output"]), wan(tokens["input"]),
                 sum(item["images"] for item in images), len(images)),
             "- 时间花在：" + "、".join("%s %s" % (item["name"], duration(item["seconds"])) for item in run["time_by_activity"] if item["seconds"] >= 1)]
    if run["missing"]:
        lines.append("- 这份记录里没有：%s" % "；".join(run["missing"]))
    if run["interrupted"]:
        lines.append("- 被用户打断，完成情况待核实。最后一条消息的用量可能没记全，输出 token 会偏小")
    if run["agents_sent"]:
        lines.append("- 派了 %d 次子代理，它们的用时和 token 在另外的记录里，没算进来" % run["agents_sent"])
    for title, said in (("要它做什么", run["said"]), *(("更早说的", item) for item in run["said_before"]), ("下一轮请求", run["next_said"])):
        if said:
            lines.append("- %s（%s，第 %d 行）：%s" % (title, said["who"], said["record_line"], said["text"]))
    docs = [entry["path"] for entry in run["files_read"] if entry["kind"] != "source"]
    lines.append("- 读了它的文档和资产：%s" % ("、".join("整个目录" if path == "." else path for path in docs) or "没见到"))
    lines.append("- 读了它的源码：%s" % ("；".join(map(source_read_text, run["source_read_places"])) or "没见到"))
    lines += command_lines(run["commands"]) + write_lines(run["writes"])
    if run["this_version"] == NO:
        return lines + ["- 步骤，共 %d 步：不是这一版，没有列。--format json 有全部" % len(run["steps"])]
    head, omitted, tail = shorten(run["steps"], STEPS_IN_TEXT)
    lines.append("- 步骤，共 %d 步：" % len(run["steps"]))
    return lines + step_lines(head) + (["    …… 省略 %d 步，--format json 有全部" % omitted] if omitted else []) + step_lines(tail)


DIRECTORY_OPTIONS = {"claude-code": "--projects-dir", "codex": "--codex-dir", "antigravity": "--antigravity-dir"}


def record_selection(parser, args):
    """先确定是否允许搜索。空目录列表只有在明确要求搜索时才代表宿主的默认位置。"""
    given = [(reader, getattr(args, "directory_" + reader.KEY)) for reader in agents.READERS]
    directories = [(reader, folder) for reader, folder in given if folder is not None]
    if not directories and args.last is None and not args.missed:
        return ("specified" if args.records else "none"), []
    if args.independent:
        parser.error("--independent 不能与 --last、--missed 或宿主记录目录一起使用")
    if args.records:
        parser.error("指定记录文件时不能再给 --last、--missed 或宿主记录目录")
    if args.last is not None and args.last < 1:
        parser.error("--last 要写 1 以上的数")
    if args.missed and not all(word.strip() for word in args.missed):
        parser.error("--missed 的词不能是空的")
    for _, folder in directories:
        if not os.path.isdir(folder):
            parser.error("记录目录不存在：%s" % folder)
    return ("missed" if args.missed else "search"), [(reader, os.path.abspath(folder)) for reader, folder in directories]


def main():
    parser = argparse.ArgumentParser(description="从会话记录里看一个 Skill 每次用到时花了多少、做了什么、用户接着说了什么。",
                                     allow_abbrev=False, epilog="退出码 0 查完或未选用运行记录，2 没查完或参数错误。")
    parser.add_argument("skill", help="Skill 目录，或 Skill 名。给目录时会比较载入的是不是这一版")
    parser.add_argument("records", nargs="*", help="只分析这些会话记录。只给 Skill 时不查历史")
    parser.add_argument("--independent", action="store_true", help="独立复查，可指定记录文件，禁止搜索本机历史")
    parser.add_argument("--target-version", metavar="版本", help="被查 Skill 的版本标识，合并报告时须与源稿版本相同，不证明某次使用属于本版")
    search = parser.add_mutually_exclusive_group()
    search.add_argument("--last", type=int, metavar="几份", help="查找并分析最近几份记录。只指定宿主记录目录时查最近 %d 份" % LAST)
    search.add_argument("--missed", nargs="+", metavar="词", help="在用户原话里找含这些词的地方，看那一轮有没有用它。不分大小写，不看空格")
    for reader in agents.READERS:
        parser.add_argument(DIRECTORY_OPTIONS[reader.KEY], dest="directory_" + reader.KEY, metavar="目录",
                            help="%s 的记录在哪，缺省 %s。指定了就只找指定的几家" % (reader.NAME, reader.DEFAULT_DIR))
    parser.add_argument("--format", choices=("json", "text"), default="json", help="输出格式，缺省 json")
    args = parser.parse_intermixed_args()
    mode, directories = record_selection(parser, args)
    try:
        target = records.SkillTarget(args.skill)
    except ValueError as exc:
        parser.error(str(exc))
    report = common.Report("runs.py")
    sections = {"skill": {"name": target.name, "directory": target.directory}}
    if args.target_version is not None:
        sections["skill"]["version"] = args.target_version
    if mode in ("search", "missed") and not directories:
        directories = [(reader, os.path.expanduser(reader.DEFAULT_DIR)) for reader in agents.READERS]
        for name, folder, count in agents.unsupported_here():
            report.add_not_checked("%s 的记录" % name, "%s 下有 %d 份，没有读它的模块" % (folder, count))
    lines = ["独立复查，不搜索本机历史。"] if args.independent else []
    if mode == "none":
        selected_count = 0
        sections.update(found=[], runs=[])
        report.add_not_checked("运行记录", "未指定记录文件，也未要求搜索本机历史")
    elif mode == "missed":
        selected_count = None
        sections["hits"] = find.find_missed(report, directories, target, args.missed)
        lines += find.missed_text(sections["hits"])
    else:
        distinct, elsewhere = {}, {}
        for path in args.records:
            distinct.setdefault(find.identity(path), path)
        paths = list(distinct.values())
        if mode == "search":
            sections["found"], elsewhere = find.find_uses(report, directories, target)
            paths = [item["record"] for item in sections["found"][:args.last or LAST]]
            lines.append("本机用过它的记录 %d 份，分析最近 %d 份" % (len(sections["found"]), len(paths)))
            lines += ["- %s　%s，%d 次，最后一次 %s%s" % (item["record"], item["agent"], item["times"], item["last_used"] or "时间不明",
                                                "，合并了 %d 份续接时抄出的记录" % item["merged_copies"] if item["merged_copies"] else "")
                      for item in sections["found"][:20]]
        selected_count = len(paths)
        sections["runs"], sections["load_events"] = analyze(report, target, paths, elsewhere)
        for event in sections["load_events"]:
            if event["status"] != "loaded":
                lines.append(f"- {event['record']}:{event['line']}　{event['how']}　{usage.LOAD_STATES[event['status']]}")
        for number, run in enumerate(sections["runs"], 1):
            lines += run_text(number, run)
    sections["record_scope"] = {"mode": mode, "independent": args.independent, "selected_count": selected_count}
    result = report.as_dict(**sections)
    if mode == "none":
        result["status"] = "未选用运行记录"
    else:
        result["record_review"] = usage.review(result)
        lines.append(usage.summary(result["record_review"]["counts"], mode))
    common.print_result(result, args.format, ["%s：%s" % (target.name, result["status"])] + lines + common.scope_text(result))
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(common.run(main))
