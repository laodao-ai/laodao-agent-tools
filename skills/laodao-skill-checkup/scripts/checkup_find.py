"""在本机各家 Agent 的记录里找一个 Skill：哪几份记录用过它，用户哪些话可能该用它。"""
import os
import re

import checkup_agents as agents
import checkup_claude as claude
import checkup_files as files
import checkup_records as records

BY_READING = "读 SKILL.md"


def local_time(moment):
    return moment.astimezone().strftime("%Y-%m-%d %H:%M") if moment else None


def table(rows):
    lines = ["| " + " | ".join(row) + " |" for row in rows]
    lines.insert(1, "|" + "---|" * len(rows[0]))
    return lines


def is_target(name, target):
    return str(name).strip().lstrip("/$").split(":")[-1] in target.names


def uses_in(record, use, target):
    """明确用了它的每一处，按先后排。Claude Code 只认 Skill 工具和斜杠命令。
    别家没有 Skill 工具，模型读 SKILL.md 就是用它的办法，也算。"""
    found = [load for load in record.skill_loads
             if is_target(load.name, target) or load.base and os.path.basename(load.base.rstrip("/")) in target.names]
    if record.agent != claude.NAME:
        # 记录里只出现过一个 Skill 目录时，才说得准读的是哪一份。
        base = next(iter(use.roots)) if len(use.roots) == 1 else None
        found += [records.SkillLoad(BY_READING, target.name, call.line, call.at, base, call.file_text or call.output, with_frontmatter=True)
                  for call, _ in use.skill_md_calls]
    return sorted(found, key=lambda load: load.line)


class Search:
    """一次查找。directories 是 [(读记录的模块, 目录)]，report 记下没找完的地方。"""

    def __init__(self, report, directories):
        self.report, self.directories = report, directories

    def cannot_read(self, exc):
        self.report.add_unverified("找记录", "读不了：%s" % exc.strerror, file=exc.filename, blocks_pass=True)

    def run(self, work, wanted, *arguments):
        """每份记录跑一次 work。wanted(reader, path) 为假的跳过。返回 [(读记录的模块, 路径, 结果)]。"""
        tasks, sizes = [], []
        for reader, directory in self.directories:
            if not os.path.isdir(directory):
                self.report.add_not_checked("%s 的记录" % reader.NAME, "没有找到它的目录 %s" % directory)
                continue
            found, unreadable = reader.find_files(directory, self.cannot_read)
            found = [path for path in found if wanted(reader, path)]
            self.report.add_completed("%s 的记录" % reader.NAME, "%d 份，在 %s" % (len(found), directory))
            for reason in unreadable:
                self.report.add_unverified("找记录", "%s：%s" % (reader.NAME, reason), file=directory)
            for path in found:
                try:
                    sizes.append(os.path.getsize(path) * (3 if path.endswith(files.ZST) else 1))
                    tasks.append((reader.KEY, path) + arguments)
                except OSError as exc:
                    self.cannot_read(exc)
        for name, folder, count in agents.unsupported_here():
            self.report.add_not_checked("%s 的记录" % name, "%s 下有 %d 份，没有读它的模块" % (folder, count))
        done = []
        for task, (result, problem) in zip(tasks, files.map_files(work, tasks, sizes)):
            if problem:
                self.report.add_unverified("找记录", "读不了：%s" % problem, file=task[1], blocks_pass=True)
            else:
                done.append((agents.by_key(task[0]), task[1], result))
        return done


def _read_mentions(reader, path, needles):
    """只解析提到它的那些行。没提到时返回 None。"""
    picked = files.pick(path, needles, lambda line: any(mark in line for mark in reader.USE_MARKS),
                        reader.CONTEXT_MARKS, reader.TIME_MARK)
    if not picked.mentioned:
        return None
    return reader.read(path) if reader.READ_WHOLE_FILE else reader.read(path, picked.rows)


def find_uses(report, directories, target):
    """用过它的记录，最近用的在前：[{record, agent, times, last_used}]。当前会话不算。"""
    found = []
    for reader, path, uses in Search(report, directories).run(_uses_one, lambda reader, path: True, target, files.needles_of(target.names)):
        if uses:
            found.append({"record": path, "agent": reader.NAME, "times": len(uses), "last_used": local_time(uses[-1])})
    return sorted(found, key=lambda item: item["last_used"] or "", reverse=True)


def _uses_one(task):
    key, path, target, needles = task
    reader = agents.by_key(key)
    try:
        record = _read_mentions(reader, path, needles)
        if record is None:
            return [], None
        session = os.environ.get(reader.SESSION_VARIABLE) if reader.SESSION_VARIABLE else None
        if session and session in (record.session, record.parent):
            return [], None
        return [load.at for load in uses_in(record, records.SkillUse(record, target), target)], None
    except OSError as exc:
        return None, exc.strerror or str(exc)


# ── 该用没用 ───────────────────────────────────────────

def find_missed(report, directories, target, words):
    """用户原话里含这些词的地方，那一轮有没有用它。子代理的记录里没有用户说话，不看。"""
    hits, seen = [], set()
    for reader, path, found in Search(report, directories).run(
            _missed_one, lambda reader, path: not reader.has_no_speech(path), target, words, files.needles_of(target.names)):
        for hit in found:
            # 续接的会话会把旧的话再抄一遍。
            key = hit.pop("key")
            if key is None or key not in seen:
                hits.append(dict(hit, agent=reader.NAME, record=path))
            seen.add(key)
    return sorted(hits, key=lambda hit: hit["at"] or "", reverse=True)


def _missed_one(task):
    key, path, target, words, needles = task
    reader = agents.by_key(key)
    # 中文和英文挨着时，有人加空格有人不加。
    pattern = re.compile("|".join(r"\s*".join(map(re.escape, re.sub(r"\s+", "", word))) for word in words), re.I)
    try:
        rows = files.pick(path, reader.SPEECH_MARKS, reader.keep_speech, time_mark=reader.TIME_MARK).rows
        said = reader.speech(rows)
        matched = [(mark, item, pattern.search(item.text)) for mark, item in said if pattern.search(item.text)]
        if not matched:
            return [], None
        record = _read_mentions(reader, path, needles)
        lines = [load.line for load in uses_in(record, records.SkillUse(record, target), target)] if record else []
        listings = reader.skill_lists(files.pick(path, reader.LIST_MARKS, lambda line: True, time_mark=reader.TIME_MARK).rows) if reader.LIST_MARKS else []
        found = []
        for mark, item, match in matched:
            end = next((other.line for _, other in said if other.starts_turn and other.line > item.line), float("inf"))
            names = next((names for line, names in reversed(listings) if line < end), None)
            found.append({"key": mark, "record_line": item.line, "at": local_time(item.at),
                          "said": records.excerpt(item.text, re.sub(r"\s+", " ", match.group(0))),
                          "used": any(item.line <= line < end for line in lines),
                          "listed": None if names is None else any(is_target(name, target) for name in names)})
        return found, None
    except OSError as exc:
        return None, exc.strerror or str(exc)


LISTED = {True: "", False: "；当时的可用清单里没有它，不算漏", None: "；不知道当时装没装它"}


def missed_text(hits):
    missed = [hit for hit in hits if not hit["used"]]
    lines = ["含这些词的 %d 句，那一轮用了它的 %d 句，没用的 %d 句。" % (len(hits), len(hits) - len(missed), len(missed)),
             "没用的算不算漏，看原话是不是在要它做的事。", ""]
    return lines + ["- %s　%s\n  %s:%d%s" % (hit["at"] or "时间不明", hit["said"], hit["record"], hit["record_line"], LISTED[hit["listed"]])
                    for hit in missed[:60]] + (["- 另有 %d 句更早的没列" % (len(missed) - 60)] if len(missed) > 60 else [])
