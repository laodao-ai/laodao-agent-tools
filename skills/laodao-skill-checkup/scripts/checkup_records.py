"""各家 Agent 的记录读进来之后的共同形式，以及其中哪些步骤用到了被查的 Skill。

每家 Agent 有一个读记录的模块，负责把自己的格式填进 Record。这里和后面的分析不认任何一家的格式。
"""
import fnmatch
import os
import re
from datetime import datetime, timezone

import checkup_frontmatter as frontmatter
import checkup_identity as identity
import checkup_markdown as markdown
import checkup_shell as shell

IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp")
CODE_SUFFIXES = (".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".css", ".scss", ".sh", ".bash", ".zsh",
                 ".rb", ".pl", ".go", ".rs", ".java", ".swift", ".ps1", ".lua", ".r")

# 工具调用的种类。各家的工具名不同，分析时只看种类。
# ASK 是弹出问题让用户选，从发出到返回都在等用户。
SHELL, READ, SEARCH, LIST, WRITE, SKILL, AGENT, ASK, OTHER = (
    "shell", "read", "search", "list", "write", "skill", "agent", "ask", "other")

EXCERPT_LENGTH = 200
# 人说的话和模型的回复是判断效果的依据，留得比命令长。
WORDS_LENGTH = 600
ANSWERED = "用户回答提问"
SPOKEN = ("用户说", "用户插话", ANSWERED, "派活方", "任务说明", "程序传入", "模型说")
# 引用命令和对话时，把像密钥的部分盖住。
SECRET_RES = (
    re.compile(r"(?i)([\w-]*(?:token|secret|passw(?:or)?d|(?:api|access|private|encryption)[_-]?key|credential)[\w-]*[\"']?\s*[=:]\s*[\"']?)[^\s\"';,]+"),
    re.compile(r"(?i)(--?(?:token|password|secret|api-key)\s+)[^\s\"';]+"),
    re.compile(r"(?i)\b((?:bearer|basic)\s+)[\w.~+/=-]{8,}"),
    re.compile(r"()\b(?:(?:sk|pk|rk|ghp|gho|ghs|github_pat|glpat|xox[abpr])[-_]|AKIA)[-_A-Za-z0-9]{12,}"),
    re.compile(r"(://[^\s/:@]+:)[^\s/@]+(?=@)"),
)


# 命令开头的赋值和 cd，说不出这一步在做什么。
PREPARATION_RE = re.compile(
    r"""^\s*(?:(?:export\s+)?(?:[A-Za-z_]\w*=(?:"[^"]*"|'[^']*'|[^\s;&|"'()]*)\s*)+|cd\s+(?:"[^"]*"|[^\s;&|"]+)\s*)(?:;|\n|&&)\s*""")


def command_excerpt(command, names=()):
    """截一段命令。给了文件名就取提到它们的那几行，没给就跳过开头的准备动作。"""
    lines = [(line, name) for line in command.split("\n") for name in names if name in line]
    if lines:
        shown = dict(lines[::-1])
        return "　".join(excerpt(line, shown[line]) for line in dict.fromkeys(line for line, _ in lines))
    rest = command
    while PREPARATION_RE.match(rest):
        rest = PREPARATION_RE.sub("", rest, count=1)
    return excerpt(rest.strip() or command)


def hide_secrets(text):
    for pattern in SECRET_RES:
        text = pattern.sub(r"\1***", text)
    return text


def excerpt(text, focus=None, length=EXCERPT_LENGTH):
    """截一段文字，换行并成空格。给了 focus 就让它落在截出来的部分里。"""
    text = hide_secrets(str(text))
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= length:
        return text
    at = text.find(focus) if focus else 0
    start = max(0, min(at - length // 2, len(text) - length))
    return ("…" if start else "") + text[start:start + length] + ("…" if start + length < len(text) else "")


OUTPUT_HEAD, OUTPUT_TAIL, OUTPUT_LINE = 1200, 500, 160


def output_excerpt(text):
    """截一段命令的输出，保留换行，留头尾，中间写明省略了几行。"""
    lines = [excerpt(line, length=OUTPUT_LINE) for line in text.split("\n") if line.strip()]
    if sum(len(line) for line in lines) <= OUTPUT_HEAD + OUTPUT_TAIL:
        return lines
    head, tail, used = [], [], 0
    while lines and used + len(lines[0]) <= OUTPUT_HEAD:
        used += len(lines[0])
        head.append(lines.pop(0))
    used = 0
    while lines and used + len(lines[-1]) <= OUTPUT_TAIL:
        used += len(lines[-1])
        tail.insert(0, lines.pop())
    return head + (["…… 省略 %d 行" % len(lines)] if lines else []) + tail


class SkillTarget:
    """被查的 Skill。只给了名字时没有目录，files 和 documented 为空。"""

    def __init__(self, argument):
        self.directory = None
        self.names = {argument}
        self.files = []
        self.documented = set()
        self.skill_text = None
        self.place = identity.NOWHERE   # 是哪个插件的、哪一版
        if os.path.isdir(argument):
            self.directory = os.path.abspath(argument)
            self.place = identity.place_of_directory(self.directory)
            self.names = {os.path.basename(self.directory)}
            self.read_directory()
        elif os.sep in argument:
            raise ValueError("目录不存在：%s" % argument)
        self.name = sorted(self.names)[0]

    def read_directory(self):
        for folder, folders, names in os.walk(self.directory):
            folders[:] = [f for f in folders if f not in (".git", "node_modules", "__pycache__")]
            for name in names:
                self.files.append(os.path.relpath(os.path.join(folder, name), self.directory).replace(os.sep, "/"))
        for path in self.files:
            if not path.endswith(".md"):
                continue
            try:
                with open(os.path.join(self.directory, path), encoding="utf-8") as handle:
                    text = handle.read()
            except (OSError, UnicodeDecodeError):
                continue
            if path == "SKILL.md":
                self.skill_text = text
                self.add_declared_name(text)
            for _, target in markdown.links(text):
                for base in (os.path.dirname(path), ""):
                    self.documented.add(os.path.normpath(os.path.join(base, target)).replace(os.sep, "/"))

    def add_declared_name(self, text):
        try:
            lines, _, _ = frontmatter.split_document(text)
            field = frontmatter.parse_known(lines)[0].get("name")
        except frontmatter.FrontmatterError:
            return
        if field and field.kind == "str":
            self.names.add(field.value)

    def has(self, path):
        """被查目录里有没有这个文件。只给了名字时没法比，返回 None。path 可以带通配符，也可以是目录。"""
        if self.directory is None:
            return None
        return path == "." or any(fnmatch.fnmatch(known, path) or known.startswith(path + "/") for known in self.files)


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
                 partial=None, texts=(), skill=None, detail="", background=False, unreadable=None,
                 activity=None):
        self.kind = kind
        self.name = name
        self.line = line
        self.at = at
        self.message = message          # 同一条消息里发出的调用，这个值相同
        self.command = command          # SHELL 的命令
        self.note = note                # 模型给这次调用写的一句说明
        self.paths = list(paths)        # READ、SEARCH、WRITE 动的文件
        self.partial = partial          # READ 只读一部分时，写明是哪部分
        self.texts = [text for text in texts if isinstance(text, str)]  # WRITE 写进去的内容
        self.skill = skill              # SKILL 载入的 Skill 名
        self.detail = detail            # 其他工具的参数
        self.background = background    # 放到后台跑的，记录里的结果不是最终结果
        self.unreadable = unreadable    # 看不出具体命令时，记下原文，用来判断有没有提到被查的 Skill
        self.activity = activity        # 时间算哪一类。不给就按种类定
        self.has_result = False
        self.result_at = None
        self.failed = None
        self.exit_code = None
        self.has_image = False
        self.output = ""
        self.file_text = None           # READ 读到的内容，去掉了行号
        self.analysis = None
        self.parse_problem = None
        if kind == SHELL:
            try:
                self.analysis = shell.analyze(command or "", cwd)
            except (shell.ParseFailure, RecursionError) as exc:
                self.parse_problem = str(exc) or "嵌套太深"

    def file_path(self):
        return self.paths[0] if self.paths else ""

    def is_image_read(self):
        return self.has_image or (self.kind == READ and self.file_path().lower().endswith(IMAGE_SUFFIXES))

    def generation_activity(self):
        """模型写出这次调用所花的时间，算哪一类。"""
        if self.kind == SHELL and self.analysis and self.analysis.writes_something and not self.has_image:
            return "writing"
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
            return "reading" if self.only_reads() else "commands"
        if self.kind in (READ, SEARCH, LIST, SKILL):
            return "reading"
        return {WRITE: "writing", AGENT: "agents", ASK: "waiting"}.get(self.kind, "other_tools")

    def only_reads(self):
        return bool(self.analysis and self.analysis.only_reads
                    and any(a.op in ("read", "search") for a in self.analysis.actions))

    def label(self):
        """给人看的短名字。"""
        if self.paths:
            more = " 等 %d 个文件" % len(self.paths) if len(self.paths) > 1 else ""
            return "%s %s%s" % (self.name, os.path.basename(self.file_path()), more)
        return self.name

    def describe(self, names=()):
        """这一步做了什么，截短。names 是要让人看到的文件名。"""
        if self.kind == SHELL:
            note = excerpt(self.note, length=80)
            return "%s%s：%s" % (self.name, "（%s）" % note if note else "", command_excerpt(self.command or "", names))
        if self.kind == WRITE:
            return "%s %s：%s" % (self.name, "、".join(self.paths), excerpt(next((t for t in self.texts if t), "")))
        if self.paths:
            return "%s %s%s" % (self.name, "、".join(self.paths), "，" + self.partial if self.partial else "")
        return "%s：%s" % (self.name, excerpt(self.detail))


class SkillLoad:
    """宿主把一个 Skill 的说明放进了对话。how 是怎么触发的。
    base 是 Skill 目录，text 是载入的内容，记录里没有时是 None。with_frontmatter 说明内容带不带开头的描述。"""

    def __init__(self, how, name, line, at, base=None, text=None, with_frontmatter=False):
        self.how = how
        self.name = name
        self.line = line
        self.at = at
        self.base = base
        self.text = text
        self.with_frontmatter = with_frontmatter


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
        self.missing = []               # 这份记录里没有的信息，照实写给人看
        self.steps_by_time = False      # 一行写的是做完的事时，行的先后不是开始的先后，步骤要按时间排

    def add_call(self, key, call):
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

    def around(self, call):
        """返回紧挨着一次调用的前一步和后一步。没有时是 None。"""
        index = next(i for i, step in enumerate(self.steps) if step.call is call)
        before = self.steps[index - 1] if index else None
        after = self.steps[index + 1] if index + 1 < len(self.steps) else None
        return before, after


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
        return self.record.has_usage()

    def start(self):
        return self.events[0].at if self.events else None

    def around(self, call):
        return self.record.around(call)


def reads_enough(extent):
    """只看开头几行或搜一下，不算载入了 SKILL.md。"""
    numbers = [int(number) for number in re.findall(r"\d+", extent)]
    if extent == "搜索" or "字节" in extent:
        return False
    lines = numbers[1] - numbers[0] + 1 if len(numbers) == 2 else numbers[0] if numbers else None
    return lines is None or lines >= 40


def parse_time(text):
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None


def from_epoch(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc)


# ── 怎么用了被查的 Skill ─────────────────────────────────

MISSING_FILE_RE = re.compile(r"(?i)no such file or directory|can't open file|cannot find module")
# 只给一个文件时，读不到就以非 0 退出的命令。
FAILS_WHEN_MISSING = ("cat", "bat", "head", "tail", "sed", "nl", "less", "more", "tac", "xxd")


def _is_same_file(word, path):
    """报错里写的路径是不是这个。命令里可能写的是相对路径、~ 或变量。"""
    word = os.path.normpath(word)
    if word == path or not word.startswith("/") and path.endswith("/" + word):
        return True
    return path.startswith(("~/", shell.UNKNOWN + "/")) and word.endswith(path[1:])


def not_found(call, action):
    """这一步要的文件不存在：输出里说了找不到它，或者只读这一个文件的命令以非 0 退出。"""
    said = [re.split(r"[\s:'\"`‘’]+", line) for line in call.output.split("\n") if MISSING_FILE_RE.search(line)]
    said = [words for words in said if any(word and _is_same_file(word, action.path) for word in words)]
    # 同一个文件在一条命令里用了几次，只有几次都报了，才说得准是这一次。
    same = [item for item in call.analysis.actions if item.path == action.path and item.op in ("read", "search", "exec")]
    if said and len(said) >= len(same):
        return True
    alone = sum(item.command is action.command for item in call.analysis.actions) == 1
    return (action.program in FAILS_WHEN_MISSING and alone and call.failed is not None and not call.background
            and bool(shell.exit_status(call.analysis.commands, action.command, not call.failed, call.exit_code, call.output)))


def _sent_together(before, call):
    """读的时候还没看到前一步的结果。没有消息标识的记录，看前一步那时返回了没有。"""
    if call.message is not None:
        return before.message == call.message
    return bool(before.result_at and call.at and before.result_at > call.at)


class SkillUse:
    def __init__(self, record, target, roots=None):
        """roots 是在整份记录里认出的 Skill 目录。只看其中一段时传进来，免得一段里线索不够认不出。"""
        self.record = record
        self.target = target
        self.reads = {}
        self.source_calls = {}
        self.skill_md_calls = []
        self.scripts = {}
        self.script_calls = {}
        self.script_roots = {}          # {记录第几行: 执行的脚本在哪个 Skill 目录里}
        self.writes = []
        self.unclear = []
        self.roots = self.find_roots() if roots is None else roots
        for call in record.calls.values():
            self.add_call(call)
        for load in record.skill_loads:
            if load.base and self.normal(load.base) in self.roots:
                self.add_read("SKILL.md", load.how, "整份", load.line)

    # 认出 Skill 目录

    @staticmethod
    def normal(path):
        return os.path.normpath(path) if path else ""

    def candidate_roots(self, path):
        """路径里每个和 Skill 同名的目录，都可能是它的根目录。"""
        parts = path.split("/")
        return ["/".join(parts[:i + 1]) for i, part in enumerate(parts) if part in self.target.names]

    def find_roots(self):
        """同名的目录不一定是这个 Skill。要有一项佐证才算：
        在 skills/ 下；里面有 SKILL.md 被用到；就是传进来的目录；用到的文件在传进来的目录里也有。"""
        roots = {self.normal(load.base) for load in self.record.skill_loads
                 if load.base and os.path.basename(self.normal(load.base)) in self.target.names}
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
            for path in call.paths:
                yield self.normal(path)
            for action in call.analysis.actions if call.analysis else ():
                yield action.path

    def inside(self, path):
        """返回相对 Skill 目录的路径。不在 Skill 目录里时返回 None，就是 Skill 目录时返回空串。"""
        root = self.root_of(path)
        return None if root is None else path[len(root) + 1:]

    def root_of(self, path):
        """这个路径在哪个 Skill 目录里。都不在时返回 None。"""
        return next((root for root in sorted(self.roots, key=len, reverse=True)
                     if path == root or path.startswith(root + "/")), None)

    def root_of_skill_md(self, call):
        """这次调用读的 SKILL.md 在哪个 Skill 目录里。"""
        paths = [self.normal(path) for path in call.paths if path]
        paths += [action.path for action in call.analysis.actions] if call.analysis else []
        return next((self.root_of(path) for path in paths if self.inside(path) == "SKILL.md"), None)

    def only_root(self):
        """记录里只认出一个 Skill 目录时返回它。"""
        return next(iter(self.roots)) if len(self.roots) == 1 else None

    # 逐个看工具调用

    def add_call(self, call):
        inside = [path for path in map(self.inside, map(self.normal, filter(None, call.paths))) if path is not None]
        if call.unreadable and self.mentions(call.unreadable):
            self.unclear.append((call.line, "%s 里提到了它，看不出跑了什么命令" % call.name))
        if call.kind in (READ, SEARCH) and call.failed:
            return      # 没读到，不能说那一版里有这个文件
        if call.kind == READ:
            for path in filter(None, inside):
                self.add_read(path, call.name, "一部分" if call.partial else "整份", call.line, call)
        elif call.kind == SEARCH:
            for path in inside:
                self.add_read(path or ".", call.name, "搜索", call.line, call)
        elif call.kind == WRITE:
            for path in filter(None, inside):
                self.add_write(path, call.name, call)
            for text in call.texts:
                self.look_in_text(text, "写进文件的内容", call)
        elif call.kind == SHELL:
            self.add_shell(call)

    def mentions(self, text):
        return any(name in text for name in self.target.names)

    def add_shell(self, call):
        if call.parse_problem:
            if self.mentions(call.command or ""):
                self.unclear.append((call.line, "命令的写法解析不了：%s" % call.parse_problem))
            return
        for action in call.analysis.actions:
            path = self.inside(action.path)
            if action.op == "git_change":
                if path is not None or any(root.startswith(action.path + "/") for root in self.roots):
                    self.unclear.append((call.line, "在 Skill 所在的仓里跑了 %s，看不出改了哪些文件" % action.program))
                continue
            if path is None:
                continue
            if action.op in ("read", "search"):
                if not_found(call, action):
                    continue
                self.add_read(path or ".", action.program, action.extent, call.line, call)
            elif action.op == "bulk_read":
                self.unclear.append((call.line, "用 %s 成批读了 Skill 目录里的文件，看不出是哪些" % action.program))
            elif action.op == "exec" and path:
                self.add_exec(path, action, call)
            elif action.op == "write":
                self.add_write(path or ".", action.program, call)
        for kind, text in call.analysis.embedded:
            self.look_in_text(text, kind, call)

    def look_in_text(self, text, kind, call):
        """内嵌代码和写出去的文件里提到 Skill 目录时，读没读、执行几次都看不出。"""
        found = set()
        for match in re.finditer(r"""(?:[/~])[^\s'"`<>()，。；：、]*""", text):
            path = self.inside(self.normal(match.group(0)))
            if path is not None:
                found.add(path or ".")
        for path in sorted(found):
            self.unclear.append((call.line, "%s里用到了 %s，读没读、执行了几次看不出" % (kind, path)))

    def add_read(self, path, how, extent, line, call=None):
        entry = self.reads.setdefault(path, {"path": path, "kind": self.kind(path), "in_target": self.target.has(path),
                                             "times": 0, "how": []})
        entry["times"] += 1
        entry["how"].append({"tool": how, "extent": extent, "record_line": line})
        if path == "SKILL.md" and call is not None and reads_enough(extent):
            self.skill_md_calls.append((call, extent))
        if entry["kind"] == "source" and call is not None:
            self.source_calls.setdefault(id(call), (call, []))[1].append({"path": path, "tool": how, "extent": extent})

    def add_write(self, path, how, call):
        self.writes.append({"path": path, "how": how, "record_line": call.line,
                            "succeeded": None if call.failed is None else not call.failed})

    def add_exec(self, path, action, call):
        entry = self.scripts.setdefault(path, {"path": path, "in_target": self.target.has(path), "times": 0,
                                               "help_only": 0, "exit_zero": 0, "exit_nonzero": 0, "exit_unknown": 0,
                                               "runs": []})
        status = None
        if call.failed is not None and not call.background:
            status = shell.exit_status(call.analysis.commands, action.command, not call.failed,
                                       call.exit_code, call.output)
        entry["times"] += 1
        entry["help_only"] += "--help" in action.args or "-h" in action.args
        entry["exit_zero" if status == 0 else "exit_unknown" if status is None else "exit_nonzero"] += 1
        entry["runs"].append({"record_line": call.line, "exit_code": status, "not_found": not_found(call, action)})
        self.script_calls.setdefault(id(call), (call, []))[1].append(path)
        self.script_roots.setdefault(call.line, self.root_of(action.path))

    def kind(self, path):
        """source 是 scripts/、assets/ 下的源码；asset 是这两处的其他文件；doc 是其余文件。"""
        if path.split("/")[0] not in ("scripts", "assets"):
            return "doc"
        suffix = os.path.splitext(path)[1].lower()
        is_pattern = any(char in path for char in "*?[")
        return "source" if suffix in CODE_SUFFIXES or not suffix or is_pattern and "*" in suffix else "asset"

    def documented(self, path):
        """Skill 的文档用链接指到了这个文件，读它是照文档做。"""
        return any(fnmatch.fnmatch(known, path) for known in self.target.documented)

    def touched(self):
        """读过、改过它的文件，或者执行过它的脚本。"""
        return bool(self.reads or self.scripts or self.writes)

    def used(self):
        return bool(self.reads or self.scripts or self.roots)

    def source_places(self):
        """读源码的每一处：在记录的哪一行，前后各做了什么。按先后排。"""
        start = self.record.start()
        places = []
        for call, files in self.source_calls.values():
            names = [os.path.basename(item["path"]) for item in files]
            before, after = self.record.around(call)
            places.append({
                "record_line": call.line,
                "at_seconds": round((call.at - start).total_seconds(), 1) if call.at and start else None,
                "files": files,
                "what": call.describe(names),
                "before": before.as_dict(start) if before else None,
                # 同一条消息里发出的调用，读的时候还没看到前一步的结果。
                "before_result_unseen": bool(before and before.call and _sent_together(before.call, call)),
                "after": after.as_dict(start) if after else None,
            })
        return sorted(places, key=lambda place: place["record_line"])

    def script_outputs(self):
        """每次执行自带脚本打印了什么。记录只存整条命令的输出，同一条命令里的几个脚本分不开。"""
        start = self.record.start()
        found = []
        for call, paths in self.script_calls.values():
            counts = {path: paths.count(path) for path in paths}
            found.append({
                "record_line": call.line,
                "at_seconds": round((call.at - start).total_seconds(), 1) if call.at and start else None,
                "scripts": [{"path": path, "times": times} for path, times in counts.items()],
                "mixed": len(call.analysis.commands) > len(paths),
                "output": output_excerpt(call.output) if call.has_result else None,
            })
        return sorted(found, key=lambda item: item["record_line"])

    def not_in_target(self):
        """用到了、但被查目录里没有的文件。这次运行自己写进去的、当时也没找到的脚本，不算。"""
        written = {entry["path"] for entry in self.writes}
        written |= {path for path, entry in self.scripts.items() if all(run["not_found"] for run in entry["runs"])}
        return [entry["path"] for entry in sorted(list(self.reads.values()) + list(self.scripts.values()),
                                                  key=lambda entry: entry["path"])
                if entry["in_target"] is False and entry["path"] not in written]
