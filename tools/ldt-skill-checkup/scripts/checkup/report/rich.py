"""把源文件里的 Markdown 转成 HTML。只认报告用得上的写法，其余原样当文字，HTML 标签一律转义。

认这些：段落、列表（可以嵌套）、代码块、引用、简单的表格，和行内的代码、加粗、链接。
[[短名字]] 指另一条意见，换成它的编号。
"""
import html
import re

import checkup.base.markdown as markdown

ITEM_REF_RE = re.compile(r"\[\[([^\[\]]+)\]\]")
LIST_RE = re.compile(r"^( *)([-*+]|\d+[.)])( +)(.*)$")
TABLE_RULE_RE = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")
LINK_RE = re.compile(r"\[([^\[\]]+)\]\(([^()\s]+)\)")
BARE_LINK_RE = re.compile(r"&lt;(https?://[^\s&]+(?:&amp;[^\s&]+)*)&gt;")
WIDE = "\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef\u3000-\u303f"


def ref_name(text):
    """短名字里可以有空格。多打的空格不算，标题和引用这样才对得上。"""
    return " ".join(text.split())


def replace_refs(text, replace):
    """换掉 [[短名字]]，代码块和行内代码里的不动。replace 收名字，返回换上的文字。"""
    prose = dict(markdown.prose_lines(text))
    result = []
    for number, line in enumerate(text.split("\n"), 1):
        if prose[number] == line:
            pieces, end = [], 0
            for span in markdown.CODE_SPAN_RE.finditer(line):
                pieces += [ITEM_REF_RE.sub(lambda m: replace(ref_name(m.group(1))), line[end:span.start()]), span.group(0)]
                end = span.end()
            line = "".join(pieces) + ITEM_REF_RE.sub(lambda m: replace(ref_name(m.group(1))), line[end:])
        result.append(line)
    return "\n".join(result)


def refs(text):
    """文字里提到的短名字。"""
    found = []
    replace_refs(text, lambda name: found.append(name) or "")
    return found


def broken_refs(text):
    """折成两行的 [[短名字]]。按行换编号时认不出来。"""
    prose = "\n".join(markdown.blank_code_spans(line) for _, line in markdown.prose_lines(text))
    return [ref_name(name) for name in ITEM_REF_RE.findall(prose) if "\n" in name]


def inline(text, ref_html):
    """一行文字。ref_html 收短名字，返回指向那条意见的 HTML。"""
    kept = []

    def keep(piece):
        kept.append(piece)
        return "\ue000%d\ue001" % (len(kept) - 1)

    def link(match):
        address = html.unescape(match.group(2))
        if re.match(r"[a-z][a-z0-9+.-]*:", address, re.I) and not re.match(r"https?:", address, re.I):
            return match.group(0)
        return '%s%s</a>' % (keep('<a href="%s">' % html.escape(address)), match.group(1))

    text = text.replace("\ue000", "").replace("\ue001", "")
    text = markdown.CODE_SPAN_RE.sub(lambda m: keep("<code>%s</code>" % html.escape(code_text(m.group(2)))), text)
    text = ITEM_REF_RE.sub(lambda m: keep(ref_html(ref_name(m.group(1)))), text)
    text = html.escape(text, quote=False)
    # 上一行没转义引号，网址拼进属性前要补上。
    text = BARE_LINK_RE.sub(lambda m: keep('<a href="%s">%s</a>' % (m.group(1).replace('"', "&quot;"), m.group(1))), text)
    text = LINK_RE.sub(link, text)
    text = re.sub(r"\*\*(\S(?:.*?\S)?)\*\*", r"<strong>\1</strong>", text)
    return re.sub("\ue000(\\d+)\ue001", lambda m: kept[int(m.group(1))], text)


def code_text(text):
    """`` `x` `` 里，紧挨反引号的那一个空格是分隔用的。"""
    return text[1:-1] if len(text) > 2 and text[0] == text[-1] == " " and text.strip() else text


def joined(lines):
    """段落里折行的几行接起来。中文之间不加空格。"""
    text = lines[0].strip()
    for line in lines[1:]:
        line = line.strip()
        glue = "" if re.search("[%s]$" % WIDE, text) and re.match("[%s]" % WIDE, line) else " "
        text += glue + line
    return text


def blocks(text, ref_html):
    """返回 [(种类, HTML)]。种类是 p 或 block。"""
    lines = text.split("\n")
    result, index = [], 0
    while index < len(lines):
        line = lines[index]
        if not line.strip():
            index += 1
            continue
        fence = markdown.FENCE_RE.match(line)
        if fence and line.lstrip().startswith(("`", "~")):
            index = _fence(lines, index, fence.group(1), result)
        elif line.lstrip().startswith(">"):
            end = index
            while end < len(lines) and lines[end].lstrip().startswith(">"):
                end += 1
            inner = "\n".join(re.sub(r"^\s*> ?", "", item) for item in lines[index:end])
            result.append(("block", "<blockquote>%s</blockquote>" % to_html(inner, ref_html)))
            index = end
        elif LIST_RE.match(line):
            index = _list(lines, index, ref_html, result)
        elif "|" in line and index + 1 < len(lines) and TABLE_RULE_RE.match(lines[index + 1]):
            index = _table(lines, index, ref_html, result)
        else:
            end = index + 1
            while end < len(lines) and lines[end].strip() and not starts_block(lines[end]):
                end += 1
            result.append(("p", inline(joined(lines[index:end]), ref_html)))
            index = end
    return result


def starts_block(line):
    return bool(markdown.FENCE_RE.match(line) or LIST_RE.match(line) or line.lstrip().startswith(">"))


def _fence(lines, index, marks, result):
    indent = len(lines[index]) - len(lines[index].lstrip())
    end = index + 1
    while end < len(lines) and not re.match(r"^\s*%s{%d,}\s*$" % (re.escape(marks[0]), len(marks)), lines[end]):
        end += 1
    body = [item[min(indent, len(item) - len(item.lstrip())):] for item in lines[index + 1:end]]
    result.append(("block", "<pre><code>%s</code></pre>" % html.escape("\n".join(body), quote=False)))
    return end + 1


def _list(lines, index, ref_html, result):
    first = LIST_RE.match(lines[index])
    base, ordered = len(first.group(1)), first.group(2)[0].isdigit()
    entries = []
    while index < len(lines):
        match = LIST_RE.match(lines[index])
        if match and len(match.group(1)) == base and match.group(2)[0].isdigit() == ordered:
            # 续行缩进到正文开头，或者至少两格。
            width = base + len(match.group(2)) + len(match.group(3))
            entries.append([match.group(4)])
            index += 1
            while index < len(lines):
                line = lines[index]
                indent = len(line) - len(line.lstrip())
                follows = next((item for item in lines[index:] if item.strip()), "")
                if not line.strip():
                    if len(follows) - len(follows.lstrip()) < base + 2:
                        break
                    entries[-1].append("")
                elif indent >= base + 2:
                    entries[-1].append(line[min(indent, width):])
                elif starts_block(line):
                    break
                else:
                    entries[-1].append(line.strip())
                index += 1
        elif not lines[index].strip():
            following = next((item for item in lines[index:] if item.strip()), "")
            again = LIST_RE.match(following)
            if not again or len(again.group(1)) != base or again.group(2)[0].isdigit() != ordered:
                break
            index += 1
        else:
            break
    tag = "ol" if ordered else "ul"
    items = "".join("<li>%s</li>" % to_html("\n".join(entry), ref_html, tight=True) for entry in entries)
    result.append(("block", "<%s>%s</%s>" % (tag, items, tag)))
    return index


def _table(lines, index, ref_html, result):
    def cells(line):
        return [cell.strip().replace("\\|", "|") for cell in re.split(r"(?<!\\)\|", line.strip().strip("|"))]

    end = index + 2
    while end < len(lines) and "|" in lines[end]:
        end += 1
    head = "".join("<th>%s</th>" % inline(cell, ref_html) for cell in cells(lines[index]))
    rows = "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % inline(cell, ref_html) for cell in cells(line))
                   for line in lines[index + 2:end])
    result.append(("block", '<div class="scroll"><table><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>' % (head, rows)))
    return end


def to_html(text, ref_html, tight=False):
    """tight 为真时，开头的一段不包 <p>，用在列表和「名称：内容」里。"""
    found = blocks(text, ref_html)
    return "".join(piece if kind == "block" or tight and number == 0 else "<p>%s</p>" % piece
                   for number, (kind, piece) in enumerate(found))
