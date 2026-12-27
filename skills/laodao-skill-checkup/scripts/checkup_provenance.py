"""找文件里说明「这份东西从哪来」的话。代码文件只看注释和文档字符串，Markdown 看正文。"""
import io
import re
import tokenize

import checkup_markdown as markdown
import checkup_python as python_script

SLASH_SUFFIXES = (".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".css", ".scss", ".go", ".rs", ".java", ".c", ".h",
                  ".cpp", ".swift", ".kt")
HASH_SUFFIXES = (".sh", ".bash", ".zsh", ".yaml", ".yml", ".toml", ".rb", ".pl", ".r", ".ps1")
MARKUP_SUFFIXES = (".html", ".htm", ".xml", ".svg", ".vue")
PROSE_SUFFIXES = (".md", ".markdown", ".txt", ".rst")
SUPPORTED = SLASH_SUFFIXES + HASH_SUFFIXES + MARKUP_SUFFIXES + PROSE_SUFFIXES + (".py", ".json")

# 注释里出现就算。
STRONG_IN_COMMENT = re.compile(
    r"(?:改自|改编自|移植自|搬自|迁自|译自|参考自|借鉴自)(?!哪|何处|什么)"
    r"|\b(?:adapted|ported|borrowed|forked)\s+from\b|\binspired\s+by\b", re.I)
# 正文里，「参考自」「借鉴自」常是对模型的要求，不算。
STRONG_IN_PROSE = re.compile(
    r"(?:改自|改编自|移植自|搬自|迁自|译自)(?!哪|何处|什么)|\b(?:adapted|ported|forked)\s+from\b", re.I)
# 这几种写法也常用来说数据从哪来，或当输出格式里的栏目，只有写在文件开头才算。
AT_TOP_ONLY = re.compile(
    r"(?:来源|出处|原文出处)\s*[:：]\s*(?P<zh>\S.*)|(?:整理|摘录|归纳)[于自]\s*\S+|(?:抄自|摘自|源自|复制自|拷贝自)(?!哪|何处|什么)|^\W*source\s*[:：]\s*(?P<en>\S.*)", re.I)
TOP_LINES = 10
# 「取自」「来自」常说的是数据流向，后面跟着外部网址或代码仓时才算出处。
FROM_OUTSIDE = re.compile(
    r"(?:取自|来自|抄自|摘自|源自|复制自|拷贝自|(?:copied|taken|derived|extracted)\s+from)\s*[<(（]?\s*"
    r"(?:https?://|(?:www\.)?(?:github|gitlab|gitee|bitbucket|codeberg)\.\w+/)", re.I)
NEGATION = re.compile(r"(?:不|别|勿|没有?|禁止|not|never|don't)[^，。,.;；]{0,6}$", re.I)
QUOTED = re.compile(r"「[^」]*」|『[^』]*』|“[^”]*”|\"[^\"]*\"|`[^`]*`")
LICENSE_WORDS = re.compile(r"copyright|licen[sc]e|SPDX|版权|许可证|©", re.I)
LICENSE_NAMES = re.compile(r"\b(?:MIT|Apache|BSD|GPL|LGPL|AGPL|MPL|ISC|CC[- ]BY)\b|许可(?:证|协议)?(?=[，。,.;；)）\s]|$)")
JSON_COMMENT = re.compile(r'"(?://|_comment|\$comment)"\s*:\s*"((?:[^"\\]|\\.)*)"')


def find(suffix, text):
    """返回 [(行号, 那句话)]。suffix 要在 SUPPORTED 里。Python 文件解析不了时抛 SyntaxError。"""
    is_prose = suffix in PROSE_SUFFIXES
    lines = _prose(text) if is_prose else _comments(suffix, text)
    found = []
    seen_content = 0
    under_heading = False
    for number, line in lines:
        if not line.strip():
            continue
        seen_content += 1
        if is_prose and re.match(r"^\s*##", line):
            under_heading = True
        near_top = seen_content <= TOP_LINES and not under_heading if is_prose else number <= TOP_LINES
        clean = QUOTED.sub(lambda m: "　" * len(m.group(0)), line)
        match = (STRONG_IN_PROSE if is_prose else STRONG_IN_COMMENT).search(clean) or FROM_OUTSIDE.search(clean)
        if match and NEGATION.search(clean[:match.start()]):
            match = None
        if not match and near_top:
            match = _top_match(clean, is_prose)
        if match:
            found.append((number, line[match.start():].strip(" \t*/#->;\"',")))
    return found


def _top_match(clean, is_prose):
    match = AT_TOP_ONLY.search(clean)
    if not match:
        return None
    # 正文里写在列表或表格里的，多半是输出格式。
    if is_prose and re.match(r"^\s*(?:[-*+|]|\d+[.)])", clean):
        return None
    value = match.group("zh") or match.group("en")
    if value and value[0] in "<{[$_…　" and not re.match(r"<https?://", value):
        return None
    # 「source: user.proto」是代码生成器写的输入文件名。
    if match.group("en") and re.match(r"^(?!https?:)\S+$", value.strip()):
        return None
    return match


def comment_lines(suffix, text):
    """返回代码文件里的注释 [(行号, 内容)]，空注释不算。说明类文件和 JSON 没有注释可言，返回空。"""
    if suffix not in SUPPORTED or suffix in PROSE_SUFFIXES + (".json",):
        return []
    return [(number, line.strip(" \t*/#")) for number, line in _comments(suffix, text) if line.strip(" \t*/#-=─")]


def mentions_license(text, line):
    """第三方许可证可能要求保留来源声明，这时不能直接建议删。看文件开头和写出处的那一行。"""
    lines = text.split("\n")
    return bool(LICENSE_WORDS.search("\n".join(lines[:30])) or LICENSE_NAMES.search(lines[line - 1]))


def _prose(text):
    lines = list(markdown.prose_lines(text))
    # 跳过 frontmatter。
    if lines and lines[0][1].rstrip() == "---":
        for index in range(1, len(lines)):
            if lines[index][1].rstrip() == "---":
                return lines[index + 1:]
    return lines


def _comments(suffix, text):
    if suffix == ".py":
        return _python_comments(text)
    if suffix == ".json":
        return [(number, match.group(1)) for number, line in enumerate(text.split("\n"), 1)
                for match in JSON_COMMENT.finditer(line)]
    if suffix in HASH_SUFFIXES:
        return _line_comments(text, r"(?:^|\s)#(.*)$")
    if suffix in MARKUP_SUFFIXES:
        return sorted(_block_comments(text, "<!--", "-->") + _slash_comments(text, True))
    return _slash_comments(text, suffix not in (".css",))


def _python_comments(text):
    lines = text.split("\n")
    found = {}
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type == tokenize.COMMENT:
                found[token.start[0]] = token.string.lstrip("#")
    except (tokenize.TokenError, IndentationError) as exc:
        raise SyntaxError(str(exc))
    for start, end in python_script.docstrings(text):
        for number in range(start, end + 1):
            found[number] = lines[number - 1]
    return sorted(found.items())


def _line_comments(text, pattern):
    found = []
    for number, line in enumerate(text.split("\n"), 1):
        match = re.search(pattern, line)
        if match:
            found.append((number, match.group(1)))
    return found


def _slash_comments(text, with_line_comments):
    found = dict(_line_comments(text, r"(?:^|[\s;{}(),])//(.*)$")) if with_line_comments else {}
    for number, line in _block_comments(text, "/*", "*/"):
        found.setdefault(number, line)
    return sorted(found.items())


def _block_comments(text, opening, closing):
    found = []
    pattern = re.escape(opening) + r"(.*?)(?:" + re.escape(closing) + r"|\Z)"
    for match in re.finditer(pattern, text, re.S):
        first = text.count("\n", 0, match.start()) + 1
        found += [(first + offset, line) for offset, line in enumerate(match.group(1).split("\n"))]
    return found
