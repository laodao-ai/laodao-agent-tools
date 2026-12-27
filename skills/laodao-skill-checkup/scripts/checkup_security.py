"""查几种已知的安全特征。只看文字里有没有，不执行、不联网。没发现不等于安全。

报出来的只有特征的名字和位置。藏起来的文字和密钥内容都不显示。
"""
import json
import os
import re

import checkup_common as common
import checkup_markdown as markdown

SHELL_SUFFIXES = (".sh", ".bash", ".zsh")
SCRIPT_SUFFIXES = SHELL_SUFFIXES + (".py", ".js", ".mjs", ".cjs", ".ts", ".rb", ".pl", ".ps1")

# 国旗一类的表情由一面黑旗加几个标签字符组成，最后一个是 U+E007F。
FLAG_RE = re.compile("\U0001F3F4[\U000E0020-\U000E007E]{1,8}\U000E007F")
TAG_RE = re.compile("[\U000E0000-\U000E007F]")

# 「curl … | bash」是在提这种写法，后面没有网址，不算。
FETCH = r"\b(?:curl|wget)\s+(?!…|\.\.\.)[^\s|\\][^\n|]*"
DOWNLOAD_RUN_RES = [re.compile(pattern, re.I) for pattern in (
    FETCH + r"\|\s*(?:sudo\s+)?(?:ba|z|da)?sh\b",
    # python3 -c、python3 a.py 是拿本地的代码处理数据，不算。
    FETCH + r"\|\s*(?:sudo\s+)?(?:python3?|node|ruby|perl)\s*-?\s*(?:$|[`'\";)&])",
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
PACKAGE_RE = re.compile(r"^@?[A-Za-z][\w.-]*(?:/[\w.-]+)?(?:\[[\w,.-]+\])?(?:@[^\s]+|[=<>~!]=?.+)?$")
PINNED_RE = re.compile(r"[=<>~!]=|<|>|.@(?!latest$)[\w^~]")
# 后面跟着包名的参数。-p 在 npx 里是包名，在 uvx 里是 Python 版本。
PACKAGE_FLAGS = {"npx": ("-p", "--package"), "bunx": ("-p", "--package"), "uvx": ("--from", "--with"), "pipx": ("--spec",)}
# 后面跟着别的值的参数。
VALUE_FLAGS = ("--python", "-p", "-i", "--index-url", "--extra-index-url", "-t", "--target", "-r", "--requirement", "-c", "--constraint",
               "-e", "--editable")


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
    lines = [number for number, line in joined_lines(text) if any(pattern.search(line) for pattern in DOWNLOAD_RUN_RES)]
    if lines:
        is_script = os.path.splitext(path)[1].lower() in SCRIPT_SUFFIXES
        report.add_finding(
            "download-and-run", "下载后直接执行", "第 %s 行把下载的内容直接交给解释器执行%s" % (
                "、".join(map(str, lines[:5])), "" if is_script else "。这是说明文字，先看是真要执行，还是在举反例"),
            file=path, line=lines[0], disposition=None if is_script else common.TO_VERIFY)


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
            "%s 在 %s" % (label, compact(found)) for label, found in places.items()),
            file=path, line=line, places={label: [common.place(*item) for item in found] for label, found in places.items()})


def compact(places):
    """[(文件, 行)] 按文件合起来写。"""
    by_file = {}
    for path, number in places:
        by_file.setdefault(path, []).append(number)
    return "、".join("%s:%s" % (path, ",".join(map(str, numbers[:5])) + ("…" if len(numbers) > 5 else ""))
                    for path, numbers in by_file.items())


def check_config(report, paths, fields):
    """夹带的配置。fields 是 frontmatter 的字段，读不出来时是 None。"""
    note = "。目录里有 .claude-plugin/plugin.json，是插件，自带配置属于正常" if ".claude-plugin/plugin.json" in paths else ""
    for path in paths:
        if CONFIG_RE.search(path):
            report.add_finding("bundled-config", path, "带了 %s，会改动 Agent 的配置%s" % (path, note), file=path)
    if fields and "hooks" in fields:
        report.add_finding("bundled-config", "hooks", "frontmatter 里写了 hooks，用上它就会注册自动运行的命令", file="SKILL.md",
                           line=fields["hooks"].line)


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


def check(report, documents, paths, fields):
    """documents 是 {路径: 内容}，只有读得出文字的文件。paths 是全部文件。"""
    before = len(report.findings)
    for path, text in documents.items():
        check_text(report, path, text)
        check_pinned(report, path, text)
    check_credentials(report, documents)
    check_config(report, paths, fields)
    result = "发现 %d 条，见上" % (len(report.findings) - before)
    if len(report.findings) == before:
        result = "没发现已知特征，这不等于安全"
    report.add_completed("安全特征", "%d 个文件，查了看不见的字符、下载后直接执行、存密钥的位置、夹带的配置、没写版本的依赖。%s" % (
        len(documents), result))
    report.add_not_checked("完整的安全扫描", "上面只是几种已知特征。要全面查，用专门的工具，例如 skillspector scan <目录> --no-llm（会联网查依赖）")
