"""读一段 shell 命令，找出它读了、搜了、执行了、写了哪些文件。只分析文字，不执行。

看不出来的部分用 UNKNOWN 占位，例如没赋过值的变量和命令替换。
"""
import posixpath
import re

UNKNOWN = "\x00"

# 每个命令里，哪些短选项后面要跟一个值；第一个普通参数是不是表达式而不是文件。
READERS = {
    "cat": ("", False), "bat": ("", False), "less": ("", False), "more": ("", False), "nl": ("bdfhilnsvw", False),
    "tac": ("", False), "strings": ("n", False), "xxd": ("cgls", False),
    "head": ("nc", False), "tail": ("nc", False), "cut": ("dfcb", False),
    "sed": ("ef", True), "awk": ("Fvf", True), "gawk": ("Fvf", True), "jq": ("", True),
    "grep": ("efmABCd", True), "egrep": ("efmABCd", True), "fgrep": ("efmABCd", True),
    "rg": ("efmABCgtTr", True), "ag": ("mABCG", True),
}
WHOLE_READERS = {"cat", "bat", "less", "more", "nl", "tac", "xxd"}
SEARCHERS = {"grep", "egrep", "fgrep", "rg", "ag"}
# 放在管道末尾时，内容不会显示出来的命令。
COUNTERS = {"wc", "md5", "md5sum", "shasum", "sha256sum", "cksum"}
INTERPRETERS = re.compile(r"^(python(\d(\.\d+)?)?|node|bun|deno|ruby|perl|bash|sh|zsh|tsx|Rscript|osascript)$")
SHELLS = {"bash", "sh", "zsh"}
WRAPPERS = {"sudo", "nohup", "time", "command", "exec", "env", "nice", "caffeinate", "builtin"}
KEYWORDS = {"if", "then", "else", "elif", "while", "until", "do", "!", "{"}
CLOSERS = {"fi", "done", "esac", "}"}
GIT_CHANGES = {"checkout", "switch", "pull", "reset", "restore", "clean", "stash", "merge", "rebase", "apply"}
OPERATORS = ("&&", "||", ";;", "|&", "|", ";", "&", "\n", "(", ")")
MAX_VALUES = 50
# 读出来的内容又交给了别的命令，显示的不一定是原样。
PIPED = "，再经过管道"


class Action:
    """op 取 read、search、copy、exec、write、bulk_read、git_change。extent 只对 read 有意义。"""

    def __init__(self, op, path, program, extent=None, command=None, args=()):
        self.op = op
        self.path = path
        self.program = program
        self.extent = extent
        self.command = command
        self.args = list(args)


class Command:
    """一个简单命令。before 和 after 是它前后的连接符。"""

    def __init__(self, words, redirects, heredocs, before):
        self.words = words
        self.redirects = redirects
        self.heredocs = heredocs
        self.before = before
        self.after = None


class Analysis:
    def __init__(self):
        self.commands = []
        self.actions = []
        self.embedded = []
        self.writes_something = False
        self.only_reads = True


class ParseFailure(Exception):
    pass


# ── 切词 ─────────────────────────────────────────────

class _Lexer:
    """把命令切成词和连接符。词是片段列表，片段是 (文字, 种类)，种类取 plain、quoted、literal、sub。"""

    def __init__(self, text):
        self.text = text.replace("\\\n", "")
        self.pos = 0
        self.pending = []

    def tokens(self):
        result = []
        while self.pos < len(self.text):
            char = self.text[self.pos]
            if char in " \t\r":
                self.pos += 1
            elif char == "#":
                end = self.text.find("\n", self.pos)
                self.pos = len(self.text) if end < 0 else end
            elif char == "\n":
                self.pos += 1
                result.append(("op", "\n"))
                self.read_heredocs()
            else:
                result.append(self.redirect() or self.operator() or ("word", self.word()))
        if self.pending:
            raise ParseFailure("内嵌文本没有结束标记")
        return result

    def redirect(self):
        match = re.compile(r"(\d*|&)(<<<|<<-|<<|<>|>>|>\||>&|<&|>|<)").match(self.text, self.pos)
        if not match or self.text.startswith(("<(", ">("), self.pos):
            return None
        self.pos = match.end()
        self.skip_spaces()
        fd, sign = match.groups()
        if sign in ("<<", "<<-"):
            word = self.word()
            record = {"tag": "".join(text for text, _ in word), "strip": sign == "<<-", "body": ""}
            self.pending.append(record)
            return ("heredoc", record)
        return ("redirect", (fd, sign, self.word()))

    def operator(self):
        for sign in OPERATORS:
            if self.text.startswith(sign, self.pos):
                self.pos += len(sign)
                return ("op", sign)
        return None

    def skip_spaces(self):
        while self.pos < len(self.text) and self.text[self.pos] in " \t":
            self.pos += 1

    def read_heredocs(self):
        for record in self.pending:
            rows = []
            while True:
                if self.pos >= len(self.text):
                    raise ParseFailure("内嵌文本没有结束标记")
                end = self.text.find("\n", self.pos)
                end = len(self.text) if end < 0 else end
                row = self.text[self.pos:end]
                self.pos = min(end + 1, len(self.text))
                if (row.lstrip("\t") if record["strip"] else row) == record["tag"]:
                    break
                rows.append(row)
            record["body"] = "\n".join(rows)
        self.pending = []

    def word(self):
        parts = []
        start = self.pos
        while self.pos < len(self.text):
            char = self.text[self.pos]
            if char in "<>" and self.text.startswith("(", self.pos + 1):
                self.pos += 1
                parts.append((self.balanced(), "sub"))
            elif char in " \t\r\n;&|<>()":
                break
            elif char == "'":
                end = self.text.find("'", self.pos + 1)
                if end < 0:
                    raise ParseFailure("单引号没有闭合")
                parts.append((self.text[self.pos + 1:end], "literal"))
                self.pos = end + 1
            elif char == '"':
                self.pos += 1
                self.double_quoted(parts)
            elif char == "\\":
                parts.append((self.text[self.pos + 1:self.pos + 2], "literal"))
                self.pos += 2
            elif char == "$" or char == "`":
                parts.append(self.dollar(False))
            else:
                match = re.compile(r"[^\s;&|<>()'\"\\$`]+").match(self.text, self.pos)
                parts.append((match.group(0), "plain"))
                self.pos = match.end()
        if self.pos == start:
            raise ParseFailure("这里有不认识的写法")
        return parts

    def double_quoted(self, parts):
        parts.append(("", "quoted"))
        while self.pos < len(self.text):
            char = self.text[self.pos]
            if char == '"':
                self.pos += 1
                return
            if char == "\\" and self.text[self.pos + 1:self.pos + 2] in ('"', "\\", "$", "`"):
                parts.append((self.text[self.pos + 1], "literal"))
                self.pos += 2
            elif char in "$`":
                parts.append(self.dollar(True))
            else:
                parts.append((char, "quoted"))
                self.pos += 1
        raise ParseFailure("双引号没有闭合")

    def dollar(self, quoted):
        if self.text[self.pos] == "`":
            end = self.text.find("`", self.pos + 1)
            if end < 0:
                raise ParseFailure("反引号没有闭合")
            inner = self.text[self.pos + 1:end]
            self.pos = end + 1
            return (inner, "sub")
        if self.text.startswith("$((", self.pos):
            self.pos += 1
            self.balanced()
            return (UNKNOWN, "literal")
        if self.text.startswith("$(", self.pos):
            self.pos += 1
            return (self.balanced(), "sub")
        if self.text.startswith("${", self.pos):
            end = self.text.find("}", self.pos)
            if end < 0:
                raise ParseFailure("花括号没有闭合")
            inner = self.text[self.pos + 2:end]
            self.pos = end + 1
            return (inner, "var")
        match = re.compile(r"\$([A-Za-z_]\w*|[0-9?!#$@*-])").match(self.text, self.pos)
        if match:
            self.pos = match.end()
            return (match.group(1), "var")
        self.pos += 1
        return ("$", "quoted" if quoted else "plain")

    def balanced(self):
        """当前位置是左括号。返回配对括号之间的文字。"""
        depth = 0
        start = self.pos + 1
        quote = None
        while self.pos < len(self.text):
            char = self.text[self.pos]
            if quote:
                if char == "\\" and quote == '"':
                    self.pos += 1
                elif char == quote:
                    quote = None
            elif char in "'\"":
                quote = char
            elif char == "\\":
                self.pos += 1
            elif char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    self.pos += 1
                    return self.text[start:self.pos - 1]
            self.pos += 1
        raise ParseFailure("圆括号没有闭合")


def _split_commands(tokens):
    """返回简单命令和括号的序列。"""
    items = []
    words, redirects, heredocs = [], [], []
    before = None

    def close(after):
        nonlocal words, redirects, heredocs, before
        if words or redirects:
            command = Command(words, redirects, heredocs, before)
            command.after = after
            items.append(command)
            before = after
        elif after not in ("\n", None):
            before = after
        words, redirects, heredocs = [], [], []

    for kind, value in tokens:
        if kind == "word":
            words.append(value)
        elif kind == "redirect":
            redirects.append(value)
        elif kind == "heredoc":
            heredocs.append(value)
        else:
            close(value)
            if value in "()":
                items.append(value)
    close(None)
    return items


# ── 按顺序走一遍 ─────────────────────────────────────────

class _Walker:
    def __init__(self, cwd, analysis, depth=0):
        self.cwd = cwd
        self.vars = {}
        self.analysis = analysis
        self.depth = depth
        self.pipeline = []

    def run(self, text):
        if self.depth > 5:
            return
        items = _split_commands(_Lexer(text).tokens())
        commands = [item for item in items if isinstance(item, Command)]
        if self.depth == 0:
            self.analysis.commands = commands
        saved = []
        for index, item in enumerate(items):
            if item == "(":
                saved.append((self.cwd, dict(self.vars)))
            elif item == ")":
                if saved:
                    self.cwd, self.vars = saved.pop()
            else:
                if item.before not in ("|", "|&"):
                    self.pipeline = []
                tail = self.pipeline_tail(items, index)
                self.command(item, tail)

    @staticmethod
    def pipeline_tail(items, index):
        """同一条管道里，这个命令之后各命令的名字。"""
        names = []
        while isinstance(items[index], Command) and items[index].after in ("|", "|&"):
            index += 1
            if index >= len(items) or not isinstance(items[index], Command):
                break
            first = items[index].words[0] if items[index].words else []
            names.append("".join(text for text, _ in first))
        return names

    # 展开

    def expand(self, word):
        """返回这个词可能的值。for 循环的变量有多个值。"""
        values = [""]
        plain = all(kind == "plain" for _, kind in word)
        for index, (text, kind) in enumerate(word):
            if kind == "sub":
                self.nested(text)
                choices = [UNKNOWN]
            elif kind == "var":
                choices = self.variable(text)
            elif kind == "plain" and index == 0 and (text == "~" or text.startswith("~/")):
                choices = [text]
            else:
                choices = [text]
            values = [value + choice for value in values for choice in choices][:MAX_VALUES]
        if plain or any(kind == "plain" and "{" in text for text, kind in word):
            values = [item for value in values for item in _braces(value)][:MAX_VALUES]
        return values

    def variable(self, expression):
        if expression == "PWD":
            return [self.cwd]
        if expression == "HOME":
            return ["~"]
        match = re.match(r"^([A-Za-z_]\w*)(?::?-(.*))?$", expression)
        if match and match.group(1) in self.vars:
            return self.vars[match.group(1)]
        if match and match.group(2) and "$" not in match.group(2):
            return [match.group(2)]
        return [UNKNOWN]

    def nested(self, text):
        inner = _Walker(self.cwd, self.analysis, self.depth + 1)
        inner.vars = dict(self.vars)
        try:
            inner.run(text)
        except ParseFailure:
            pass

    def resolve(self, value):
        if value.startswith(("/", "~", UNKNOWN)):
            path = value
        else:
            path = posixpath.join(self.cwd, value)
        return posixpath.normpath(path)

    # 单个命令

    def command(self, command, tail):
        words = command.words
        while words and _literal(words[0]) in KEYWORDS:
            words = words[1:]
        if words and _literal(words[0]) == "for":
            self.for_loop(words)
            return
        if words and _literal(words[0]) in CLOSERS:
            words = []
        words = self.assignments(words)
        if words and _literal(words[0]) in ("export", "local", "readonly", "declare", "typeset"):
            self.assignments(words[1:])
            return
        argv = [self.expand(word) for word in words]
        argv = self.unwrap(argv)
        self.redirects(command, argv, tail)
        if not argv:
            return
        name = posixpath.basename(argv[0][0])
        if name in ("cd", "pushd"):
            targets = [arg for arg in argv[1:] if not re.match(r"^-[LPe]$|^--$", arg[0])]
            self.cwd = self.resolve(targets[0][0]) if targets and targets[0][0] != "-" else UNKNOWN
        else:
            self.program(command, name, argv, tail)
        self.pipeline.append(argv)

    def for_loop(self, words):
        if len(words) > 2 and _literal(words[2]) == "in":
            values = [value for word in words[3:] for value in self.expand(word)]
            self.vars[_literal(words[1])] = values[:MAX_VALUES] or [UNKNOWN]
        elif len(words) > 1:
            self.vars[_literal(words[1]) or ""] = [UNKNOWN]

    def assignments(self, words):
        """处理开头的 名字=值，返回剩下的词。"""
        while words and words[0]:
            text, kind = words[0][0]
            match = re.match(r"^([A-Za-z_]\w*)\+?=(.*)$", text, re.S) if kind == "plain" else None
            if not match:
                break
            value = [(match.group(2), "plain")] + words[0][1:]
            self.vars[match.group(1)] = self.expand(value)
            words = words[1:]
        return words

    def unwrap(self, argv):
        """去掉 sudo、env、timeout 这类套在外面的命令。"""
        while argv:
            name = posixpath.basename(argv[0][0])
            if name in WRAPPERS:
                argv = argv[1:]
                while argv and (argv[0][0].startswith("-") or re.match(r"^[A-Za-z_]\w*=", argv[0][0])):
                    argv = argv[1:]
            elif name in ("timeout", "gtimeout"):
                argv = argv[1:]
                while argv and argv[0][0].startswith("-"):
                    argv = argv[1:]
                argv = argv[1:]
            elif name in ("uv", "poetry", "pipenv") and len(argv) > 1 and argv[1][0] == "run":
                argv = argv[2:]
                while argv and argv[0][0].startswith("-"):
                    argv = argv[1:]
                if argv and re.search(r"\.py$", argv[0][0]):
                    argv = [["python3"]] + argv
            elif name == "npx" and len(argv) > 1:
                argv = argv[1:]
            else:
                break
        return argv

    def redirects(self, command, argv, tail):
        for fd, sign, word in command.redirects:
            for value in self.expand(word):
                if sign in (">", ">>", ">|") and not value.startswith("/dev/") or sign == ">&" and not re.match(r"^\d+$|^-$", value):
                    self.write(value, "重定向", command)
                elif sign == "<" and argv and posixpath.basename(argv[0][0]) in READERS:
                    self.add("read", value, posixpath.basename(argv[0][0]), command, extent="整份")
        for record in command.heredocs:
            name = posixpath.basename(argv[0][0]) if argv else ""
            if name in SHELLS:
                self.nested(record["body"])
            else:
                kind = "内嵌代码" if INTERPRETERS.match(name) else "写进文件的内容"
                self.analysis.embedded.append((kind, record["body"]))

    def program(self, command, name, argv, tail):
        if name in READERS:
            self.reader(command, name, argv, tail)
            return
        if name not in ("echo", "printf", "ls", "wc", "find", "pwd", "true", "test", "[", "stat", "file", "sort", "uniq", "tr", "date"):
            self.analysis.only_reads = False
        plain = [arg for arg in argv[1:] if not arg[0].startswith("-") or arg[0] == "-"]
        if INTERPRETERS.match(name):
            self.interpreter(command, name, argv)
        elif name in ("source", ".") and plain:
            self.add_all("exec", plain[0], name, command)
        elif name in ("cp", "mv", "ln", "install", "rsync") and len(plain) > 1:
            for arg in plain[:-1]:
                self.add_all("write" if name == "mv" else "copy", arg, name, command)
            for value in plain[-1]:
                self.write(value, name, command)
        elif name in ("rm", "rmdir", "unlink", "mkdir", "touch", "tee", "truncate"):
            for arg in plain:
                for value in arg:
                    self.write(value, name, command)
        elif name == "xargs":
            self.xargs(command, argv)
        elif name == "find":
            self.find(command, argv)
        elif name == "git":
            self.git(command, argv)
        elif "/" in argv[0][0]:
            self.add_all("exec", argv[0], name, command, args=argv[1:])

    def reader(self, command, name, argv, tail):
        value_options, first_is_expression = READERS[name]
        positional, expression, options = [], None, ""
        index = 1
        while index < len(argv):
            text = argv[index][0]
            if text == "--":
                positional += argv[index + 1:]
                break
            if text.startswith("--"):
                options += " " + text
            elif re.match(r"^-[A-Za-z]", text):
                options += text[1:]
                takes_value = [c for c in text[1:] if c in value_options]
                if takes_value and text[-1] == takes_value[0]:
                    index += 1
                    value = argv[index][0] if index < len(argv) else ""
                    if takes_value[0] in "ef" and first_is_expression:
                        expression = value
                    elif takes_value[0] in "nc":
                        options += value
                elif takes_value and takes_value[0] in "ef" and first_is_expression:
                    expression = text
            elif re.match(r"^-\d+$", text):
                options += text[1:]
            elif text != "-":
                positional.append(argv[index])
            index += 1
        # macOS 的 sed -i 后面带一个空字符串，它不是表达式。
        positional = [arg for arg in positional if arg[0]]
        if first_is_expression and expression is None and positional:
            expression = positional[0][0]
            positional = positional[1:]
        if name == "sed" and re.search(r"(^|[a-zA-Z])i", options) and "--" not in options:
            for arg in positional:
                for value in arg:
                    self.write(value, "sed -i", command)
            return
        if name in SEARCHERS and re.search(r"[lLcq]", options.split(" ")[0]):
            return
        if name in SEARCHERS and not positional and command.before not in ("|", "|&"):
            positional = [["."]] if name in ("rg", "ag") else []
        to_file = any(fd in ("", "1", "&") and sign in (">", ">>", ">|") for fd, sign, _ in command.redirects)
        op = "copy" if to_file else "search" if name in SEARCHERS else "read"
        if tail and tail[-1] in COUNTERS:
            return
        extent = self.extent(name, options, expression, tail)
        for arg in positional:
            self.add_all(op, arg, name, command, extent=extent)

    @staticmethod
    def extent(name, options, expression, tail):
        if name in SEARCHERS:
            return "搜索"
        if name == "sed" and expression:
            match = re.match(r"^(\d+),(\d+)p;?$", expression)
            if match:
                return "第 %s 到 %s 行%s" % (match.groups() + (PIPED if tail else "",))
        if name in ("head", "tail"):
            match = re.search(r"\d+", options)
            count = match.group(0) if match else "10"
            return "%s %s %s%s" % ("前" if name == "head" else "后", count, "字节" if "c" in options else "行", PIPED if tail else "")
        if name in WHOLE_READERS and not tail:
            return "整份"
        return "一部分"

    def interpreter(self, command, name, argv):
        index = 1
        while index < len(argv):
            text = argv[index][0]
            if text in ("-c", "-e", "-p", "--eval") and index + 1 < len(argv):
                code = argv[index + 1][0]
                if name in SHELLS:
                    self.nested(code)
                else:
                    self.analysis.embedded.append(("内嵌代码", code))
                return
            if text == "-m" or text == "-":
                return
            if text in ("run",) and name in ("deno", "bun") or text in ("-W", "-X", "-r"):
                index += 1 if text == "run" else 2
                continue
            if text.startswith("-"):
                index += 1
                continue
            self.add_all("exec", argv[index], name, command, args=argv[index + 1:])
            return

    def xargs(self, command, argv):
        index = 1
        while index < len(argv) and argv[index][0].startswith("-"):
            index += 2 if re.match(r"^-[nPILsEd]$", argv[index][0]) else 1
        inner = posixpath.basename(argv[index][0]) if index < len(argv) else ""
        if inner in READERS or INTERPRETERS.match(inner):
            self.bulk(command, inner)

    def bulk(self, command, program):
        """要读的文件名来自管道上游，只能记下上游提到的位置。"""
        places = []
        for argv in self.pipeline:
            if posixpath.basename(argv[0][0]) == "find":
                places += _find_starts(argv)
            else:
                places += [value for arg in argv[1:] for value in arg if "/" in value and not value.startswith("-")]
        for value in places or ["."]:
            self.add("bulk_read", value, program, command)

    def find(self, command, argv):
        flat = [arg[0] for arg in argv]
        starts = _find_starts(argv)
        if "-delete" in flat:
            for value in starts:
                self.write(value, "find -delete", command)
        for flag in ("-exec", "-execdir"):
            if flag in flat and flat.index(flag) + 1 < len(flat):
                inner = posixpath.basename(flat[flat.index(flag) + 1])
                for value in starts:
                    if inner in ("rm", "mv", "touch"):
                        self.write(value, "find -exec " + inner, command)
                    elif inner in READERS:
                        self.add("bulk_read", value, inner, command)

    def git(self, command, argv):
        where = self.cwd
        index = 1
        while index < len(argv) and argv[index][0].startswith("-"):
            if argv[index][0] == "-C" and index + 1 < len(argv):
                where = self.resolve(argv[index + 1][0])
            index += 2 if argv[index][0] in ("-C", "-c") else 1
        if index < len(argv) and argv[index][0] in GIT_CHANGES:
            self.analysis.actions.append(Action("git_change", where, "git " + argv[index][0], command=command))

    def write(self, value, program, command):
        self.analysis.writes_something = True
        self.analysis.only_reads = False
        self.add("write", value, program, command)

    def add_all(self, op, values, program, command, extent=None, args=()):
        for value in values:
            self.add(op, value, program, command, extent, args)

    def add(self, op, value, program, command, extent=None, args=()):
        flat = [text for arg in args for text in arg]
        self.analysis.actions.append(Action(op, self.resolve(value), program, extent, command, flat))


def _find_starts(argv):
    """find 从哪些目录找起。"""
    starts = []
    for arg in argv[1:]:
        if arg[0] in ("-L", "-H", "-P"):
            continue
        if arg[0][:1] in ("-", "(", "!"):
            break
        starts += arg
    return starts or ["."]


def _literal(word):
    return "".join(text for text, _ in word) if all(kind == "plain" for _, kind in word) else None


def _braces(value):
    match = re.match(r"^(.*?)\{([^{}]*,[^{}]*)\}(.*)$", value, re.S)
    if not match:
        return [value]
    return [item for choice in match.group(2).split(",") for item in _braces(match.group(1) + choice + match.group(3))]


def analyze(text, cwd):
    """分析一段命令。写法认不出来时抛 ParseFailure。"""
    analysis = Analysis()
    _Walker(cwd or UNKNOWN, analysis).run(text)
    return analysis


# ── 退出码 ───────────────────────────────────────────

def exit_status(commands, command, succeeded, exit_code, output):
    """判断一个命令的退出码。返回整数；记录里看不出时返回 None。

    succeeded 是整段命令的结果，exit_code 是整段失败时的退出码，output 是整段的输出。
    """
    if command not in commands:
        return None
    index = commands.index(command)
    if command.after not in ("|", "|&", "&") and index + 1 < len(commands):
        echoed = _echoed_status(commands, index, output)
        if echoed is not None:
            return echoed
    rest = commands[index:]
    if rest[-1].after == "&":
        return None
    separators = [item.after for item in rest[:-1]]
    earlier = commands[index - 1].after if index else None
    if succeeded and all(sign == "&&" for sign in separators) and earlier != "||":
        return 0
    if not succeeded and exit_code is not None and not separators and earlier not in ("&&", "||") and len(rest) == 1:
        return exit_code
    return None


def _echoed_status(commands, index, output):
    """紧跟着的命令是 echo rc=$? 这类时，从输出里取退出码。"""
    template = _status_template(commands[index + 1])
    if template is None:
        return None
    same = [i for i, item in enumerate(commands) if _status_template(item) == template]
    pattern = re.escape(template).replace(re.escape(UNKNOWN), r"(\d+)")
    matches = re.findall(r"^%s\s*$" % pattern, output, re.M)
    if len(matches) != len(same):
        return None
    return int(matches[same.index(index + 1)])


def _status_template(command):
    words = command.words
    if not words or _literal(words[0]) != "echo" or command.redirects or command.after in ("|", "|&"):
        return None
    pieces = []
    for word in words[1:]:
        text = ""
        for part, kind in word:
            if kind == "var":
                if part != "?":
                    return None
                text += UNKNOWN
            elif kind == "sub":
                return None
            else:
                text += part
        pieces.append(text)
    template = " ".join(pieces)
    return template if template.count(UNKNOWN) == 1 else None
