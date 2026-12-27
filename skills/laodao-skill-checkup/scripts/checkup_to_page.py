"""把核对过的内容排成一个 HTML 文件。顺序和 checkup_to_markdown.py 一致。"""
import html
import re

import checkup_catalog as catalogs
import checkup_cite as cite
import checkup_intro as intro
import checkup_page as page_tools
import checkup_rich as rich
import checkup_score as scoring
import checkup_source as source
import checkup_to_markdown as to_markdown

RUN_RE = re.compile(r'<main [^>]*data-run="(\d+)"')


def tag(kind, text, link=""):
    if link:
        return '<a class="lsc-tag %s" href="#%s">%s</a>' % (kind.css, link, text)
    return '<span class="lsc-tag %s">%s</span>' % (kind.css, text)


class Builder:
    def __init__(self, report, stamp):
        self.report, self.stamp = report, stamp
        self.whole_file = len(report.files.lines(cite.SKILL_FILE)) <= cite.WHOLE_FILE_LINES

    # ── 文字 ──

    def ref(self, name):
        item = next(item for item in self.report.items if item.name == name)
        return '<a href="#%s">%s</a>' % (item.anchor, item.number)

    def inline(self, text):
        return rich.inline(rich.joined(text.split("\n")), self.ref)

    def rich(self, text, tight=False):
        return rich.to_html(text, self.ref, tight)

    def section(self, anchor, title, body, number=0):
        """data-where 会跟着写在这里的意见一起复制出去。"""
        circle = '<span class="number">%d</span>' % number if number else ""
        return ['<section id="%s" data-where="%s">' % (anchor, title),
                '<div class="section-head">%s<h2>%s</h2></div>' % (circle, title)] + body + ["</section>"]

    def text_section(self, anchor, title, text):
        return self.section(anchor, title, ['<div class="lsc-text-block">%s</div>' % self.rich(text)])

    # ── 首屏 ──

    def hero(self):
        """名字、它做什么、总评、几张数字卡、版本和目录，下面是概览图。1440×900 的窗口里要一屏看全。"""
        report, head = self.report, self.report.head
        lines = ['<header class="hero" id="top" data-where="开头和概览图">',
                 '<div class="lsc-top">',
                 '<div class="lsc-title"><h1>%s <small>评估报告</small></h1><p>%s。</p></div>' % (
                     html.escape(report.name), self.inline(head["做什么"].rstrip("。"))),
                 '<div class="lead">%s</div>' % self.rich(head["总评"], tight=True)]
        lines += self.board() + self.meta() + ["</div>"]
        blocks = report.catalog.blocks
        for group in ([block for block in blocks if block["stage"]], [block for block in blocks if not block["stage"]]):
            lines.append('<div class="lsc-map">')
            for block in group:
                lines += self.row(block)
            lines.append("</div>")
        lines.append(self.fact("%s。%s 评估。" % (head["规模"].rstrip("。"), head["评估日期"].rstrip("。"))))
        return lines + self.score_tip() + ["</header>"]

    def meta(self):
        """版本、第几次出、目录，一项一行。宽屏时排在名字右边，窄屏时在数字卡下面。"""
        folder = self.report.head["目录"]
        # 给别人看的报告里，这一项的内容写成「目录 `名字`」，前面已经有名称了，不写两遍。
        rows = [("版本", self.report.head["版本"].rstrip("。")), ("报告", self.stamp), ("目录", folder[3:] if folder.startswith("目录 ") else folder)]
        return ['<dl class="lsc-meta" data-no-annotate>'] + [
            '<div><dt>%s</dt><dd title="%s">%s</dd></div>' % (name, self.plain(text), self.inline(text)) for name, text in rows] + ["</dl>"]

    def plain(self, text):
        """悬停时看的全文，放在 title 里。"""
        return html.escape(" ".join(rich.replace_refs(text, self.report.number_of).replace("`", "").split()))

    def fact(self, text):
        """一行小字，放不下就截断，悬停看全文。"""
        return '<div class="lsc-fact" title="%s">%s</div>' % (self.plain(text), self.inline(text))

    def board(self):
        """总评一张大的，旁边是各级意见和要点的数。都是数出来的，不让人在上面写意见。

        开场动画的章和格子落到这几张卡上，按 lsc-stat 的先后认：总评、三个级别、要点。
        """
        report = self.report
        grade, value = report.head["档次"], scoring.score(report).value
        # 卡片上不写它是什么，读屏软件靠 aria-label 读出来。
        lines = ['<div class="lsc-board" data-no-annotate>',
                 '<div class="lsc-stat lsc-stat-grade %s" role="group" aria-label="总评：%s，参考分 %d"><b>%s</b>%s'
                 '<i class="lsc-scale" style="--at: %d%%"></i></div>' % (
                     source.GRADE_KINDS[grade].css, grade, value, grade, self.score(value), value)]
        for name, kind in source.KINDS.items():
            items = report.items_of_kind(kind)
            inside = '<b>%d</b><span class="lsc-tag %s">%s</span>' % (len(items), kind.css, name)
            happened = report.happened_of_kind(kind)
            if happened is not None:
                inside += "<small>%s %d</small>" % (source.HAPPENED, happened)
            if items:
                lines.append('<a class="lsc-stat %s" href="#%s" title="看第一条%s的意见">%s</a>' % (kind.css, items[0].anchor, name, inside))
            else:
                lines.append('<div class="lsc-stat lsc-zero">%s</div>' % inside)
        return lines + self.points_stat() + ["</div>"]

    @staticmethod
    def score(value):
        """总评卡片里的参考分，后面跟一个问号，点开看算法。"""
        return ('<span class="lsc-score"><b>%d</b> 分<button type="button" class="lsc-help" aria-label="参考分怎么算" aria-expanded="false" '
                'aria-controls="score-tip">?</button></span>' % value)

    def score_tip(self):
        """问号打开的算法。这次的算式和规则数在报告最后。"""
        rows = "".join("<dt>%s</dt><dd>%s</dd>" % row for row in scoring.rules_text(len(self.report.catalog.rules)))
        return ['<div class="lsc-tip" id="score-tip" data-no-annotate hidden><b>参考分怎么算</b><dl>%s</dl><p>%s</p><p>%s</p>'
                '<p><a href="#score">看这次的算式和规则数</a></p></div>' % (rows, scoring.ABOUT_LEVELS, scoring.CAUTION)]

    def rule_counts(self):
        """每一块有几条规则，三种状态各几条，下面写这次的参考分怎么算出来的。都是算出来的，不让人在上面写意见。"""
        lines = ['<div class="lsc-tally" id="score" data-no-annotate>', "<table><thead><tr>%s</tr></thead><tbody>" % "".join(
            "<th>%s</th>" % name for name in ("块", "规则") + scoring.STATES)]
        lines += ["<tr><td>%s</td>%s</tr>" % (title, "".join("<td>%d</td>" % number for number in numbers))
                  for title, numbers in scoring.rows(self.report)]
        return lines + ["</tbody></table>", "<p>%s</p>" % scoring.this_time_text(scoring.score(self.report)), "<p>%s</p>" % scoring.CAUTION, "<p>%s</p>" % scoring.ABOUT_LEVELS, "</div>"]

    def points_stat(self):
        """要点那张卡：总数，好、有问题、没查各几个，下面一条按比例分段的细条。"""
        groups = self.report.points_by_state()
        numbers = to_markdown.point_numbers(self.report)
        parts = []
        for name in ("好", "有问题", "没查"):
            text = "%s <b>%d</b>" % (name, numbers[name])
            unchecked = groups[page_tools.UNCHECKED]
            if name == "没查" and unchecked:
                parts.append('<a href="#why-%s" title="看为什么没查">%s</a>' % (unchecked[0]["id"], text))
            else:
                parts.append("<span>%s</span>" % text)
        bar = "".join('<i class="%s" style="flex-grow: %d" title="%s %d"></i>' % (kind.css, len(points), kind.name, len(points))
                      for kind, points in groups.items() if points)
        return ['<div class="lsc-stat lsc-stat-points">', "<b>%d</b><span>个要点</span>" % numbers["要点"],
                '<div class="lsc-split">%s</div>' % "".join(parts), '<div class="lsc-bar">%s</div>' % bar, "</div>"]

    def row(self, block):
        """概览图的一行。卡片上只有名字和数字，细的在下面各节。"""
        # 行名只是标题：第几级、叫什么。有几条要处理看右边的卡片。
        lines = ['<div class="lsc-row">', '<div class="lsc-row-name"><b>%s</b></div>' % (
            "<br>".join(filter(None, (block["stage"], block["name"])))),
            '<div class="lsc-cards">']
        for point in block["points"]:
            kind = self.report.state(point["name"])
            words = self.counts(point["name"]) or ("✓ 好" if kind is page_tools.GOOD else kind.name)
            # 有问题的跳到它的标题条，没查的跳到写原因的地方。
            target = "part-" if self.report.counts(point["name"]) else "why-" if kind is page_tools.UNCHECKED else ""
            inside = 'class="lsc-card %s"' % kind.css, point["name"], words
            if target:
                lines.append('<a href="#%s%s" %s><b>%s</b><span>%s</span></a>' % ((target, point["id"]) + inside))
            else:
                lines.append("<div %s><b>%s</b><span>%s</span></div>" % inside)
        return lines + ["</div>", "</div>"]

    def counts(self, point):
        """「严重 1 · 一般 2」，数字放大。"""
        return " · ".join('%s <i class="lsc-count">%d</i>' % (kind.name, count) for kind, count in self.report.counts(point))

    # ── 六节 ──

    def block(self, block, number):
        """先列有问题的要点，再列这一块的意见。意见按级别排，会跨要点，所以不夹在要点中间。"""
        report = self.report
        lines = ['<p class="lead">%s</p>' % block["about"]]
        for point in block["points"]:
            items, also = report.items_of(point["name"]), report.also_of(point["name"])
            if not items and not also:
                continue
            lines += ['<div class="lsc-part-head %s" id="part-%s" data-lsc="part-%s"><b>%s</b>%s</div>' % (
                          report.state(point["name"]).css, point["id"], point["id"], point["name"], self.counts(point["name"])),
                      '<p class="lsc-checks">查什么：%s<a href="#point-%s">看规则</a></p>' % (point["checks"], point["id"])]
            if items:
                lines.append('<p class="lsc-checks">意见：%s</p>' % "、".join('<a href="#%s">%s</a>' % (item.anchor, item.number) for item in items))
            if also:
                lines.append('<p class="lsc-checks">也和这个要点有关：%s</p>' % "、".join(
                    '<a href="#%s">%s %s</a>' % (item.anchor, item.number, self.inline(item.title)) for item in also))
        for item in report.items_of_block(block):
            lines += self.item(item)
        lines += self.rest(block)
        return self.section("block-%d" % number, catalogs.block_title(block), lines, number)

    def rest(self, block):
        """这一块的最后：没有问题的要点，和查到哪为止。没查的要点有锚点，概览图的卡链到这里。"""
        report = self.report
        clean = to_markdown.clean_points(report, block)
        lines = ['<div class="lsc-rest">']
        if clean:
            names = "、".join('<a href="#point-%s">%s</a>' % (point["id"], point["name"]) for point in clean)
            lines.append("<p>%s</p>" % to_markdown.clean_sentence(report, block, names))
        this_time = []
        for points, said in to_markdown.unchecked_groups(report, block):
            names = "、".join('<b id="why-%s">%s</b>' % (point["id"], point["name"]) for point in points)
            marks = " ".join("why-" + point["id"] for point in points)
            this_time.append("<li%s>%s%s</li>" % (
                ' data-lsc="%s"' % marks if points else "", names + "：" if points else "", self.inline(said)))
        lines += ['<div class="lsc-bounds">'] + self.listed(to_markdown.THIS_TIME, this_time or ["<li>没有。</li>"])
        harmless = ["<li>%s：%s</li>" % ("、".join(names), self.inline(said)) for names, said in to_markdown.harmless_of(report, block)]
        if harmless:
            lines += self.listed(source.HARMLESS, harmless)
        lines += self.listed(to_markdown.NEVER, ["<li>%s</li>" % self.inline(said) for said in block["limits"]])
        if "advice" in block:
            lines.append("<p>%s</p>" % self.inline(block["advice"]))
        return lines + ["</div>", "</div>"]

    @staticmethod
    def listed(title, rows):
        return ["<h4>%s</h4>" % title, "<ul>"] + rows + ["</ul>"]

    def item(self, item):
        report = self.report
        basis = ['<a href="#rule-%s">%s</a>（<code>%s</code>）' % (rule, html.escape(report.catalog.rules[rule]["title"]), rule)
                 for rule in item.rules]
        if item.fields.get("理由"):
            basis.append(self.rich(item.fields["理由"], tight=True))
        fields = [(name, self.rich(item.fields[name], tight=True)) for name in ("这段在管什么", "有什么后果", "证据")]
        point = next(point for block in report.catalog.blocks for point in block["points"] if point["name"] == item.points[0])
        fields += [("要点", '<a href="#part-%s">%s</a>' % (point["id"], point["name"])), ("依据", "；".join(basis)), ("建议", self.rich(item.fields["建议"], tight=True))]
        where = html.escape("%s（源文件里的 %s）" % (item.number, item.name))
        mark = '<span class="tag %s">%s</span>' % ("lsc-happened" if item.happened else "lsc-from-reading", to_markdown.happened_text(item))
        # 缺省收起，只露标题。
        return ['<details class="lsc-item" data-where="%s">' % where,
                '<summary><h3 id="%s" data-lsc="%s"><span class="tag lsc-tag %s">%s</span> %s %s %s</h3></summary>' % (
                    item.anchor, item.anchor, item.kind.css, item.kind.name, mark, item.number, self.inline(item.title)),
                '<div class="lsc-item-body">', cite.item_html(item.cites, report.files, self.whole_file),
                '<ul class="lsc-fields">'] + [
                    "<li><strong>%s：</strong>%s</li>" % field for field in fields] + ["</ul>", "</div>", "</details>"]

    # ── 其余几节 ──

    def good(self):
        rows = ["<li>%s：%s</li>" % (self.inline(to_markdown.place_text(one.places)), self.inline(one.text)) for one in self.report.good]
        if not rows:
            return self.section("good", source.GOOD, ["<p>没有写。</p>"])
        return self.section("good", source.GOOD, [
            '<div class="more"><details><summary>%d 处，展开看</summary><div class="more-body"><ul>' % len(rows)] + rows + [
            "</ul></div></details></div>"])

    def usage(self):
        report = self.report
        names = [name for name in source.RUN_FIELDS if name != source.IS_THIS_VERSION]
        lines = ['<div class="lsc-text-block">%s</div>' % self.rich("%s\n\n%s" % (report.usage_intro, to_markdown.looked_at(report)))]
        for words, runs in to_markdown.usage_groups(report):
            lines += ["<p>%s</p>" % words] if words else []
            lines.append('<div class="scroll"><table class="lsc-runs"><thead><tr>%s</tr></thead><tbody>' % "".join(
                "<th>%s</th>" % name for name in ["哪一次"] + names))
            lines += ["<tr>%s</tr>" % "".join("<td>%s</td>" % self.inline(text) for text in [run.title] + [run.fields[name] for name in names])
                      for run in runs]
            lines.append("</tbody></table></div>")
        if report.usage_notes:
            lines.append('<div class="lsc-text-block lsc-rest">%s</div>' % self.rich(report.usage_notes))
        return self.section("usage", source.USAGE, lines)

    def last(self):
        parts = to_markdown.last_parts(self.report)
        lines = ['<div class="lsc-text-block lsc-rest">%s%s</div>' % ("<h4>%s</h4>" % name if len(parts) > 1 else "", self.rich(text))
                 for name, text in parts]
        return self.section("last", "，和".join(name for name, _ in parts), lines) if parts else []

    def skill_file(self):
        lines = self.report.files.lines(cite.SKILL_FILE)
        cites = [one for item in self.report.items for one in item.cites if one.path == cite.SKILL_FILE]
        body = cite.skill_file_html(lines, cites) if self.whole_file else "<p>%s</p>" % to_markdown.too_long(lines)
        return self.section("skill-file", "SKILL.md 全文", [body])

    def rules(self):
        lines = self.rule_counts()
        for block in self.report.catalog.blocks:
            items = [item for item in self.report.items if any(
                self.report.catalog.rules[rule]["block"] == block["name"] for rule in item.rules)]
            marks = " ".join(tag(item.kind, item.number) for item in items)
            lines += ['<details class="lsc lsc-file lsc-block">',
                      '<summary class="lsc-name"><b>%s</b>%d 个要点，%d 条规则。%s</summary>' % (
                          catalogs.block_title(block), len(block["points"]), len(self.report.catalog.of_block(block)),
                          "这次有意见的：" + marks if items else "这次没有意见")]
            for point in block["points"]:
                kind = self.report.state(point["name"])
                lines.append('<h4 class="lsc-point" id="point-%s" data-lsc="point-%s">%s %s</h4>' % (
                    point["id"], point["id"], point["name"], tag(kind, self.report.state_text(point["name"]))))
                for rule in self.report.catalog.of_point(point["name"]):
                    lines += self.rule(rule, self.report.items_of_rule(rule["id"]))
            lines.append("</details>")
        return self.section("rules", "规则", lines)

    def rule(self, rule, items):
        sources = []
        for one in rule["sources"]:
            text = html.escape("%s，%s" % (one["title"], one["location"]))
            sources.append('<li><a href="%s">%s</a></li>' % (html.escape(one["url"]), text) if one["url"] else "<li>%s</li>" % text)
        css = " " + min((item.kind for item in items), key=page_tools.KINDS.index).css if items else ""
        marks = " " + " ".join(tag(item.kind, item.number, item.anchor) for item in items) if items else ""
        return ['<div class="lsc-rule%s" id="rule-%s" data-lsc="rule-%s">' % (css, rule["id"], rule["id"]),
                "<h5>%s（<code>%s</code>）%s</h5>" % (self.inline(rule["title"]), rule["id"], marks),
                "<p>%s</p>" % self.inline(catalogs.explanation(rule)),
                "<p>%s，最高标「%s」。依据：%s</p>" % tuple(html.escape(rule[key]) for key in ("checked_by", "disposition", "basis")),
                "<ul>"] + sources + ["</ul>", "</div>"]

    def main(self):
        lines = self.hero() + self.text_section("conclusions", source.CONCLUSIONS, self.report.texts[source.CONCLUSIONS])
        for number, block in enumerate(self.report.catalog.blocks, 1):
            lines += self.block(block, number)
        lines += self.good() + self.usage() + self.last() + self.skill_file() + self.rules()
        return "\n".join(lines)


def last_run(page):
    """已有的页面是第几次出的。不是本脚本出的页面返回 None。"""
    match = RUN_RE.search(page)
    return int(match.group(1)) if match else None


def build(report, run, at, source_path, with_intro=True, shared=False):
    """run 是第几次出，at 是出的时间。source_path 写进复制出去的意见里，改报告时知道改哪个文件。

    with_intro 是页面打开时先放一段开场动画。shared 是页面要给别人看，复制出去的意见里只写页面的文件名。
    """
    stamp = to_markdown.stamp_text(run, at)
    attributes = {"data-run": str(run), "data-version": stamp, "data-source": source_path}
    if shared:
        attributes["data-shared"] = "yes"
    return page_tools.page_html(
        "%s 评估报告" % report.name, attributes,
        Builder(report, stamp).main(), intro.parts(report) if with_intro else ("", ""))
