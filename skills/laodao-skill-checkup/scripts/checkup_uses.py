"""在一份记录里分出每一次使用 Skill 的那一段，并比较载入的 SKILL.md 是不是被查的这一版。"""
import collections
import difflib
import os
import re

import checkup_frontmatter as frontmatter
import checkup_identity as identity
import checkup_records as records

# 这两种是从模型做的事推断出来的。其他的触发方式由各家读记录的模块给出，记录里有明确的一笔。
BY_READING = "读 SKILL.md"
BY_SCRIPT = "直接执行自带脚本"
INFERRED = (BY_READING, BY_SCRIPT)

END = float("inf")
SPAN_RULE = ("一段从载入 Skill 的那一步算起（Skill 工具、斜杠命令、用户点名、读 SKILL.md；没载入就直接执行自带脚本的，从执行那一步算起），"
             "到用户下一次开口之前模型的最后一步为止。模型干活途中用户插进来的话不断开。"
             "同一段里又调用一次这个 Skill，算新的一段。token 按整条消息算，载入那一步所在的消息算在这一段里。")
WHOLE_RULE = "整份记录是专门跑它的，报整份：子代理的任务说明里提到了它，或者整场会话用户只说了一句话、话里提到了它。"

SAME, DIFFERENT, UNKNOWN = "相同", "不同", "看不出"
# 一次使用归到哪一类。逐段的输出和汇总都按 group_of 分。
THIS_VERSION, OTHER_VERSION, UNKNOWN_VERSION = GROUPS = ("这一版", "别的版本", "看不出")
PART_IS_SAME = "只读了一部分，读到的相同"


class Load:
    """一次载入。text 是载入的内容，记录里没有时是 None。
    clean 说明内容就是文件本身；不是的话，是命令的输出，可能混着别的东西。base 是 Skill 目录，不知道时是 None。
    asked 是命令要了开头多少行，不是从头要的、又过了管道的是 None。"""

    def __init__(self, how, line, at, text=None, whole=True, clean=True, with_frontmatter=False, base=None, asked=None):
        self.how = how
        self.line = line
        self.at = at
        self.text = text
        self.whole = whole
        self.clean = clean
        self.with_frontmatter = with_frontmatter
        self.base = base
        self.asked = asked


FROM_THE_TOP_RE = re.compile(r"(?:第 1 到|前) (\d+) 行")


def is_target(name, target):
    return str(name).strip().lstrip("/$").split(":")[-1] in target.names


def find_loads(record, target, use):
    """按先后返回记录里每一次载入。"""
    loads = [Load(load.how, load.line, load.at, load.text, with_frontmatter=load.with_frontmatter,
                  base=use.normal(load.base) or use.only_root())
             for load in record.skill_loads
             if is_target(load.name, target) or load.base and os.path.basename(load.base.rstrip("/")) in target.names]
    for call, extent in use.skill_md_calls:
        clean = call.file_text is not None
        asked = FROM_THE_TOP_RE.fullmatch(extent)
        loads.append(Load(BY_READING, call.line, call.at, (call.file_text if clean else call.output) or None,
                          extent == "整份" and not call.partial, clean, with_frontmatter=True,
                          base=use.root_of_skill_md(call), asked=int(asked.group(1)) if asked else None))
    return sorted(loads, key=lambda load: load.line)


# 一份记录里和这个名字有关的使用。verdicts 是 {Skill 目录: 是不是被查的这个}。
Part = collections.namedtuple("Part", "use loads spans verdicts")


def split(record, target):
    """把同名的另一个 Skill 的使用分出去。返回 (被查的这个, 同名的另一个)，后一个没有时是 None。"""
    use = records.SkillUse(record, target)
    loads = find_loads(record, target, use)
    verdicts = {}
    for root in use.roots:
        texts = [load.text for load in loads if load.base == root and (load.clean or identity.shows_skill_md(load.text, target.names))]
        verdicts[root] = identity.judge(root, texts, target)
    others = {root for root, verdict in verdicts.items() if verdict.result == identity.ANOTHER_SKILL}
    if not others:
        return Part(use, loads, find_spans(record, target, use, loads), verdicts), None
    # 记录里没写载入的是哪一份时，只有全都是另一个的，才算到另一个头上。
    unknown_goes_to_other = others == use.roots
    parts = []
    for roots, is_other in ((use.roots - others, False), (others, True)):
        own = records.SkillUse(record, target, roots)
        here = [load for load in loads
                if (load.base in roots if load.base in verdicts else is_other == unknown_goes_to_other)]
        # 名字只在记录里出现过、目录都是另一个的，不能算用了这个。
        spans = find_spans(record, target, own, here) if own.touched() or here else []
        parts.append(Part(own, here, spans, {root: verdicts[root] for root in roots}))
    return tuple(parts)


class Span:
    """一次使用。first 和 last 是行号范围，不含 last。"""

    def __init__(self, how, line, first, last, whole, load, base, said, answer=None):
        """base 是用的那份 Skill 在哪。said 是引出这次使用的话，answer 是用户看完之后说的下一句。"""
        self.how = how
        self.line = line
        self.first = first
        self.last = last
        self.whole = whole
        self.load = load
        self.base = base
        self.said = said
        self.answer = answer


def find_spans(record, target, use, loads):
    turns = [item for item in record.utterances if item.starts_turn]
    if turns and use.used() and _is_dedicated(record, turns, target):
        load = loads[0] if loads else None
        return [Span(load.how if load else "没有载入", load.line if load else None, 0, END, True, load, load.base if load else use.only_root(), turns[0])]
    starts = [(load.line, load.how, load) for load in loads]
    starts += [(run["record_line"], BY_SCRIPT, None) for entry in use.scripts.values() for run in entry["runs"]]
    starts.sort(key=lambda item: item[0])
    spans = []
    for line, how, load in starts:
        if spans and line < spans[-1].last:
            if how in INFERRED or line == spans[-1].line:
                continue
            spans[-1].last = line
            spans[-1].answer = None
        answer = next((turn for turn in turns if turn.line > line), None)
        last = answer.line if answer else END
        if load is None:
            load = next((item for item in reversed(loads) if item.line < line), None)
        base = use.script_roots.get(line) if how == BY_SCRIPT else load.base
        said = next((item for item in reversed(record.utterances) if item.line <= line), None)
        spans.append(Span(how, line, line, last, False, load, base, said, answer))
    return spans


def _is_dedicated(record, turns, target):
    named = any(name in turns[0].text for name in target.names)
    return named and (record.is_subagent or len(record.utterances) == 1)


# 等这么久才来的后台消息，也另起一轮。
LONG_WAIT = 60


def find_rounds(record, part, span):
    """把一段拆成几轮。返回 [(这一轮的 Slice, 引出它的话或 None, 之前等了几秒)]。"""
    turn_starts = {item.line: item for item in record.utterances if item.starts_turn}
    first = part.events[0].line if part.events else span.first
    borders = [first]
    for before, event in zip(part.events, part.events[1:]):
        long_wait = event.kind in ("user", "note") and (event.at - before.at).total_seconds() >= LONG_WAIT
        if event.line > borders[-1] and (long_wait or event.line in turn_starts):
            borders.append(event.line)
    rounds = []
    ended = None
    for border, following in zip(borders, borders[1:] + [span.last]):
        piece = records.Slice(record, border, following)
        if not piece.events:
            continue
        waited = (piece.start() - ended).total_seconds() if ended else 0.0
        rounds.append((piece, turn_starts.get(border), waited))
        ended = piece.events[-1].at
    return rounds


def doubts(part, use, how):
    """这一段可能不是在用它的迹象。只列事实。"""
    found = []
    if use.writes:
        found.append("这一段里改了它的文件，可能是在开发它")
    if how not in INFERRED:
        return found
    others = set()
    for call in part.calls.values():
        paths = list(call.paths) if call.kind == records.READ else []
        paths += [a.path for a in call.analysis.actions if a.op in ("read", "search")] if call.analysis else []
        others.update(os.path.basename(os.path.dirname(path)) for path in paths
                      if os.path.basename(path) == "SKILL.md" and use.inside(use.normal(path)) is None)
    others -= {"", "."}
    if others:
        found.append("同一段里还读了别的 Skill 的 SKILL.md（%s），可能是在查看或检查，不是在用" % "、".join(sorted(others)))
    return found


# ── 版本 ─────────────────────────────────────────────

def group_of(version, missing):
    """version 是 compare_version 的结果，missing 是用到了、但被查目录里没有的文件。"""
    if version["result"] == DIFFERENT or missing:
        return OTHER_VERSION
    return THIS_VERSION if version["result"] == SAME else UNKNOWN_VERSION


def compare_version(load, target, base=None):
    """返回 {result, detail}。result 取 相同、不同、看不出。先比内容，内容比不全时再看路径上的版本号。"""
    found = _compare_content(load, target)
    if found["result"] == DIFFERENT or found["result"] == SAME and found["detail"] != PART_IS_SAME:
        return found
    same, words = identity.compare_places(identity.place_of(base), target.place)
    if same is not None:
        return _version(SAME if same else DIFFERENT, "%s。%s" % (words, found["detail"]))
    return _version(found["result"], "%s。%s" % (found["detail"], words) if words else found["detail"])


def _compare_content(load, target):
    if target.directory is None:
        return _version(UNKNOWN, "只给了名字，没有目录可比")
    if target.skill_text is None:
        return _version(UNKNOWN, "被查目录里没有能读的 SKILL.md")
    if load is None:
        return _version(UNKNOWN, "记录里没有载入 SKILL.md")
    if not load.text:
        return _version(UNKNOWN, "记录里没有留下载入的内容")
    if load.how == BY_READING:
        return _compare_reading(load, target.skill_text)
    return _compare_loaded(load, target.skill_text)


def _version(result, detail):
    return {"result": result, "detail": detail}


def _compare_loaded(load, skill_text):
    """宿主载入的。有的带 frontmatter，有的只有正文，正文后面可能接着参数。"""
    loaded = _clean(load.text)
    try:
        body = _clean(skill_text if load.with_frontmatter else frontmatter.split_document(skill_text)[1])
    except frontmatter.Missing:
        body = _clean(skill_text)
    what = "全文" if load.with_frontmatter else "正文"
    if body and body in loaded:
        return _version(SAME, "全文相同" if load.with_frontmatter else "正文相同。载入的内容不含描述，描述没比")
    loaded = re.sub(r"\n+ARGUMENTS: .*\Z", "", loaded, flags=re.S)
    if re.search(r"\$\{CLAUDE_|\$ARGUMENTS|\$\d|!`", body):
        return _version(UNKNOWN, "正文里有载入时会被替换的变量或命令，没法直接比")
    return _version(DIFFERENT, "%s有出入：%s" % (what, _difference(loaded, body)))


# nl 和 cat -n 加的行号。
LINE_NUMBER_RE = re.compile(r"(?m)^ *\d+(?:\t|$)")


def _compare_reading(load, skill_text):
    whole, text = _clean(skill_text), _clean(load.text)
    if whole in text:
        return _version(SAME, "全文相同")
    if load.clean and text:
        if load.whole:
            return _version(DIFFERENT, "全文有出入：" + _difference(text, whole))
        return _version(SAME, PART_IS_SAME) if text in whole else _version(DIFFERENT, "只读了一部分，读到的有出入")
    # 用命令读的，输出里可能混着别的文件，只有认得出开头时才能断定不同。
    text = LINE_NUMBER_RE.sub("", text)
    if whole in text:
        return _version(SAME, "全文相同")
    lines = whole.split("\n")
    if "\n".join(lines[:2]) in text and "Output too large" not in text and "truncated" not in text:
        if load.whole:
            return _version(DIFFERENT, "用命令读的全文，里面找不到和被查目录相同的一份")
        if load.asked and "\n".join(lines[:load.asked]).rstrip() not in text:
            return _version(DIFFERENT, "用命令读的前 %d 行，和被查目录的前 %d 行有出入" % (load.asked, load.asked))
    return _version(UNKNOWN, "用命令读的，输出不完整或混了别的内容")


def _clean(text):
    return "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").split("\n")).strip()


def _difference(loaded, current):
    old, new = loaded.split("\n"), current.split("\n")
    only_old = only_new = 0
    for tag, a, b, c, d in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag != "equal":
            only_old += b - a
            only_new += d - c
    return "载入的那份有 %d 行是被查目录里没有的，被查目录有 %d 行是那份里没有的" % (only_old, only_new)
