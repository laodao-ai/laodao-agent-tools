"""从 Markdown 里找链接和反引号里的路径。代码块和注释里的内容不算。"""
import re
from urllib.parse import unquote

FENCE_RE = re.compile(r"^\s*(?:>\s*)*(?:[-*+]\s+|\d+[.)]\s+)?(`{3,}|~{3,})(.*)$")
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


def prose_lines(text):
    """逐行返回 (行号, 内容)。代码块的行和 HTML 注释换成空白，行号不变。"""
    text = re.sub(r"<!--.*?-->", lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.S)
    fence = None
    for number, line in enumerate(text.split("\n"), 1):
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


def code_lines(text):
    """逐行返回 (行号, 代码)：代码块里的行，和正文里反引号中的内容。用反斜杠续行的接成一行。"""
    fence, start, held = None, None, ""
    for number, line in enumerate(text.split("\n"), 1):
        match = FENCE_RE.match(line)
        if fence is None:
            if match and not (match.group(1)[0] == "`" and "`" in match.group(2)):
                fence = match.group(1)
            else:
                for span in CODE_SPAN_RE.finditer(line):
                    yield number, span.group(2)
        elif match and match.group(1)[0] == fence[0] and len(match.group(1)) >= len(fence) and not match.group(2).strip():
            fence, start, held = None, None, ""
        elif line.endswith("\\"):
            start, held = start or number, held + line[:-1] + " "
        else:
            yield start or number, held + line
            start, held = None, ""


def blank_code_spans(line):
    return CODE_SPAN_RE.sub(lambda m: " " * len(m.group(0)), line)


def links(text):
    """返回 [(行号, 目标)]，目标去掉了锚点和查询参数。网址和纯锚点不在内。"""
    found = []
    for number, line in prose_lines(text):
        clean = blank_code_spans(line)
        targets = [m.group(1) for m in INLINE_LINK_RE.finditer(clean)]
        definition = DEFINITION_RE.match(clean)
        if definition:
            targets.append(definition.group(1))
        for target in targets:
            if target.startswith("<") and target.endswith(">"):
                target = target[1:-1]
            if SCHEME_RE.match(target) or target.startswith("//"):
                continue
            target = unquote(re.split(r"[#?]", target, maxsplit=1)[0])
            if target:
                found.append((number, target))
    return found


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


OUTSIDE_PATH_RE = re.compile(r"^(?:~|\.{1,2}|/?[^\s/`:!]+)(?:/[^\s/`:]+)*/?$")


def mentioned_paths(text):
    """返回 [(行号, 路径)]：反引号里带斜杠、以文件后缀或斜杠结尾的单个路径。
    「feat/x」「text/html」这类没有后缀的不算，分不清是不是路径。"""
    found = []
    for number, line in prose_lines(text):
        for match in CODE_SPAN_RE.finditer(line):
            path = match.group(2).strip()
            if "/" not in path.strip("/") and not path.startswith("~/") or is_placeholder(path) or not OUTSIDE_PATH_RE.match(path):
                continue
            first = path.split("/")[0]
            if re.match(r"^[\w-]+(?:\.[\w-]+)+$", first):
                continue  # 域名开头的是网址
            if path.startswith(("~/", "../")) or path.endswith("/") or re.search(r"\.[A-Za-z][A-Za-z0-9]{0,7}$", path):
                found.append((number, path))
    return found


def is_placeholder(target):
    return bool(PLACEHOLDER_RE.search(target))
