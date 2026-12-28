"""解析 SKILL.md 开头的 frontmatter。只支持常见写法，遇到别的写法抛错，不猜。

两种错要分开：InvalidYaml 是按 YAML 语法确定写错了；Unsupported 是本解析器不认识，可能没错。
"""
import re


class FrontmatterError(Exception):
    def __init__(self, line, reason):
        super().__init__(reason)
        self.line = line
        self.reason = reason


class Missing(FrontmatterError):
    pass


class InvalidYaml(FrontmatterError):
    pass


class Unsupported(FrontmatterError):
    pass


class Field:
    """一个字段。kind 取 str、null、bool、number、ambiguous、map、list。

    ambiguous 是不同 YAML 版本解析结果不同的值，例如 yes 和 2026-01-01。
    """

    def __init__(self, value, kind, line):
        self.value = value
        self.kind = kind
        self.line = line


class Skipped:
    """值没读懂、跳过去的字段。line 是键所在的行，reason_line 是读不懂的那一行。"""

    def __init__(self, line, reason_line, reason):
        self.line = line
        self.reason_line = reason_line
        self.reason = reason


class Unread:
    """哪些字段没读出来。whole 为真时一个都没读出来。

    lines 是 {字段名: 行号}，只知道写了这个键，不知道值。
    """

    def __init__(self, lines=None, whole=False):
        self.lines = lines or {}
        self.whole = whole

    def misses(self, *names):
        """要用这些字段的检查能不能做。有一个没读出来就返回真。"""
        return self.whole or any(name in self.lines for name in names)


KEY_RE = re.compile(r"""^(?P<key>"[^"]*"|'[^']*'|[^\s"'#&*!|>%@`\[\]{},?:-][^:#]*?|[-?:][^\s:#][^:#]*?)\s*:(?:[ \t]+(?P<rest>.*))?$""")
BLOCK_RE = re.compile(r"^([|>])([+-]?)\s*(?:#.*)?$")
NUMBER_RE = re.compile(r"^[-+]?(?:0x[0-9a-fA-F]+|0o[0-7]+|(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?|\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN))$")
DATE_RE = re.compile(r"^\d{4}-\d{1,2}-\d{1,2}(?:[Tt ].*)?$")
# 合法、但 KEY_RE 不认的键：? 开头的，带引号又有转义的，名字里有 # 或冒号的。
ODD_KEY_RE = re.compile(r"""^(?:[?:](?:\s|$)|"(?:[^"\\]|\\.)*"\s*:(?:\s|$)|'(?:[^']|'')*'\s*:(?:\s|$)|[^"'].*?:(?:\s|$))""")
# 值前面的锚点和类型标记。
PROPERTIES_RE = re.compile(r"^(?:[&!]\S*(?:\s+|$))+")
SIMPLE_ESCAPES = {"0": "\0", "a": "\a", "b": "\b", "t": "\t", "n": "\n", "v": "\v", "f": "\f", "r": "\r",
                  "e": "\x1b", " ": " ", '"': '"', "/": "/", "\\": "\\", "N": "\x85", "_": "\xa0",
                  "L": "\u2028", "P": "\u2029"}
HEX_ESCAPES = {"x": 2, "u": 4, "U": 8}


def split_document(text):
    """返回 (frontmatter 的行, 正文, 正文起始行号)。行号从 1 起。"""
    lines = text.lstrip("\ufeff").splitlines()
    if not lines or lines[0].rstrip() != "---":
        raise Missing(1, "第一行不是 ---，没有 frontmatter")
    for index in range(1, len(lines)):
        if lines[index].rstrip() == "---":
            return lines[1:index], "\n".join(lines[index + 1:]), index + 2
    raise Missing(1, "开头的 --- 没有对应的结束行")


def parse(lines, first_line=2):
    """返回 {键: Field}。first_line 是这些行在文件里的起始行号。有一处读不懂就整个不读，抛 Unsupported。"""
    return _parse(_Parser(lines, first_line))


def parse_known(lines, first_line=2):
    """返回 ({键: Field}, {键: Skipped})。读不懂的顶层字段跳过去，其余照读。

    看不出那个字段到哪里结束时，仍抛 Unsupported。
    """
    skipped = {}
    return _parse(_Parser(lines, first_line, skipped)), skipped


def _parse(parser):
    fields = parser.mapping(0)
    if parser.skip_blank():
        raise InvalidYaml(parser.line_number(), "缩进对不上")
    return fields


def top_level_keys(lines, first_line=2):
    """返回 {键: 行号}。只看顶格写的键，不解析。整个读不出来时，用它看写了哪些字段。"""
    found = {}
    for number, line in enumerate(lines, first_line):
        match = KEY_RE.match(line.rstrip())
        if match:
            found.setdefault(_key_name(match), number)
    return found


def _key_name(match):
    key = match.group("key")
    return key[1:-1] if key[0] in "\"'" else key


def plain_kind(text):
    if text in ("", "~", "null", "Null", "NULL"):
        return "null"
    if text in ("true", "True", "TRUE", "false", "False", "FALSE"):
        return "bool"
    if NUMBER_RE.match(text):
        return "number"
    if text.lower() in ("yes", "no", "on", "off", "y", "n") or DATE_RE.match(text):
        return "ambiguous"
    return "str"


class _Parser:
    def __init__(self, lines, first_line, skipped=None):
        """skipped 是用来记跳过的顶层字段的字典。不给时不跳，直接抛错。"""
        self.lines = lines
        self.first_line = first_line
        self.skipped = skipped
        self.index = 0

    def line_number(self, index=None):
        return self.first_line + (self.index if index is None else index)

    def skip_blank(self):
        """跳过空行和注释行。后面还有内容时返回真。"""
        while self.index < len(self.lines):
            stripped = self.lines[self.index].strip()
            if stripped and not stripped.startswith("#"):
                return True
            self.index += 1
        return False

    def indent(self, index=None):
        index = self.index if index is None else index
        line = self.lines[index]
        lead = line[:len(line) - len(line.lstrip())]
        if "\t" in lead:
            raise InvalidYaml(self.line_number(index), "用制表符缩进，YAML 不允许")
        return len(lead)

    def mapping(self, indent):
        fields = {}
        while self.skip_blank():
            current = self.indent()
            if current < indent:
                break
            if current > indent:
                raise InvalidYaml(self.line_number(), "缩进对不上")
            line = self.line_number()
            content = self.lines[self.index].strip()
            if content in ("...", "---"):
                raise Unsupported(line, "一段 frontmatter 里有多个 YAML 文档")
            match = KEY_RE.match(content)
            if not match:
                if content[0] in "&*!?{[":
                    raise Unsupported(line, "用了本解析器不支持的写法")
                raise InvalidYaml(line, "这一行不是「键: 值」")
            key = _key_name(match)
            if key in fields or indent == 0 and key in (self.skipped or ()):
                raise InvalidYaml(line, "键 %s 重复" % key)
            self.index += 1
            start, rest = self.index, (match.group("rest") or "").strip()
            try:
                fields[key] = self.value(rest, indent, line)
            except Unsupported as exc:
                # 里层的键读不懂时，跳过的是它所在的整个顶层字段。
                if indent > 0 or self.skipped is None:
                    raise
                self.index = start
                if not self.skip_value(rest):
                    raise
                self.skipped[key] = Skipped(line, exc.line, exc.reason)
        return fields

    def skip_value(self, rest):
        """跳过一个顶层字段的值，停在下一个字段前面。看不出到哪里结束时返回假。"""
        text = PROPERTIES_RE.sub("", rest)
        if (not text or text.startswith("#")) and self.skip_blank() and self.lines[self.index][:1] in (" ", "\t"):
            text = PROPERTIES_RE.sub("", self.lines[self.index].strip())
            self.index += 1
        # 引号和括号里的内容可以顶格写，要找到闭合的地方，不能只看缩进。
        if text and text[0] in "[{\"'" and not self.skip_to_close(text):
            return False
        while self.skip_blank():
            line = self.lines[self.index]
            # 顶层字段下面的列表可以不缩进。顶格的右括号也不会是下一个字段。
            if line[0] not in " \t]}" and not re.match(r"-(\s|$)", line):
                break
            self.index += 1
        return True

    def skip_to_close(self, text):
        """从 text 开头的引号或括号往后找，停在闭合处的下一行。到最后都没闭合时返回假。"""
        depth, quote, before = 0, "", ""
        while True:
            at = 0
            while at < len(text):
                char = text[at]
                if quote:
                    if char == "\\" and quote == '"' or char == quote == "'" == text[at + 1:at + 2]:
                        at += 1     # 转义的字符，和单引号里连写的两个单引号
                    elif char == quote:
                        quote = ""
                elif char in "\"'" and before in ("", "[", "{", ",", ":"):
                    quote = char    # 别的位置上的引号是文字的一部分，例如 it's
                elif char == "#" and (at == 0 or text[at - 1].isspace()):
                    break
                elif char in "[{":
                    depth += 1
                elif char in "]}":
                    depth -= 1
                if not char.isspace():
                    before = char
                at += 1
            if not quote and depth <= 0:
                return True
            if self.index >= len(self.lines):
                return False
            text = self.lines[self.index].strip()
            self.index += 1

    def value(self, rest, indent, line):
        if not rest or rest.startswith("#"):
            return self.nested(indent, line)
        block = BLOCK_RE.match(rest)
        if block:
            return Field(self.block_scalar(indent, block.group(1), block.group(2)), "str", line)
        if rest[0] in "|>":
            raise Unsupported(line, "块文本带了缩进数字")
        if rest[0] in "\"'":
            return Field(self.quoted(rest, line), "str", line)
        if rest[0] == "[":
            return Field(self.flow_list(rest, line), "list", line)
        if rest[0] in "{&*!%],}":
            raise Unsupported(line, "用了本解析器不支持的写法（以 %s 开头）" % rest[0])
        if rest[0] in "@`":
            raise InvalidYaml(line, "没加引号的值不能以 %s 开头" % rest[0])
        if re.match(r"[-?:](\s|$)", rest):
            raise InvalidYaml(line, "没加引号的值不能以「%s 」开头" % rest[0])
        text = self.plain(rest, indent, line)
        return Field(text, plain_kind(text), line)

    def nested(self, indent, line):
        """键后面没写值：下面缩进的内容是它的值，没有就是空。"""
        if not self.skip_blank():
            return Field(None, "null", line)
        current = self.indent()
        is_item = re.match(r"-(\s|$)", self.lines[self.index].strip())
        if is_item and current >= indent:
            return Field(self.block_list(current), "list", line)
        if current <= indent:
            return Field(None, "null", line)
        content = self.lines[self.index].strip()
        if KEY_RE.match(content):
            return Field(self.mapping(current), "map", line)
        if ODD_KEY_RE.match(content):
            raise Unsupported(self.line_number(), "下面缩进的键写法不认识")
        self.index += 1
        found = self.value(content, indent, self.line_number(self.index - 1))
        return Field(found.value, found.kind, line)

    def block_list(self, indent):
        items = []
        while self.skip_blank() and self.indent() == indent:
            line = self.line_number()
            match = re.match(r"-(?:\s+(.*))?$", self.lines[self.index].strip())
            if not match:
                break
            text = match.group(1) or ""
            if not text or KEY_RE.match(text) or text[0] in "|>[{&*!-#":
                raise Unsupported(line, "列表项不是简单的一行文字")
            self.index += 1
            items.append(self.value(text, indent, line).value)
        return items

    def flow_list(self, rest, line):
        match = re.match(r"^\[([^\[\]{}]*)\]\s*(?:#.*)?$", rest)
        if not match:
            raise Unsupported(line, "方括号列表跨行或有嵌套")
        inner = match.group(1).strip()
        if not inner:
            return []
        pieces = re.findall(r"""\s*("(?:[^"\\]|\\.)*"|'(?:[^']|'')*'|[^,"']+)\s*(?:,|$)""", inner)
        if len(pieces) != len([p for p in re.split(r""",(?=(?:[^"']|"[^"]*"|'[^']*')*$)""", inner) if p.strip()]):
            raise Unsupported(line, "方括号列表的写法不认识")
        return [self.quoted(p, line) if p[0] in "\"'" else p.strip() for p in pieces]

    def plain(self, rest, indent, line):
        """没加引号的值，可以续到下面缩进更深的行。"""
        def without_comment(text):
            return re.split(r"\s#", text, maxsplit=1)[0].rstrip()

        text = without_comment(rest)
        self.check_plain(text, line)
        ended_by_comment = text != rest.rstrip()
        blank_lines = 0
        while self.index < len(self.lines):
            raw = self.lines[self.index]
            if not raw.strip():
                blank_lines += 1
                self.index += 1
                continue
            if self.indent() <= indent:
                break
            if ended_by_comment or raw.strip().startswith("#"):
                raise Unsupported(self.line_number(), "多行的值中间有注释")
            piece = without_comment(raw.strip())
            self.check_plain(piece, self.line_number())
            text += "\n" * blank_lines if blank_lines else " "
            text += piece
            ended_by_comment = piece != raw.strip()
            blank_lines = 0
            self.index += 1
        return text

    def check_plain(self, text, line):
        if re.search(r":(\s|$)", text):
            raise InvalidYaml(line, "没加引号的值里有「冒号加空格」，YAML 会解析失败，整个值要加引号")

    def quoted(self, rest, line):
        """带引号的值，可以跨行。"""
        quote = rest[0]
        pattern = r'"((?:[^"\\]|\\.)*)"' if quote == '"' else r"'((?:[^']|'')*)'"
        text = rest
        blank_lines = 0
        while True:
            match = re.match(pattern, text, re.S)
            if match:
                break
            if self.index >= len(self.lines):
                raise InvalidYaml(line, "引号没有闭合")
            piece = self.lines[self.index].strip()
            self.index += 1
            if not piece:
                blank_lines += 1
                continue
            if text.endswith("\\") and quote == '"':
                raise Unsupported(line, "双引号里用反斜杠续行")
            text += ("\n" * blank_lines if blank_lines else " ") + piece
            blank_lines = 0
        tail = text[match.end():].strip()
        if tail and not tail.startswith("#"):
            raise InvalidYaml(line, "引号闭合之后还有内容")
        inner = match.group(1)
        return inner.replace("''", "'") if quote == "'" else self.unescape(inner, line)

    def unescape(self, text, line):
        output = []
        index = 0
        while index < len(text):
            char = text[index]
            if char != "\\":
                output.append(char)
                index += 1
                continue
            code = text[index + 1]
            if code in SIMPLE_ESCAPES:
                output.append(SIMPLE_ESCAPES[code])
                index += 2
                continue
            size = HEX_ESCAPES.get(code)
            digits = text[index + 2:index + 2 + size] if size else ""
            if not size or not re.match(r"^[0-9a-fA-F]{%d}$" % size, digits) or int(digits, 16) > 0x10FFFF:
                raise InvalidYaml(line, "双引号里的转义 \\%s 不合法" % code)
            output.append(chr(int(digits, 16)))
            index += 2 + size
        return "".join(output)

    def block_scalar(self, indent, style, chomp):
        rows = []
        while self.index < len(self.lines):
            raw = self.lines[self.index]
            if raw.strip() and self.indent() <= indent:
                break
            rows.append(raw)
            self.index += 1
        while rows and not rows[-1].strip():
            rows.pop()
        if not rows:
            return ""
        first = next(row for row in rows if row.strip())
        base = len(first) - len(first.lstrip())
        contents = []
        for row in rows:
            if row.strip() and len(row) - len(row.lstrip()) < base:
                raise Unsupported(self.line_number(), "块文本的缩进前后不一")
            contents.append(row[base:])
        if style == "|":
            text = "\n".join(contents)
        else:
            if any(row[:1] in (" ", "\t") for row in contents):
                raise Unsupported(self.line_number(), "折叠文本里有更深的缩进")
            text = self.fold(contents)
        return text if chomp == "-" else text + "\n"

    def fold(self, rows):
        text = rows[0]
        blank_lines = 0
        for row in rows[1:]:
            if not row.strip():
                blank_lines += 1
                continue
            text += ("\n" * blank_lines if blank_lines else " ") + row
            blank_lines = 0
        return text
