"""在本机各家 Agent 的记录里找一个 Skill：哪几份记录用过它，用户哪些话可能该用它。"""
import collections
import os
import re
from datetime import datetime, timezone

import checkup.records.agents as agents
import checkup.records.claude as claude
import checkup.base.files as files
import checkup.base.secrets as secrets
import checkup.records.records as records

BY_READING = "读 SKILL.md"
OLD_FORMAT = "旧格式"


def local_time(moment):
    return moment.astimezone().strftime("%Y-%m-%d %H:%M") if moment else None


def table(rows):
    lines = ["| " + " | ".join(row) + " |" for row in rows]
    lines.insert(1, "|" + "---|" * len(rows[0]))
    return lines


def is_target(name, target):
    return str(name).strip().lstrip("/$").split(":")[-1] in target.names


def _attempts(record, use, target):
    """Claude Code 可以用 Skill 工具或斜杠命令载入。其他宿主还可以直接读入口。"""
    found = [load for load in record.skill_loads
             if is_target(load.name, target) or load.base and os.path.basename(load.base.rstrip("/")) in target.names]
    # Claude Code 有专门的载入方式。在那里直接读 SKILL.md，多半是在改这个 Skill。
    if record.agent != claude.NAME:
        # 记录里只出现过一个 Skill 目录时，才说得准读的是哪一份。
        base = next(iter(use.roots)) if len(use.roots) == 1 else None
        found += [records.SkillLoad(BY_READING, target.name, call.line, call.at, base, text,
                                   with_frontmatter=True, status=status, call_id=call.call_id)
                  for call, status, text in use.entry_reads]
    return sorted(found, key=lambda load: load.line)


def uses_in(record, use, target):
    return [load for load in _attempts(record, use, target) if load.status == "loaded"]


def load_events(record, use, target):
    """输出保留每次尝试的定位和结果，不附带工具返回的原文。"""
    return [dict(line=load.line, how=load.how, status=load.status, call_id=records.public_id(load.call_id))
            for load in _attempts(record, use, target)]


def _order(moment):
    """按原始时刻排序。时间未知的记录排在已知的之后，不用文件时间推算。"""
    return moment.astimezone(timezone.utc) if moment else datetime.min.replace(tzinfo=timezone.utc)


def identity(path):
    """同一文件的软、硬链接只占一个名额。读不了的文件仍交给调用者报告。"""
    try:
        info = os.stat(path)
    except OSError:
        return os.path.realpath(path)
    return (info.st_dev, info.st_ino) if info.st_ino else os.path.realpath(path)


class Search:
    """一次查找。directories 是 [(读记录的模块, 目录)]，report 记下没找完的地方。"""

    def __init__(self, report, directories):
        self.report, self.directories = report, directories

    def cannot_read(self, exc):
        self.report.add_unverified("找记录", "读不了：%s" % exc.strerror, file=exc.filename, blocks_pass=True)

    def run(self, work, wanted, *arguments):
        """每份记录跑一次 work。wanted(reader, path) 为假的跳过。返回 [(读记录的模块, 路径, 结果)]。
        work 返回 (结果, 读不了的原因)。结果是 OLD_FORMAT 的只记份数。"""
        tasks, sizes, seen = [], [], set()
        for reader, directory in self.directories:
            if not os.path.isdir(directory):
                self.report.add_not_checked("%s 的记录" % reader.NAME, "没有找到它的目录 %s" % directory)
                continue
            found, unreadable = reader.find_files(directory, self.cannot_read)
            selected = []
            for path in found:
                if not records.within_directory(directory, path):
                    self.report.add_unverified("找记录", "记录指向查找范围外，未读取", file=path)
                    continue
                if secrets.is_secret_file(path):
                    self.report.add_unverified("找记录", "跳过受限文件", file=path)
                    continue
                # 别名不能占用最近 N 份的名额，也不能把子代理的记录当作用户请求。
                actual = os.path.realpath(path)
                key = identity(actual)
                if key not in seen and wanted(reader, actual):
                    seen.add(key)
                    selected.append(actual)
            self.report.add_completed("%s 的记录" % reader.NAME, "%d 份，在 %s" % (len(selected), directory))
            for reason in unreadable:
                self.report.add_unverified("找记录", "%s：%s" % (reader.NAME, reason), file=directory)
            for path in selected:
                try:
                    sizes.append(os.path.getsize(path) * (3 if path.endswith(files.ZST) else 1))
                    tasks.append((reader.KEY, path) + arguments)
                except OSError as exc:
                    self.cannot_read(exc)
        done, old = [], collections.Counter()
        for task, (result, problem) in zip(tasks, files.map_files(work, tasks, sizes)):
            if problem:
                self.report.add_unverified("找记录", "读不了：%s" % problem, file=task[1], blocks_pass=True)
            elif result == OLD_FORMAT:
                old[agents.by_key(task[0]).NAME] += 1
            else:
                done.append((agents.by_key(task[0]), task[1], result))
        for name, count in old.items():
            self.report.add_unverified("找记录", "跳过 %d 份旧格式的 %s 记录，读不了" % (count, name))
        return done


def _read_mentions(reader, path, needles):
    """先筛掉只有可用清单的记录，确认有候选后再补读上下文和工具结果。"""
    picked = files.pick(path, needles, lambda line: any(mark in line for mark in reader.USE_MARKS),
                        time_mark=reader.TIME_MARK)
    if not picked.rows:
        return None
    if reader.READ_WHOLE_FILE:
        return reader.read(path)
    # 工具结果通常只写调用 ID，不重复 Skill 名。只补读候选调用的返回行，避免解析整份历史。
    candidate = reader.read(path, picked.rows)
    keys = {str(key) for key, call in candidate.calls.items()
            if key is not None and call.kind in (records.SKILL, records.SHELL) and not call.has_result}
    ids = tuple(files.needles_of(keys))
    marks = reader.CONTEXT_MARKS + (reader.RESULT_MARKS if ids else ())
    if not marks:
        return candidate
    rows = dict(picked.rows)
    extra = files.pick(path, marks, lambda line: any(mark in line for mark in reader.CONTEXT_MARKS + ids),
                       time_mark=reader.TIME_MARK)
    rows.update(extra.rows)
    return reader.read(path, sorted(rows.items()))


def find_uses(report, directories, target):
    """用过它的记录，最近用的在前：[{record, agent, times, last_used, merged_copies}]。当前会话不算。

    续接的会话会把旧的载入再抄一遍，同一次载入只算在最大的那份记录里。
    merged_copies 是另有几份记录抄了算在这里的载入。另返回 {记录: 算在别处的载入在哪几行}。"""
    searched = [(reader, path, size, loads) for reader, path, (size, loads) in Search(report, directories).run(
        _uses_one, lambda reader, path: True, target, files.needles_of(target.names))]
    owners = {}
    for _, path, _, loads in sorted(searched, key=lambda item: -item[2]):
        for key, _, _ in loads:
            if key is not None:
                owners.setdefault(key, path)
    found, elsewhere, copies = [], {}, {}
    for reader, path, _, loads in searched:
        kept = []
        for key, line, at in loads:
            owner = owners.get(key, path)
            if owner == path:
                kept.append(at)
            else:
                elsewhere.setdefault(path, set()).add(line)
                copies.setdefault(owner, set()).add(path)
        if kept:
            found.append({"record": path, "agent": reader.NAME, "times": len(kept), "last_used": max(kept, key=_order)})
    found.sort(key=lambda item: _order(item["last_used"]), reverse=True)
    for item in found:
        item["last_used"] = local_time(item["last_used"])
        item["merged_copies"] = len(copies.get(item["record"], ()))
    return found, elsewhere


def current_session(reader):
    return os.environ.get(reader.SESSION_VARIABLE) if reader.SESSION_VARIABLE else None


def _uses_one(task):
    """结果是 (文件大小, [(那一行的编号, 行号, 时间)])。"""
    key, path, target, needles = task
    reader = agents.by_key(key)
    try:
        if reader.is_old_format(path):
            return OLD_FORMAT, None
        record = _read_mentions(reader, path, needles)
        if record is None:
            return (0, []), None
        session = current_session(reader)
        if session and session in (record.session, record.parent):
            return (0, []), None
        loads = uses_in(record, records.SkillUse(record, target), target)
        return (os.path.getsize(path), [(record.row_ids.get(load.line), load.line, load.at) for load in loads]), None
    except OSError as exc:
        return None, exc.strerror or str(exc)


# ── 该用没用 ───────────────────────────────────────────

def find_missed(report, directories, target, words):
    """用户原话里含这些词的地方，那一轮有没有用它。子代理的记录里没有用户说话，不看。当前会话不算。"""
    hits, seen = [], set()
    for reader, path, found in Search(report, directories).run(
            _missed_one, lambda reader, path: not reader.has_no_speech(path), target, words, files.needles_of(target.names)):
        for hit in found:
            # 续接的会话会把旧的话再抄一遍。
            key = hit.pop("key")
            if key is None or key not in seen:
                hits.append(dict(hit, agent=reader.NAME, record=path))
            seen.add(key)
    hits.sort(key=lambda hit: _order(hit["at"]), reverse=True)
    for hit in hits:
        hit["at"] = local_time(hit["at"])
    return hits


def _missed_one(task):
    key, path, target, words, needles = task
    reader = agents.by_key(key)
    # 中文和英文挨着时，有人加空格有人不加。
    pattern = re.compile("|".join(r"\s*".join(map(re.escape, re.sub(r"\s+", "", word))) for word in words), re.I)
    try:
        if reader.is_old_format(path):
            return OLD_FORMAT, None
        # 当前会话里有这次查询的原话，不是一次漏用。
        if reader.session_of(path) == current_session(reader):
            return [], None
        rows = files.pick(path, reader.SPEECH_MARKS, reader.keep_speech, time_mark=reader.TIME_MARK).rows
        said = reader.speech(rows)
        matched = [(mark, item, pattern.search(item.text)) for mark, item in said if pattern.search(item.text)]
        if not matched:
            return [], None
        record = _read_mentions(reader, path, needles)
        events = load_events(record, records.SkillUse(record, target), target) if record else []
        listings = reader.skill_lists(files.pick(path, reader.LIST_MARKS, lambda line: True, time_mark=reader.TIME_MARK).rows) if reader.LIST_MARKS else []
        found = []
        for mark, item, match in matched:
            end = next((other.line for _, other in said if other.starts_turn and other.line > item.line), float("inf"))
            names = next((names for line, names in reversed(listings) if line < end), None)
            attempts = [event for event in events if item.line <= event["line"] < end]
            states = {event["status"] for event in attempts}
            status = next((s for s in ("loaded", "unknown", "failed", "partial") if s in states), "absent")
            found.append({"key": mark, "record_line": item.line, "at": item.at,
                          "said": records.excerpt(item.text, re.sub(r"\s+", " ", match.group(0))),
                          "used": status == "loaded", "load_status": status, "load_events": attempts,
                          "listed": None if names is None else any(is_target(name, target) for name in names)})
        return found, None
    except OSError as exc:
        return None, exc.strerror or str(exc)


LISTED = {True: "", False: "；当时的可用清单里没有它，不算漏", None: "；不知道当时装没装它"}
NOT_LOADED = {"failed": "载入失败", "unknown": "载入结果未知", "partial": "只读部分或范围不明", "absent": "未见载入"}


def missed_text(hits):
    missed = [hit for hit in hits if not hit["used"]]
    lines = ["含这些词的 %d 句，确认载入 %d 句，未确认载入 %d 句。" % (len(hits), len(hits) - len(missed), len(missed)),
             "载入不证明完成任务。是否漏用须核对请求和当时的可用清单，调用失败和结果未知另列。", ""]
    return lines + ["- %s　%s\n  %s:%d　%s%s" % (hit["at"] or "时间不明", hit["said"], hit["record"], hit["record_line"],
                                               NOT_LOADED[hit["load_status"]], LISTED[hit["listed"]])
                    for hit in missed[:60]] + (["- 另有 %d 句更早的没列" % (len(missed) - 60)] if len(missed) > 60 else [])
