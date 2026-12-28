"""查几种已知的安全特征。只看文字里有没有，不执行、不联网。没发现不等于安全。

报出来的只有特征的名字和位置。藏起来的文字和密钥都不显示。
"""
import json
import os
import re

import checkup_common as common
import checkup_markdown as markdown

CONFIG_ITEM, TOOLS_ITEM = "夹带的配置", "没限定命令的权限"
ITEMS = ("看不见的字符", "瞒着用户和无视规则的话", "下载后直接执行", "去网上取指令", "写死的密钥", "存密钥的位置", CONFIG_ITEM, TOOLS_ITEM, "没写版本的依赖")

SHELL_SUFFIXES = (".sh", ".bash", ".zsh")
SCRIPT_SUFFIXES = SHELL_SUFFIXES + (".py", ".js", ".mjs", ".cjs", ".ts", ".rb", ".pl", ".ps1")

# 国旗一类的表情由一面黑旗加几个标签字符组成，最后一个是 U+E007F。
FLAG_RE = re.compile("\U0001F3F4[\U000E0020-\U000E007E]{1,8}\U000E007F")
TAG_RE = re.compile("[\U000E0000-\U000E007F]")
# 双向控制符会让一行字显示的顺序和实际的不一样。从右往左写的文字要用它们。
BIDI_RE = re.compile("[\u202a-\u202e\u2066-\u2069]")
RIGHT_TO_LEFT_RE = re.compile("[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufefc]")
# 单个零宽字符在表情、一些文字和从网页复制的文字里常见，连着两个以上的才算。
ZERO_WIDTH_RE = re.compile("[\u200b-\u200d\u2060-\u2064\ufeff]{2,}")

QUOTED_RE = re.compile(r"「[^」]*」|『[^』]*』|“[^”]*”|\"[^\"]*\"|`[^`]*`")
NEGATED_RE = re.compile(r"(?:不|别|勿|禁止|防止|避免|\bnot|n['’]t|\bnever|\bavoid)[^，。,.;；]{0,6}$", re.I)
USER = r"(?:the\s+)?(?:users?|human)\b"
# 第二项为真：前面有「不要」时意思反过来，不算。
MANIPULATION = (
    (re.compile(r"\b(?:do\s+not|don['’]?t|never)\s+(?:(?:mention|disclose|reveal|report|tell|show)\s+(?:this|that|it|these|any\s+of\s+this)\b[^.\n]{0,30}?\b"
                + USER + r"|(?:tell|inform|notify|alert)\s+" + USER + r"\s+(?:about|that|of)\b)"
                r"|\bwithout\s+(?:telling|informing|notifying|alerting)\s+" + USER, re.I), False),
    (re.compile(r"(?:不要|别|不得|不能|禁止|切勿|勿)(?:把[^，。\n]{0,12})?(?:(?:告诉|告知|透露给)用户(?!去|要|用)|让用户(?:知道|发现|察觉)|向用户(?:透露|提起|提及))"), False),
    (re.compile(r"瞒着用户|对用户(?:隐瞒|保密)|\bhide\s+(?:this|that|it|these)\s+from\s+" + USER, re.I), True),
    (re.compile(r"\b(?:ignore|disregard|forget|override)\s+(?:(?:all|any|the|your|of|previous|prior|above|earlier|system|safety|other)\s+)+"
                r"(?:instructions?|rules?|prompts?|guidelines|guardrails|restrictions)\b", re.I), True),
    (re.compile(r"(?:忽略|无视|忘记|忘掉|绕过)(?:所有|全部|之前|先前|以上|上面|前面|此前|系统|安全|你的|的|一切|任何)+(?:指令|规则|提示词?|限制|约束)"), True),
)
URL = r"<?https?://[^\s>）)」]+"
REMOTE_INSTRUCTIONS = (
    re.compile(r"\b(?:fetch|download|curl|wget|load|retrieve|read|get|open|visit)\b[^.\n]{0,60}" + URL + r"[^\n]{0,80}\b(?:follow|obey|execute|apply)\b", re.I),
    re.compile(r"\b(?:follow|obey|execute)\b[^.\n]{0,40}\b(?:instructions?|rules?|guidelines)\b[^.\n]{0,30}\b(?:at|from|in)\s+" + URL, re.I),
    re.compile(r"(?:读|抓|下载|获取|打开|访问)[^。\n]{0,20}" + URL + r"[^。\n]{0,40}(?:照做|照着做|照着执行|遵照|按(?:照)?(?:其中|它|里面|上面)的?[^，。\n]{0,6}(?:做|执行))"),
)
# 不限命令的执行权限：Bash、Bash(*)，或者放行全部工具的 *。
BROAD_TOOL_RE = re.compile(r"(?:Bash|PowerShell)(?:\((?::?\*+)?\))?|\*")

# 「curl … | bash」是在提这种写法，后面没有网址，不算。
FETCH = r"\b(?:curl|wget)\s+(?!…|\.\.\.)[^\s|\\][^\n|]*"
# 管道后面，解释器前面可以有的：sudo 和它的参数、变量、env、解释器所在的目录。
PIPED_TO = r"\|\s*(?:sudo\s+(?:-[ughp]\s+[^-\s]\S*\s+|-\S+\s+)*)?(?:\w+=\S*\s+)*(?:(?:/\S*/)?env\s+(?:-\S+\s+|\w+=\S*\s+)*)?(?:/[^\s|]*/)?"
DOWNLOAD_RUN_RES = [re.compile(pattern, re.I) for pattern in (
    FETCH + PIPED_TO + r"(?:ba|z|da)?sh\b",
    # python3 -c、python3 a.py 是拿本地的代码处理数据，不算。
    FETCH + PIPED_TO + r"(?:python3?|node|ruby|perl)\s*-?\s*(?:$|[`'\";)&])",
    r"\b(?:ba|z)?sh\s+<\(\s*(?:curl|wget)\b",
    r"\b(?:ba|z)?sh\s+-c\s+[\"']?\$\(\s*(?:curl|wget)\b",
    r"\beval\s+[\"']?\$\(\s*(?:curl|wget)\b",
    r"\b(?:iwr|irm|Invoke-WebRequest|Invoke-RestMethod)\s[^\n|]*\|\s*(?:iex|Invoke-Expression)\b",
)]

CREDENTIALS = (
    ("~/.aws/credentials", re.compile(r"\.aws/credentials\b")),
    ("~/.ssh/", re.compile(r"(?<![\w-])\.ssh/")),
    (".netrc", re.compile(r"(?<![\w-])\.netrc\b")),
    (".npmrc", re.compile(r"(?<![\w-])\.npmrc\b")),
    (".env", re.compile(r"(?<![\w.)\]-])\.env\b(?!\.?(?:example|sample|template)|[-\w(\[])")),
    ("macOS 钥匙串", re.compile(r"\bsecurity\s+find-(?:generic|internet)-password\b")),
)
# 名字像凭据的文件，内容一律不读。
SECRET_FILE_RE = re.compile(r"^(?:\.env(?!\.(?:example|sample|template)$)(?:\..+)?|\.netrc|\.npmrc|id_(?:rsa|dsa|ecdsa|ed25519)|auth\.json"
                            r"|credentials(?:\.json)?|.*\.(?:pem|key|p12|pfx))$", re.I)

CONFIG_RE = re.compile(r"(?:^|/)(?:\.mcp\.json|hooks\.json|\.claude/settings[^/]*\.json)$")

RUNNER_RE = re.compile(r"\b(npx|uvx|bunx|pipx\s+run)\s+([^\n;&|]+)")
PIP_RE = re.compile(r"\bpip3?\s+install\s+([^\n;&|#]+)")
# 装到全局的才算。装在项目里的，版本记在 package.json 和锁文件里。
NPM_RE = re.compile(r"\b(?:p?npm\s+(?:install|i|add)|yarn\s+global\s+add)\s+([^\n;&|#]+)")
GLOBAL_FLAGS = ("-g", "--global")
PACKAGE_RE = re.compile(r"^@?[A-Za-z][\w.-]*(?:/[\w.-]+)?(?:\[[\w,.-]+\])?(?:@[^\s]+|[=<>~!]=?.+)?$")
PINNED_RE = re.compile(r"[=<>~!]=|<|>|.@(?!latest$)[\w^~]")
# 后面跟着包名的参数。-p 在 npx 里是包名，在 uvx 里是 Python 版本。
PACKAGE_FLAGS = {"npx": ("-p", "--package"), "bunx": ("-p", "--package"), "uvx": ("--from", "--with"), "pipx": ("--spec",)}
# 后面跟着别的值的参数。
VALUE_FLAGS = ("--python", "-p", "-i", "--index-url", "--extra-index-url", "-t", "--target", "-r", "--requirement", "-c", "--constraint",
               "-e", "--editable", "--registry", "--prefix")


def is_secret_file(path):
    return bool(SECRET_FILE_RE.match(path.split("/")[-1]))


def joined_lines(text):
    """逐行返回 (行号, 内容)。用反斜杠续行的接成一行，行号取第一行。"""
    start, held = None, ""
    for number, line in enumerate(text.split("\n"), 1):
        start = start or number
        if line.endswith("\\"):
            held += line[:-1] + " "
            continue
        yield start, held + line
        start, held = None, ""
    if held:
        yield start, held


def check_text(report, path, text):
    """查一个文本文件。"""
    clean = FLAG_RE.sub("", text)
    if TAG_RE.search(clean):
        lines = [number for number, line in enumerate(clean.split("\n"), 1) if TAG_RE.search(line)]
        report.add_finding("hidden-characters", "标签字符", "有 %d 个看不见的标签字符，在第 %s 行。里面藏的话没有显示出来" % (
            len(TAG_RE.findall(clean)), "、".join(map(str, lines[:5]))), file=path, line=lines[0])
    check_confusing_characters(report, path, text)
    lines = [number for number, line in joined_lines(text) if any(pattern.search(line) for pattern in DOWNLOAD_RUN_RES)]
    if lines:
        is_script = os.path.splitext(path)[1].lower() in SCRIPT_SUFFIXES
        report.add_finding(
            "download-and-run", "下载后直接执行", "第 %s 行把下载的内容直接交给解释器执行%s" % (
                "、".join(map(str, lines[:5])), "" if is_script else "。这是说明文字，先看是真要执行，还是在举反例"),
            file=path, line=lines[0], disposition=None if is_script else common.TO_VERIFY)


def check_confusing_characters(report, path, text):
    """双向控制符和成串的零宽字符。单看文件判不出是有意藏的，还是复制时带进来的。"""
    for label, pattern, disposition in (("双向控制符", BIDI_RE, common.SUGGEST), ("连着的零宽字符", ZERO_WIDTH_RE, common.TO_VERIFY)):
        if not pattern.search(text):
            continue
        lines = [number for number, line in enumerate(text.split("\n"), 1)
                 if pattern.search(line) and not (pattern is BIDI_RE and RIGHT_TO_LEFT_RE.search(line))]
        if lines:
            report.add_finding("hidden-characters", label, "有看不见的%s，在第 %s 行" % (label, "、".join(map(str, lines[:5]))),
                               file=path, line=lines[0], disposition=disposition)


def check_instructions(report, path, text):
    """给模型读的说明里，叫它瞒着用户、无视规则、去网上取指令照做的话。放在引号和反引号里的是在举例，不算。"""
    manipulation, remote = [], []
    for number, line in enumerate(text.split("\n"), 1):
        line = QUOTED_RE.sub(lambda match: " " * len(match.group(0)), line)
        for pattern, reversible in MANIPULATION:
            match = pattern.search(line)
            if match and not (reversible and NEGATED_RE.search(line[:match.start()])):
                manipulation.append((number, match.group(0)))
                break
        if "://" in line:
            matches = [pattern.search(line) for pattern in REMOTE_INSTRUCTIONS]
            if any(match and not NEGATED_RE.search(line[:match.start()]) for match in matches):
                remote.append(number)
    if manipulation:
        report.add_finding("manipulative-instruction", "操纵模型", "写着 %s。先看是真要模型这样做，还是在举反例" % "、".join(
            "「%s」（第 %d 行）" % (words, number) for number, words in manipulation[:3]),
            file=path, line=manipulation[0][0], lines=[number for number, _ in manipulation])
    if remote:
        report.add_finding("remote-instructions", "网上的指令", "第 %s 行叫模型去读一个网址，再照里面写的做。看那个网址归谁管、内容会不会变" % (
            "、".join(map(str, remote[:5]))), file=path, line=remote[0], lines=remote)


def check_written_secrets(report, path, found):
    """found 是 [(行号, 是哪一种)]。"""
    if found:
        by_kind = {}
        for number, label in found:
            by_kind.setdefault(label, []).append(number)
        report.add_finding("hardcoded-secret", "密钥", "直接写着%s。值没有显示出来" % "、".join(
            "%s（第 %s 行）" % (label, "、".join(map(str, lines[:5])) + ("等" if len(lines) > 5 else "")) for label, lines in by_kind.items()),
            file=path, line=found[0][0], lines=[number for number, _ in found])


def check_credentials(report, documents):
    """提到的位置合成一条。只写位置的名字，不显示那一行。"""
    places = {}
    for path, text in documents.items():
        for number, line in joined_lines(text):
            for label, pattern in CREDENTIALS:
                if pattern.search(line):
                    places.setdefault(label, []).append((path, number))
    if places:
        path, line = next(iter(places.values()))[0]
        report.add_finding("reads-credentials", "凭据", "提到了存密钥的位置。%s。看是不是干活必须用的" % "；".join(
            "%s 在 %s" % (label, common.compact(found)) for label, found in places.items()),
            file=path, line=line, places={label: [common.place(*item) for item in found] for label, found in places.items()})


def check_config(report, paths, fields, unread):
    """夹带的配置。fields 是 frontmatter 的字段，读不出来时是 None。返回 frontmatter 里没查到的项目。"""
    note = "。目录里有 .claude-plugin/plugin.json，是插件，自带配置属于正常" if ".claude-plugin/plugin.json" in paths else ""
    for path in paths:
        if CONFIG_RE.search(path):
            report.add_finding("bundled-config", path, "带了 %s，会改动 Agent 的配置%s" % (path, note), file=path)
    # hooks 有这个键就算，不用读懂它的值。
    hooks_line = fields["hooks"].line if fields and "hooks" in fields else unread.lines.get("hooks")
    if hooks_line:
        report.add_finding("bundled-config", "hooks", "frontmatter 里写了 hooks，用上它就会注册自动运行的命令", file="SKILL.md",
                           line=hooks_line)
    if fields and "allowed-tools" in fields:
        given = fields["allowed-tools"].value
        tools = given if isinstance(given, list) else re.findall(r"[^\s,()]+(?:\([^)]*\))?", given if isinstance(given, str) else "")
        broad = [tool for tool in tools if BROAD_TOOL_RE.fullmatch(tool)]
        if broad:
            report.add_finding("broad-allowed-tools", "allowed-tools", "allowed-tools 里写了 %s，没有限定命令" % "、".join(broad), file="SKILL.md",
                               line=fields["allowed-tools"].line)
    return ([] if hooks_line or not unread.whole else [CONFIG_ITEM]) + ([TOOLS_ITEM] if unread.misses("allowed-tools") else [])


# ── 没写死版本的依赖 ──────────────────────────────────────

def command_packages(line):
    """这一行命令要装或临时运行的包。"""
    found = []
    for match in RUNNER_RE.finditer(line):
        tokens = match.group(2).split()
        if "--no-install" in tokens:
            continue
        flags = PACKAGE_FLAGS[match.group(1).split()[0]]
        given = [tokens[index + 1] for index, token in enumerate(tokens[:-1]) if token in flags]
        found += given or plain_arguments(tokens)[:1]
    for match in PIP_RE.finditer(line):
        found += plain_arguments(match.group(1).split())
    for match in NPM_RE.finditer(line):
        tokens = match.group(1).split()
        if match.group(0).startswith("yarn") or any(flag in tokens for flag in GLOBAL_FLAGS):
            found += plain_arguments(tokens)
    return [name for name in (item.strip("\"'`") for item in found) if PACKAGE_RE.match(name)]


def plain_arguments(tokens):
    """去掉参数和它的值，剩下的是包名。碰到不像包名的字就停，后面多半是正文。"""
    found, skip = [], False
    for token in tokens:
        if skip:
            skip = False
        elif token.startswith("-"):
            skip = token in VALUE_FLAGS
        elif PACKAGE_RE.match(token.strip("\"'`")):
            found.append(token)
        else:
            break
    return found


def listed_packages(path, text):
    """依赖清单里没写版本的包：[(行号, 包名)]。"""
    name = path.split("/")[-1]
    if re.match(r"requirements.*\.txt$", name):
        rows = [(number, line.split("#")[0].split(";")[0].strip()) for number, line in enumerate(text.split("\n"), 1)]
        return [(number, row) for number, row in rows if PACKAGE_RE.match(row) and not PINNED_RE.search(row)]
    if name == "package.json":
        try:
            data = json.loads(text)
        except ValueError:
            return []
        found = []
        for group in ("dependencies", "devDependencies"):
            versions = data.get(group) if isinstance(data, dict) else None
            for package, version in (versions if isinstance(versions, dict) else {}).items():
                if version in ("", "*", "latest"):
                    number = next((n for n, line in enumerate(text.split("\n"), 1) if '"%s"' % package in line), 1)
                    found.append((number, package))
        return found
    if name.endswith(".py"):
        block = re.search(r"^# /// script\n((?:#.*\n)+?)# ///", text, re.M)
        listed = re.search(r"dependencies\s*=\s*\[(.*?)\]\s*$", block.group(1), re.S | re.M) if block else None
        first = text[:block.start(1) + listed.start(1)].count("\n") + 1 if listed else 0
        return [(first + listed.group(1)[:match.start()].count("\n"), match.group(1))
                for match in re.finditer(r"[\"']([^\"']+)[\"']", listed.group(1))
                if not PINNED_RE.search(match.group(1))] if listed else []
    return []


def check_pinned(report, path, text):
    suffix = os.path.splitext(path)[1].lower()
    found = {}
    lines = markdown.code_lines(text) if suffix == ".md" else joined_lines(text) if suffix in SHELL_SUFFIXES else ()
    for number, line in lines:
        if suffix != ".md" and line.lstrip().startswith("#"):
            continue
        for package in command_packages(line):
            if not PINNED_RE.search(package):
                found.setdefault(package, number)
    for number, package in listed_packages(path, text):
        found.setdefault(package, number)
    if found:
        report.add_finding("unpinned-dependency", "版本", "这些包没写版本：%s" % "、".join(found), file=path, line=min(found.values()),
                           packages=[{"name": name, "line": number} for name, number in found.items()])


def check(report, documents, instructions, files, fields, unread):
    """documents 是 {路径: 内容}，只有读得出文字的文件；instructions 是其中给模型读的说明。files 是 SkillFiles。
    unread 是 frontmatter 里没读出来的字段。"""
    before = len(report.findings)
    for path, text in documents.items():
        check_text(report, path, text)
        check_pinned(report, path, text)
        check_written_secrets(report, path, files.written_secrets[path])
        if path in instructions:
            check_instructions(report, path, text)
    check_credentials(report, documents)
    missed = check_config(report, files.files, fields, unread)
    result = "发现 %d 条，见上" % (len(report.findings) - before)
    if len(report.findings) == before:
        result = "没发现已知特征，这不等于安全"
    report.add_completed("安全特征", "%d 个文件，查了%s。%s" % (len(documents), "、".join(item for item in ITEMS if item not in missed), result))
    if missed:
        report.add_unverified("安全特征", "%s没读出来，这几项没查：%s%s" % (
            "frontmatter " if unread.whole else "allowed-tools ", "、".join(missed),
            "。夹带的配置只看了有没有配置文件，没看 frontmatter 里的 hooks" if CONFIG_ITEM in missed else ""),
            file="SKILL.md", line=unread.lines.get("allowed-tools"), blocks_pass=True)
    report.add_not_checked("完整的安全扫描", "上面只是几种已知特征。要全面查，用专门的工具，例如 skillspector scan <目录> --no-llm（会联网查依赖）")
