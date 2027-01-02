#!/usr/bin/env python3
"""多种 Agent 共用的钩子：阻止大模型读写真实的 env 文件、私钥和登录凭据。

用法：ldt-secret-guard.py [宿主]，宿主见 HOSTS，不带参数等于 claude。stdin 是宿主给的事件 JSON。
判断规则只有一份，宿主之间只有工具名、参数名和输出格式不同：
- claude：PreToolUse 查 Read/Edit/Write/NotebookEdit/Grep/Bash/Monitor/mcp__*，命中输出 deny；
  UserPromptSubmit 里用 @ 引用受保护文件时输出 block。
- codex：PreToolUse 查 Bash 和 apply_patch，其他工具按参数名找路径。输出格式与 claude 相同。
- antigravity：PreToolUse 查 read_file/write_file/edit_file/run_command/manage_task/call_mcp_tool，
  其他工具按参数名找路径。命中输出 {"decision": "deny"}，放行输出 {}。
- codebuddy、qoder-cn：事件和主要工具名同 claude，其他工具按参数名找路径。
- cursor：preToolUse 查全部工具，beforeSubmitPrompt 查附件和 @ 引用。
- opencode：输入由同目录的 opencode-plugin.js 组成，不是 OpenCode 的原始事件。

由同目录的 install.py 复制到用户目录并写入各 Agent 的配置。安装器靠脚本文件名识别自己的条目，不能改名。

已知限制（这是防误读，不是安全边界）：
- 脚本内部的读取识别不了，例如 python3 app.py 自己打开 .env。
- 运行时才拼出来的路径识别不了，例如 a=.en; cat "${a}v"，或 Path.home() / ".codex" / "auth.json"。
- grep -r、cp -r、tar 等递归处理目录时，识别不了目录里的受保护文件。
- 文件名经管道传给 while read 循环，或由 grep 从列表中筛出再交给 xargs，识别不了。
- 放在别处、名字和后缀都看不出来的私钥识别不了，例如 deploy/work。
- 除了 SSH 的默认文件名，私钥要读开头的内容才能判断，所以远程主机和容器里的、二进制格式的识别不了。
  find、rg 按 *.pem 这类模式匹配到的子目录文件，以及 bash -c 里先 cd 再用的相对路径，也识别不了。
- 反过来，先把私钥路径存进变量再传给 ssh -i 会被拦，因为不跟踪变量后来怎么用。
- Codex 的 write_stdin 不触发 PreToolUse，向已打开的终端会话里输入 cat .env 拦不到。
  Cursor 的 WriteShellStdin 只给出字符数，同样拦不到。

守卫自身出错时放行，只向 stderr 写一行说明：守卫崩溃不能让所有工具不可用。
需兼容 macOS 自带的 Python 3.9。
"""
import fnmatch
import json
import os
import re
import sys

# ---------------------------------------------------------------- 受保护文件判定

ENV_NAME = re.compile(r"\.env(\..*)?|\..*\.env", re.DOTALL)
DBMETA_FILE = re.compile(
    r"(?:.*/)?\.dbmeta/db-readonly/(?:.*/)?(?:setup\.sql|userlist-fragment\.txt)", re.DOTALL
)
DBMETA_DIR = re.compile(r"(?:.*/)?\.dbmeta/db-readonly", re.DOTALL)
DBMETA_NAMES = ("setup.sql", "userlist-fragment.txt")
GLOB_CHARS = re.compile(r"[*?\[]")

# 判断通配符时用的代表性文件名，不访问磁盘。
SAMPLE_NAMES = (
    ".env", ".env.local", ".env.production", ".env.development", ".env.test",
    ".dbllm.env", ".prod.env", ".local.env",
)

SSH_KEY_NAMES = ("id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "id_ecdsa_sk", "id_ed25519_sk")
# 这些后缀也用于证书、公钥、Keynote 文稿和代码里的 item.key，要看内容才能确定。
KEY_TEXT_SUFFIXES = {"pem", "key", "p8", "ppk"}
KEY_STORE_SUFFIXES = {"p12", "pfx"}
KEY_MARKS = (b"PRIVATE KEY-----", b"PuTTY-User-Key-File")
KEY_HEAD_BYTES = 64 * 1024

# 项目里叫 auth.json 的普通文件很多，所以只认这些目录下的。
# codex_home 对应没能展开的 $CODEX_HOME：守卫进程里可能没有这个变量。
LOGIN_DIRS = {".codex", "opencode", ".composer", "composer", "codex_home"}

# 一次事件里最多看多少个目录项、读多少个文件的开头，防止通配符或构造的输入让钩子变慢。
disk_budget = {"entries": 5000, "reads": 200}

ENV, KEY, LOGIN = "env", "key", "login"

# 受保护的原因：(种类, 说明)。种类决定拦截时给什么替代做法，以及「只使用私钥」的例外是否适用。
WHY_ENV = (ENV, "文件名符合 .env / .env.* / .*.env")
WHY_GLOB = (ENV, "通配符会匹配到 env 文件")
WHY_DBMETA = (ENV, "是 .dbmeta/db-readonly/ 下含数据库凭据的产物")
WHY_SSH_KEY = (KEY, "是 SSH 私钥的文件名")
WHY_KEY_FILE = (KEY, "文件里有私钥")
WHY_KEY_GLOB = (KEY, "通配符会匹配到 SSH 私钥")
WHY_LOGIN = (LOGIN, "是保存登录凭据的 auth.json")
LINK_TEXT = "是符号链接，实际指向受保护文件"
GLOB_TEXT = "通配符会匹配到受保护文件"


class Hit(Exception):
    """命中受保护文件。用异常是为了从多层解析里直接返回第一个命中。"""

    def __init__(self, shown, why):
        super().__init__(shown)
        self.shown = shown
        self.kind, self.why = why


def is_env_name(name):
    name = name.lower()
    return not name.endswith(".example") and ENV_NAME.fullmatch(name) is not None


def glob_hits_env(name, dot_glob):
    """dot_glob：该工具的 * 能匹配开头的点（find、grep --include、rg -g）。"""
    name = name.lower().replace("[^", "[!")
    if not GLOB_CHARS.search(name) or name.endswith(".example"):
        return False
    # shell 的 * 不匹配隐藏文件，所以一般只看以点开头的模式。
    # dot_glob 时要求出现 env 字样，否则 * 和 *.* 也会被拦。
    if not name.startswith(".") and not (dot_glob and "env" in name):
        return False
    return any(fnmatch.fnmatchcase(sample, name) for sample in SAMPLE_NAMES)


def holds_private_key(path):
    """按位置、名字和开头的内容判断。读不了就当不是。"""
    folder, name = os.path.split(path.lower())
    suffix = name.rpartition(".")[2]
    # 自己取名的 SSH 私钥多半没有后缀，如 ~/.ssh/work、id_ed25519_github。
    maybe_ssh = name.startswith("id_") or os.path.basename(folder) == ".ssh"
    if not maybe_ssh and suffix not in KEY_TEXT_SUFFIXES and suffix not in KEY_STORE_SUFFIXES:
        return False
    if not os.path.isfile(path):  # 打开 FIFO 会一直等
        return False
    if suffix in KEY_STORE_SUFFIXES:
        return True
    if disk_budget["reads"] <= 0:
        return False
    disk_budget["reads"] -= 1
    try:
        with open(path, "rb") as file:
            head = file.read(KEY_HEAD_BYTES)
    except OSError:
        return False
    return any(mark in head for mark in KEY_MARKS)


def is_login_dir(folder):
    """folder 是已转成小写的绝对路径。"""
    if os.path.basename(folder).strip("${}") in LOGIN_DIRS:
        return True
    home = os.environ.get("CODEX_HOME")
    return bool(home) and folder in (os.path.abspath(home).lower(), os.path.realpath(home).lower())


def why_file(path):
    """判断一个绝对路径，不看它是不是 env 文件名，也不跟随链接。"""
    full = os.path.normpath(path).lower()
    folder, name = os.path.split(full)
    if DBMETA_FILE.fullmatch(full):
        return WHY_DBMETA
    if path.endswith("/"):
        return None  # sed 's/id_rsa/id_ed25519/'：末尾是 / 的不是文件
    if name in SSH_KEY_NAMES:
        return WHY_SSH_KEY
    if name == "auth.json" and is_login_dir(folder):
        return WHY_LOGIN
    if holds_private_key(path):
        return WHY_KEY_FILE
    return None


def why_file_or_target(path):
    why = why_file(path)
    if why or not os.path.lexists(path):
        return why
    real = os.path.realpath(path)
    target = WHY_ENV if is_env_name(os.path.basename(real)) else why_file(real)
    return (target[0], LINK_TEXT) if target else None


def expand_glob(pattern, cwd):
    """在磁盘上展开通配符，逐个给出匹配的路径。看过的目录项用完 disk_budget 就停。

    不用 glob 模块：它只能限制结果个数，不能限制扫描量。** 按 zsh 的规则匹配任意层目录。
    """
    parts = [part for part in pattern.split("/") if part]
    todo = [("/" if pattern.startswith("/") else cwd, parts)]
    while todo:
        folder, parts = todo.pop(0)
        if not parts:
            yield folder
            continue
        part, rest = parts[0].lower().replace("[^", "[!"), parts[1:]
        if not GLOB_CHARS.search(part):
            todo.append((os.path.join(folder, parts[0]), rest))
            continue
        if part == "**":
            todo.append((folder, rest))
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if disk_budget["entries"] <= 0:
                        return
                    disk_budget["entries"] -= 1
                    name = entry.name.lower()
                    if name.startswith(".") and not part.startswith("."):
                        continue
                    if part == "**":
                        if entry.is_dir(follow_symlinks=False):
                            todo.append((entry.path, parts))
                    elif fnmatch.fnmatchcase(name, part):
                        todo.append((entry.path, rest))
        except OSError:
            continue


def why_glob(pattern, cwd):
    """判断带通配符的路径。能只凭模式确定的先判断，其余在磁盘上展开。"""
    full = os.path.normpath(os.path.join(cwd, pattern)).lower().replace("[^", "[!")
    folder, name = os.path.split(full)
    if DBMETA_DIR.fullmatch(folder) and any(fnmatch.fnmatchcase(n, name) for n in DBMETA_NAMES):
        return WHY_DBMETA
    if name.startswith("id_") or os.path.basename(folder) == ".ssh":
        if any(fnmatch.fnmatchcase(n, name) for n in SSH_KEY_NAMES):
            return WHY_KEY_GLOB

    # * 和 *.* 这类没有字母的模式太常用，只在存放登录凭据的目录里才展开。
    if not re.search(r"[a-z]", name) and not is_login_dir(folder):
        return None
    suffix = name.rpartition(".")[2]
    if not (suffix in KEY_TEXT_SUFFIXES or suffix in KEY_STORE_SUFFIXES or GLOB_CHARS.search(suffix)
            or fnmatch.fnmatchcase("auth.json", name)):
        return None
    for path in expand_glob(pattern, cwd):
        why = why_file_or_target(path)
        if why:
            return why[0], GLOB_TEXT
    return None


def why_protected(path, cwd, dot_glob=False):
    """返回受保护的原因 (种类, 说明)；不受保护返回 None。"""
    if not path or "\0" in path:
        return None
    name = path.rsplit("/", 1)[-1]
    if is_env_name(name):
        return WHY_ENV
    if glob_hits_env(name, dot_glob):
        return WHY_GLOB

    expanded = os.path.expanduser(os.path.expandvars(path))
    why = why_file_or_target(os.path.join(cwd, expanded))
    if why is None and GLOB_CHARS.search(path):
        why = why_glob(expanded, cwd)
    return why


def check_path(path, cwd, dot_glob=False, shown=None, key_use=False):
    """key_use：这个路径只被拿来使用，内容不会显示，是私钥就放行。"""
    why = why_protected(path, cwd, dot_glob)
    if why and not (key_use and why[0] == KEY):
        raise Hit(shown or path, why)


# ---------------------------------------------------------------- 只使用私钥的写法

KEY_OPTION = re.compile(r"--?[\w-]*key(?:-?file)?", re.IGNORECASE)
# ssh、scp 等的 -i，前面可以合写不带值的短选项，如 -Ti。
SSH_IDENTITY = re.compile(r"-[346ABCGKMNTVXYafgknqrstvxy]*i(.*)", re.DOTALL)
IDENTITY_FILE = re.compile(r"\s*IdentityFile\s*[=\s]\s*(.+)", re.IGNORECASE | re.DOTALL)
# 不含 rsync：它的 -i 是列出改动，不带值，后面的私钥是要复制的文件。它用私钥靠 -e 'ssh -i ...'。
SSH_TOOLS = {"ssh", "scp", "sftp", "autossh", "ssh-copy-id"}
KEY_TOOLS = {"ssh-add", "ssh-keygen"}

# 代码或文字里，私钥路径前面紧挨着的内容。引号和逗号是为了认 ['ssh', '-i', '路径'] 这种列表。
KEY_USE_BEFORE = re.compile(
    r"(?:(?<![\w.-])(?:ssh|scp|sftp|autossh|ssh-copy-id)(?=[\s'\",])(?:\\\n|[^;|&(\n])*"
    r"[\s'\"]-[346ABCGKMNTVXYafgknqrstvxy]*i[\s'\",]*"
    r"|identityfile[\s=]+['\"]?"
    r"|(?<![\w.-])ssh-(?:add|keygen)(?=[\s'\",])(?:\\\n|[^;|&(\n])*"
    r"|(?<![\w-])--?[\w-]*key(?:-?file)?[\s='\",]+)$",
    re.IGNORECASE,
)


def is_key_use(text, start):
    """text[start:] 处的私钥是不是只被 ssh -i、--key 等使用。"""
    before = text[max(0, start - 500):start]
    if text.startswith("-i", start):
        before += "-i"  # -i 和路径连写时，切词会把它们切成一个
    return KEY_USE_BEFORE.search(before) is not None


def split_key_uses(name, args):
    """把参数分成 (其余参数, 只被使用的值)。取走的值在其余参数里留空串，别的参数位置不变。"""
    if name in KEY_TOOLS:
        return [], args
    if name in PATTERN_TOOLS:
        return args, []  # grep -ekey 文件：-ekey 是模式串，后面是要显示的文件
    tool = name
    if name in KEY_USE_WRAPPERS:
        # 取第一个：sshpass rsync -e ssh -i 私钥，这里的 -i 属于 rsync。
        bases = (arg.rsplit("/", 1)[-1] for arg in args)
        tool = next((base for base in bases if base in SSH_TOOLS or base == "rsync"), "")

    rest = []
    used = []
    index = 0
    while index < len(args):
        text = args[index]
        following = args[index + 1] if index + 1 < len(args) else ""
        index += 1
        option, equals, value = text.partition("=")
        identity = SSH_IDENTITY.fullmatch(text) if tool in SSH_TOOLS else None
        if KEY_OPTION.fullmatch(option):
            takes_next = not equals and not following.startswith("-")
        elif identity:
            option, value = "-i", identity.group(1)
            takes_next = not value
        elif tool in SSH_TOOLS and text.startswith("-o"):
            option = "-o"
            takes_next = text == "-o"
            setting = IDENTITY_FILE.fullmatch(following if takes_next else text[2:])
            if setting is None:
                rest.append(text)
                continue
            value = setting.group(1)
        else:
            rest.append(text)
            continue
        rest.append(option)
        if takes_next:
            rest.append("")
            index += 1
            value = value or following
        used.append(value)
    return rest, used


# ---------------------------------------------------------------- 从参数和代码里找路径

PARAM = re.compile(r"\$\{[^}]*\}")
PARAM_DEFAULT = re.compile(r"\$\{\w+:?[-=+]([^}]+)\}")
BRACES = re.compile(r"\{([^{}]*,[^{}]*)\}")
SHORT_OPTION_VALUE = re.compile(r"-[A-Za-z](.+)")
CODE_TOKEN = re.compile(r"[\w./~+%*?-]+")
# 名字部分没有字母，但明显是路径而不是正则的通配。
CREDENTIAL_DIR_GLOB = re.compile(r"(?:.*/)?\.(?:ssh|codex)/\*", re.DOTALL)


def expand_braces(text):
    """展开 {a,b}。上限 64 个，防止构造的输入让 hook 超时。"""
    done = []
    todo = [text]
    while todo and len(done) + len(todo) < 64:
        item = todo.pop()
        match = BRACES.search(item)
        if match is None:
            done.append(item)
            continue
        for option in match.group(1).split(","):
            todo.append(item[:match.start()] + option + item[match.end():])
    return done + todo


def check_argument(text, cwd, dot_glob=False, key_use=False):
    """判断一个命令行参数，含 --opt=值、host:路径、HEAD:.env、@.env、VAR=.env 等形态。"""
    if text.startswith("!"):
        return  # rg -g '!.env' 是排除，不是读取
    if re.search(r"\s", text):
        # 含空格的参数多半是文字；只有最后一段是完整文件名（"my dir/.env"）才算路径。
        if not re.search(r"\s", text.rsplit("/", 1)[-1]):
            # GIT_SSH_COMMAND="ssh -i ~/.ssh/id_rsa" 也是这种形态。
            start = len(text) - len(re.split(r"[\s=]", text)[-1])
            check_path(text, cwd, dot_glob, key_use=key_use or is_key_use(text, start))
        return

    candidates = [text]
    candidates.extend(PARAM_DEFAULT.findall(text))
    candidates.append(PARAM_DEFAULT.sub(r"\1", text))  # ${CODEX_HOME:-$HOME/.codex}/auth.json
    # 先换掉 ${X}，否则 ${X}.env 会被当成花括号展开，切出一个 .env。
    for variant in expand_braces(PARAM.sub("$()", text)):
        candidates.append(variant)
        attached = SHORT_OPTION_VALUE.fullmatch(variant)
        if attached:
            candidates.append(attached.group(1))
        candidates.extend(re.split(r"[=:@,]", variant))
    for candidate in dict.fromkeys(candidates):  # 去重，同一个文件不重复读
        if not candidate.startswith("!"):
            check_path(candidate, cwd, dot_glob, shown=text, key_use=key_use)


def scan_code(text, cwd, key_use=False):
    """把代码或无法解析的命令按非路径字符切词，逐个判断。"""
    seen = set()
    for match in CODE_TOKEN.finditer(text):
        token = match.group()
        before = text[match.start() - 1] if match.start() else ""
        if token.startswith(".") and before and before in ")]}":
            continue  # load().env 是取属性，不是文件
        if re.match(r"\.\.\.\w", token):
            token = token[3:]  # JS 展开语法 ...process.env
        if token in seen:
            continue
        if GLOB_CHARS.search(token) and not re.search(r"[A-Za-z]", token.rsplit("/", 1)[-1]):
            if not CREDENTIAL_DIR_GLOB.fullmatch(token):
                continue  # 代码里的 .* 几乎都是正则
        why = why_protected(token, cwd)
        if why is None:
            seen.add(token)
        elif why[0] != KEY or not (key_use or is_key_use(text, match.start())):
            raise Hit(token, why)
        # 放行的私钥不记入 seen：同一个路径后面还可能被 cat。


# ---------------------------------------------------------------- shell 解析


class ParseError(Exception):
    pass


class Word:
    """一个去掉引号后的词。subs 是词内命令替换解析出的脚本。"""

    def __init__(self, text="", subs=None):
        self.text = text
        self.subs = subs if subs is not None else []


class Command:
    def __init__(self):
        self.words = []
        self.redirects = []   # 重定向的目标或来源（Word）
        self.inputs = []      # heredoc 正文与 here-string（Word）
        self.groups = []      # ( ... ) 子 shell 内的脚本

    def is_empty(self):
        return not (self.words or self.redirects or self.inputs or self.groups)


REDIRECT = re.compile(r"&>>|&>|<<<|<<-|<<|<>|<&|>>|>&|>\||<|>")
# 只有这四种空白分隔词。不能用 \s：全角空格等不分隔词，会让解析停在原地。
PLAIN_RUN = re.compile(r"[^ \t\r\n\\'\"$`;&|<>()]+")
QUOTED_RUN = re.compile(r"[^\\\"$`}()]+")
ANSI_C_STRING = re.compile(r"\$'((?:[^'\\]|\\.)*)'", re.DOTALL)
KEYWORDS = {"if", "then", "elif", "else", "while", "until", "do", "!", "{", "}"}


class ShellParser:
    """只解析定位文件参数所需的 shell 语法。

    脚本 = 管道的列表；管道 = Command 的列表。不认识的写法抛 ParseError，由调用方退回切词扫描。
    """

    def __init__(self, text):
        self.text = text
        self.pos = 0
        self.pending = []  # 已读到 << 但正文还没读到的 heredoc

    def parse(self):
        script = self.parse_script(closer=None)
        if self.pending:
            raise ParseError("heredoc 没有正文")
        return script

    def at(self, prefix):
        return self.text.startswith(prefix, self.pos)

    def parse_script(self, closer):
        script = []
        pipeline = []
        cmd = Command()
        after_pipe = False

        while True:
            if self.pos >= len(self.text):
                if closer:
                    raise ParseError("括号不配对")
                break
            char = self.text[self.pos]

            if char in " \t\r":
                self.pos += 1
                continue
            if self.at("\\\n"):
                self.pos += 2
                continue
            if char == "#":
                end = self.text.find("\n", self.pos)
                self.pos = len(self.text) if end < 0 else end
                continue

            if char == "\n":
                self.pos += 1
                self.read_heredocs()
                if after_pipe and cmd.is_empty():
                    continue  # 「a |」换行后仍是同一条管道
            elif char == ")":
                self.pos += 1
                if closer is None:
                    # 顶层多出的 ) 只会来自 case 分支，前面的词是匹配模式，不是文件。
                    cmd = self.as_case_pattern(pipeline + [cmd])
                    pipeline = []
                else:
                    if not cmd.is_empty():
                        pipeline.append(cmd)
                    if pipeline:
                        script.append(pipeline)
                    return script
            elif char == "|" and not self.at("||"):
                self.pos += 2 if self.at("|&") else 1
                pipeline.append(cmd)
                cmd = Command()
                after_pipe = True
                continue
            elif char in ";|" or (char == "&" and not self.at("&>")):
                self.pos += 2 if self.at("&&") or self.at("||") or self.at(";;") else 1
            elif char == "(":
                self.parse_group(cmd)
                continue
            elif char in "<>&" and not (self.at("<(") or self.at(">(")):
                self.parse_redirect(cmd)
                continue
            else:
                self.parse_command_word(cmd)
                continue

            # 走到这里说明遇到了命令分隔符。
            after_pipe = False
            if not cmd.is_empty():
                pipeline.append(cmd)
            if pipeline:
                script.append(pipeline)
            pipeline = []
            cmd = Command()

        if not cmd.is_empty():
            pipeline.append(cmd)
        if pipeline:
            script.append(pipeline)
        return script

    @staticmethod
    def as_case_pattern(commands):
        result = Command()
        subs = []
        for cmd in commands:
            for word in cmd.words:
                subs.extend(word.subs)
            result.redirects.extend(cmd.redirects)
            result.groups.extend(cmd.groups)
        result.words = [Word("case", subs)]
        return result

    def parse_group(self, cmd):
        is_array = bool(cmd.words) and self.text[self.pos - 1] == "="
        self.pos += 1
        nested = self.parse_script(closer=")")
        if is_array:
            # arr=(.env x)：元素不是命令，补一个占位命令名，让每个元素都按参数判断。
            for pipeline in nested:
                for item in pipeline:
                    item.words.insert(0, Word("array"))
        cmd.groups.append(nested)
        if not is_array:
            # f() { cat .env; }：括号之后重新开始识别命令。
            cmd.groups.append([[self.take_words(cmd)]])

    @staticmethod
    def take_words(cmd):
        moved = Command()
        moved.words = cmd.words
        cmd.words = []
        return moved

    def parse_redirect(self, cmd):
        operator = REDIRECT.match(self.text, self.pos).group()
        self.pos += len(operator)
        while self.pos < len(self.text) and self.text[self.pos] in " \t":
            self.pos += 1
        start = self.pos
        target = self.parse_word()
        if self.pos == start:
            raise ParseError("重定向缺少目标")
        if operator in ("<<", "<<-"):
            quoted = re.search(r"['\"\\]", self.text[start:self.pos]) is not None
            body = Word()
            cmd.inputs.append(body)
            self.pending.append((target.text, operator == "<<-", quoted, body))
        elif operator == "<<<":
            cmd.inputs.append(target)
        else:
            cmd.redirects.append(target)

    def read_heredocs(self):
        for delimiter, strip_tabs, quoted, body in self.pending:
            start = self.pos
            tabs = r"\t*" if strip_tabs else ""
            line = r"^" + tabs + re.escape(delimiter)
            end = re.compile(line + r"$", re.MULTILINE).search(self.text, start)
            if end is None:
                # bash 在命令替换里也接受「EOF)」写在同一行。
                end = re.compile(line + r"(?=\))", re.MULTILINE).search(self.text, start)
            if end is None:
                raise ParseError("heredoc 没有结束标记")
            body.text = self.text[start:end.start()]
            self.pos = end.end()
            if not quoted:
                # 定界符不带引号时，shell 会执行正文里的 $(...)。
                body.subs = ShellParser(body.text).parse_quoted(end=None).subs
        self.pending = []

    def parse_command_word(self, cmd):
        word = self.parse_word()
        if word.text.isdigit() and self.pos < len(self.text) and self.text[self.pos] in "<>":
            return  # 2> 里的 2 是文件描述符
        at_start = all(w.text in KEYWORDS for w in cmd.words)
        cmd.words.append(word)
        if word.text == "[[" and at_start:
            self.parse_test(cmd)

    def parse_test(self, cmd):
        """[[ ... ]] 里的 && || < > ( ) 是条件运算符，不是命令分隔符。"""
        while True:
            while self.pos < len(self.text) and self.text[self.pos] in " \t\r\n":
                self.pos += 1
            if self.at("]]"):
                self.pos += 2
                return
            if self.pos >= len(self.text):
                raise ParseError("[[ 没有结束")
            cmd.words.append(self.parse_word(in_test=True))

    def parse_word(self, in_test=False):
        word = Word()
        while self.pos < len(self.text):
            char = self.text[self.pos]
            run = PLAIN_RUN.match(self.text, self.pos)
            if run:
                word.text += run.group()
                self.pos = run.end()
            elif char == "\\":
                if not self.at("\\\n"):
                    word.text += self.text[self.pos + 1:self.pos + 2]
                self.pos += 2
            elif char == "'":
                end = self.text.find("'", self.pos + 1)
                if end < 0:
                    raise ParseError("单引号不配对")
                word.text += self.text[self.pos + 1:end]
                self.pos = end + 1
            elif char == '"':
                self.pos += 1
                self.add_part(word, self.parse_quoted(end='"'))
            elif char == "$":
                self.parse_dollar(word, in_quotes=False)
            elif char == "`":
                self.parse_backtick(word)
            elif not in_test and (self.at("<(") or self.at(">(")):
                self.pos += 2
                word.subs.append(self.parse_script(closer=")"))
                word.text += "$()"
            elif in_test and char not in " \t\r\n":
                word.text += char
                self.pos += 1
            else:
                break
        return word

    @staticmethod
    def add_part(word, part):
        word.text += part.text
        word.subs.extend(part.subs)

    def parse_quoted(self, end):
        """解析双引号内容、${...} 内容（end 为 }）或 heredoc 正文（end 为 None）。"""
        word = Word()
        while self.pos < len(self.text):
            char = self.text[self.pos]
            run = QUOTED_RUN.match(self.text, self.pos)
            if run:
                word.text += run.group()
                self.pos = run.end()
            elif char == end:
                self.pos += 1
                return word
            elif char == "\\":
                following = self.text[self.pos + 1:self.pos + 2]
                if following in ("$", "`", '"', "\\"):
                    word.text += following
                elif following != "\n":
                    word.text += char + following
                self.pos += 2
            elif char == "$":
                self.parse_dollar(word, in_quotes=True)
            elif char == "`":
                self.parse_backtick(word)
            else:
                word.text += char
                self.pos += 1
        if end is not None:
            raise ParseError("引号或 ${ 不配对")
        return word

    def parse_dollar(self, word, in_quotes):
        ansi_c = None if in_quotes else ANSI_C_STRING.match(self.text, self.pos)
        if ansi_c:
            word.text += re.sub(r"\\(.)", r"\1", ansi_c.group(1), flags=re.DOTALL)
            self.pos = ansi_c.end()
        elif self.at("$(("):
            self.pos += 3
            self.parse_arithmetic(word)
        elif self.at("$("):
            self.pos += 2
            word.subs.append(self.parse_script(closer=")"))
            word.text += "$()"  # 占位，使 $(pwd)/.env 仍能取到 basename
        elif self.at("${"):
            self.pos += 2
            inner = self.parse_quoted(end="}")
            self.add_part(word, Word("${" + inner.text + "}", inner.subs))
        else:
            word.text += "$"
            self.pos += 1

    def parse_arithmetic(self, word):
        """跳过 $((...))，避免把 1<<2 当成 heredoc；里面的命令替换仍要解析。"""
        depth = 2
        ignored = Word("", word.subs)
        while depth:
            if self.pos >= len(self.text):
                raise ParseError("$(( 不配对")
            char = self.text[self.pos]
            if char == "$":
                self.parse_dollar(ignored, in_quotes=True)
            elif char == "`":
                self.parse_backtick(ignored)
            else:
                depth += {"(": 1, ")": -1}.get(char, 0)
                self.pos += 1
        word.text += "$()"

    def parse_backtick(self, word):
        match = re.compile(r"`((?:[^`\\]|\\.)*)`", re.DOTALL).match(self.text, self.pos)
        if match is None:
            raise ParseError("反引号不配对")
        inner = re.sub(r"\\([`$\\])", r"\1", match.group(1))
        word.subs.append(ShellParser(inner).parse())
        word.text += "$()"
        self.pos = match.end()


# ---------------------------------------------------------------- 命令规则

ASSIGNMENT = re.compile(r"[A-Za-z_]\w*(\[[^\]]*\])?\+?=.*", re.DOTALL)

# 前缀命令 → 需要额外吃掉一个值的选项。
PREFIX_COMMANDS = {
    "sudo": {"-u", "-g", "-h", "-p", "-C", "-D", "-R", "-T", "-U", "-r", "-t"},
    "doas": {"-u", "-C"},
    "env": {"-u", "-C", "-P"},
    "time": {"-f", "-o"},
    "nohup": set(),
    "command": set(),
    "builtin": set(),
    "exec": {"-a"},
    "nice": {"-n"},
    "timeout": {"-s", "-k"},
    "gtimeout": {"-s", "-k"},
    "stdbuf": {"-i", "-o", "-e"},
    "caffeinate": {"-t", "-w"},
    "setsid": set(),
    "noglob": set(),
    "nocorrect": set(),
}

# 只涉及文件名或元数据。case 的词是匹配模式，也放在这里。
METADATA_COMMANDS = {
    "ls", "stat", "test", "[", "[[", "chmod", "echo", "printf",
    "basename", "dirname", "realpath", "case",
}
# 没有输出，放在 $(...) 里也不会把文件名交给外层命令。
NO_OUTPUT_COMMANDS = {"test", "[", "[[", "case"}
GIT_METADATA = {"check-ignore", "ls-files", "status", "commit"}
GIT_VALUE_OPTIONS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}
FIND_ACTIONS = ("-exec", "-ok", "-delete", "-fprint", "-fls")

SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "fish"}
INTERPRETER = re.compile(
    r"(?:sh|bash|zsh|dash|ksh|fish|python|pypy|node|nodejs|deno|bun|tsx|ts-node|ruby|perl|php|lua"
    r"|osascript|[gmn]?awk)[\d.]*"
)
CODE_WRAPPERS = {"eval", "ssh", "xargs", "parallel"}
CONTAINER_COMMANDS = {"docker", "podman", "kubectl", "docker-compose"}
# 参数里可能跟着一条 ssh 命令的命令。不能对所有命令都找 ssh：grep ssh -i 私钥 会显示内容。
KEY_USE_WRAPPERS = {"sshpass", "xargs", "parallel", "eval"} | CONTAINER_COMMANDS
# 会把标准输入当成文件名或命令来用的下游命令。
STDIN_CONSUMERS = SHELLS | {"xargs", "parallel", "ssh"}


class PatternTool:
    """第一个位置参数是模式串（或过滤表达式）而不是文件的命令。"""

    def __init__(self, pattern="", script="f", values="", long_values=()):
        self.pattern = pattern          # 值是模式串的短选项
        self.script = script            # 值是模式文件的短选项
        self.values = values            # 其它带值的短选项
        self.long_values = long_values  # 带值的长选项


GREP = PatternTool("e", "f", "ABCmdD", {
    "--include", "--exclude-dir", "--exclude-from", "--max-count", "--context",
    "--after-context", "--before-context",
})
RIPGREP = PatternTool("e", "f", "ABCmdgtTjMrE", {
    "--glob", "--iglob", "--type", "--type-not", "--max-count", "--max-depth", "--context",
    "--after-context", "--before-context", "--replace", "--threads", "--ignore-file", "--sort",
})
JQ = PatternTool("", "f", "L", {"--indent"})
PATTERN_TOOLS = {
    "grep": GREP, "egrep": GREP, "fgrep": GREP, "zgrep": GREP, "ggrep": GREP,
    "rg": RIPGREP, "jq": JQ, "yq": JQ,
}


def pattern_tool_files(tool, args):
    """返回需要按文件判断的参数，去掉模式串。"""
    to_check = []
    positionals = []
    has_pattern = False
    index = 0
    while index < len(args):
        text = args[index]
        index += 1
        if text == "--":
            positionals.extend(args[index:])
            break
        if text.startswith("--"):
            key, equals, _ = text.partition("=")
            if key == "--regexp":
                has_pattern = True
                index += 0 if equals else 1
                continue
            to_check.append(text)
            if key in ("--file", "--from-file", "--files"):
                has_pattern = True  # rg --files 没有模式串，位置参数全是路径
            if key in ("--arg", "--argjson", "--slurpfile", "--rawfile"):
                to_check.extend(args[index:index + 2])
                index += 2
            elif not equals and (key in tool.long_values or key in ("--file", "--from-file")):
                to_check.extend(args[index:index + 1])
                index += 1
        elif text.startswith("-") and len(text) > 1:
            for offset, letter in enumerate(text[1:], start=2):
                if letter not in tool.pattern + tool.script + tool.values:
                    continue
                value = text[offset:]
                if not value:
                    value = args[index] if index < len(args) else ""
                    index += 1
                if letter in tool.pattern + tool.script:
                    has_pattern = True
                if letter not in tool.pattern:
                    to_check.append(value)
                break
        else:
            positionals.append(text)
    return to_check + (positionals if has_pattern else positionals[1:])


def resolve_command(words):
    """剥掉关键字、变量赋值和 sudo/env 等前缀，返回 (前缀部分, 命令名, 参数)。"""
    texts = [word.text for word in words]
    lead = []
    index = 0
    while index < len(texts) and texts[index] in KEYWORDS:
        index += 1
    while index < len(texts):
        text = texts[index]
        name = text.rsplit("/", 1)[-1]
        if ASSIGNMENT.fullmatch(text):
            lead.append(text)
            index += 1
            continue
        if name not in PREFIX_COMMANDS:
            return lead, text, texts[index + 1:]
        index += 1
        while index < len(texts) and texts[index].startswith("-"):
            option = texts[index]
            lead.append(option)
            index += 1
            if option in PREFIX_COMMANDS[name] and index < len(texts):
                lead.append(texts[index])
                index += 1
        if name in ("timeout", "gtimeout"):
            index += 1  # 时长
    return lead, "", []


def git_subcommand(args):
    index = 0
    while index < len(args) and args[index].startswith("-"):
        index += 2 if args[index] in GIT_VALUE_OPTIONS else 1
    if index >= len(args):
        return "", []
    return args[index], args[index + 1:]


def is_metadata_command(name, args):
    if name in METADATA_COMMANDS:
        return True
    if name == "find":
        return not any(arg.startswith(FIND_ACTIONS) for arg in args)
    if name == "git":
        subcommand, rest = git_subcommand(args)
        return subcommand in GIT_METADATA or (subcommand == "rm" and "--cached" in rest)
    return False


def runs_code(name, args):
    """参数或标准输入里可能有代码的命令。"""
    if INTERPRETER.fullmatch(name) or name in CODE_WRAPPERS:
        return True
    if name in CONTAINER_COMMANDS and "exec" in args:
        return True
    # uv run python -c '...'、docker run img sh -c '...'：解释器出现在参数里且后面跟着选项。
    for current, following in zip(args, args[1:]):
        if following.startswith("-") and INTERPRETER.fullmatch(current.rsplit("/", 1)[-1]):
            return True
    return False


class CommandChecker:
    def __init__(self, cwd):
        self.cwd = cwd

    def check_text(self, text):
        try:
            script = ShellParser(text).parse()
        except (ParseError, RecursionError):
            scan_code(text, self.cwd)
            return
        self.check_script(script, output_used=False)

    def check_script(self, script, output_used):
        """output_used：脚本的输出会成为别的命令的参数，此时元数据命令也要查。"""
        saved_cwd = self.cwd
        for pipeline in script:
            names = []
            for cmd in pipeline:
                _, command, args = resolve_command(cmd.words)
                names.append((command.rsplit("/", 1)[-1], args))
            for index, cmd in enumerate(pipeline):
                later = names[index + 1:]
                feeds_names = any(name in STDIN_CONSUMERS for name, _ in later)
                # awk 的标准输入是数据，不是代码。
                feeds_code = any(
                    runs_code(name, args) and not name.endswith("awk") for name, args in later
                )
                self.check_command(cmd, output_used, feeds_names, feeds_code)
        self.cwd = saved_cwd

    def check_args(self, args, dot_glob=False):
        skip_next = False
        for arg in args:
            if skip_next:
                skip_next = False
            elif arg == "--exclude":
                skip_next = True  # 排除 .env 是保护动作
            elif not arg.startswith("--exclude="):
                check_argument(arg, self.cwd, dot_glob)

    def check_command(self, cmd, output_used, feeds_names, feeds_code):
        lead, command, args = resolve_command(cmd.words)
        name = command.rsplit("/", 1)[-1]
        is_metadata = is_metadata_command(name, args)
        is_code = runs_code(name, args)

        for target in cmd.redirects:
            check_argument(target.text, self.cwd)
            for sub in target.subs:
                self.check_script(sub, output_used=True)
        for word in cmd.words:
            for sub in word.subs:
                self.check_script(sub, output_used or not is_metadata)
        for group in cmd.groups:
            self.check_script(group, output_used or feeds_names)
        for body in cmd.inputs:
            for sub in body.subs:
                self.check_script(sub, output_used=is_code)
            if is_code or feeds_code:
                scan_code(body.text, self.cwd)

        self.check_args(lead)
        if "-S" in lead or "--split-string" in lead:
            scan_code(" ".join(lead + [command] + args), self.cwd)  # env -S 'cat .env'
        if "/" in command:
            check_argument(command, self.cwd)  # 不带 / 的命令名走 PATH，不会读当前目录文件

        if is_metadata:
            self.check_metadata_command(name, args, output_used, feeds_names)
            return
        if name in ("cd", "pushd") and len(args) == 1:
            # 记住目录，后面的相对路径才能正确检查符号链接。
            folder = PARAM_DEFAULT.sub(r"\1", args[0])
            self.cwd = os.path.join(self.cwd, os.path.expanduser(os.path.expandvars(folder)))

        args, used_keys = split_key_uses(name, args)
        for value in used_keys:
            check_argument(value, self.cwd, key_use=True)
            if is_code:
                scan_code(value, self.cwd, key_use=True)

        if is_code:
            for arg in args:
                scan_code(arg, self.cwd)

        tool = PATTERN_TOOLS.get(name)
        if name == "git" and git_subcommand(args)[0] == "grep":
            tool = GREP
            args = git_subcommand(args)[1]
        if name == "yq" and args and args[0] in ("e", "eval", "ea", "eval-all"):
            args = args[1:]
        if tool:
            args = pattern_tool_files(tool, args)
        self.check_args(args, dot_glob=name == "find" or tool in (GREP, RIPGREP))

    def check_metadata_command(self, name, args, output_used, feeds_names):
        if name == "git" and git_subcommand(args)[0] == "commit":
            # git commit -F .env 会把文件内容写进提交说明。
            for option, value in zip(args, args[1:]):
                if option in ("-F", "--file", "-t", "--template"):
                    check_argument(value, self.cwd)
            self.check_args([arg for arg in args if arg.startswith(("--file=", "--template="))])
        if name in NO_OUTPUT_COMMANDS:
            return
        if feeds_names:
            for arg in args:
                scan_code(arg, self.cwd)
        if feeds_names or output_used:
            self.check_args(args, dot_glob=name == "find")


# ---------------------------------------------------------------- 工具与 prompt

PATH_KEY = re.compile(r"path|file|uri", re.IGNORECASE)
BODY_KEY = re.compile(r"(?:content|contents|text|body)$", re.IGNORECASE)


def check_grep_tool(tool_input, cwd):
    path = tool_input.get("path")
    if isinstance(path, str):
        check_path(path, cwd)
        cwd = os.path.join(cwd, os.path.expanduser(path))  # glob 相对于搜索目录
    glob = tool_input.get("glob")
    if isinstance(glob, str):
        for variant in expand_braces(glob):
            for pattern in re.split(r"[\s,]+", variant):
                if not pattern.startswith("!"):
                    check_path(pattern, cwd, dot_glob=True, shown=glob)


def check_uri_or_path(value, cwd):
    path = value
    if path.lower().startswith("file://"):
        path = re.split(r"[?#]", path[len("file://"):])[0]
        path = re.sub(r"%([0-9A-Fa-f]{2})", lambda m: chr(int(m.group(1), 16)), path)
    check_path(path, cwd, shown=value)


def check_mcp_input(value, key, cwd):
    if isinstance(value, dict):
        for child_key, child in value.items():
            check_mcp_input(child, child_key, cwd)
    elif isinstance(value, list):
        for child in value:
            check_mcp_input(child, key, cwd)  # paths: [...] 沿用外层键名
    elif isinstance(value, str):
        if key.lower() == "command":
            CommandChecker(cwd).check_text(value)
        elif PATH_KEY.search(key) and not BODY_KEY.search(key):
            check_uri_or_path(value, cwd)


def check_claude_tool(tool_name, tool_input, cwd):
    if tool_name in ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit"):
        for key in ("file_path", "notebook_path"):
            path = tool_input.get(key)
            if isinstance(path, str):
                check_path(path, cwd)
    elif tool_name == "Grep":
        check_grep_tool(tool_input, cwd)
    elif tool_name in ("Bash", "Monitor"):
        command = tool_input.get("command")
        if isinstance(command, str):
            CommandChecker(cwd).check_text(command)
    elif tool_name.startswith("mcp__"):
        check_mcp_input(tool_input, "", cwd)


# 补丁正文的每一行都以 +、- 或空格开头，所以只有行首的 *** 才是文件头。
PATCH_FILE = re.compile(r"^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+)$", re.MULTILINE)


def check_patch(patch, cwd):
    for match in PATCH_FILE.finditer(patch):
        check_path(match.group(1).strip(), cwd)


def check_codex_tool(tool_name, tool_input, cwd):
    command = tool_input.get("command")
    if tool_name == "Bash" and isinstance(command, str):
        CommandChecker(cwd).check_text(command)
        if re.search(r"\bapply_?patch\b", command):
            check_patch(command, cwd)  # 模型有时在终端里用 heredoc 调用 apply_patch
    elif tool_name == "apply_patch" and isinstance(command, str):
        check_patch(command, cwd)  # 整个补丁放在 command 字段里，不是 shell 命令
    else:
        check_mcp_input(tool_input, "", cwd)


def check_claude_like_tool(tool_name, tool_input, cwd):
    """工具名沿用 Claude 的 Agent。不认识的工具按参数名找路径。

    CodeBuddy 调 MCP 时工具名是 DeferExecuteTool，真正的参数在 params 里，逐层查找能覆盖。
    """
    if tool_name in ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit", "Grep", "Bash"):
        check_claude_tool(tool_name, tool_input, cwd)
    else:
        check_mcp_input(tool_input, "", cwd)


def check_shell_in(command, directory, cwd):
    """directory 是工具参数里另外指定的工作目录，可能缺省或为空。"""
    if isinstance(command, str):
        if isinstance(directory, str):
            cwd = os.path.join(cwd, directory)
        CommandChecker(cwd).check_text(command)


def check_cursor_tool(tool_name, tool_input, cwd):
    if tool_name == "Shell":
        # Cursor 源码里的字段是 cwd，文档示例写的是 working_directory。
        directory = tool_input.get("cwd") or tool_input.get("working_directory")
        check_shell_in(tool_input.get("command"), directory, cwd)
    elif tool_name == "Grep":
        check_grep_tool({"path": tool_input.get("file_path"), "glob": tool_input.get("glob")}, cwd)
    else:
        check_mcp_input(tool_input, "", cwd)


def check_opencode_tool(tool_name, tool_input, cwd):
    if tool_name == "shell":
        check_shell_in(tool_input.get("command"), tool_input.get("workdir"), cwd)
    elif tool_name == "patch":
        patch = tool_input.get("patchText")
        if isinstance(patch, str):
            check_patch(patch, cwd)
    elif tool_name == "grep":
        check_grep_tool({"path": tool_input.get("path"), "glob": tool_input.get("include")}, cwd)
    else:
        check_mcp_input(tool_input, "", cwd)


def check_antigravity_tool(tool_name, args, cwd):
    if tool_name in ("read_file", "write_file", "edit_file"):
        path = args.get("Path")
        if isinstance(path, str):
            check_uri_or_path(path, cwd)
    elif tool_name == "run_command":
        command = args.get("CommandLine")
        if isinstance(command, str):
            CommandChecker(cwd).check_text(command)
    elif tool_name == "manage_task":
        text = args.get("Input")  # 发给后台任务的输入，任务可能是一个 shell
        if isinstance(text, str):
            CommandChecker(cwd).check_text(text)
    elif tool_name == "call_mcp_tool":
        arguments = args.get("Arguments")
        if isinstance(arguments, str):
            arguments = json.loads(arguments)  # 实际会话记录里，对象和 JSON 字符串两种形式都有
        check_mcp_input(arguments, "", cwd)
    else:
        check_mcp_input(args, "", cwd)


MENTION = re.compile(r'(?<!\S)@(?:"([^"\n]+)"|((?:\\\s|\S)+))')
CJK_PUNCTUATION = re.compile(r"[，。；：！？、（）【】《》「」『』“”‘’…]")
LINE_SUFFIX = re.compile(r"#L?\d+(?:-L?\d+)?$")


def check_prompt(prompt, cwd):
    for match in MENTION.finditer(prompt):
        path = match.group(1)
        if path is None:
            # 中文标点后常直接跟正文，没有空格，所以在第一个中文标点处截断。
            path = CJK_PUNCTUATION.split(match.group(2))[0]
            path = re.sub(r"\\(\s)", r"\1", path).rstrip(".,;:!?)]}>'\"`")
        check_path(LINE_SUFFIX.sub("", path), cwd)


# ---------------------------------------------------------------- 入口


ADVICE = {
    ENV: "看同名的 .example 文件了解格式；需要改值时，请用户自己在编辑器里改。",
    KEY: "只使用、不显示私钥的写法可以用，如 ssh -i、curl --key；要看或改内容时，请用户自己操作。",
    LOGIN: "查登录状态用那个工具自己的命令，如 codex login status；要看或改内容时，请用户自己操作。",
}


def build_message(hit):
    shown = " ".join(hit.shown.split())
    if len(shown) > 200:
        shown = shown[:200] + "…"
    return (
        f"已拦截：{shown} 是受保护文件（{hit.why}），可能含密码或密钥，大模型不能读写。"
        f"替代做法：{ADVICE[hit.kind]}"
    )


def get_cwd(data):
    cwd = data.get("cwd")
    if not isinstance(cwd, str) or not cwd:
        return os.getcwd()
    return cwd


def decide(data, check_tool):
    """Claude 和 Codex 的事件。返回要输出的 JSON 对象；放行时返回 None。

    Codex 不接受多余的输出字段，也不接受单独的 allow，所以放行时不能输出决策。
    """
    event = data.get("hook_event_name")
    cwd = get_cwd(data)

    if event == "PreToolUse":
        tool_name = data.get("tool_name")
        tool_input = data.get("tool_input")
        if not isinstance(tool_name, str) or not isinstance(tool_input, dict):
            raise ValueError("缺少 tool_name 或 tool_input")
        try:
            check_tool(tool_name, tool_input, cwd)
        except Hit as hit:
            return {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": build_message(hit),
                }
            }
    elif event == "UserPromptSubmit":
        prompt = data.get("prompt")
        if not isinstance(prompt, str):
            raise ValueError("缺少 prompt")
        try:
            check_prompt(prompt, cwd)
        except Hit as hit:
            return {"decision": "block", "reason": build_message(hit)}
    elif not isinstance(event, str):
        raise ValueError("缺少 hook_event_name")
    return None


def decide_antigravity(data):
    """返回要输出的 JSON 对象；放行时返回 None。"""
    if data.get("hookEventName") != "PreToolUse":
        raise ValueError("只支持 PreToolUse")
    call = data.get("toolCall")
    if not isinstance(call, dict):
        raise ValueError("缺少 toolCall")
    tool_name = call.get("name")
    args = call.get("args")
    if not isinstance(tool_name, str) or not isinstance(args, dict):
        raise ValueError("缺少 toolCall.name 或 toolCall.args")
    try:
        check_antigravity_tool(tool_name, args, get_cwd(data))
    except Hit as hit:
        return {"decision": "deny", "reason": build_message(hit)}
    return None


def decide_codebuddy(data):
    result = decide(data, check_claude_like_tool)
    if result and "decision" in result:
        # CodeBuddy 的文档已弃用 decision: block，拦提示词要用 continue。
        return {"continue": False, "reason": result["reason"]}
    return result


def decide_cursor(data):
    """返回要输出的 JSON 对象；放行时返回 None。

    放行时不能输出 permission: allow。它会和其他钩子的结果合并，等于守卫替用户表态，
    空输出才是没有意见。输出不合字段要求时 Cursor 会拦下操作，所以也不能输出别的内容。
    """
    event = data.get("hook_event_name")
    cwd = data.get("cwd")
    if not isinstance(cwd, str) or not cwd:
        roots = data.get("workspace_roots")
        cwd = roots[0] if isinstance(roots, list) and roots and isinstance(roots[0], str) else os.getcwd()

    if event == "preToolUse":
        tool_name = data.get("tool_name")
        tool_input = data.get("tool_input")
        if not isinstance(tool_name, str) or not isinstance(tool_input, dict):
            raise ValueError("缺少 tool_name 或 tool_input")
        try:
            check_cursor_tool(tool_name, tool_input, cwd)
        except Hit as hit:
            message = build_message(hit)
            return {"permission": "deny", "user_message": message, "agent_message": message}
    elif event == "beforeSubmitPrompt":
        prompt = data.get("prompt")
        attachments = data.get("attachments") or []
        if not isinstance(prompt, str) or not isinstance(attachments, list):
            raise ValueError("缺少 prompt，或 attachments 不是列表")
        try:
            check_mcp_input(attachments, "", cwd)
            check_prompt(prompt, cwd)
        except Hit as hit:
            return {"continue": False, "user_message": build_message(hit)}
    elif not isinstance(event, str):
        raise ValueError("缺少 hook_event_name")
    return None


# opencode run -f 不给出附件列表，而是把内容这样拼进提示词。格式取自 2.3.0 的实际输入，文档没有写。
OPENCODE_FILE = re.compile(r'<file name="([^"\n]+)">\n.*?\n</file>', re.DOTALL)


def decide_opencode(data):
    """返回要输出的 JSON 对象；放行时返回 None。输入由 opencode-plugin.js 组成，两边的字段要一起改。"""
    event = data.get("event")
    cwd = get_cwd(data)
    try:
        if event == "tool":
            tool_name = data.get("tool")
            tool_input = data.get("input")
            if not isinstance(tool_name, str) or not isinstance(tool_input, dict):
                raise ValueError("缺少 tool 或 input")
            check_opencode_tool(tool_name, tool_input, cwd)
        elif event == "prompt":
            text = data.get("text")
            files = data.get("files")
            if not isinstance(text, str) or not isinstance(files, list):
                raise ValueError("缺少 text 或 files")
            for uri in files:
                # data: 是已经读进来的内容，里面没有路径。
                if isinstance(uri, str) and not uri.startswith("data:"):
                    check_uri_or_path(uri, cwd)
            for match in OPENCODE_FILE.finditer(text):
                check_path(match.group(1), cwd)
            # 附件正文里提到 @.env 不算引用，去掉后再查。
            check_prompt(OPENCODE_FILE.sub("", text), cwd)
        else:
            raise ValueError("不认识的 event")
    except Hit as hit:
        return {"decision": "deny", "reason": build_message(hit)}
    return None


# 宿主参数 → (处理函数, 放行时要输出的对象)。处理函数收事件 JSON，返回要输出的对象，放行时返回 None。
# 第二项为 None 表示放行时什么都不输出。要求 stdout 总是合法 JSON 的宿主，ldt-secret-guard.sh 里也要加上。
HOSTS = {
    "claude": (lambda data: decide(data, check_claude_tool), None),
    "codex": (lambda data: decide(data, check_codex_tool), None),
    "antigravity": (decide_antigravity, {}),
    "codebuddy": (decide_codebuddy, None),
    "opencode": (decide_opencode, None),
    "cursor": (decide_cursor, None),
    "qoder-cn": (lambda data: decide(data, check_claude_like_tool), None),
}


def main():
    host = sys.argv[1] if len(sys.argv) > 1 else "claude"
    handler, allowed = HOSTS.get(host, (None, None))
    result = None
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace"))
        if handler is None:
            raise ValueError("不认识的宿主参数")
        if not isinstance(data, dict):
            raise ValueError("输入不是 JSON 对象")
        result = handler(data)
    except Exception as error:
        # 只写异常类型：异常内容可能带有命令原文。
        print(f"ldt-secret-guard: 内部错误或输入非法（{type(error).__name__}），本次放行", file=sys.stderr)
    if result is None:
        result = allowed
    try:
        if result is not None:
            # 默认转义成 ASCII，避免终端编码不是 UTF-8 时写出失败。
            print(json.dumps(result))
    except OSError as error:
        print(f"ldt-secret-guard: 写出结果失败（{type(error).__name__}），本次放行", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
