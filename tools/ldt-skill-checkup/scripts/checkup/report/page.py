"""级别和状态的名字、颜色，以及页面的外壳：样式、目录、跳转、写意见。"""
import collections
import html
import json
import os
import re

import checkup.base.common as common

# 一种颜色的写法。tag_back、tag_text 是标签的底色和字色，row 是被引用的行的底色（红,绿,蓝）。
# 行的底色半透明，文字颜色跟着页面走，深浅背景下都看得清。
Kind = collections.namedtuple("Kind", "name css tag_back tag_text row")
MUST = Kind(common.MUST_FIX, "lsc-must", "#c81e1e", "#ffffff", "200,30,30")
SUGGEST = Kind(common.SUGGEST, "lsc-suggest", "#f5a71f", "#1b2226", "245,167,31")
VERIFY = Kind(common.TO_VERIFY, "lsc-verify", "#2f6fc9", "#ffffff", "47,111,201")
EVIDENCE = Kind("证据", "lsc-evidence", "#dde2e5", "#1b2226", "127,127,127")
# 从重到轻。同一行被几处引用时，按最重的那处上色。
KINDS = (MUST, SUGGEST, VERIFY, EVIDENCE)
# 没有意见的要点用这三种。没查的斜纹和虚线框、不适用的细灰框、好的细绿框写在 report.css 里。
UNCHECKED = Kind("没查", "lsc-unchecked", "#e1e6e9", "#3d484f", "95,107,114")
NOT_APPLICABLE = Kind("不适用", "lsc-not-applicable", "#eceff1", "#4d5960", "127,127,127")
GOOD = Kind("好", "lsc-good", "#ffffff", "#1a7f37", "26,127,55")

# report.css 里写着它的地方换成各级别的颜色，它后面的样式能盖过这些颜色。
KINDS_MARK = ".lsc-kinds-here {}"

ASSETS = os.path.join(os.path.dirname(common.SCRIPT_DIR), "assets")


def asset(name):
    """样式或脚本的内容。给维护者看的说明不进页面：样式去掉注释，脚本去掉整行的注释。"""
    with open(os.path.join(ASSETS, name), encoding="utf-8") as handle:
        text = handle.read()
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S) if name.endswith(".css") else re.sub(r"^[ \t]*//.*$", "", text, flags=re.M)
    return "\n".join(line for line in text.split("\n") if line.strip())


def kinds_css():
    """每一种级别和状态的颜色。"""
    css = []
    for kind in KINDS + (UNCHECKED, NOT_APPLICABLE, GOOD):
        css += [".lsc-tag.%s { background: %s; color: %s; }" % (kind.css, kind.tag_back, kind.tag_text),
                ".lsc-line.%s { background: rgba(%s,.15); border-left-color: rgb(%s); }" % (kind.css, kind.row, kind.row),
                ".lsc-line.%s.lsc-on { background: rgba(%s,.36); }" % (kind.css, kind.row),
                ".lsc-rule.%s { border-left-color: rgb(%s); }" % (kind.css, kind.row),
                ".lsc-bar .%s { background: %s; }" % (kind.css, kind.tag_back),
                ".lsc-card.%s, .lsc-stat-grade.%s, .lsc-part-head.%s { border-color: %s; background: %s; color: %s; }" % (
                    kind.css, kind.css, kind.css, kind.tag_back, kind.tag_back, kind.tag_text)]
    return "\n".join(css)


PAGE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%(title)s</title>
<style>
%(css)s
</style>
<style id="note-style">
%(note_css)s
</style>
%(head)s</head>
<body>
<main %(attributes)s>
%(body)s
</main>
<script>
%(js)s
</script>
<script>
%(note_js)s
</script>
%(tail)s</body>
</html>
"""


def data_script(name, data):
    """给页面里的脚本读的数据。< 换成转义，内容里有 </script> 也不会提前结束。"""
    return '<script type="application/json" id="%s">%s</script>' % (name, json.dumps(data, ensure_ascii=False).replace("<", "\\u003c"))


def page_html(title, attributes, body, extra=("", "")):
    """单文件的完整页面。attributes 是 {属性名: 值}，写在 <main> 上，写意见的脚本要读。

    extra 是另外放进 <head> 的和放在 <body> 最后的，开场动画用。
    """
    head, tail = (part + "\n" if part else "" for part in extra)
    return PAGE % {
        "head": head, "tail": tail,
        "title": html.escape(title, quote=False), "body": body,
        "attributes": " ".join('%s="%s"' % (name, html.escape(value)) for name, value in attributes.items()),
        "css": asset("report.css").replace(KINDS_MARK, kinds_css()), "note_css": asset("notes.css"),
        "js": asset("report.js"), "note_js": asset("notes.js")}
