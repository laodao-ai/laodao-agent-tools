"""取出网页、样式和脚本资源里的注释，用来看哪些会跟着进产物。写的是不是出处，由模型读了判断。"""
import re

SLASH_SUFFIXES = (".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".css", ".scss", ".go", ".rs", ".java", ".c", ".h",
                  ".cpp", ".swift", ".kt")
MARKUP_SUFFIXES = (".html", ".htm", ".xml", ".svg", ".vue")
# 认得出是文件的后缀。链接指到这种名字的目录，算目标类型不对。
KNOWN_SUFFIXES = SLASH_SUFFIXES + MARKUP_SUFFIXES + (
    ".sh", ".bash", ".zsh", ".yaml", ".yml", ".toml", ".rb", ".pl", ".r", ".ps1", ".md", ".markdown", ".txt", ".rst", ".py", ".json")

LINE_COMMENT = re.compile(r"(?:^|[\s;{}(),])//(.*)$")
EMBEDDED_CODE = re.compile(r"<(?P<tag>script|style)\b[^>]*>(?P<code>.*?)(?=</(?P=tag)\s*>|\Z)", re.I | re.S)


def comment_lines(suffix, text):
    """返回 [(行号, 内容)]，空注释不算。别的类型没有注释可言，返回空。"""
    return [(number, line.strip(" \t*/#")) for number, line in _comments(suffix, text) if line.strip(" \t*/#-=─")]


def _comments(suffix, text):
    if suffix in MARKUP_SUFFIXES:
        slashes = dict(_line_comments(text))
        for number, line in _block_comments(_embedded_code(text), "/*", "*/"):
            slashes.setdefault(number, line)
        return sorted(_block_comments(text, "<!--", "-->", to_end=True) + list(slashes.items()))
    return _slash_comments(text, suffix != ".css") if suffix in SLASH_SUFFIXES else []


def _line_comments(text):
    found = []
    for number, line in enumerate(text.split("\n"), 1):
        match = LINE_COMMENT.search(line)
        if match:
            found.append((number, match.group(1)))
    return found


def _embedded_code(text):
    """只留下 <script> 和 <style> 里的内容，别处换成空格，行号不变。属性里的 image/* 不是注释。"""
    kept, at = "", 0
    for match in EMBEDDED_CODE.finditer(text):
        kept += re.sub(r"[^\n]", " ", text[at:match.start("code")]) + match.group("code")
        at = match.end("code")
    return kept


def _slash_comments(text, with_line_comments):
    found = dict(_line_comments(text)) if with_line_comments else {}
    for number, line in _block_comments(text, "/*", "*/"):
        found.setdefault(number, line)
    return sorted(found.items())


def _block_comments(text, opening, closing, to_end=False):
    """to_end 为真时，没有结尾的算到文件末尾，HTML 就是这样解析的。"""
    found = []
    pattern = re.escape(opening) + r"(.*?)(?:" + re.escape(closing) + (r"|\Z)" if to_end else ")")
    for match in re.finditer(pattern, text, re.S):
        first = text.count("\n", 0, match.start()) + 1
        found += [(first + offset, line) for offset, line in enumerate(match.group(1).split("\n"))]
    return found
