#!/usr/bin/env python3
"""runs.py — 从各家 Agent 的会话记录里看一个 Skill 每次被用到时花了多少、做了什么。

支持 Claude Code、Codex、Antigravity。

用法：
  runs.py <Skill 目录或 Skill 名> <记录> [<记录> ...] [--expand <段号> ...] [--format json|text]
  runs.py <Skill 目录或 Skill 名> --last <几份> [--agent <哪家>] [--expand <段号> ...] [--format json|text]
  runs.py <Skill 目录或 Skill 名> --find [--agent <哪家>] [--format json|text]
  runs.py <Skill 目录或 Skill 名> --missed <词> [<词> ...] [--drafts <目录>] [--agent <哪家>] [--format json|text]
  runs.py <Skill 目录或 Skill 名> --summary [<记录> ...] [--agent <哪家>] [--format json|text]

第一种分析给出的记录，按每一次使用分段报。整份记录是专门跑这个 Skill 的，报整份。是哪家的记录自动认。
第二种不用给记录，自己在本机找最近几份「在用」和「开发时试跑」的来分析。当前会话不算。
第三种在本机的记录里找提到这个 Skill 的，分清在用它、在开发它、只读没用。只列出来，不分析。
第四种在用户原话里找含这些词的地方，列出那一轮有没有调用这个 Skill、当时的可用清单里有没有它。算不算漏触发要自己判断。
Codex 没调用的按版本分开列：0.176.0 起缺省只给模型看名字，不给描述。
加 --drafts 时，把这些原话整理成触发题的候选，写进给定的目录。不能是 Skill 目录，已经有的文件不覆盖。
第五种把几次使用合起来看：参考文件读过几次，自带脚本和说明里的命令成了几次，同一件事反复跑了几轮。
没给记录时在本机找，只算在用它的。第一种的输出里也有这一部分。

在本机找时，缺省三家都找。--agent 只找某一家，可以写几次。
记录不在缺省的位置时，用 --projects-dir（Claude Code）、--codex-dir、--antigravity-dir 指定；
指定了位置又没写 --agent 的，只找指定了的那几家。

记录里的 Skill 路径按 Skill 名认，和传进来的目录不必是同一处。
给的是目录时，会比较载入的 SKILL.md 是不是这一版。不是这一版的段，问题单独列、不计入条数。
不是这一版的、看不出版本的，缺省只给摘要，用 --expand 写上段号展开。
名字一样、看位置和内容是另一个 Skill 的，单独列出来，不算它的使用。拿不准的照常算，写明原因。
引用的命令和对话都截短，像密钥的部分会盖住。
只读记录和 Skill 目录，除了 --drafts 不写文件，不联网，不执行 Skill 的脚本。
.zst 压缩的记录用 Python 3.14 的标准库或本机的 zstd 命令解压，两样都没有时列进未核验。

退出码：0 查完，没有严重问题 | 1 查完，有严重问题 | 2 没查完（记录读不了、有坏行，或记录里没用到这个 Skill）
        --find、--last 和 --missed 时：0 找完了，一份没找到也是 0 | 2 没找完（记录目录不存在，或有记录读不了）
        参数错误也是 2，原因写在 stderr
"""
import argparse
import os
import sys

# 本脚本会导入同目录的模块。先关掉字节码缓存，才不会在 Skill 目录里生成文件。
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import checkup_agents as agents  # noqa: E402
import checkup_common as common  # noqa: E402
import checkup_drafts as drafts_of  # noqa: E402
import checkup_files as files  # noqa: E402
import checkup_find as find  # noqa: E402
import checkup_identity as identity  # noqa: E402
import checkup_records as records  # noqa: E402
import checkup_shell as shell  # noqa: E402
import checkup_summary as summary_of  # noqa: E402
import checkup_uses as uses_of  # noqa: E402

# 步骤清单的上限。超出时留开头和结尾，中间写明省略了几步。
STEPS_IN_TEXT = 40
STEPS_IN_JSON = 300
NOT_RECORDED = "记录里没有"
SHORT_NOTE = "%s，只给摘要。加 --expand %d 看全部。"
# 摘要里最多列几步报错的。
FAILED_IN_SUMMARY = 3
# 汇总里，不是这一版的记录每类列最近几份。
RECORDS_SHOWN = 5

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


# ── 汇总 ─────────────────────────────────────────────

def describe_rounds(record, part, span):
    """每一轮各花了多少。两轮之间的等待单独算，不进任何一轮。一轮中间等用户回答提问的，记在 waiting_seconds。"""
    described = []
    for piece, said, waited in uses_of.find_rounds(record, part, span):
        total, activities, _ = time_breakdown(piece)
        inner = sum(item["seconds"] for item in activities if item["activity"] == "waiting")
        described.append({
            "record_line": piece.events[0].line, "waited_before_seconds": round(waited, 1),
            "seconds": round(total, 1), "active_seconds": round(total - inner, 1),
            "waiting_seconds": round(inner, 1), "tool_calls": len(piece.calls), "tokens": token_totals(piece),
            "images_read": sum(call.is_image_read() for call in piece.calls.values()),
            "said": spoken(said) if said else None,
        })
    return described


def spoken(utterance):
    return {"record_line": utterance.line, "who": utterance.speaker,
            "text": records.excerpt(utterance.text, length=records.WORDS_LENGTH)}


def describe_other_skill(record, part):
    """同名的另一个 Skill 的每次使用。只说在哪、凭什么认定，不分析。"""
    verdicts = list(part.verdicts.items())
    return [{"agent": record.agent, "record": record.path, "record_line": span.line, "how": span.how,
             "started": find.local_time((record if span.whole else records.Slice(record, span.first, span.last)).start()),
             "found_at": span.base or verdicts[0][0],
             "reason": part.verdicts.get(span.base, verdicts[0][1]).reason} for span in part.spans]


def describe_span(record, span, whole_use, target, expand, verdicts):
    """一次使用。expand 是不管哪一版都展开。verdicts 说明各个 Skill 目录是不是被查的这个。返回 (SkillUse, 结果)。"""
    verdict = verdicts.get(span.base)
    part = record if span.whole else records.Slice(record, span.first, span.last)
    use = whole_use if span.whole else records.SkillUse(part, target, whole_use.roots)
    total, activities, timing = time_breakdown(part)
    waiting = sum(item["seconds"] for item in activities if item["activity"] == "waiting")
    images = [call for call in part.calls.values() if call.is_image_read()]
    reads = sorted(use.reads.values(), key=lambda entry: entry["path"])
    steps = step_list(part, timing)
    slowest = sorted((s for s in steps if "tool" in s), key=lambda s: -(s["generate_seconds"] + s["run_seconds"]))[:3]
    version = uses_of.compare_version(span.load, target, span.base)
    missing = use.not_in_target()
    group = uses_of.group_of(version, missing)
    other_version = group == uses_of.OTHER_VERSION
    # 只给了名字时没有版本可比，都看不出，照常展开。
    folded = bool(target.directory) and group != uses_of.THIS_VERSION and not expand
    failed = [step for step in steps if step.get("failed")]
    head, omitted, tail = ([], len(steps), []) if folded else shorten(steps, STEPS_IN_JSON)
    lines = [step.line for step in part.steps]
    return use, {
        "agent": record.agent,
        "record": record.path,
        "whole_record": span.whole,
        "first_line": min(lines) if lines else None,
        "last_line": max(lines) if lines else None,
        "started": find.local_time(part.start()),
        "how": span.how,
        "how_inferred": span.how in uses_of.INFERRED,
        "how_line": span.line,
        "said": spoken(span.said) if span.said else None,
        "next_said": spoken(span.answer) if span.answer else None,
        "version_group": group,
        "maybe_another_skill": verdict.reason if verdict and verdict.result == identity.NOT_SURE else None,
        "other_version": other_version,
        "folded": folded,
        "maybe_not_use": [] if span.whole else uses_of.doubts(part, use, span.how),
        "loaded_version": version,
        "loaded_line": span.load.line if span.load else None,
        "other_skills": sorted({load.name for load in part.skill_loads if not uses_of.is_target(load.name, target)}),
        "agents_sent": sum(call.kind == records.AGENT for call in part.calls.values()),
        "models": sorted(record.models),
        "seconds": round(total, 1),
        "active_seconds": round(total - waiting, 1),
        "waiting_seconds": round(waiting, 1),
        "rounds": describe_rounds(record, part, span),
        "tool_calls": len(part.calls),
        "tool_calls_by_name": count_by(call.name for call in part.calls.values()),
        "tokens": token_totals(part),
        "images_read": len(images),
        "image_rounds": image_rounds(part),
        "time_by_activity": activities,
        "slowest_steps": slowest,
        "failed_total": len(failed),
        "failed_steps": [{key: step[key] for key in ("record_line", "what", "exit_code")} for step in failed[:FAILED_IN_SUMMARY]],
        "steps": head + tail,
        "steps_total": len(steps),
        "steps_omitted": {"after": len(head), "count": omitted} if omitted else None,
        "skill": {
            "found_at": sorted(root.replace(shell.UNKNOWN, "?") for root in use.roots),
            "files_read": reads,
            "source_read": [entry["path"] for entry in reads if entry["kind"] == "source"],
            "source_read_places": use.source_places(),
            "script_outputs": [] if folded else use.script_outputs(),
            "not_in_target": missing,
            "scripts_run": sorted(use.scripts.values(), key=lambda entry: entry["path"]),
            "writes": use.writes,
        },
    }


def describe_record(record, whole_use, spans):
    """整份记录的规模，以及各段之外还碰过这个 Skill 的哪些文件。"""
    def outside(line):
        return not any(span.whole or span.first <= line < span.last for span in spans)

    total, _, _ = time_breakdown(record)
    return {
        "agent": record.agent,
        "record": record.path,
        "by_program": record.by_program,
        "missing": record.missing,
        "seconds": round(total, 1),
        "tool_calls": len(record.calls),
        "tokens": token_totals(record),
        "uses": len(spans),
        "outside_uses": {
            "files_read": sorted({path for path, entry in whole_use.reads.items()
                                  if any(outside(how["record_line"]) for how in entry["how"])}),
            "files_written": sorted({entry["path"] for entry in whole_use.writes if outside(entry["record_line"])}),
        },
    }


def count_by(names):
    counts = {}
    for name in names:
        counts[name] = counts.get(name, 0) + 1
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


def add_findings(report, uses):
    """uses 里的段要么都是被查的这一版，要么都不是，分两次调用。"""
    sources, writes = {}, {}
    for record, use in uses:
        for path, entry in use.reads.items():
            if entry["kind"] == "source" and entry["in_target"] is not False and not use.documented(path):
                sources.setdefault(path, []).extend((record, how) for how in entry["how"])
        for entry in use.writes:
            writes.setdefault(entry["path"], []).append((record, entry))
    for path, places in sorted(sources.items()):
        report.add_finding(
            "run-reads-source", path, "%s，模型读了自带的源码 %s" % (count_records(places), path), file=path,
            evidence=common.OBSERVED,
            seen_at=[{"record": record.path, "record_line": how["record_line"], "tool": how["tool"],
                      "extent": how["extent"]} for record, how in places])
    for path, places in sorted(writes.items()):
        report.add_finding(
            "run-writes-skill-dir", path, "%s，运行时写了 Skill 目录里的 %s" % (count_records(places), path), file=path,
            evidence=common.OBSERVED,
            seen_at=[{"record": record.path, "record_line": entry["record_line"], "tool": entry["how"]}
                     for record, entry in places])


def count_records(places):
    return "%d 份记录里" % len({record.path for record, _ in places})


def bad_lines_of(record):
    """解析不了的行：[(查什么, 原因, 第几行)]，没有时是空的。逐段分析和汇总都用。"""
    if not record.bad_lines:
        return []
    return [("运行记录", "有 %d 行解析不了，数字可能偏小" % len(record.bad_lines), record.bad_lines[0])]


def no_use_of(target, part, other):
    """这份记录里没用到它：[(查什么, 原因, None)]，用到了时是空的。"""
    if other and not part.use.touched() and not part.loads:
        reason = "这里用的是同名的另一个 Skill，在 %s。没找到被查的这个" % "、".join(sorted(other.verdicts))
    elif not part.use.used() and not part.loads:
        reason = "记录里没找到 %s" % target.name
    elif not part.spans:
        reason = "碰过它的文件，但没有载入 SKILL.md，也没有执行自带脚本，分不出哪一段在用它"
    else:
        return []
    return [("Skill 的使用", reason, None)]


def analyze(target, paths, expand=(), report=None):
    """expand 是要展开的段号，从 1 数起。report 里可以先有找记录时记下的事。"""
    report = report or common.Report("runs.py")
    others = common.Report("runs.py")
    runs, uses, other_uses, summaries = [], [], [], []
    groups = {name: [] for name in uses_of.GROUPS}
    other_skill, maybe_other = [], []
    documented = summary_of.documented_commands(target) if target.directory else {}
    for path in paths:
        try:
            reader = agents.reader_of(path)
            record = reader.read(path) if reader else None
        except OSError as exc:
            report.add_unverified("运行记录", "记录读不了：%s" % exc.strerror, file=path, blocks_pass=True)
            continue
        if record is None or not record.events:
            report.add_unverified("运行记录", "认不出是哪家 Agent 的记录，或里面没有会话内容。支持 %s"
                                  % "、".join(item.NAME for item in agents.READERS), file=path, blocks_pass=True)
            continue
        part, other = uses_of.split(record, target)
        for check, reason, line in bad_lines_of(record) + no_use_of(target, part, other):
            report.add_unverified(check, reason, file=path, line=line, blocks_pass=True)
        whole_use, spans = part.use, part.spans
        summary = describe_record(record, whole_use, spans)
        summaries.append(summary)
        if other:
            other_skill += describe_other_skill(record, other)
        for span in spans:
            use, run = describe_span(record, span, whole_use, target, len(runs) + 1 in expand, part.verdicts)
            runs.append(run)
            (other_uses if run["other_version"] else uses).append((record, use))
            groups[run["version_group"]].append(summary_of.facts_of(run, use, documented))
            add_span_doubts(report, path, use, run)
            if run["maybe_another_skill"]:
                maybe_other.append(run)
        report.add_completed("运行记录", "%s 的 %s，用到 %d 次" % (record.agent, short_name(record.path), len(spans)))
    add_findings(report, uses)
    add_findings(others, other_uses)
    together = summarize_groups(target, groups, documented, report)
    add_same_name(report, len(other_skill), len(maybe_other))
    folded = sum(run["folded"] for run in runs)
    if folded:
        report.add_unverified("Skill 的版本", "%d 段用的不是被查的这一版，或者看不出是哪一版，只能作旁证，只给了摘要。用 --expand 写上段号看全部" % folded)
    for number in expand:
        if not 1 <= number <= len(runs):
            report.add_unverified("要展开的段", "没有第 %d 段，一共 %d 段" % (number, len(runs)))
    report.add_not_checked("别的记录", "只看了这几份。--find 能在本机找，并写明哪些 Agent 的记录读不了")
    report.add_not_checked("脚本运行时自己写了什么", "记录里只看得到命令和工具写明的写入")
    if target.directory:
        report.add_not_checked("自带脚本和参考文件是不是这一版", "只比了 SKILL.md 的内容，别的文件只比了在不在")
    return report.as_dict(skill={"name": target.name, "directory": target.directory},
                          span_rule=[uses_of.SPAN_RULE, uses_of.WHOLE_RULE],
                          use_rules=[reader.RULE for reader in agents.READERS
                                     if reader.NAME in {item["agent"] for item in summaries}], records=summaries, runs=runs,
                          other_version_findings=others.sorted_findings(), other_skill_uses=other_skill, **together)


def summarize_groups(target, groups, documented, report):
    """groups 是 {这一版、别的版本、看不出: [一次使用的事实]}，三类各合起来数。

    问题只从用这一版的几次里出。只给了名字时没有版本可比，都在「看不出」里，就从那里出。
    """
    found = {name: summary_of.summarize(target, facts, documented) for name, facts in groups.items()}
    summary_of.add_findings(report, found[uses_of.THIS_VERSION if target.directory else uses_of.UNKNOWN_VERSION])
    if groups[uses_of.OTHER_VERSION]:
        report.add_not_checked("别的版本的使用", "合起来数时只作旁证，不出问题")
    if groups[uses_of.UNKNOWN_VERSION] and target.directory:
        report.add_not_checked("看不出版本的使用", "合起来数时只列数，不出问题。不能当成这一版的写进报告")
    return {"together": found[uses_of.THIS_VERSION], "together_other_version": found[uses_of.OTHER_VERSION],
            "together_unknown_version": found[uses_of.UNKNOWN_VERSION]}


def add_same_name(report, another, maybe):
    """another 和 maybe 是同名的另一个、拿不准的，各用了几次。"""
    if another:
        report.add_not_checked("同名的另一个 Skill 的使用", "%d 次，不是被查的这个，没算进来，也没分析" % another)
    if maybe:
        report.add_unverified("是不是同一个 Skill", "%d 次使用拿不准：名字一样，内容或位置对不上。逐段分析会写明原因，要自己看" % maybe)


def _facts_one(task):
    """一份记录里每次使用的事实。返回 ([(归到哪一类, 事实)], 同名的另一个用了几次, 拿不准的几次, 没查完的几处)，和读不了的原因。"""
    path, target, documented, given = task
    try:
        reader = agents.reader_of(path)
        record = reader.read(path) if reader else None
    except OSError as exc:
        return ([], 0, 0, []), exc.strerror or str(exc)
    if record is None or not record.events:
        return ([], 0, 0, []), "认不出是哪家 Agent 的记录，或里面没有会话内容"
    part, other = uses_of.split(record, target)
    found, maybe = [], 0
    for span in part.spans:
        use, run = describe_span(record, span, part.use, target, False, part.verdicts)
        found.append((run["version_group"], summary_of.facts_of(run, use, documented)))
        maybe += run["maybe_another_skill"] is not None
    # 自己在本机找来的记录，没用到它不算没查完。
    incomplete = bad_lines_of(record) + (no_use_of(target, part, other) if given else [])
    return (found, len(other.spans) if other else 0, maybe, incomplete), None


def summarize_uses(target, paths, report, given):
    """只要合起来的数，不逐段报。记录多时分几个进程读。given 说明这些记录是不是用户给的。"""
    documented = summary_of.documented_commands(target) if target.directory else {}
    groups = {name: [] for name in uses_of.GROUPS}
    tasks, sizes = [], []
    for path in paths:
        try:
            sizes.append(os.path.getsize(path) * (3 if path.endswith(files.ZST) else 1))
            tasks.append((path, target, documented, given))
        except OSError as exc:
            report.add_unverified("运行记录", "记录读不了：%s" % exc.strerror, file=path, blocks_pass=True)
    another = maybe = 0
    use_records = []
    for task, ((found, others, unsure, incomplete), problem) in zip(tasks, files.map_files(_facts_one, tasks, sizes)):
        if problem:
            report.add_unverified("运行记录", "记录读不了：%s" % problem, file=task[0], blocks_pass=True)
        for check, reason, line in incomplete:
            report.add_unverified(check, reason, file=task[0], line=line, blocks_pass=True)
        another, maybe = another + others, maybe + unsure
        for group, facts in found:
            groups[group].append(facts)
        use_records += records_of_uses(task[0], found)
    use_records.sort(key=lambda row: row["last_started"] or "", reverse=True)
    use_records.sort(key=lambda row: uses_of.GROUPS.index(row["version_group"]))
    together = summarize_groups(target, groups, documented, report)
    report.add_completed("运行记录", "%d 份，%s，同名的另一个 Skill %d 次" % (len(tasks), group_counts_text(together), another))
    add_same_name(report, another, maybe)
    return report.as_dict(skill={"name": target.name, "directory": target.directory}, records=[task[0] for task in tasks],
                          use_records=use_records, **together)


def records_of_uses(path, found):
    """一份记录里各类使用有几次、最后一次什么时候开始。found 是 [(归到哪一类, 事实)]。"""
    rows = []
    for name in uses_of.GROUPS:
        facts = [one for group, one in found if group == name]
        if facts:
            rows.append({"record": path, "agent": facts[0]["agent"], "version_group": name, "uses": len(facts),
                         "last_started": max((one["started"] or "" for one in facts)) or None})
    return rows


def use_records_text(rows):
    """汇总里的每一类是哪几份记录，最近的在前。"""
    lines = ["", "是哪几份记录，要逐段看就把路径传给本脚本"] if rows else []
    for name in uses_of.GROUPS:
        here = [row for row in rows if row["version_group"] == name]
        # 这一版的全列，另两类只作旁证，列最近几份。
        shown = here if name == uses_of.THIS_VERSION else here[:RECORDS_SHOWN]
        lines += ["  %s，%d 份记录：" % (name, len(here))] if here else []
        lines += ["    - %s　【%s】%d 次，最后一次 %s" % (row["record"], row["agent"], row["uses"], row["last_started"] or "时间不明") for row in shown]
        if len(here) > len(shown):
            lines.append("    - 另有 %d 份，--format json 的 use_records 里有全部" % (len(here) - len(shown)))
    return lines


def search_uses(target, directories):
    """在本机找出在用它的记录，当前会话不算。返回 (找到的, 记下了没找完的那几处的 Report, 全部结果)。"""
    found = find.find_records(target, directories)
    entries = [entry for entry in found["records"]
               if entry["used_as"] in (find.USING, find.TRYING) and not entry["current_session"]]
    report = common.Report("runs.py")
    report.unverified += found["scope"]["unverified"]
    report.not_checked += [item for item in found["scope"]["not_checked"] if item["item"] != "记录的内容"]
    return entries, report, found


def analyze_last(target, directories, count, expand):
    """最近用它的几份记录，逐段分析。同名的另一个 Skill 的不算。"""
    def last_used(entry):
        return entry["loads"] and entry["loads"][-1]["at"] or entry["ended"] or ""

    entries, report, _ = search_uses(target, directories)
    entries = sorted((entry for entry in entries if not entry["another_skill"]), key=last_used, reverse=True)
    if not entries:
        report.add_not_checked("运行记录", "本机没有找到在用它的记录")
    chosen = entries[:count]
    result = analyze(target, [entry["record"] for entry in chosen], expand, report)
    result["last"] = {"asked": count, "found": len(entries), "records": [
        {"record": entry["record"], "agent": entry["agent"], "category": entry["category"], "last_used": last_used(entry)} for entry in chosen]}
    return result


def last_text(last):
    lines = ["", "最近 %d 份，本机一共找到 %d 份" % (len(last["records"]), last["found"])]
    return lines + ["- %s　【%s】【%s】最后一次用它 %s" % (item["record"], item["agent"], item["category"], item["last_used"] or "时间不明")
                    for item in last["records"]]


def summarize_found(target, directories):
    """在本机找出在用它的记录，合起来看。"""
    entries, report, found = search_uses(target, directories)
    paths = [entry["record"] for entry in entries]
    maybe = sum(entry["category"] == find.MAYBE for entry in found["records"])
    if maybe:
        report.add_not_checked("可能在用的 %d 份记录" % maybe, "只读了 SKILL.md，看不出是照着做还是只看看，没算进来。--find 会列出它们")
    return summarize_uses(target, paths, report, given=False)


def group_counts_text(result):
    return "，".join("%s %d 次" % (name, result[key]["uses"]) for name, key in zip(
        uses_of.GROUPS, ("together", "together_other_version", "together_unknown_version")))


def together_text(result):
    lines = ["", "几次使用合起来看：%s" % group_counts_text(result)]
    details = summary_of.text(result["together"], "用的是这一版")
    details += summary_of.text(result["together_other_version"], "用别的版本的几次，只能作旁证")
    details += summary_of.text(result["together_unknown_version"], "看不出是哪一版的几次，不能当成这一版")
    return lines + (details or ["  没有哪一类满 2 次，不合起来数"])


def add_span_doubts(report, path, use, run):
    if run["folded"]:
        return
    for line, reason in use.unclear:
        report.add_unverified("Skill 的使用", reason, file=path, line=line)
    if run["agents_sent"]:
        report.add_unverified("子代理", "这一段派了 %d 次子代理。它们的记录是另外的文件，没算在内" % run["agents_sent"],
                              file=path, line=run["first_line"])


def wan(number):
    return "%.1f 万" % (number / 10000.0) if number >= 10000 else str(number)


def tokens_text(tokens, key):
    return NOT_RECORDED if tokens is None or tokens[key] is None else wan(tokens[key])


def short_name(path):
    """记录的短名字。Antigravity 的文件名都一样，用会话的标识。"""
    name = os.path.basename(path)
    return agents.antigravity.session_of(path) if name.startswith("transcript") else name


def tables_text(runs):
    """两张 Markdown 表，每一段一行，可以直接放进报告。"""
    if not runs:
        return []
    cost = [["段", "Agent", "记录", "范围", "这一版", "开始", "用时", "等待", "轮数", "工具调用", "输出 token", "读入 token", "读图"]]
    for number, run in enumerate(runs, 1):
        cost.append(["第 %d 段" % number, run["agent"], "`%s`" % short_name(run["record"]), range_text(run), version_text(run),
                     run["started"] or "不明", duration(run["active_seconds"]), duration(run["waiting_seconds"]),
                     "%d" % len(run["rounds"]), "%d 次" % run["tool_calls"], tokens_text(run["tokens"], "output"),
                     tokens_text(run["tokens"], "input"), "%d 张，%d 批" % (run["images_read"], len(run["image_rounds"]["rounds"]))])
    spent = [{item["activity"]: item for item in run["time_by_activity"]} for run in runs]
    shown = [(name, label) for name, label in ACTIVITIES
             if any(name in items and items[name]["seconds"] >= 0.5 for items in spent)]
    activity = [["段"] + [label for _, label in shown]]
    for number, items in enumerate(spent, 1):
        activity.append(["第 %d 段" % number] + [
            "%d 秒（%d%%）" % (round(items[name]["seconds"]), round(items[name]["share"] * 100)) if name in items else "0 秒"
            for name, _ in shown])
    return (["", "用时和用量", ""] + find.table(cost)
            + ["", "用时不含等用户、派活方和后台消息的时间，也不含等用户回答提问的时间，等待单独一列。连着看图算一批，中间一有别的工具调用就算下一批。",
               "", "时间花在哪", ""] + find.table(activity))


def version_text(run):
    if run["version_group"] == uses_of.OTHER_VERSION:
        return "不是" if run["loaded_version"]["result"] == uses_of.DIFFERENT else "可能不是"
    return "是" if run["version_group"] == uses_of.THIS_VERSION else "看不出"


def duration(seconds):
    return "%d 秒" % round(seconds) if seconds < 120 else "%.1f 分钟" % (seconds / 60)


def rounds_text(run):
    if len(run["rounds"]) < 2:
        return []
    rows = [["轮", "从记录哪行起", "之前等了", "用时", "工具调用", "输出 token", "读入 token", "读图", "由什么引出"]]
    for number, item in enumerate(run["rounds"], 1):
        said = "%s：%s" % (item["said"]["who"], records.excerpt(item["said"]["text"], length=40).replace("|", "/")) \
            if item["said"] else "载入 Skill" if number == 1 else "后台消息"
        inner = "（中间等了 %s）" % duration(item["waiting_seconds"]) if item["waiting_seconds"] >= 1 else ""
        rows.append(["第 %d 轮" % number, "%d" % item["record_line"], duration(item["waited_before_seconds"]),
                     duration(item["active_seconds"]) + inner, "%d 次" % item["tool_calls"], tokens_text(item["tokens"], "output"),
                     tokens_text(item["tokens"], "input"), "%d 张" % item["images_read"], said])
    return ["  按轮拆开（用户或派活方每说一次话起一轮，等后台消息超过 %d 秒也另起一轮）" % uses_of.LONG_WAIT, ""] + find.table(rows) + [""]


def outputs_text(run):
    outputs = run["skill"]["script_outputs"]
    if not outputs:
        return []
    lines = ["  执行自带脚本时的输出："]
    for item in outputs:
        names = "、".join(s["path"] + (" %d 次" % s["times"] if s["times"] > 1 else "") for s in item["scripts"])
        lines.append("    - 记录第 %d 行，第 %d 秒，%s%s" % (item["record_line"], item["at_seconds"] or 0, names,
                                                   "（同一条命令里还有别的命令，输出混在一起）" if item["mixed"] else ""))
        if item["output"] is None:
            lines.append("      | 记录里没有结果")
        else:
            lines += ["      | " + line for line in item["output"]] or ["      | 没有打印"]
    return lines


def folded_text(number, run):
    """不是这一版的、看不出版本的段，只给摘要：谁说了什么、跑了哪些脚本、哪几步报错，够看出要不要展开。"""
    skill = run["skill"]
    which = "这一段用的不是被查的这一版" if run["other_version"] else "看不出这一段用的是不是被查的这一版"
    lines = ["  " + SHORT_NOTE % (which, number), version_line(run)]
    lines += maybe_another_text(run)
    if skill["not_in_target"]:
        lines.append("  被查目录里没有：" + "、".join(skill["not_in_target"]))
    lines += said_text(run, records.EXCERPT_LENGTH)
    if skill["scripts_run"]:
        lines.append("  执行的脚本：" + "、".join("%s %d 次" % (item["path"], item["times"]) for item in skill["scripts_run"]))
    if run["failed_total"]:
        lines.append("  报错的有 %d 步：%s" % (run["failed_total"], "；".join(
            "第 %d 行 %s" % (item["record_line"], records.excerpt(item["what"], length=100)) for item in run["failed_steps"]))
            + ("；……" if run["failed_total"] > len(run["failed_steps"]) else ""))
    if skill["writes"]:
        lines.append(writes_line(skill))
    places = ["第 %d 行 %s" % (place["record_line"], "、".join(item["path"] for item in place["files"]))
              for place in run["skill"]["source_read_places"]]
    lines.append("  读了源码的位置：" + ("；".join(places) or "没有"))
    return lines


def version_line(run):
    return "  载入的是不是这一版：%s。%s" % (run["loaded_version"]["result"], run["loaded_version"]["detail"])


def writes_line(skill):
    return "  往 Skill 目录写：" + ("、".join(sorted({item["path"] for item in skill["writes"]})) or "没有")


def said_text(run, length=records.WORDS_LENGTH):
    """引出这一段的话，和这一段之后的下一句话。"""
    lines = []
    if run["said"]:
        lines.append("  %s（第 %d 行）：%s" % ("用户原话" if run["said"]["who"] == "用户" else run["said"]["who"],
                                          run["said"]["record_line"], records.excerpt(run["said"]["text"], length=length)))
    if run["next_said"]:
        lines.append("  这一段之后%s的下一句话（第 %d 行）：%s" % (
            run["next_said"]["who"], run["next_said"]["record_line"], records.excerpt(run["next_said"]["text"], length=length)))
    return lines


def maybe_another_text(run):
    if not run["maybe_another_skill"]:
        return []
    return ["  可能是同名的另一个 Skill，拿不准：%s。在 %s" % (run["maybe_another_skill"], "、".join(run["skill"]["found_at"]))]


def other_skill_text(result):
    if not result["other_skill_uses"]:
        return []
    lines = ["", "同名的另一个 Skill（%d 次），不是被查的这个，不算它的使用" % len(result["other_skill_uses"])]
    return lines + ["- %s，%s，%s，%s。在 %s。%s" % (item["agent"], short_name(item["record"]), item["started"] or "时间不明", item["how"],
                                               item["found_at"], item["reason"]) for item in result["other_skill_uses"]]


def other_findings_text(result):
    if not result["other_version_findings"]:
        return []
    lines = ["", "别的版本的段里的问题，不算这一版的，不计入下面的条数（%d）" % len(result["other_version_findings"])]
    for item in result["other_version_findings"]:
        lines.append("- %s  %s" % (item["file"], item["message"]))
    return lines


def range_text(run):
    return "整份" if run["whole_record"] else "第 %s 到 %s 行" % (run["first_line"], run["last_line"])


def records_text(result):
    lines = ["", "怎么分段", "- " + result["span_rule"][0], "- " + result["span_rule"][1]]
    if result["use_rules"]:
        lines += ["", "凭什么认定在用"] + ["- " + rule for rule in result["use_rules"]]
    lines += ["", "记录"]
    for item in result["records"]:
        lines.append("- %s，%s%s：整份 %s，%d 次工具调用，用到它 %d 次" % (
            short_name(item["record"]), item["agent"], "，由程序启动" if item["by_program"] else "", duration(item["seconds"]), item["tool_calls"], item["uses"]))
        if item["missing"]:
            lines.append("  这份记录里没有：%s" % "；".join(item["missing"]))
        outside = item["outside_uses"]
        if outside["files_read"]:
            lines.append("  各段之外读过它的文件：%s" % find.some(outside["files_read"]))
        if outside["files_written"]:
            lines.append("  各段之外改过它的文件：%s" % find.some(outside["files_written"]))
    return lines


def steps_text(run):
    head, omitted, tail = shorten(run["steps"], STEPS_IN_TEXT)
    if run["steps_omitted"]:
        omitted += run["steps_omitted"]["count"]
    lines = ["  步骤（共 %d 步）：" % run["steps_total"]]
    lines += step_lines(head)
    if omitted:
        lines.append("    …… 省略 %d 步，JSON 输出里留得更多" % omitted)
        lines += step_lines(tail)
    return lines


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


def places_text(run):
    lines = []
    for place in run["skill"]["source_read_places"]:
        read = "、".join("%s（%s %s）" % (item["path"], item["tool"], item["extent"]) for item in place["files"])
        when = "" if place["at_seconds"] is None else "，第 %d 秒" % place["at_seconds"]
        lines.append("    - 记录第 %d 行%s，读了 %s" % (place["record_line"], when, read))
        if place["before"]:
            together = "（和这一步同时发出，读的时候还没看到它的结果）" if place["before_result_unseen"] else ""
            lines.append("      前一步%s：[%s] %s" % (together, place["before"]["who"], place["before"]["what"]))
        lines.append("      这一步：%s" % place["what"])
        if place["after"]:
            lines.append("      后一步：[%s] %s" % (place["after"]["who"], place["after"]["what"]))
    return lines


def run_text(number, run):
    skill = run["skill"]
    lines = ["", "第 %d 段：%s，%s，%s" % (number, run["agent"], short_name(run["record"]), range_text(run))]
    if run["folded"]:
        return lines + folded_text(number, run)
    where = "" if run["how_line"] is None else "，记录第 %d 行" % run["how_line"]
    lines.append("  怎么开始的：%s%s%s" % (run["how"], "（推断）" if run["how_inferred"] else "", where))
    lines += said_text(run)
    lines.append(version_line(run))
    lines += maybe_another_text(run)
    lines += ["  留意：" + reason for reason in run["maybe_not_use"]]
    if run["other_skills"]:
        lines.append("  这一段里还载入了别的 Skill：" + "、".join(run["other_skills"]))
    if run["image_rounds"]["rounds"]:
        lines.append("  从第一次看图到最后一次看图：%s，中间的修改也算在内" %
                     duration(run["image_rounds"]["first_to_last_seconds"]))
    if run["slowest_steps"]:
        lines.append("  最慢的几步：" + "；".join("第 %d 秒的 %s，生成 %d 秒，执行 %d 秒" % (
            s["at_seconds"] or 0, s["label"], round(s["generate_seconds"]), round(s["run_seconds"]))
            for s in run["slowest_steps"]))
    lines.append("  Skill 的位置：" + ("、".join(skill["found_at"]) or "没找到"))
    for kind, title in (("doc", "读了的文档"), ("asset", "读了的其他资产"), ("source", "读了的源码")):
        entries = [e for e in skill["files_read"] if e["kind"] == kind]
        lines.append("  %s：%s" % (title, "、".join("%s（%s）" % (
            "整个目录" if e["path"] == "." else e["path"], "，".join(dict.fromkeys("%s %s" % (h["tool"], h["extent"]) for h in e["how"])))
            for e in entries) or "没有"))
    lines += places_text(run)
    if skill["not_in_target"]:
        lines.append("  被查目录里没有，这一段用的可能是别的版本：" + "、".join(skill["not_in_target"]))
    lines.append("  执行的脚本：" + ("、".join("%s %d 次（退出码 0 有 %d 次，非 0 有 %d 次，看不出 %d 次）" % (
        s["path"], s["times"], s["exit_zero"], s["exit_nonzero"], s["exit_unknown"]) for s in skill["scripts_run"]) or "没有"))
    lines.append(writes_line(skill))
    return lines + outputs_text(run) + rounds_text(run) + steps_text(run)


def save_drafts(result, target, words, path):
    """把候选写进文件，结果里只记数和文件的位置。"""
    drafts, dropped = drafts_of.collect(result["hits"], target.names)
    try:
        drafts_of.write(path, drafts_of.to_markdown(target.name, words, drafts, dropped))
    except OSError as exc:
        print("runs.py: 候选写不了：%s" % exc, file=sys.stderr)
        sys.exit(common.EXIT_INCOMPLETE)
    used = sum(bool(draft["used"]) for draft in drafts)
    result["drafts"] = {"file": path, "matched": len(result["hits"]), "used": used, "not_used": len(drafts) - used,
                        "repeated": sum(draft["times"] - 1 for draft in drafts), "looks_private": sum(bool(draft["private"]) for draft in drafts), "dropped": dropped}


def drafts_text(drafts):
    lines = ["触发题的候选：%s" % drafts["file"], "里面是用户原话，没有脱敏。脱敏、给用户看过、同意了，才能写进题库。", "",
             "- 含这些词的 %d 句，整理出 %d 句：当时用上了它的 %d 句，没用上的 %d 句" % (
                 drafts["matched"], drafts["used"] + drafts["not_used"], drafts["used"], drafts["not_used"]),
             "- 像是有路径、网址、邮箱这类内容的 %d 句。人名和项目名脚本认不出" % drafts["looks_private"]]
    lines += ["- 重复的合成一句，少了 %d 句" % drafts["repeated"]] if drafts["repeated"] else []
    return lines + ["- 没要的：%s %d 句" % (label, drafts["dropped"][key]) for key, label in drafts_of.DROPPED if drafts["dropped"][key]]


DIRECTORY_OPTIONS = {"claude-code": "--projects-dir", "codex": "--codex-dir", "antigravity": "--antigravity-dir"}


def directories_to_search(parser, given, chosen):
    """返回 [(读记录的模块, 目录)]。指定了位置又没说找哪家的，只找指定了的。"""
    keys = chosen or [key for key, folder in given.items() if folder] or list(given)
    directories = []
    for reader in agents.READERS:
        if reader.KEY not in keys:
            continue
        folder = os.path.abspath(os.path.expanduser(given[reader.KEY] or reader.DEFAULT_DIR))
        if given[reader.KEY] and not os.path.isdir(folder):
            parser.error("记录目录不存在：%s" % folder)
        directories.append((reader, folder))
    if not any(os.path.isdir(folder) for _, folder in directories):
        parser.error("一家的记录目录都没找到：%s" % "、".join(folder for _, folder in directories))
    return directories


def main():
    parser = argparse.ArgumentParser(
        description="从 Claude Code、Codex、Antigravity 的会话记录里看一个 Skill 每次被用到时花了多少、做了什么；"
                    "或用 --find 找记录，用 --missed 找该用没用的地方。",
        epilog="退出码：0 查完，没有严重问题；1 查完，有严重问题；2 没查完或参数错误。--find 和 --missed 一条没找到也是 0。"
               "例：runs.py my-skill --find --format text；runs.py my-skill --missed 提交 commit --format text")
    parser.add_argument("skill", help="Skill 目录，或 Skill 名。给目录时会比较载入的是不是这一版")
    parser.add_argument("records", nargs="*", help="要分析的会话记录，.jsonl 或 .jsonl.zst 文件，可以给几份，哪家的都行")
    parser.add_argument("--find", action="store_true", help="在本机的记录里找提到这个 Skill 的记录，分类列出来")
    parser.add_argument("--missed", nargs="+", metavar="词",
                        help="在用户原话里找含这些词的地方，列出那一轮有没有调用这个 Skill。不分大小写，不看空格，含一个就算")
    parser.add_argument("--drafts", metavar="目录",
                        help="配合 --missed，把找到的用户原话整理成触发题的候选，写进这个目录。里面是没脱敏的原话")
    parser.add_argument("--summary", action="store_true",
                        help="只报几次使用合起来的数，不逐段报。没给记录时，在本机找出在用它的记录来算")
    parser.add_argument("--last", type=int, metavar="几份",
                        help="不给记录，自己在本机找最近几份在用它和开发时试跑的来逐段分析")
    parser.add_argument("--expand", type=int, nargs="+", default=[], metavar="段号",
                        help="逐段分析时，把这几段展开。不是被查这一版的、看不出版本的段，缺省只给摘要")
    parser.add_argument("--agent", action="append", choices=[reader.KEY for reader in agents.READERS],
                        help="配合 --find、--last、--missed 或 --summary，只找这一家的记录，可以写几次。缺省都找")
    for reader in agents.READERS:
        parser.add_argument(DIRECTORY_OPTIONS[reader.KEY], default=None, dest="directory_" + reader.KEY, metavar="目录",
                            help="%s 的记录在哪，配合 --find、--last、--missed 或 --summary，缺省 %s" % (reader.NAME, reader.DEFAULT_DIR))
    parser.add_argument("--format", choices=("json", "text"), default="json", help="输出格式，缺省 json")
    args = parser.parse_args()
    searching = args.find or bool(args.missed) or args.last is not None or args.summary and not args.records
    if args.last is not None and (args.find or args.missed or args.summary):
        parser.error("--last 不能和 --find、--missed、--summary 一起用")
    if args.last is not None and args.last < 1:
        parser.error("--last 要写 1 以上的数")
    if args.find and args.missed:
        parser.error("--find 和 --missed 一次只能用一个")
    if args.summary and (args.find or args.missed):
        parser.error("--summary 不能和 --find、--missed 一起用")
    if args.missed and not all(word.strip() for word in args.missed):
        parser.error("--missed 的词不能是空的")
    if args.drafts and not args.missed:
        parser.error("--drafts 只能配合 --missed")
    if searching and args.records:
        parser.error("--find、--last 和 --missed 不能和记录一起给")
    if args.expand and (args.find or args.missed or args.summary):
        parser.error("--expand 只能在逐段分析记录时用")
    given = {reader.KEY: getattr(args, "directory_" + reader.KEY) for reader in agents.READERS}
    if not searching and (args.agent or any(given.values())):
        parser.error("--agent 和指定记录位置的参数只能在本机找记录时用")
    if not searching and not args.records:
        parser.error("要给记录，或用 --last 找最近几份来分析")
    try:
        target = records.SkillTarget(args.skill)
    except ValueError as exc:
        parser.error(str(exc))
    if args.drafts:
        try:
            drafts_path = drafts_of.place_for(target.name, args.drafts)
        except ValueError as exc:
            parser.error(str(exc))
    if searching:
        directories = directories_to_search(parser, given, args.agent)
    if args.find:
        result = find.find_records(target, directories)
        lines = find.find_text(result)
    elif args.missed:
        result = find.find_missed(target, directories, args.missed)
        if args.drafts:
            save_drafts(result, target, args.missed, drafts_path)
        for hit in result["hits"]:
            del hit["full"]
        lines = drafts_text(result["drafts"]) if args.drafts else find.missed_text(result)
    elif args.summary:
        result = summarize_uses(target, args.records, common.Report("runs.py"), given=True) if args.records else summarize_found(target, directories)
        lines = ["%s：%s" % (target.name, result["status"])]
        lines += together_text(result) + use_records_text(result["use_records"])
        lines += common.findings_text(result) + common.scope_text(result)
    else:
        result = analyze_last(target, directories, args.last, args.expand) if args.last else analyze(target, args.records, args.expand)
        lines = ["%s：%s" % (target.name, result["status"])] + (last_text(result["last"]) if args.last else []) + tables_text(result["runs"]) + together_text(result) + records_text(result)
        for number, run in enumerate(result["runs"], 1):
            lines += run_text(number, run)
        lines += other_skill_text(result) + other_findings_text(result) + common.findings_text(result) + common.scope_text(result)
    common.print_result(result, args.format, lines)
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(common.run(main))
