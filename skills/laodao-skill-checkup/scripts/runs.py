#!/usr/bin/env python3
"""runs.py — 从会话记录里看一个 Skill 每次用到时花了多少、做了什么、用户接着说了什么。

用法：
  runs.py <Skill 目录或名字> [--last <几份>] [--format json|text]
  runs.py <Skill 目录或名字> <记录> [<记录> ...] [--format json|text]
  runs.py <Skill 目录或名字> --missed <词> [<词> ...] [--format json|text]

第一种在本机找最近几份用过它的记录，缺省 3 份。第二种分析给定的记录，Claude Code、Codex、Antigravity 的都行。
第三种在用户原话里找含这些词的地方，看那一轮有没有用它。

什么算用了它：Skill 工具、斜杠命令、用户点名。Codex 和 Antigravity 没有 Skill 工具，模型读了 SKILL.md 也算。
给定的记录里没有明确调用、但碰过它的文件的，整份算一次，例如照任务说明用它的子代理。
一次使用从调用它算起，到用户下一次开口之前。

只读记录和 Skill 目录，不写文件，不联网，不执行 Skill 的脚本。引用的内容都截短，像密钥的部分会盖住。

退出码：0 查完 | 2 没查完（记录读不了、有坏行，或给定的记录里没用到它），或参数错误（原因写在 stderr）
"""
import argparse
import os
import sys

# 本脚本会导入同目录的模块。先关掉字节码缓存，才不会在 Skill 目录里生成文件。
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import checkup_agents as agents  # noqa: E402
import checkup_common as common  # noqa: E402
import checkup_find as find  # noqa: E402
import checkup_frontmatter as frontmatter  # noqa: E402
import checkup_records as records  # noqa: E402

LAST = 3
STEPS_IN_TEXT = 60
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
    """整份记录都没有用量时返回 None。某一项没有时，那一项是 None，不填 0。"""
    if not record.has_usage():
        return None

    def total(key):
        values = [item[key] for item in record.usage.values() if key in item]
        return sum(values) if values or not record.usage else None

    parts = {"uncached": total("uncached"), "cache_read": total("cache_read"), "cache_write": total("cache_write")}
    return {"output": total("output"), "input": sum(value or 0 for value in parts.values()), "input_parts": parts}


def time_breakdown(record):
    """把整段时间切成相邻两个事件之间的小段，每段归给后一个事件所属的活动。各类相加等于总用时。"""
    seconds = {name: 0.0 for name, _ in ACTIVITIES}
    timing = {}
    events = record.events
    for before, event in zip(events, events[1:]):
        gap = (event.at - before.at).total_seconds()
        if event.kind == "call":
            activity = event.call.generation_activity()
            timing.setdefault(id(event.call), [0.0, 0.0])[0] += gap
        elif event.kind == "result":
            activity = event.call.run_activity()
            if activity != "waiting":   # 等用户的时间不算这一步慢
                timing.setdefault(id(event.call), [0.0, 0.0])[1] += gap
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

    正文不同就不是。正文相同也可能只改了脚本，记录里又没有脚本的内容，所以去看当时载入的那个目录：
    里面的文件从那以后都没动过，它就是当时用的那一份，和被查目录逐个文件比。"""
    if load is None or target.directory is None:
        return UNKNOWN, ""
    body = same_body(load, target)
    if body == NO:
        return NO, "正文不同"
    said = "正文相同，" if body == YES else ""
    loaded = records.working_files(load.base) if load.base else {}
    if "SKILL.md" not in loaded or load.at is None:
        return UNKNOWN, said + "当时载入的目录找不到，别的文件改没改过不知道"
    try:
        if records.touched_after(load.base, loaded.values(), load.at):
            return UNKNOWN, said + "当时载入的目录后来动过，别的文件改没改过不知道"
        changed = records.different_files(loaded, records.working_files(target.directory))
    except OSError:
        return UNKNOWN, said + "当时载入的目录有文件读不了"
    if changed:
        return NO, "%s%d 个文件不同：%s%s" % (said, len(changed), "、".join(changed[:3]), " 等" if len(changed) > 3 else "")
    return YES, "当时载入的文件没动过，和被查目录里的一样"


def same_body(load, target):
    """载入的正文和被查目录里的比。记录里没有正文，或正文里有载入时会被换掉的变量，就看不出。"""
    if not load.text or not target.skill_text:
        return UNKNOWN
    try:
        body = frontmatter.split_document(target.skill_text)[1]
    except frontmatter.Missing:
        return UNKNOWN
    loaded, body = ("\n".join(line.rstrip() for line in text.split("\n")).strip() for text in (load.text, body))
    if body in loaded:
        return YES
    return UNKNOWN if load.how == find.BY_READING or "${CLAUDE_" in body or "$ARGUMENTS" in body else NO


def find_spans(record, use, target):
    """[(载入的那一笔或 None, 这一段, 用户接着说的话或 None)]。"""
    loads = find.uses_in(record, use, target)
    if not loads:
        return [(None, record, None)] if use.touched() else []
    turns = [item for item in record.utterances if item.starts_turn]
    found = []
    for index, load in enumerate(loads):
        answer = next((turn for turn in turns if turn.line > load.line), None)
        end = answer.line if answer else float("inf")
        if index + 1 < len(loads) and loads[index + 1].line < end:
            end, answer = loads[index + 1].line, None
        if end > load.line:
            found.append((load, records.Slice(record, load.line, end), answer))
    return found


def spoken(item):
    return {"record_line": item.line, "who": item.speaker, "text": records.excerpt(item.text, length=records.WORDS_LENGTH)} if item else None


def describe(record, load, part, answer, whole_use, target):
    """一次使用。返回 (SkillUse, 结果)。"""
    use = whole_use if part is record else records.SkillUse(part, target, whole_use.roots)
    total, activities, timing = time_breakdown(part)
    waiting = sum(item["seconds"] for item in activities if item["activity"] == "waiting")
    line = load.line if load else float("inf")
    said = next((item for item in reversed(record.utterances) if item.line <= line), None) if load else next(iter(record.utterances), None)
    steps = step_list(part, timing)
    this_version, why = is_this_version(load, target)
    interrupted = [line for line in record.interrupted if part is record or part.first <= line < part.last]
    return use, {
        "agent": record.agent, "record": record.path, "record_line": load.line if load else None, "started": find.local_time(part.start()),
        "how": load.how if load else "没有明确调用，整份算一次", "this_version": this_version, "version_reason": why, "interrupted": bool(interrupted),
        "said": spoken(said), "next_said": spoken(answer),
        "active_seconds": round(total - waiting, 1), "waiting_seconds": round(waiting, 1), "time_by_activity": activities,
        "tool_calls": len(part.calls), "tokens": token_totals(part), "models": sorted(record.models),
        "agents_sent": sum(call.kind == records.AGENT for call in part.calls.values()), "images": image_rounds(part),
        "found_at": sorted(use.roots), "files_read": sorted(use.reads.values(), key=lambda entry: entry["path"]),
        "source_read_places": use.source_places(), "scripts_run": sorted(use.scripts.values(), key=lambda entry: entry["path"]),
        "writes": use.writes, "steps": steps,
    }


def analyze(report, target, paths):
    runs, sources = [], {}
    for path in paths:
        try:
            if agents.is_event_stream(path):
                report.add_unverified("运行记录", "这是命令行输出的过程文件，不是会话记录，用量不全，没有读。"
                                      "评测的会话记录在同一个保留目录的 config/projects/ 下", file=path, blocks_pass=True)
                continue
            reader = agents.reader_of(path)
            record = reader.read(path) if reader else None
        except OSError as exc:
            report.add_unverified("运行记录", "记录读不了：%s" % exc.strerror, file=path, blocks_pass=True)
            continue
        if record is None or not record.events:
            report.add_unverified("运行记录", "认不出是哪家 Agent 的记录，或里面没有会话内容。支持 %s"
                                  % "、".join(item.NAME for item in agents.READERS), file=path, blocks_pass=True)
            continue
        if record.bad_lines:
            report.add_unverified("运行记录", "有 %d 行解析不了，数字可能偏小" % len(record.bad_lines), file=path, line=record.bad_lines[0], blocks_pass=True)
        whole_use = records.SkillUse(record, target)
        spans = find_spans(record, whole_use, target)
        if not spans:
            report.add_unverified("运行记录", "记录里没用到 %s" % target.name, file=path, blocks_pass=True)
        for load, part, answer in spans:
            use, run = describe(record, load, part, answer, whole_use, target)
            runs.append(run)
            for line, reason in use.unclear:
                report.add_unverified("Skill 的使用", reason, file=path, line=line)
            for place in run["source_read_places"] if run["this_version"] != NO else ():
                for item in place["files"]:
                    if target.has(item["path"]) is not False and not use.documented(item["path"]):
                        sources.setdefault(item["path"], []).append("%s:%d" % (path, place["record_line"]))
        report.add_completed("运行记录", "%s，用到 %d 次" % (path, len(spans)))
    if sources:
        report.add_finding("run-reads-source", "源码", "模型读了自带的源码：%s" % "；".join(
            "%s 读了 %d 次" % (name, len(places)) for name, places in sorted(sources.items())),
            file=sorted(sources)[0], evidence=common.OBSERVED, seen_at=sources)
    report.add_not_checked("脚本运行时自己写了什么", "记录里只看得到命令和工具写明的写入")
    return runs


# ── 给人看 ────────────────────────────────────────────

def wan(number):
    return "记录里没有" if number is None else "%.1f 万" % (number / 10000.0) if number >= 10000 else str(number)


def duration(seconds):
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


def run_text(number, run):
    tokens, images = run["tokens"] or {"output": None, "input": None}, run["images"]["rounds"]
    where = ":%d" % run["record_line"] if run["record_line"] else ""
    lines = ["", "══ 第 %d 次：%s，%s，%s" % (number, run["started"] or "时间不明", run["agent"], run["how"]),
             "- 记录：%s%s" % (run["record"], where),
             "- 是这一版：%s%s。Skill 在 %s" % (run["this_version"], "，" + run["version_reason"] if run["version_reason"] else "", "、".join(run["found_at"]) or "记录里没写"),
             "- 用时 %s，另外等用户 %s；工具调用 %d 次；输出 %s token，读入 %s token；看图 %d 张，分 %d 轮" % (
                 duration(run["active_seconds"]), duration(run["waiting_seconds"]), run["tool_calls"], wan(tokens["output"]), wan(tokens["input"]),
                 sum(item["images"] for item in images), len(images)),
             "- 时间花在：" + "、".join("%s %s" % (item["name"], duration(item["seconds"])) for item in run["time_by_activity"] if item["seconds"] >= 1)]
    if run["interrupted"]:
        lines.append("- 被用户打断，没做完。最后一条消息的用量可能没记全，输出 token 会偏小")
    if run["agents_sent"]:
        lines.append("- 派了 %d 次子代理，它们的用时和 token 在另外的记录里，没算进来" % run["agents_sent"])
    for title, said in (("要它做什么", run["said"]), ("做完以后，下一句话", run["next_said"])):
        if said:
            lines.append("- %s（%s，第 %d 行）：%s" % (title, said["who"], said["record_line"], said["text"]))
    docs = [entry["path"] for entry in run["files_read"] if entry["kind"] != "source"]
    lines.append("- 读了它的文档和资产：%s" % ("、".join("整个目录" if path == "." else path for path in docs) or "没有"))
    lines.append("- 读了它的源码：%s" % ("；".join("第 %d 行 %s" % (place["record_line"], "、".join(
        "%s（%s）" % (item["path"], item["extent"]) for item in place["files"])) for place in run["source_read_places"]) or "没有"))
    lines.append("- 执行它的脚本：%s" % ("、".join("%s %d 次%s" % (
        item["path"], item["times"], "，非 0 退出 %d 次" % item["exit_nonzero"] if item["exit_nonzero"] else "") for item in run["scripts_run"]) or "没有"))
    lines.append("- 往它的目录里写：%s" % ("、".join(sorted({item["path"] for item in run["writes"]})) or "没有"))
    if run["this_version"] == NO:
        return lines + ["- 步骤，共 %d 步：不是这一版，没有列。--format json 有全部" % len(run["steps"])]
    head, omitted, tail = shorten(run["steps"], STEPS_IN_TEXT)
    lines.append("- 步骤，共 %d 步：" % len(run["steps"]))
    return lines + step_lines(head) + (["    …… 省略 %d 步，--format json 有全部" % omitted] if omitted else []) + step_lines(tail)


DIRECTORY_OPTIONS = {"claude-code": "--projects-dir", "codex": "--codex-dir", "antigravity": "--antigravity-dir"}


def main():
    parser = argparse.ArgumentParser(description="从会话记录里看一个 Skill 每次用到时花了多少、做了什么、用户接着说了什么。",
                                     epilog="退出码：0 查完；2 没查完或参数错误。")
    parser.add_argument("skill", help="Skill 目录，或 Skill 名。给目录时会比较载入的是不是这一版")
    parser.add_argument("records", nargs="*", help="要分析的会话记录。不给就在本机找")
    parser.add_argument("--last", type=int, default=LAST, metavar="几份", help="不给记录时，分析最近几份，缺省 %d" % LAST)
    parser.add_argument("--missed", nargs="+", metavar="词", help="在用户原话里找含这些词的地方，看那一轮有没有用它。不分大小写，不看空格")
    for reader in agents.READERS:
        parser.add_argument(DIRECTORY_OPTIONS[reader.KEY], dest="directory_" + reader.KEY, metavar="目录",
                            help="%s 的记录在哪，缺省 %s。指定了就只找指定的几家" % (reader.NAME, reader.DEFAULT_DIR))
    parser.add_argument("--format", choices=("json", "text"), default="json", help="输出格式，缺省 json")
    args = parser.parse_args()
    if args.last < 1:
        parser.error("--last 要写 1 以上的数")
    if args.missed and args.records:
        parser.error("--missed 在本机的记录里找，不能和记录一起给")
    if args.missed and not all(word.strip() for word in args.missed):
        parser.error("--missed 的词不能是空的")
    given = {reader: getattr(args, "directory_" + reader.KEY) for reader in agents.READERS}
    for folder in filter(None, given.values()):
        if not os.path.isdir(folder):
            parser.error("记录目录不存在：%s" % folder)
    directories = [(reader, os.path.abspath(os.path.expanduser(folder or reader.DEFAULT_DIR)))
                   for reader, folder in given.items() if folder or not any(given.values())]
    try:
        target = records.SkillTarget(args.skill)
    except ValueError as exc:
        parser.error(str(exc))
    report = common.Report("runs.py")
    sections = {"skill": {"name": target.name, "directory": target.directory}}
    lines = []
    if args.missed:
        sections["hits"] = find.find_missed(report, directories, target, args.missed)
        lines += find.missed_text(sections["hits"])
    else:
        paths = args.records
        if not paths:
            sections["found"] = find.find_uses(report, directories, target)
            paths = [item["record"] for item in sections["found"][:args.last]]
            lines.append("本机用过它的记录 %d 份，分析最近 %d 份" % (len(sections["found"]), len(paths)))
            lines += ["- %s　%s，%d 次，最后一次 %s" % (item["record"], item["agent"], item["times"], item["last_used"] or "时间不明")
                      for item in sections["found"][:20]]
        sections["runs"] = analyze(report, target, paths)
        for number, run in enumerate(sections["runs"], 1):
            lines += run_text(number, run)
    result = report.as_dict(**sections)
    if not args.missed:
        lines += common.findings_text(result)
    common.print_result(result, args.format, ["%s：%s" % (target.name, result["status"])] + lines + common.scope_text(result))
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(common.run(main))
