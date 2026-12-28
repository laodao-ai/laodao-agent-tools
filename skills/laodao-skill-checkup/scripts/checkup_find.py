"""在本机各家 Agent 的记录里找一个 Skill：哪些记录在用它，哪些地方用户说了相关的话却没用它。"""
import os
import re

import checkup_agents as agents
import checkup_codex as codex
import checkup_common as common
import checkup_files as files
import checkup_identity as identity
import checkup_records as records
import checkup_uses as uses_of

USING, TRYING, MAYBE, DEVELOPING, CHECKING, READING, ANOTHER = (
    "在用", "开发时试跑", "可能在用", "在开发", "在检查它", "只读没用", "同名的另一个 Skill")
CATEGORIES = (
    (USING, "明确调用了它，或者执行了它的脚本。没有 Skill 工具的 Agent，读了 SKILL.md 全文也算，标「推断」"),
    (TRYING, "子代理用了它，派它的主会话在改它的文件"),
    (MAYBE, "读了 SKILL.md，但看不出是照着做还是只看看"),
    (DEVELOPING, "没有调用过它，改了它的文件，或者读了它的源码又跑了它的测试"),
    (CHECKING, "在用 laodao-skill-checkup 检查它"),
    (READING, "只读了它的文件，没有调用，也没有执行脚本"),
    (ANOTHER, "名字一样，看位置和内容不是被查的这个。不算它的使用"),
)
CHECKUP_NAME = "laodao-skill-checkup"
TEST_RE = re.compile(r"\b(?:unittest|pytest|jest|vitest)\b|\b(?:npm|pnpm|yarn|bun|go|cargo|make)\s+(?:run\s+)?test\b|\bnode\s+--test\b")
MISSED_IN_TEXT = 60
# Codex 里没调用它的地方，先看什么。各版本给模型看的不一样，不能一律怪描述。
CODEX_ADVICE = (
    (codex.NAMES_ONLY, "0.176.0 起", "缺省只给模型看名字和位置，不给描述。先看名字能不能看出任务。"
                                    "用户设了 omit_skill_descriptions = false 时仍给描述，设没设没有查"),
    (codex.WITH_DESCRIPTIONS, "0.176.0 之前", "名字和描述都给模型看，两样都看"),
    (codex.UNKNOWN_LIST, "不知道版本", "记录里没有版本号，或者看不出是哪一种。先看名字，再看描述"),
)


def local_time(moment):
    return moment.astimezone().strftime("%Y-%m-%d %H:%M") if moment else None


class Search:
    """一次查找：找哪几家，各在哪，读了几份，哪些读不了。directories 是 [(读记录的模块, 目录)]。"""

    def __init__(self, check, directories):
        self.report = common.Report("runs.py")
        self.check = check
        self.directories = directories
        self.searched = {}
        self.tasks = []

    def cannot_read(self, exc):
        self.report.add_unverified(self.check, "读不了：%s" % exc.strerror, file=exc.filename, blocks_pass=True)

    def collect(self, wanted):
        """列出要读的记录。wanted(reader, path) 为假的跳过，不算在份数里。"""
        for reader, directory in self.directories:
            if not os.path.isdir(directory):
                self.report.add_not_checked("%s 的记录" % reader.NAME, "没有找到它的目录 %s" % directory)
                continue
            found, unreadable = reader.find_files(directory, self.cannot_read)
            found = [path for path in found if wanted(reader, path)]
            self.searched[reader.NAME] = len(found)
            self.tasks += [(reader.KEY, path) for path in found]
            for reason in unreadable:
                self.report.add_unverified(self.check, "%s：%s" % (reader.NAME, reason), file=directory)

    def run(self, work, *arguments):
        """返回 [(读记录的模块, 路径, 结果)]。读不了的记下来，不在结果里。"""
        tasks, sizes = [], []
        for key, path in self.tasks:
            try:
                size = os.path.getsize(path)
            except OSError as exc:
                self.cannot_read(exc)
                continue
            tasks.append((key, path) + arguments)
            # 压缩的读起来比占的地方大几倍。
            sizes.append(size * 3 if path.endswith(files.ZST) else size)
        done = []
        for task, (result, problem) in zip(tasks, files.map_files(work, tasks, sizes)):
            if problem:
                self.report.add_unverified(self.check, "读不了：%s" % problem, file=task[1], blocks_pass=True)
            else:
                done.append((agents.by_key(task[0]), task[1], result))
        return done

    def result(self, target, **sections):
        """汇总。写明读了哪几家、各几份，和本机还有哪些 Agent 的记录没读。"""
        for reader, directory in self.directories:
            if reader.NAME in self.searched:
                self.report.add_completed("%s 的记录" % reader.NAME, "%d 份，在 %s" % (self.searched[reader.NAME], directory))
        skipped = [reader.NAME for reader in agents.READERS if reader not in [item[0] for item in self.directories]]
        if skipped:
            self.report.add_not_checked("、".join(skipped) + " 的记录", "这次按参数没有找")
        for name, folder, count in agents.unsupported_here():
            self.report.add_not_checked("%s 的记录" % name, "%s 下有 %d 份，没有读它的模块，不知道里面用没用过" % (folder, count))
        result = self.report.as_dict(
            skill={"name": target.name, "directory": target.directory},
            agents=[{"agent": reader.NAME, "directory": directory, "searched": self.searched.get(reader.NAME)}
                    for reader, directory in self.directories],
            searched=sum(self.searched.values()), zst_reader=files.zst_reader(), **sections)
        result["status"] = "没找完" if result["exit_code"] == common.EXIT_INCOMPLETE else "找完了"
        return result


def _read_mentions(reader, path, needles):
    """粗筛一份记录。返回 (挑出来的行, Record)。没提到名字时 Record 是 None。"""
    picked = files.pick(path, needles, lambda line: any(mark in line for mark in reader.USE_MARKS),
                        reader.CONTEXT_MARKS, reader.TIME_MARK)
    if not picked.mentioned:
        return picked, None
    return picked, reader.read(path) if reader.READ_WHOLE_FILE else reader.read(path, picked.rows)


def _current_session(reader, record):
    """这份记录是不是当前会话的。认不出当前会话时返回 None。"""
    session = os.environ.get(reader.SESSION_VARIABLE) if reader.SESSION_VARIABLE else None
    if not session:
        return None
    if record.session == session:
        return "当前会话"
    return "当前会话的子代理" if record.parent == session else None


# ── 找记录 ────────────────────────────────────────────

def find_records(target, directories):
    """先按名字粗筛整个文件，再只解析提到它的那些行。"""
    search = Search("找记录", directories)
    search.collect(lambda reader, path: True)
    entries, mentioned_only = [], []
    for reader, path, entry in search.run(_find_one, target, files.needles_of(target.names)):
        if entry == "mentioned":
            mentioned_only.append({"agent": reader.NAME, "record": path})
        elif entry:
            entries.append(entry)
    editing = {entry["session"] for entry in entries
               if (entry["files_written"] or changed_unseen(entry)) and not entry["another_skill"]}
    for entry in entries:
        # used_as 是照怎么用它分的类。同名的另一个也分，汇总时要数它用了几次。
        entry["used_as"], entry["inferred"] = category(entry, target, entry["parent"] in editing)
        entry["category"] = ANOTHER if entry["another_skill"] else entry["used_as"]
    order = {name: index for index, (name, _) in enumerate(CATEGORIES)}
    entries.sort(key=lambda entry: entry["started"] or "", reverse=True)
    entries.sort(key=lambda entry: order[entry["category"]])
    search.report.add_completed("找记录", "%d 份记录，%d 份用过、读过或改过它，另有 %d 份只是提到名字" % (
        sum(search.searched.values()), len(entries), len(mentioned_only)))
    search.report.add_not_checked("记录的内容", "这一步只列出来。要分析，把路径传给本脚本")
    return search.result(
        target, skill_md_modified=skill_md_modified(target),
        current_session_known=any(reader.SESSION_VARIABLE and os.environ.get(reader.SESSION_VARIABLE)
                                  for reader, _ in directories),
        use_rules=[reader.RULE for reader, _ in directories],
        counts_by_category={name: sum(e["category"] == name for e in entries) for name, _ in CATEGORIES},
        counts_by_agent={agent: dict(
            [(name, sum(e["category"] == name and e["agent"] == agent for e in entries)) for name, _ in CATEGORIES],
            mentioned_only=sum(item["agent"] == agent for item in mentioned_only)) for agent in search.searched},
        records=entries, mentioned_only=mentioned_only)


def _find_one(task):
    """看一份记录。返回 (结果, 读不了的原因)。结果是 None、"mentioned" 或这份记录怎么碰了这个 Skill。"""
    key, path, target, needles = task
    reader = agents.by_key(key)
    try:
        picked, record = _read_mentions(reader, path, needles)
        if record is None:
            return None, None
        entry = describe(reader, path, record, target)
        if entry is None:
            return "mentioned", None
        entry["started"] = local_time(records.parse_time(picked.started))
        entry["ended"] = local_time(records.parse_time(picked.ended))
        entry["bytes"] = os.path.getsize(path)
        return entry, None
    except OSError as exc:
        return None, exc.strerror or str(exc)


def skill_md_modified(target):
    if not target.directory:
        return None
    try:
        return local_time(records.from_epoch(os.path.getmtime(os.path.join(target.directory, "SKILL.md"))))
    except OSError:
        return None


def describe(reader, path, record, target):
    """这份记录怎么碰了这个 Skill。没碰过返回 None。只碰过同名的另一个时，说的是那一个，another_skill 写明凭什么。"""
    part, other = uses_of.split(record, target)
    another = other is not None and not part.use.touched() and not part.loads
    if another:
        part = other
    use, loads = part.use, part.loads
    doubts = {identity.ANOTHER_SKILL: [], identity.NOT_SURE: [], identity.THIS_SKILL: []}
    for root, verdict in sorted(part.verdicts.items()):
        doubts[verdict.result].append("%s：%s" % (root, verdict.reason))
    runs = sum(entry["times"] for entry in use.scripts.values())
    others = sorted(name for name in use.reads if name != "SKILL.md")
    written = sorted({entry["path"] for entry in use.writes})
    if not (loads or runs or use.reads or written):
        return None
    return {
        "agent": reader.NAME,
        "record": path,
        "session": record.session,
        "parent": record.parent,
        "is_subagent": record.is_subagent,
        "by_program": record.by_program,
        "current_session": _current_session(reader, record),
        "loads": [{"record_line": load.line, "at": local_time(load.at), "how": load.how,
                   "inferred": load.how in uses_of.INFERRED} for load in loads],
        "scripts_run": runs,
        "files_read": others,
        "read_skill_md": "SKILL.md" in use.reads,
        "files_written": written,
        "tested": bool(use.source_calls) and tested(record, target),
        "another_skill": doubts[identity.ANOTHER_SKILL],
        "maybe_another_skill": doubts[identity.NOT_SURE],
        "checking": any(action.op == "exec" and "/%s/scripts/" % CHECKUP_NAME in action.path
                        for call in record.calls.values() if call.analysis for action in call.analysis.actions)
        and CHECKUP_NAME not in target.names,
    }


def tested(record, target):
    """跑过它自己的测试没有。测试命令里，或者先 cd 去的目录里，要有它的名字，不然是在测别的项目。"""
    for call in record.calls.values():
        here = ""
        for piece in re.split(r"&&|\|\||[;|\n]", call.command or ""):
            if piece.split()[:1] == ["cd"]:
                here = piece
            elif TEST_RE.search(piece) and any(name in here + piece for name in target.names):
                return True
    return False


def invoked_it(entry):
    return any(not load["inferred"] for load in entry["loads"])


def changed_unseen(entry):
    """多半是在改它，只是看不出改了哪些文件：用 Python 之类的脚本改，记录里没有写文件的那一笔。"""
    return entry["tested"] and not invoked_it(entry)


def category(entry, target, parent_is_editing):
    """返回 (类别, 是不是推断)。"""
    if changed_unseen(entry):
        return DEVELOPING, True
    invoked = invoked_it(entry)
    ran = entry["scripts_run"] and not entry["files_written"]
    using = TRYING if entry["is_subagent"] and parent_is_editing else USING
    if invoked or ran:
        return using, not invoked
    if entry["files_written"]:
        return DEVELOPING, False
    if entry["checking"]:
        return CHECKING, False
    if entry["loads"]:
        has_scripts = target.directory and any(path.startswith("scripts/") for path in target.files)
        # Claude Code 有 Skill 工具，没用工具只读文件，多半是在看。别家读 SKILL.md 就是用它的办法。
        if agents.by_name(entry["agent"]) is agents.claude:
            return (READING, False) if has_scripts else (MAYBE, True)
        return (MAYBE if has_scripts else using), True
    return READING, False


def table(rows):
    lines = ["| " + " | ".join(row) + " |" for row in rows]
    lines.insert(1, "|" + "---|" * len(rows[0]))
    return lines


def find_text(result):
    names = list(result["counts_by_agent"])
    lines = ["%s：%s" % (result["skill"]["name"], result["status"])]
    if result["skill_md_modified"]:
        lines.append("被查目录里 SKILL.md 的修改时间：%s" % result["skill_md_modified"])
    rows = [["类别"] + names + ["意思"]]
    rows += [[name] + [str(result["counts_by_agent"][agent][name]) for agent in names] + [meaning]
             for name, meaning in CATEGORIES]
    rows.append(["只是提到名字"] + [str(result["counts_by_agent"][agent]["mentioned_only"]) for agent in names]
                + ["多半是列在可用 Skill 的清单里，或者搜到过。下面不列，JSON 输出里有"])
    lines += ["", "各类有几份", ""] + table(rows)
    lines += ["", "凭什么认定在用"] + ["- " + rule for rule in result["use_rules"]]
    if not result["current_session_known"]:
        lines.append("- 认不出当前会话，没有标")
    for name, _ in CATEGORIES:
        entries = [entry for entry in result["records"] if entry["category"] == name]
        if entries:
            lines += ["", "%s（%d）" % (name, len(entries))]
        for entry in entries:
            lines.append("- %s　%s" % (entry["record"], "".join("【%s】" % tag for tag in tags_of(entry))))
            lines.append("  %s 到 %s；%.1f MB" % (entry["started"] or "不明", entry["ended"] or "不明", entry["bytes"] / 1e6))
            lines.append("  " + "；".join(reasons(entry)))
    return lines + common.scope_text(result)


def tags_of(entry):
    tags = [entry["agent"]]
    if entry["current_session"]:
        tags.append(entry["current_session"])
    elif entry["is_subagent"]:
        tags.append("子代理")
    if entry["by_program"]:
        tags.append("由程序启动")
    if entry["inferred"]:
        tags.append("推断")
    if entry["another_skill"]:
        tags.append(entry["used_as"])
    return tags


def some(paths, limit=6):
    names = ["整个目录" if path == "." else path for path in paths]
    return "、".join(names[:limit]) + ("，共 %d 个" % len(names) if len(names) > limit else "")


def reasons(entry):
    parts = []
    for how in dict.fromkeys(load["how"] for load in entry["loads"]):
        times = [load["at"] or "时间不明" for load in entry["loads"] if load["how"] == how]
        span = times[0] if len(times) == 1 else "%s 起，最后一次 %s" % (times[0], times[-1])
        parts.append("%s %d 次（%s）" % (how, len(times), span))
    if entry["scripts_run"]:
        parts.append("执行自带脚本 %d 次" % entry["scripts_run"])
    if entry["read_skill_md"] and not entry["loads"]:
        parts.append("只看了 SKILL.md 的几行")
    if entry["files_read"]:
        parts.append("读了别的文件：" + some(entry["files_read"]))
    if entry["files_written"]:
        parts.append("改过它的文件：" + some(entry["files_written"]))
    if entry["checking"]:
        parts.append("跑过 %s 的脚本" % CHECKUP_NAME)
    parts += ["凭什么说是另一个：" + words for words in entry["another_skill"]]
    parts += ["可能是同名的另一个，拿不准：" + words for words in entry["maybe_another_skill"]]
    return parts


# ── 找该用没用的 ─────────────────────────────────────────

def find_missed(target, directories, words):
    """在用户原话里找这些词。子代理和程序启动的记录没有用户说话，不看。
    每一处的 full 是没截短、没遮密钥的原话，只用来整理候选，不进输出。"""
    search = Search("找用户原话", directories)
    search.collect(lambda reader, path: not reader.has_no_speech(path))
    hits, seen = [], set()
    spoken = {name: 0 for name in search.searched}
    for reader, _, (keys, found) in search.run(_missed_one, target, words, files.needles_of(target.names)):
        # 续接和分叉的会话会把旧的话再抄一遍，按标识只算一次。
        copied = {key for key in keys if key and key in seen}
        spoken[reader.NAME] += sum(key not in copied for key in keys)
        hits += [hit for hit in found if hit.pop("key") not in copied]
        seen.update(keys)
    hits.sort(key=lambda hit: hit["at"] or "", reverse=True)

    def counts(chosen):
        used = sum(hit["used_this_turn"] is not None for hit in chosen)
        return {"matched": len(chosen), "used_this_turn": used, "not_used_this_turn": len(chosen) - used}

    search.report.add_completed("找用户原话", "%s；%d 句含这些词" % (
        "，".join("%s %d 句" % item for item in spoken.items()), len(hits)))
    search.report.add_not_checked("算不算漏触发", "只列事实。用户那句话是不是在要这个 Skill 做的事，要读原话判断")
    not_used = [hit["listed"] for hit in hits if not hit["used_this_turn"]]
    listed = {"listed": not_used.count(True), "not_listed": not_used.count(False), "unknown": not_used.count(None)}
    if listed["unknown"]:
        search.report.add_not_checked("当时装没装这个 Skill", "没调用的有 %d 处，记录里没有当时的可用清单。那时还没装的话，没调用是正常的" % listed["unknown"])
    missed = [hit for hit in hits if hit["agent"] == codex.NAME and not hit["used_this_turn"]]
    by_version = [{"versions": versions, "count": sum(hit["codex_shows"] == shows for hit in missed), "look_at": advice}
                  for shows, versions, advice in CODEX_ADVICE]
    return search.result(target, words=words, counts=counts(hits), not_used_listed=listed, spoken=spoken,
                         codex_not_used=[item for item in by_version if item["count"]],
                         counts_by_agent={name: counts([hit for hit in hits if hit["agent"] == name]) for name in spoken},
                         hits=hits)


def _missed_one(task):
    """返回 ((每句话的标识, 含这些词的地方), 读不了的原因)。比的时候不看大小写和空格。"""
    key, path, target, words, names = task
    reader = agents.by_key(key)
    try:
        picked = files.pick(path, reader.SPEECH_MARKS, reader.keep_speech, time_mark=reader.TIME_MARK)
        said = reader.speech(picked.rows)
        matched = [(mark, item, [word for word in words if word_re(word).search(item.text)]) for mark, item in said]
        matched = [item for item in matched if item[2]]
        found = []
        if matched:
            _, record = _read_mentions(reader, path, names)
            listings = files.pick(path, reader.LIST_MARKS, lambda line: True, time_mark=reader.TIME_MARK).rows if reader.LIST_MARKS else []
            found = describe_hits(reader, path, matched, [item for _, item in said], record, target, reader.skill_lists(listings))
            version = codex.version_of(picked.rows) if reader is codex else None
            for hit in found:
                hit["codex_version"] = version
                hit["codex_shows"] = codex.skill_list_of(version) if reader is codex else None
        return ([mark for mark, _ in said], found), None
    except OSError as exc:
        return None, exc.strerror or str(exc)


def describe_hits(reader, path, matched, utterances, record, target, skill_lists):
    loads, touches, others = [], [], []
    if record is not None:
        part, other = uses_of.split(record, target)
        loads, touches = part.loads, _touches(part)
        others = _touches(other) if other else []
    hits = []
    for mark, item, found in matched:
        turn_end = next((other.line for other in utterances if other.starts_turn and other.line > item.line), uses_of.END)
        now = next((touch for touch in touches if item.line <= touch[0] < turn_end), None)
        another = next((touch for touch in others if item.line <= touch[0] < turn_end), None)
        before = [load for load in loads if load.line < item.line]
        # 清单常写在用户那句话后面，所以算到这一轮结束。
        names = next((names for line, names in reversed(skill_lists) if line < turn_end), None)
        hits.append({
            "key": mark, "agent": reader.NAME, "record": path, "record_line": item.line, "at": local_time(item.at),
            "words": found, "said": records.excerpt(item.text, first_word(item.text, found)),
            "said_length": len(item.text), "full": item.text,
            "accepted_suggestion": item.accepted, "while_working": not item.starts_turn,
            "used_this_turn": {"record_line": now[0], "how": now[1], "inferred": now[1] in uses_of.INFERRED} if now else None,
            "listed": None if names is None else any(uses_of.is_target(name, target) for name in names),
            "another_skill_this_turn": another[0] if another else None,
            "loaded_before": {"record_line": before[-1].line, "at": local_time(before[-1].at), "times": len(before)}
            if before else None,
            "current_session": _current_session(reader, record) if record is not None else None,
        })
    return hits


def _touches(part):
    """载入它、执行它的脚本的每一步：[(记录第几行, 怎么用的)]。"""
    found = [(load.line, load.how) for load in part.loads]
    found += [(run["record_line"], uses_of.BY_SCRIPT) for entry in part.use.scripts.values() for run in entry["runs"]]
    return sorted(found)


def word_re(word):
    """在原话里找这个词。中文和英文挨着时，有人加空格有人不加。"""
    return re.compile(r"\s*".join(re.escape(char) for char in re.sub(r"\s+", "", word)), re.I)


def first_word(text, words):
    """这些词在原话里的写法，截短时让它留在里面。"""
    first = min((word_re(word).search(text) for word in words), key=lambda match: match.start())
    return re.sub(r"\s+", " ", first.group(0))


LISTED_WORDS = {True: "当时的可用清单里有它", False: "当时的可用清单里没有它", None: "不知道当时的可用清单里有没有它"}


def missed_text(result):
    rows = [["Agent", "含这些词", "那一轮调用了", "没调用"]]
    rows += [[name, str(c["matched"]), str(c["used_this_turn"]), str(c["not_used_this_turn"])]
             for name, c in result["counts_by_agent"].items()]
    lines = ["%s：%s" % (result["skill"]["name"], result["status"]), "找的词：%s" % "、".join(result["words"]), ""]
    lines += table(rows) + ["", "一轮从这句话算起，到用户下一次开口之前。"]
    listed = result["not_used_listed"]
    if any(listed.values()):
        lines.append("没调用的 %d 处里，当时的可用清单里有它的 %d 处，没有的 %d 处，不知道的 %d 处。清单里没有它，模型就看不到它，不算漏触发。" % (
            sum(listed.values()), listed["listed"], listed["not_listed"], listed["unknown"]))
    if result["codex_not_used"]:
        lines += ["", "Codex 没调用的，先看什么"]
        lines += ["- %s（%d 处）：%s。" % (item["versions"], item["count"], item["look_at"]) for item in result["codex_not_used"]]
        lines.append("版本是会话开始时的。后来升级过的会话，这里看不出。")
    missed = [hit for hit in result["hits"] if not hit["used_this_turn"]]
    called = [hit for hit in result["hits"] if hit["used_this_turn"]]
    for title, hits, limit in (("那一轮没有调用它", missed, MISSED_IN_TEXT), ("那一轮调用了它", called, 10)):
        lines += ["", "%s（%d）" % (title, len(hits))]
        for hit in hits[:limit]:
            lines += hit_lines(hit)
        if not hits:
            lines.append("- 没有")
        if len(hits) > limit:
            lines.append("- 另有 %d 处更早的没列，JSON 输出里有全部" % (len(hits) - limit))
    return lines + common.scope_text(result)


def hit_lines(hit):
    notes = [hit["agent"]]
    if hit["agent"] == codex.NAME:
        notes = ["%s %s" % (codex.NAME, hit["codex_version"]) if hit["codex_version"] else codex.NAME + "，不知道版本"]
    if hit["used_this_turn"]:
        notes.append("%s%s，第 %d 行" % (hit["used_this_turn"]["how"], "（推断）" if hit["used_this_turn"]["inferred"] else "",
                                      hit["used_this_turn"]["record_line"]))
    if hit["another_skill_this_turn"]:
        notes.append("那一轮用的是同名的另一个 Skill，第 %d 行" % hit["another_skill_this_turn"])
    if hit["loaded_before"]:
        notes.append("此前这场会话里载入过 %d 次，最近一次在第 %d 行（%s）" % (
            hit["loaded_before"]["times"], hit["loaded_before"]["record_line"], hit["loaded_before"]["at"]))
    else:
        notes.append("此前这场会话里没有载入过")
    notes.append(LISTED_WORDS[hit["listed"]])
    if hit["accepted_suggestion"]:
        notes.append("这句是界面给的建议，用户采用了")
    if hit["while_working"]:
        notes.append("模型干活途中插进来的话")
    if hit["current_session"]:
        notes.append(hit["current_session"])
    return ["- %s  %s" % (hit["at"] or "时间不明", hit["said"]),
            "  %s；%s:%d" % ("；".join(notes), hit["record"], hit["record_line"])]
