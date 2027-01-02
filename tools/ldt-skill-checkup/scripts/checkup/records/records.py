"""各家 Agent 的记录读进来之后的共同形式，以及其中哪些步骤用到了被查的 Skill。

每家 Agent 有一个读记录的模块，负责把自己的格式填进 Record。这里和后面的分析不认任何一家的格式。
"""
import os
import re
from datetime import datetime, timezone

import checkup.base.frontmatter as frontmatter
import checkup.base.secrets as secrets

IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp")
CODE_SUFFIXES = (".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".css", ".scss", ".sh", ".bash", ".zsh",
                 ".rb", ".pl", ".go", ".rs", ".java", ".swift", ".ps1", ".lua", ".r")

# 工具调用的种类。各家的工具名不同，分析时只看种类。
# ASK 是弹出问题让用户选，或交出计划等用户批准，从发出到返回都在等用户。
SHELL, READ, SEARCH, LIST, WRITE, SKILL, AGENT, ASK, OTHER = (
    "shell", "read", "search", "list", "write", "skill", "agent", "ask", "other")

EXCERPT_LENGTH = 200
# 人说的话和模型的回复是判断效果的依据，留得比命令长。
WORDS_LENGTH = 600
# 提到被查 Skill 的命令要留给人核对，也留得长。
COMMAND_LENGTH = 600
ANSWERED = "用户回答提问"
SPOKEN = ("用户说", "用户插话", ANSWERED, "派活方", "任务说明", "程序传入", "模型说")


# 命令开头的赋值和 cd，说不出这一步在做什么。
PREPARATION_RE = re.compile(
    r"""^\s*(?:(?:export\s+)?(?:[A-Za-z_]\w*=(?:"[^"]*"|'[^']*'|[^\s;&|"'()]*)\s*)+|cd\s+(?:"[^"]*"|[^\s;&|"]+)\s*)(?:;|\n|&&)\s*""")


def command_excerpt(command):
    """截一段命令，跳过开头的准备动作。"""
    rest = command
    while PREPARATION_RE.match(rest):
        rest = PREPARATION_RE.sub("", rest, count=1)
    return excerpt(rest.strip() or command)


def command_text(command, focus):
    """命令的原文，保留换行：(文字, 截短了没有)。太长的截出含 focus 的一段，写明原来多长。"""
    text = secrets.hide_secrets(command).strip()
    if len(text) <= COMMAND_LENGTH:
        return text, False
    at = max(0, text.find(focus))
    start = 0 if at < COMMAND_LENGTH // 2 else min(at - COMMAND_LENGTH // 2, len(text) - COMMAND_LENGTH)
    return "%s%s…（原文 %d 字，已截短）" % ("…" if start else "", text[start:start + COMMAND_LENGTH], len(text)), True


def public_id(key):
    """调用按原始 ID 关联，只在输出时脱敏。"""
    return secrets.hide_secrets(key) if isinstance(key, str) else key


def excerpt(text, focus=None, length=EXCERPT_LENGTH):
    """截一段文字，换行并成空格。给了 focus 就让它落在截出来的部分里。"""
    text = secrets.hide_secrets(str(text))
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= length:
        return text
    at = text.find(focus) if focus else 0
    start = max(0, min(at - length // 2, len(text) - length))
    return ("…" if start else "") + text[start:start + length] + ("…" if start + length < len(text) else "")


# 这几个目录干活时不用，比版本时不看。
NOT_AT_WORK = ("evals", "tests", "test")


def within_directory(folder, path):
    """目录本身和它的子路径都在范围内。软链接按实际指向判断。"""
    try:
        root = os.path.realpath(folder)
        return os.path.commonpath((root, os.path.realpath(path))) == root
    except (ValueError, OSError):
        return False


def readable_resource(folder, path):
    return (not secrets.is_secret_file(path) and within_directory(folder, path)
            and os.path.isfile(path))


def working_folders(folder):
    """干活时用得上的各级目录和里面的文件名，从 folder 自己开始。"""
    for base, folders, names in os.walk(folder):
        folders[:] = [name for name in folders if name not in (".git", "node_modules", "__pycache__")
                      and (base != folder or name not in NOT_AT_WORK)]
        yield base, names


def working_files(folder):
    """干活时用得上的文件：{相对路径: 完整路径}。运行产物、评测和测试用的不算。"""
    found = {}
    for base, names in working_folders(folder):
        for name in names:
            if name != ".DS_Store" and not name.endswith((".pyc", ".pyo")):
                path = os.path.join(base, name)
                # 少比较一个文件也不能证明两个版本相同。
                if not readable_resource(folder, path):
                    raise OSError("有文件不在允许读取的范围内")
                found[os.path.relpath(path, folder).replace(os.sep, "/")] = path
    return found


def touched_after(folder, paths, moment):
    """这些文件、它们所在的各级目录，或通到 folder 的软链接，在 moment 之后动过没有。
    目录也要看：文件删掉以后，只有它所在的目录留下痕迹。
    cp -p 和 rsync 会保留旧的修改时间，所以也看状态变更时间，取晚的。"""
    paths = list(paths) + [base for base, _ in working_folders(folder)]
    links, here = [], os.path.abspath(folder)
    while here != os.path.dirname(here):
        if os.path.islink(here):
            links.append(here)
        here = os.path.dirname(here)
    stats = [os.lstat(path) for path in links + paths] + [os.stat(path) for path in paths]
    return any(max(info.st_mtime, info.st_ctime) > moment.timestamp() for info in stats)


def different_files(one, other):
    """两份 working_files 里，只有一边有的和内容不同的，按名字排。"""
    def content(path):
        with open(path, "rb") as handle:
            return handle.read()

    return sorted(path for path in set(one) | set(other)
                  if path not in one or path not in other or content(one[path]) != content(other[path]))


class SkillTarget:
    """被查的 Skill。只给了名字时没有目录，files 为空。"""

    def __init__(self, argument):
        self.directory = None
        self.name = argument
        self.names = {argument}
        self.files = []
        self.skill_text = None
        if os.path.isdir(argument):
            self.directory = os.path.abspath(argument)
            self.names = {os.path.basename(self.directory)}
            self.read_directory()
            # 和 check.py 一样写目录的实际名字，两份结果才合得进同一份报告。
            self.name = os.path.basename(os.path.realpath(self.directory))
        elif os.sep in argument:
            raise ValueError("目录不存在：%s" % argument)

    def read_directory(self):
        for folder, folders, names in os.walk(self.directory):
            folders[:] = [f for f in folders if f not in (".git", "node_modules", "__pycache__")]
            for name in names:
                self.files.append(os.path.relpath(os.path.join(folder, name), self.directory).replace(os.sep, "/"))
        entry = os.path.join(self.directory, "SKILL.md")
        if readable_resource(self.directory, entry):
            try:
                with open(entry, encoding="utf-8") as handle:
                    self.skill_text = handle.read()
            except (OSError, UnicodeDecodeError):
                return
            self.add_declared_name(self.skill_text)

    def add_declared_name(self, text):
        try:
            lines, _, _ = frontmatter.split_document(text)
            field = frontmatter.parse_known(lines)[0].get("name")
        except frontmatter.FrontmatterError:
            return
        if field and field.kind == "str":
            self.names.add(field.value)

    def has(self, path):
        """被查目录里有没有这个文件。只给了名字时没法比，返回 None。path 也可以是目录。"""
        if self.directory is None:
            return None
        return path == "." or any(known == path or known.startswith(path + "/") for known in self.files)


class Event:
    """时间线上的一点。kind 取 call、result、thinking、reply、user、note。"""

    def __init__(self, at, kind, call, line):
        self.at = at
        self.kind = kind
        self.call = call
        self.line = line


class Utterance:
    """用户的一句话。starts_turn 为假的，是模型干活途中插进来的。
    子代理的记录里没有用户，任务说明和派活方后来发的话占用户的位置，is_task 为真。"""

    def __init__(self, line, at, text, starts_turn, is_task, accepted=False, speaker="用户"):
        self.line = line
        self.at = at
        self.text = text
        self.starts_turn = starts_turn
        self.is_task = is_task
        self.accepted = accepted
        self.speaker = speaker


class ToolCall:
    """一次工具调用。kind 是种类，name 是那家 Agent 里的工具名，只用来给人看。"""

    def __init__(self, kind, name, line, at, message=None, command=None, cwd=None, note="", paths=(),
                 partial=None, texts=(), skill=None, detail="", background=False, parsed=(), activity=None):
        self.kind = kind
        self.name = name
        self.call_id = None
        self.line = line
        self.at = at
        self.message = message          # 同一条消息里发出的调用，这个值相同
        self.command = command          # SHELL 的命令
        self.cwd = cwd
        self.note = note                # 模型给这次调用写的一句说明
        self.paths = list(paths)        # READ、SEARCH、WRITE 动的文件
        self.partial = partial          # READ 只读一部分时，写明是哪部分
        self.texts = [text for text in texts if isinstance(text, str)]  # WRITE 写进去的内容
        self.skill = skill              # SKILL 载入的 Skill 名
        self.detail = detail            # 其他工具的参数
        self.background = background    # 放到后台跑的，记录里的结果不是最终结果
        self.parsed = list(parsed)      # 宿主自己把 SHELL 的命令解析成了哪几步：[(read、search 或别的, 路径)]
        self.activity = activity        # 时间算哪一类。不给就按种类定
        self.has_result = False
        self.result_at = None
        self.failed = None
        self.exit_code = None
        self.has_image = False
        self.output = ""
        self.file_text = None           # READ 读到的内容，去掉了行号

    def file_path(self):
        return self.paths[0] if self.paths else ""

    def succeeded(self):
        """SHELL 的结果是整条命令的，不能分给里面的某一段。后台命令返回时还没跑完。"""
        if self.background or not self.has_result or self.failed is None:
            return None
        return not self.failed

    def is_image_read(self):
        return self.has_image or (self.kind == READ and self.file_path().lower().endswith(IMAGE_SUFFIXES))

    def generation_activity(self):
        """模型写出这次调用所花的时间，算哪一类。"""
        if self.kind == ASK:
            return "other_tools"    # 写出问题的是模型，还没开始等
        return self.run_activity()

    def run_activity(self):
        """等这次调用返回所花的时间，算哪一类。"""
        if self.activity:
            return self.activity
        if self.is_image_read():
            return "images"
        if self.kind == SHELL:
            return "commands"
        if self.kind in (READ, SEARCH, LIST, SKILL):
            return "reading"
        return {WRITE: "writing", AGENT: "agents", ASK: "waiting"}.get(self.kind, "other_tools")

    def label(self):
        """给人看的短名字。"""
        if self.paths:
            more = " 等 %d 个文件" % len(self.paths) if len(self.paths) > 1 else ""
            return "%s %s%s" % (self.name, os.path.basename(self.file_path()), more)
        return self.name

    def describe(self):
        """这一步做了什么，截短。"""
        if self.kind == SHELL:
            note = excerpt(self.note, length=80)
            return "%s%s：%s" % (self.name, "（%s）" % note if note else "", command_excerpt(self.command or ""))
        if self.kind == WRITE:
            return "%s %s：%s" % (self.name, "、".join(self.paths), excerpt(next((t for t in self.texts if t), "")))
        if self.paths:
            return "%s %s%s" % (self.name, "、".join(self.paths), "，" + excerpt(self.partial) if self.partial else "")
        return "%s：%s" % (self.name, excerpt(self.detail))


class SkillLoad:
    """一次载入尝试。只有 status 为 loaded 才能确认宿主或工具给出了说明。
    base 是 Skill 目录，text 是载入的内容，记录里没有时是 None。with_frontmatter 说明内容带不带开头的描述。"""

    def __init__(self, how, name, line, at, base=None, text=None, with_frontmatter=False,
                 status="loaded", call_id=None):
        self.how = how
        self.name = name
        self.line = line
        self.at = at
        self.base = base
        self.text = text
        self.with_frontmatter = with_frontmatter
        self.status = status
        self.call_id = call_id


class Step:
    """记录里的一步：一次工具调用，或模型、用户的一段话。"""

    def __init__(self, line, at, speaker, text=None, call=None):
        self.line = line
        self.at = at
        self.speaker = speaker
        self.text = text
        self.call = call

    def as_dict(self, start, words_length=EXCERPT_LENGTH):
        """words_length 是人说的话和模型回复的长度上限。命令和思考始终按短的截。"""
        length = words_length if self.speaker in SPOKEN else EXCERPT_LENGTH
        return {"record_line": self.line,
                "at_seconds": round((self.at - start).total_seconds(), 1) if self.at and start else None,
                "who": self.speaker, "what": self.call.describe() if self.call else excerpt(self.text, length=length)}


class Record:
    """一份会话记录的共同形式。读记录的模块往里填，填完调 finish。"""

    def __init__(self, path, agent):
        self.path = path
        self.agent = agent              # 哪家 Agent，给人看的名字
        self.session = None
        self.parent = None              # 子代理的上级会话
        self.is_subagent = False
        self.by_program = False         # 由程序启动，说话的不是人
        self.bad_lines = []
        self.calls = {}
        self.events = []
        self.steps = []
        self.utterances = []
        self.skill_loads = []
        self.usage = {}
        self.message_lines = {}
        self.models = set()
        self.interrupted = []           # 用户打断模型的那几行
        self.row_ids = {}               # {行号: 宿主给这一行的编号}。续接时抄过来的行，编号不变
        self.missing = []               # 这份记录里没有的信息，runs.py 照实列出来
        self.steps_by_time = False      # 一行写的是做完的事时，行的先后不是开始的先后，步骤要按时间排

    def add_call(self, key, call):
        call.call_id = key
        self.calls[key] = call
        self.steps.append(Step(call.line, call.at, "模型", call=call))
        self.add_event(call.at, "call", call.line, call)

    def add_result(self, key, at, line, output="", failed=None, exit_code=None, has_image=False, file_text=None):
        call = self.calls.get(key)
        if not call or call.has_result:
            return
        call.has_result = True
        call.result_at = at
        call.output = output
        call.failed = failed
        call.exit_code = exit_code
        call.has_image = has_image
        call.file_text = file_text
        self.add_event(at, "result", line, call)

    def add_words(self, line, at, speaker, text, event=None):
        """event 是时间线上的种类：thinking、reply、user、note。文字是空的时只记时间，不算一步。"""
        if text and str(text).strip():
            self.steps.append(Step(line, at, speaker, text=text))
        if event:
            self.add_event(at, event, line)

    def add_event(self, at, kind, line, call=None):
        if at is not None:
            self.events.append(Event(at, kind, call, line))

    def add_usage(self, message, line, output, uncached, cache_read, cache_write):
        """一条消息的用量。同一条消息多次出现时各项取最大值。没有的项传 None。"""
        self.message_lines.setdefault(message, line)
        kept = self.usage.setdefault(message, {})
        for key, value in (("output", output), ("uncached", uncached), ("cache_read", cache_read),
                           ("cache_write", cache_write)):
            if value is not None:
                kept[key] = max(kept.get(key, 0), value)

    def last_step_is_words(self, line):
        """这一行之前模型是不是已经停下。上一步是工具调用，说明还在干活。"""
        before = next((step for step in reversed(self.steps) if step.line < line), None)
        return before is None or before.call is None

    def finish(self):
        self.events.sort(key=lambda event: event.at)
        self.steps.sort(key=lambda step: step.line)
        if self.steps_by_time:
            timed = [step for step in self.steps if step.at]
            self.steps = sorted(timed, key=lambda step: step.at)
        self.utterances.sort(key=lambda item: item.line)
        self.skill_loads.sort(key=lambda load: load.line)
        return self

    def has_usage(self):
        return bool(self.usage)

    def start(self):
        return self.events[0].at if self.events else None


class Slice:
    """记录里的一段，从 first 行到 last 行（不含 last）。能当 Record 用来算用时和用量。"""

    def __init__(self, record, first, last):
        def inside(line):
            return first <= line < last

        self.record = record
        self.path = record.path
        self.first = first
        self.last = last
        self.calls = {key: call for key, call in record.calls.items() if inside(call.line)}
        self.events = [event for event in record.events if inside(event.line)]
        # 最后一步做完之后的闲置不算在这一段里。
        while self.events and self.events[-1].kind in ("user", "note"):
            self.events.pop()
        end = max([event.line for event in self.events] + [call.line for call in self.calls.values()] + [first])
        self.steps = [step for step in record.steps if first <= step.line <= end]
        # 载入那一步所在的消息可能从更早的行开始，它的用量也算进来。
        messages = {call.message for call in self.calls.values()}
        self.usage = {key: usage for key, usage in record.usage.items()
                      if key in messages or inside(record.message_lines.get(key, 0))}
        self.models = record.models
        self.skill_loads = [load for load in record.skill_loads if inside(load.line)]

    def has_usage(self):
        return bool(self.usage)

    def start(self):
        return self.events[0].at if self.events else None


def parse_time(text):
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None


def from_epoch(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc)


# ── 怎么用了被查的 Skill ─────────────────────────────────

# 一个词到空白、引号和这些标点为止。「\ 」是路径里转义过的空格。
WORD_RE = re.compile(r"""(?:\\ |[^\s'"`|&;<>()=,:\\，。；：、（）「」])+""")
HOME_RE = re.compile(r"^(?:\$HOME|\$\{HOME\})(?=/|$)")
BY_PATH, BY_NAME = "路径", "文件名"
# 只给了 Skill 名、不知道它有哪些文件时，相对路径只认这几处。
USUAL_PLACES_RE = re.compile(r"(?:scripts|references|assets)/.|SKILL\.md$")
# nl、cat -n 和读文件工具加在每行前面的行号。
LINE_NUMBER_RE = re.compile(r"^\s*\d+(?:\t|→)")
# 宿主截短返回内容时插进去的说明，例如「…900 tokens truncated…」。
CUT_RE = re.compile(r"(?i)(?:…|\.{3}|\[|<)[^\n]{0,60}\b(?:truncated|omitted)\b|<persisted-output>")
UNKNOWN_EXTENT = "看不出"


def words_in(command):
    """命令里可能是路径的词。只切开文字，不解析 Shell。"""
    words = (re.sub(r"(?<=\w)\.+$", "", word.replace("\\ ", " ")) for word in WORD_RE.findall(command))
    return list(dict.fromkeys(HOME_RE.sub("~", word) for word in words))


def is_relative(word):
    """以变量开头的不知道在哪，不接到工作目录后面。"""
    return not word.startswith(("/", "~", "$"))


def normal(path, folder=None):
    if folder and path and is_relative(path):
        path = folder + "/" + path
    return os.path.normpath(path) if path else ""


def plain_lines(text):
    """去掉行号和行尾空白的各行，好和 SKILL.md 逐行比。"""
    return [LINE_NUMBER_RE.sub("", line).rstrip() for line in text.lstrip("\ufeff").split("\n")]


def has_lines(text, part):
    """part 是不是 text 里连着的几行。"""
    return "\n%s\n" % part in "\n%s\n" % text


def find_entry(text, names):
    """从文字里找 name 对得上的文件头：(从文件头起的文字, 正文)。没有时返回 None。"""
    if not any(name in text for name in names):
        return None
    lines = plain_lines(text)
    marks = [index for index, line in enumerate(lines) if line == "---"]
    for first, last in zip(marks, marks[1:]):
        named = (re.match(r"name:\s*(.+)", line) for line in lines[first + 1:last])
        if any(match and match.group(1).strip("'\" ") in names for match in named):
            return "\n".join(lines[first:]), "\n".join(lines[last + 1:]).strip()
    return None


class SkillUse:
    def __init__(self, record, target, roots=None):
        """roots 是在整份记录里认出的 Skill 目录。只看其中一段时传进来，免得一段里线索不够认不出。"""
        self.record = record
        self.target = target
        self.reads = {}
        self.source_calls = {}
        self.entry_reads = []       # 可能读到入口的调用：(调用, 状态, 读到的内容)
        self.writes = []
        self.commands = []
        entry = find_entry(target.skill_text or "", target.names)
        self.entry_body = entry[1] if entry else ""
        self.roots = self.find_roots() if roots is None else roots
        for call in record.calls.values():
            self.add_call(call)
        for load in record.skill_loads:
            if load.status == "loaded" and load.base and normal(load.base) in self.roots:
                self.add_read("SKILL.md", load.how, "整份", load.line, call_id=load.call_id)

    # 认出 Skill 目录

    def candidate_roots(self, path):
        """路径里每个和 Skill 同名的目录，都可能是它的根目录。"""
        parts = path.split("/")
        return ["/".join(parts[:i + 1]) for i, part in enumerate(parts) if part in self.target.names]

    def find_roots(self):
        """同名的目录不一定是这个 Skill。要有一项佐证才算：
        在 skills/ 下；里面有 SKILL.md 被用到；就是传进来的目录；用到的文件在传进来的目录里也有。"""
        roots = {normal(load.base) for load in self.record.skill_loads
                 if load.base and os.path.basename(normal(load.base)) in self.target.names}
        for path in self.all_paths():
            for root in self.candidate_roots(path):
                inside = path[len(root) + 1:]
                parent = os.path.basename(os.path.dirname(root))
                if (parent == "skills" or inside == "SKILL.md" or root == self.target.directory
                        or inside in self.target.files):
                    roots.add(root)
        return roots

    def all_paths(self):
        for call in self.record.calls.values():
            for path in call.paths + [path for _, path in call.parsed if path]:
                yield normal(path, call.cwd)
            if call.kind == SHELL:
                words = words_in(call.command or "")
                folders = [normal(word, call.cwd) for word in words if "/" in word] + [normal(call.cwd)]
                folders = [folder for folder in folders if self.candidate_roots(folder)]
                yield from folders
                # 进到目录里再用相对路径的，两半合起来才看得出用了哪个文件。
                yield from (normal(word, folder) for folder in folders for word in words if is_relative(word))

    def inside(self, path):
        """返回相对 Skill 目录的路径。不在 Skill 目录里时返回 None，就是 Skill 目录时返回空串。"""
        root = next((root for root in sorted(self.roots, key=len, reverse=True)
                     if path == root or path.startswith(root + "/")), None)
        return None if root is None else path[len(root) + 1:]

    # 逐个看工具调用

    def add_call(self, call):
        paths = [path for path in (self.inside(normal(path, call.cwd)) for path in call.paths if path) if path is not None]
        if call.kind == SHELL:
            self.add_command(call)
        elif call.kind == READ:
            self.add_entry_read(call, "SKILL.md" in paths, True)
            for path in filter(None, paths if not call.failed else ()):     # 没读到的，不能说那一版里有这个文件
                self.add_read(path, call.name, "一部分" if call.partial else "整份", call.line, call)
        elif call.kind == SEARCH and not call.failed:
            for path in paths:
                self.add_read(path or ".", call.name, "搜索", call.line, call)
        elif call.kind == WRITE:
            for path in filter(None, paths):
                self.add_write(path, call)

    def add_command(self, call):
        found = self.mentions(call)
        if found:
            text, truncated = command_text(call.command, os.path.basename(next(iter(found))))
            self.commands.append({
                "record_line": call.line, "call_id": public_id(call.call_id), "command": text, "truncated": truncated,
                "mentions": [{"path": path, "matched_by": how} for path, how in found.items()],
                "exit_code": None if call.background else call.exit_code,
                "failed": None if call.succeeded() is None else call.failed, "background": call.background})
        # 一条命令里有几步时，只有整条的结果，说不准哪一步读到了。
        succeeded = call.succeeded() if len(call.parsed) == 1 else None
        parsed = [(kind, self.inside(normal(path, call.cwd))) for kind, path in call.parsed
                  if kind in (READ, SEARCH) and path and succeeded is not False]
        parsed = [(kind, path) for kind, path in parsed if path is not None]
        status = self.add_entry_read(call, found.get("SKILL.md") == BY_PATH, (READ, "SKILL.md") in parsed)
        if status == "loaded":
            self.add_read("SKILL.md", "返回内容", UNKNOWN_EXTENT, call.line, call, succeeded=True)
        for kind, path in parsed:
            if path != "SKILL.md" or status != "loaded":
                self.add_read(path or ".", "parsed_cmd", UNKNOWN_EXTENT, call.line, call, succeeded=succeeded)

    def mentions(self, call):
        """命令里提到了 Skill 的哪些文件：{路径: 怎么认的}。只按文字找，藏在变量里的路径会漏。"""
        text = call.command or ""
        words, cwd = words_in(text), normal(call.cwd)
        # 在 Skill 目录里跑的命令，每个词接上去都像它的文件，要核对过才算。
        works_inside = self.inside(cwd) is not None
        folders, found = [cwd] if works_inside else [], {}
        for word in words:
            path = None if works_inside and is_relative(word) else self.inside(normal(word, cwd))
            if path is not None:
                # 有通配符的只认到它前面那级目录。
                found[re.split(r"/?[^/]*[{*?\[]", path, maxsplit=1)[0] or "."] = BY_PATH
                folders.append(normal(word, cwd))
        for word in filter(is_relative, words):
            for folder in folders:
                path = self.inside(normal(word, folder))
                if path and (path in self.target.files or not self.target.directory and path == normal(word)
                             and USUAL_PLACES_RE.match(path)):
                    found[path] = BY_PATH
        for path in self.target.files:
            name = os.path.basename(path)
            if (path.startswith("scripts/") and path not in found and name != "__init__.py"
                    and re.search(r"(?<![\w.-])%s(?![\w-]|\.\w)" % re.escape(name), text)):
                found[path] = BY_NAME
        return found

    def add_entry_read(self, call, named, is_read):
        """这次调用有没有读到入口，只看返回了什么，不看命令怎么写。返回状态，和入口无关时是 None。
        named 是调用里写着 SKILL.md，is_read 是记录写明了这一步在读文件。"""
        text = call.file_text or call.output
        entry = find_entry(text, self.target.names)
        if not entry and not named:
            return None
        shown = "\n".join(plain_lines(text)).strip()
        known = self.target.skill_text or ""
        cut_short = CUT_RE.search(shown) and not CUT_RE.search(known)
        if call.background:
            status = "unknown"
        elif entry:
            text, body = entry
            if self.entry_body and has_lines(body, self.entry_body):
                status, text = "loaded", known
            elif cut_short:
                status = "unknown"
            elif not body or call.partial or self.entry_body.startswith(body):
                status = "partial"
            else:
                status = "loaded"   # 可能是另一版，和被查的比不出是不是整份
        elif call.failed:
            status = "failed"
        elif not shown or cut_short:
            status = "unknown"
        else:
            # 命令里写着 SKILL.md 不等于读了它，例如 wc 和 git add。
            part = has_lines("\n".join(plain_lines(known)), shown) if known else shown.startswith("---")
            status = "partial" if is_read or part else None
        if status:
            self.entry_reads.append((call, status, text))
        return status

    def add_read(self, path, how, extent, line, call=None, call_id=None, succeeded=True):
        entry = self.reads.setdefault(path, {"path": path, "kind": self.kind(path), "in_target": self.target.has(path),
                                             "times": 0, "how": []})
        entry["times"] += 1
        if call is not None and call.kind != SHELL:
            succeeded = call.succeeded()
        entry["how"].append({"tool": how, "extent": extent, "record_line": line,
                             "call_id": public_id(call.call_id if call else call_id), "succeeded": succeeded})
        if entry["kind"] == "source" and call is not None:
            self.source_calls.setdefault(id(call), (call, []))[1].append({"path": path, "tool": how, "extent": extent})

    def add_write(self, path, call):
        succeeded = call.succeeded()
        self.writes.append({"path": path, "how": call.name, "record_line": call.line, "call_id": public_id(call.call_id),
                            "succeeded": succeeded, "status": {True: "succeeded", False: "failed", None: "unknown"}[succeeded]})

    def kind(self, path):
        """source 是 scripts/、assets/ 下的源码；asset 是这两处的其他文件；doc 是其余文件。"""
        if path.split("/")[0] not in ("scripts", "assets"):
            return "doc"
        suffix = os.path.splitext(path)[1].lower()
        return "source" if suffix in CODE_SUFFIXES or not suffix else "asset"

    def touched(self):
        """见到了它的哪些文件。只按文件名认的不算，别的项目也可能有同名脚本。"""
        named = {item["path"] for command in self.commands for item in command["mentions"] if item["matched_by"] == BY_PATH}
        return (set(self.reads) | {write["path"] for write in self.writes} | named) - {"."}

    def source_places(self):
        """读源码的每一处，按先后排。"""
        return sorted(({"record_line": call.line, "files": files} for call, files in self.source_calls.values()),
                      key=lambda place: place["record_line"])
