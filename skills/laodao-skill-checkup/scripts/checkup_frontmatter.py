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


KEY_RE = re.compile(r"""^(?P<key>"[^"]*"|'[^']*'|[^\s"'#&*!|>%@`\[\]{},?:-][^:#]*?|[-?:][^\s:#][^:#]*?)\s*:(?:[ \t]+(?P<rest>.*))?$""")
BLOCK_RE = re.compile(r"^([|>])([+-]?)\s*(?:#.*)?$")
NUMBER_RE = re.compile(r"^[-+]?(?:0x[0-9a-fA-F]+|0o[0-7]+|(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?|\.(?:inf|Inf|INF)|\.(?:nan|NaN|NAN))$")
DATE_RE = re.compile(r"^\d{4}-\d{1,2}-\d{1,2}(?:[Tt ].*)?$")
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
    """返回 {键: Field}。first_line 是这些行在文件里的起始行号。"""
    parser = _Parser(lines, first_line)
    fields = parser.mapping(0)
    if parser.skip_blank():
        raise InvalidYaml(parser.line_number(), "缩进对不上")
    return fields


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
    def __init__(self, lines, first_line):
        self.lines = lines
        self.first_line = first_line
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
            key = match.group("key")
            key = key[1:-1] if key[0] in "\"'" else key
            if key in fields:
                raise InvalidYaml(line, "键 %s 重复" % key)
            self.index += 1
            fields[key] = self.value((match.group("rest") or "").strip(), indent, line)
        return fields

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
        if not KEY_RE.match(self.lines[self.index].strip()):
            raise Unsupported(self.line_number(), "值从下一行开始写")
        return Field(self.mapping(current), "map", line)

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
