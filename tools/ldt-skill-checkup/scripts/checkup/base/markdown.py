"""从 Markdown 里找链接和反引号里的路径。代码块和注释里的内容不算。"""
import re
from urllib.parse import unquote

FENCE_RE = re.compile(r"^\s*(?:>\s*)*(?:[-*+]\s+|\d+[.)]\s+)?(`{3,}|~{3,})(.*)$")
# 后面缩进的段落属于它的写法：列表，和脚注、提示框。
CONTAINER_RE = re.compile(r"( *)(?:(?:[-*+]|\d{1,9}[.)])(?: +|$)|(\[\^[^\]]+\]:|!!! |\?\?\?\+? |=== ))")
CODE_SPAN_RE = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")
INLINE_LINK_RE = re.compile(
    r"\[(?:[^\[\]]|\[[^\[\]]*\])*\]\(\s*(<[^<>]*>|[^()\s]*(?:\([^()\s]*\)[^()\s]*)*)(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)")
DEFINITION_RE = re.compile(r"^\s{0,3}\[(?!\^)[^\]]+\]:\s*(<[^<>]*>|\S+)")
SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
PLACEHOLDER_RE = re.compile(r"[<>{}$*\u2026]|\.\.\.")
# 包内约定的几个目录。以它们开头的路径，说的多半是包里的文件。
PACKAGE_FOLDERS = r"(?:scripts|references|assets|templates)/"
BARE_PATH_RE = re.compile(r"^(?:\./)?(%s[^\s`]+)$" % PACKAGE_FOLDERS)
# 命令里的写法，前面可以有代表 Skill 目录的占位或变量，例如 <skill-dir>/、<本目录>/ 和 $SKILL_DIR/。
# 插件里还会写成 ${CLAUDE_PLUGIN_ROOT}/skills/<名字>/，名字在第一组。
# 只认脚本和文字类的后缀：命令里的图片、音频、视频，多半是用户自己的文件。
COMMAND_PATH_RE = re.compile(r"""(?<![^\s"'=(])(?:\./|\$\{?\w*PLUGIN_ROOT\}?/skills/([^\s/]+)/|(?:<[^<>\s/]{0,60}skill[^<>\s/]{0,60}>|<(?:本|此|所在|当前)目录>|\$\{?\w*skill\w*\}?|\{\w*(?:skill|base)\w*\})/)?"""
                             r"""(%s[^\s`"',;:|&()?#]*\.(?:py|sh|bash|zsh|[cm]?[jt]s|rb|pl|ps1|md|txt|json|ya?ml|toml|html?|css|xml|tmpl|tpl))"""
                             r"""(?![\w./<{$*])""" % PACKAGE_FOLDERS, re.I)


def _blank_comments(line, may_continue):
    """把这一行里的 HTML 注释换成空白，返回 (内容, 注释是不是延续到下一行)。反引号里的不算。
    只有行首开始的注释能跨行：句子里单独提到注释开头时，不能把后面的内容都当成注释。"""
    at = line.find("<!--")
    while at >= 0:
        span = next((m for m in CODE_SPAN_RE.finditer(line) if m.start() < at < m.end()), None)
        end = line.find("-->", at + 4)
        if span:
            at = line.find("<!--", span.end())
        elif end >= 0:
            line = line[:at] + " " * (end + 3 - at) + line[end + 3:]
            at = line.find("<!--", end + 3)
        elif may_continue and not line[:at].strip():
            return " " * len(line), True
        else:
            at = line.find("<!--", at + 4)
    return line, False


def prose_lines(text):
    """逐行返回 (行号, 内容)。代码块的行和 HTML 注释换成空白，行号不变。"""
    lines = text.split("\n")
    last_end = max((number for number, line in enumerate(lines, 1) if "-->" in line), default=0)
    fence, in_comment = None, False
    for number, line in enumerate(lines, 1):
        if in_comment:
            head, end, rest = line.partition("-->")
            in_comment = not end
            line = " " * len(head + end) + rest
        if not fence and not in_comment:
            line, in_comment = _blank_comments(line, number < last_end)
        match = FENCE_RE.match(line)
        if fence:
            closes = match and match.group(1)[0] == fence[0] and len(match.group(1)) >= len(fence)
            if closes and not match.group(2).strip():
                fence = None
            yield number, ""
        elif match and not (match.group(1)[0] == "`" and "`" in match.group(2)):
            fence = match.group(1)
            yield number, ""
        else:
            yield number, line


def code_lines(text, languages=None):
    """逐行返回 (行号, 代码)：代码块里的行，和正文里反引号中的内容。用反斜杠续行的接成一行。"""
    fence, start, held = None, None, ""
    selected = True
    for number, line in enumerate(text.split("\n"), 1):
        match = FENCE_RE.match(line)
        if fence is None:
            if match and not (match.group(1)[0] == "`" and "`" in match.group(2)):
                fence = match.group(1)
                language = match.group(2).strip().lower().partition(" ")[0]
                selected = languages is None or language in languages
            else:
                for span in CODE_SPAN_RE.finditer(line):
                    yield number, span.group(2)
        elif match and match.group(1)[0] == fence[0] and len(match.group(1)) >= len(fence) and not match.group(2).strip():
            fence, start, held = None, None, ""
        elif not selected:
            continue
        elif line.endswith("\\"):
            start, held = start or number, held + line[:-1] + " "
        else:
            yield start or number, held + line
            start, held = None, ""


def blank_code_spans(line):
    return CODE_SPAN_RE.sub(lambda m: " " * len(m.group(0)), line)


def indented_code(text):
    """用四格缩进写的代码块占了哪几行。拿不准的不算：紧接着上一行文字、围栏或注释的，引用里的。"""
    found, blank = set(), True
    # 各层列表正文从第几列起。再缩进四格才是代码。
    columns = [0]
    lines = text.expandtabs(4).split("\n")
    for number, prose in prose_lines(text):
        line = lines[number - 1]
        indent = len(line) - len(line.lstrip())
        if not line.strip():
            blank = True
            continue
        if blank:
            while indent < columns[-1]:
                columns.pop()
            if indent >= columns[-1] + 4 and prose.strip():
                found.add(number)
                continue
        blank = False
        if prose.strip():
            _open_containers(line, columns)
    return found


def _open_containers(line, columns):
    """这一行起了列表的，把各层正文的起始列记进 columns。"""
    at = 0
    marker = CONTAINER_RE.match(line)
    while marker:
        start = at + len(marker.group(1))
        while start < columns[-1]:
            columns.pop()
        at += marker.end()
        columns.append(start + 4 if marker.group(2) else at)
        marker = CONTAINER_RE.match(line[at:])


def located_links(text):
    """逐个返回 (行号, 左方括号列号, 目标, 锚点)。空目标和纯锚点分开处理。"""
    text = text.removeprefix("\ufeff")
    code = indented_code(text)
    # rumdl 从 1 开始按 Unicode 码点计列，文件开头的 BOM 不占一列。
    for number, line in prose_lines(text):
        if number in code:
            continue
        clean = blank_code_spans(line)
        targets = [(m.start() + 1, m.group(1)) for m in INLINE_LINK_RE.finditer(clean)]
        definition = DEFINITION_RE.match(clean)
        if definition:
            targets.append((clean.index("[") + 1, definition.group(1)))
        for column, target in targets:
            if target.startswith("<") and target.endswith(">"):
                target = target[1:-1]
            if SCHEME_RE.match(target) or target.startswith("//"):
                continue
            path, _, anchor = target.partition("#")
            path = unquote(path.partition("?")[0])
            if path or not target:
                yield number, column, path, unquote(anchor)


def local_links(text):
    """逐个返回 (行号, 目标, 锚点)。"""
    for line, _, path, anchor in located_links(text):
        yield line, path, anchor


def links(text):
    """给记录分析的文件引用，不含空目标。"""
    return [(line, path) for line, path, _ in local_links(text) if path]


def bare_paths(text):
    """返回 [(行号, 路径)]：反引号里以 PACKAGE_FOLDERS 开头的单个路径。"""
    found = []
    for number, line in prose_lines(text):
        for match in CODE_SPAN_RE.finditer(line):
            path = BARE_PATH_RE.match(match.group(2).strip())
            if path and not is_placeholder(path.group(1)):
                found.append((number, path.group(1)))
    return found


def command_paths(text, folder):
    """返回 [(行号, 路径)]：命令里以 PACKAGE_FOLDERS 开头的脚本和文字类文件。写明是别的 Skill 的不算，folder 是这个 Skill 的目录名。"""
    return [(number, match.group(2)) for number, line in code_lines(text) for match in COMMAND_PATH_RE.finditer(line)
            if match.group(1) in (None, folder) and not is_placeholder(match.group(2))]


def is_placeholder(target):
    return bool(PLACEHOLDER_RE.search(target))
