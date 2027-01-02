"""从被查的 Skill 里取原文，带行号和前后文，排成 Markdown 或 HTML。只读，不写文件。"""
import collections
import html
import os
import posixpath
import re

import checkup.base.markdown as markdown
import checkup.report.page as page_tools
import checkup.base.secrets as secrets

PLACE_RE = re.compile(r"(.+):([0-9]{1,9})(?:-([0-9]{1,9}))?")
HEADING_RE = re.compile(r"^ {0,3}#{1,6}[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
MARKDOWN_SUFFIXES = (".md", ".markdown")

SKILL_FILE = "SKILL.md"
# 前后各带几行。
CONTEXT = 3
# 两处的前后文之间只隔这么几行时，合成一段。
SMALL_GAP = 2
# SKILL.md 不超过这么多行才把全文放进报告。
WHOLE_FILE_LINES = 300
# 压缩过的文件一行可能有几十万字，全放会撑爆报告。
MAX_LINE_CHARS = 2000

# 除了制表符，控制字符换成看得见的符号，免得弄坏报告。
CONTROL_CHARS = {code: 0x2400 + code for code in range(32) if code != 9}
CONTROL_CHARS[127] = 0x2421


class CiteError(Exception):
    pass


class Cite:
    """一处引用。number 是意见的编号，例如 3.1；kind 是颜色，证据用证据的颜色；index 是它在这条意见里排第几。"""

    def __init__(self, path, start, end, evidence=False):
        self.path, self.start, self.end, self.evidence = path, start, end, evidence
        self.number, self.kind, self.index = "", None, 0

    @property
    def item_anchor(self):
        return "item-" + self.number.replace(".", "-")

    @property
    def anchor(self):
        return "cite-%s-%d" % (self.number.replace(".", "-"), self.index)

    @property
    def label(self):
        return "%s %s" % (self.number, self.kind.name)

    def covers(self, line):
        return self.start <= line <= self.end


# 一段原文：同一条意见、同一个文件里挨得近的几处引用，加上前后文。
Fragment = collections.namedtuple("Fragment", "path first last cites")


# ── 取原文 ──

def parse_place(raw):
    """「文件:行」或「文件:行-行」，返回 (路径, 开始行, 结束行)。"""
    match = PLACE_RE.fullmatch(raw)
    if not match:
        raise CiteError("写法不对，应为 <文件>:<行> 或 <文件>:<行>-<行>")
    path, start, end = match.groups()
    start, end = int(start), int(end or start)
    if start < 1:
        raise CiteError("行号从 1 起")
    if end < start:
        raise CiteError("结束行 %d 在开始行 %d 前面" % (end, start))
    if os.path.isabs(path) or ".." in re.split(r"[/\\]", path):
        raise CiteError("文件要写相对 Skill 目录的路径，不能用绝对路径或 ..")
    return posixpath.normpath(path), start, end


def inside(root, path):
    return os.path.realpath(path).startswith(os.path.realpath(root).rstrip(os.sep) + os.sep)


def read_lines(root, path):
    """返回文件的各行，不带换行符，里面的密钥已经遮住。行号和编辑器里看到的一致。"""
    full = os.path.join(root, *path.split("/"))
    if not inside(root, full):
        raise CiteError("%s 指到了 Skill 目录外面" % path)
    if secrets.is_secret_file(full):
        raise CiteError("%s 指向凭据文件，不能引用" % path)
    if not os.path.isfile(full):
        raise CiteError("没有 %s 这个文件" % path)
    try:
        with open(full, encoding="utf-8-sig") as handle:
            text = secrets.hide(handle.read())[0]
    except UnicodeDecodeError:
        raise CiteError("%s 不是 UTF-8 文本" % path)
    except OSError as error:
        raise CiteError("%s 读不了：%s" % (path, error.strerror))
    if "\0" in text:
        raise CiteError("%s 是二进制文件" % path)
    lines = text.split("\n")
    return lines[:-1] if lines[-1] == "" else lines


class Files:
    """被查的 Skill 里的文件，读过的留着。"""

    def __init__(self, root):
        self.root = root
        self._lines = {}
        # 分享版才设。核对版本要用原文，所以等核对完再设。
        self.hide_named_secrets = False

    def lines(self, path):
        if path not in self._lines:
            self._lines[path] = read_lines(self.root, path)
        lines = self._lines[path]
        return [secrets.hide_secrets(line) for line in lines] if self.hide_named_secrets else lines

    def place(self, raw):
        """核对一处位置，文件和行都在才返回。"""
        path, start, end = parse_place(raw)
        count = len(self.lines(path))
        if end > count:
            raise CiteError("%s 只有 %d 行，没有第 %d 行" % (path, count, end))
        return path, start, end


def fragments(cites, files):
    """一条意见的引用分成几段：先是问题本身，后是证据。同一文件里挨得近的合成一段。"""
    result = []
    for evidence in (False, True):
        by_path = {}
        for cite in cites:
            if cite.evidence == evidence:
                by_path.setdefault(cite.path, []).append(cite)
        for path, chosen in by_path.items():
            merged = []
            for cite in sorted(chosen, key=lambda item: (item.start, item.end)):
                first, last = max(1, cite.start - CONTEXT), min(len(files.lines(path)), cite.end + CONTEXT)
                if merged and first <= merged[-1].last + 1 + SMALL_GAP:
                    before = merged.pop()
                    merged.append(Fragment(path, before.first, max(before.last, last), before.cites + [cite]))
                else:
                    merged.append(Fragment(path, first, last, [cite]))
            result += merged
    return result


def shown(line):
    """一行原文放进报告的样子。只处理控制字符和特别长的行。"""
    cut = line[:MAX_LINE_CHARS].translate(CONTROL_CHARS)
    if len(line) > MAX_LINE_CHARS:
        cut += " ……（这一行共 %d 个字，后面的没放）" % len(line)
    return cut


def lines_text(cite):
    return "第 %d 行" % cite.start if cite.start == cite.end else "第 %d 到 %d 行" % (cite.start, cite.end)


def heading_before(path, lines, number):
    """第 number 行所在一节的标题。不是 Markdown、前面没有标题时返回空。"""
    if not path.lower().endswith(MARKDOWN_SUFFIXES):
        return ""
    body_start = 1
    if lines[0].rstrip() == "---":  # frontmatter 里 # 开头的是注释，不是标题
        ends = [index for index, line in enumerate(lines[1:], 2) if line.rstrip() == "---"]
        body_start = ends[0] + 1 if ends else 1
    found = ""
    for index, line in markdown.prose_lines("\n".join(lines)):
        if index > number:
            break
        match = HEADING_RE.match(line)
        if match and index >= body_start:
            found = match.group(1)
    # 链接只留文字。
    return shown(re.sub(r"\[([^\[\]]*)\]\([^()]*\)", r"\1", found).replace("`", ""))


def section_text(fragment, lines):
    """「，在「版本」一节」。几处引用分在几节时都写上，没有标题时返回空。"""
    names = dict.fromkeys(heading_before(fragment.path, lines, cite.start) for cite in fragment.cites)
    names = ["「%s」" % name for name in names if name]
    return "，在%s%s" % ("".join(names), "一节" if len(names) == 1 else "几节") if names else ""


# ── Markdown ──

def longest_backticks(text):
    return max([len(run) for run in re.findall(r"`+", text)] or [0])


def code_span(text):
    """行内代码。原文里有反引号时，外面用更长的一串。"""
    ticks = "`" * (longest_backticks(text) + 1)
    space = " " if "`" in text else ""
    return ticks + space + text + space + ticks


def escape_markdown(text):
    """不让标题里的 Markdown 记号在报告里生效。"""
    return re.sub(r"([\\*_\[\]<>|~&])", r"\\\1", text)


def fragment_markdown(fragment, lines):
    width = len(str(fragment.last))
    rows = []
    for number in range(fragment.first, fragment.last + 1):
        mark = ">" if any(cite.covers(number) for cite in fragment.cites) else " "
        # 前面加了行号，制表符会对不齐，换成空格。
        rows.append(("%s %*d | %s" % (mark, width, number, shown(lines[number - 1]).expandtabs(4))).rstrip())
    fence = "`" * max(3, longest_backticks("\n".join(rows)) + 1)

    cite = fragment.cites[0]
    title = "%s 的证据" % cite.number if cite.evidence else "%s 的原文" % cite.number
    places = "、".join(dict.fromkeys(lines_text(item) for item in fragment.cites))
    return ["**%s**：%s %s%s。行首带 `>` 的是被引用的行。" % (
        title, code_span(fragment.path), places, escape_markdown(section_text(fragment, lines))),
        "", fence + "text"] + rows + [fence, ""]


# ── 图示页 ──

def line_html(number, text, kind=None, marks="", anchors=""):
    css = " " + kind.css if kind else ""
    data = ' data-lsc="%s"' % anchors if anchors else ""
    return '<div class="lsc-line%s"%s>%s<span class="lsc-number">%d</span><span class="lsc-text">%s</span></div>' % (
        css, data, marks, number, html.escape(shown(text)))


def fragment_html(fragment, lines, linked):
    """linked 为真时，行号链到页面里 SKILL.md 全文的那一行。"""
    places = {}
    for cite in fragment.cites:
        text = lines_text(cite)
        if linked:
            text = '<a href="#%s" title="到 %s 全文里看这一行">%s</a>' % (cite.anchor, SKILL_FILE, text)
        places.setdefault((cite.start, cite.end), text)
    first = fragment.cites[0]
    result = ['<div class="lsc-part">',
              '<p class="lsc-place"><span class="lsc-tag %s">%s</span> <b>%s</b>%s%s</p>' % (
                  first.kind.css, first.label, html.escape(fragment.path), "、".join(places.values()),
                  html.escape(section_text(fragment, lines))),
              '<div class="lsc-lines">']
    for number in range(fragment.first, fragment.last + 1):
        cited = any(cite.covers(number) for cite in fragment.cites)
        result.append(line_html(number, lines[number - 1], first.kind if cited else None))
    return result + ["</div>", "</div>"]


def item_html(cites, files, linked):
    """一条意见的全部原文片段。linked 为真时，SKILL.md 的片段链到页面里的全文。"""
    result = ['<div class="lsc" data-no-annotate>']
    for fragment in fragments(cites, files):
        result += fragment_html(fragment, files.lines(fragment.path), linked and fragment.path == SKILL_FILE)
    return "\n".join(result + ["</div>"])


def skill_file_html(lines, cites):
    """SKILL.md 全文，缺省收起。被引用的行标上编号，点编号回到那条意见。"""
    order = page_tools.KINDS.index
    result = ['<details class="lsc lsc-file" data-no-annotate>',
              '<summary class="lsc-name"><b>%s</b>全文，共 %d 行。上了颜色的是被引用的行，点编号回到那条意见</summary>' % (
                  SKILL_FILE, len(lines)),
              '<div class="lsc-lines">']
    for number, text in enumerate(lines, 1):
        here = sorted((cite for cite in cites if cite.covers(number)), key=lambda cite: order(cite.kind))
        tags = []
        for cite in here:
            # 锚点放在第一行的编号上，一行有几处引用时各有各的锚点。
            anchor = ' id="%s"' % cite.anchor if number == cite.start else ""
            tags.append('<a class="lsc-tag %s"%s data-lsc="%s" href="#%s" title="回到意见 %s">%s</a>' % (
                cite.kind.css, anchor, cite.anchor, cite.item_anchor, cite.number, cite.label))
        marks = '<span class="lsc-marks">%s</span>' % "".join(tags)
        result.append(line_html(number, text, here[0].kind if here else None, marks, " ".join(c.anchor for c in here)))
    return "\n".join(result + ["</div>", "</details>"])
