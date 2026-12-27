"""把核对过的内容排成 Markdown 报告。顺序和 checkup_to_page.py 一致。"""
import checkup_catalog as catalogs
import checkup_cite as cite
import checkup_page as page_tools
import checkup_rich as rich
import checkup_score as scoring
import checkup_source as source

KIND_NAMES = tuple(source.KINDS)
THIS_TIME = "这次没查的"
NEVER = "本工具本来就不查的"


def facts(report):
    """被查的是什么，两行。"""
    head = report.head
    return ["被查的是 `%s`：%s。" % (report.name, head["做什么"].rstrip("。")),
            "%s。%s。%s。%s 评估。" % tuple(head[name].rstrip("。") for name in ("目录", "版本", "规模", "评估日期"))]


def point_numbers(report):
    """要点一共几个，好、有问题、没查各几个。"""
    groups = report.points_by_state()
    good, unchecked = len(groups[page_tools.GOOD]), len(groups[page_tools.UNCHECKED])
    total = sum(len(points) for points in groups.values())
    return {"要点": total, "好": good, "有问题": total - good - unchecked, "没查": unchecked}


def numbers_line(report):
    """「建议修改 · 50 分｜严重 1（实际出现过 0）· 一般 8（实际出现过 2）· 待验证 1｜27 个要点：好 17，有问题 6，没查 4」，和页面首屏那排卡片是同一批数。"""
    words = []
    for name, kind in source.KINDS.items():
        happened = report.happened_of_kind(kind)
        words.append("%s %d" % (name, len(report.items_of_kind(kind))) + ("" if happened is None else "（%s %d）" % (source.HAPPENED, happened)))
    kinds = " · ".join(words).replace("） ·", "）·")
    return "**%s · %d 分**｜%s｜%d 个要点：好 %d，有问题 %d，没查 %d" % (
        (report.head["档次"], scoring.score(report).value, kinds) + tuple(point_numbers(report).values()))


def stamp_text(run, at):
    return "第 %d 次出，%s" % (run, at)


def happened_text(item):
    """这条意见的证据是哪来的。"""
    return source.HAPPENED if item.happened else source.FROM_READING


def cell(text):
    return " ".join(text.split()).replace("|", "\\|")


def field(name, text):
    """「- **名称**：内容」，后面的行缩进两格，留在这一条里。"""
    lines = text.split("\n")
    first = "- **%s**：%s" % (name, lines[0])
    if rich.starts_block(lines[0]):
        first, lines = "- **%s**：" % name, ["", ""] + lines
    return "\n".join([first.rstrip()] + [("  " + line).rstrip() for line in lines[1:]])


def rule_names(report, item):
    names = ["%s（`%s`）" % (report.catalog.rules[rule]["title"], rule) for rule in item.rules]
    if item.fields.get("理由"):
        names.append(item.fields["理由"])
    return "；".join(names)


def overview(report):
    lines = ["| 块 | 要点 | 状态 | %s |" % " | ".join(KIND_NAMES), "|%s" % ("---|" * (3 + len(KIND_NAMES)))]
    for block in report.catalog.blocks:
        for index, point in enumerate(block["points"]):
            counts = {kind.name: count for kind, count in report.counts(point["name"])}
            lines.append("| %s | %s | %s | %s |" % (
                "" if index else "**%s**" % catalogs.block_title(block), point["name"], report.state(point["name"]).name,
                " | ".join(str(counts.get(name, "")) for name in KIND_NAMES)))
    return lines + [""]


def rule_counts(report):
    """每一块有几条规则，三种状态各几条，下面写这次的参考分怎么算出来的。"""
    names = ("块", "规则") + scoring.STATES
    lines = ["| %s |" % " | ".join(names), "|%s" % ("---|" * len(names))]
    lines += ["| **%s** | %s |" % (title, " | ".join(map(str, numbers))) for title, numbers in scoring.rows(report)]
    return lines + ["", scoring.this_time_text(scoring.score(report)), "", scoring.CAUTION, "", scoring.ABOUT_LEVELS, ""]


def item_lines(report, item):
    lines = ["#### %s %s（%s）：%s" % (item.number, item.kind.name, happened_text(item), item.title), ""]
    for fragment in cite.fragments(item.cites, report.files):
        lines += cite.fragment_markdown(fragment, report.files.lines(fragment.path))
    for name in ("这段在管什么", "有什么后果", "证据"):
        lines.append(field(name, item.fields[name]))
    return lines + [field("要点", item.points[0]), field("依据", rule_names(report, item)), field("建议", item.fields["建议"]), ""]


def clean_points(report, block):
    """这一块里没有问题、也查过的要点。"""
    return [point for point in block["points"] if report.state(point["name"]) is page_tools.GOOD]


def unchecked_groups(report, block):
    """这次没查的：[([要点], 说明)]。原因相同的要点放一起；要点是空的，说的是这一块里的一部分。"""
    groups = {}
    for point in block["points"]:
        if point["name"] in report.unchecked:
            groups.setdefault(report.unchecked[point["name"]], []).append(point)
    return [(points, reason) for reason, points in groups.items()] + [([], said) for said in report.partly[block["name"]]]


def harmless_of(report, block):
    """脚本报了、不用改的，和这一块有关的几条：[([要点或块的名字], 说明)]。"""
    here = {block["name"]} | {point["name"] for point in block["points"]}
    found = [([name for name in names if name in here], said) for names, said in report.harmless]
    return [(names, said) for names, said in found if names]


def clean_sentence(report, block, names):
    """names 是要点名字拼好的一串。整块都没有问题时换一种说法。"""
    words = block.get("clean", "没有发现问题")
    if len(clean_points(report, block)) == len(block["points"]):
        return "这一块查了 %s，都%s。" % (names, words)
    return "%s的：%s。" % (words, names)


def block_lines(report, block, number):
    lines = ["## %d %s" % (number, catalogs.block_title(block)), "", block["about"], ""]
    for point in block["points"]:
        items, also = report.items_of(point["name"]), report.also_of(point["name"])
        if not items and not also:
            continue
        lines += ["### %s（%s）" % (point["name"], report.state_text(point["name"])), "", "查什么：%s" % point["checks"], ""]
        if items:
            lines += ["意见：%s。" % "、".join(item.number for item in items), ""]
        if also:
            lines += ["也和这个要点有关：%s。" % "、".join("%s %s" % (item.number, item.title) for item in also), ""]
    here = report.items_of_block(block)
    if here:
        lines += ["### 意见", ""]
    for item in here:
        lines += item_lines(report, item)
    clean = clean_points(report, block)
    if clean:
        lines += [clean_sentence(report, block, "、".join(point["name"] for point in clean)), ""]
    lines += ["### 查到哪为止", "", "**%s**" % THIS_TIME, ""]
    lines += ["- %s%s" % ("、".join(point["name"] for point in points) + "：" if points else "", said)
              for points, said in unchecked_groups(report, block)] or ["- 没有。"]
    if harmless_of(report, block):
        lines += ["", "**%s**" % source.HARMLESS, ""]
        lines += ["- %s：%s" % ("、".join(names), said) for names, said in harmless_of(report, block)]
    lines += ["", "**%s**" % NEVER, ""] + ["- " + said for said in block["limits"]] + [""]
    return lines + ([block["advice"], ""] if "advice" in block else [])


def runs_table(runs):
    names = [name for name in source.RUN_FIELDS if name != source.IS_THIS_VERSION]
    lines = ["| 哪一次 | %s |" % " | ".join(names), "|%s" % ("---|" * (len(names) + 1))]
    return lines + ["| %s |" % " | ".join(cell(text) for text in [run.title] + [run.fields[name] for name in names]) for run in runs] + [""]


def usage_groups(report):
    """[(这张表前面的话, [Run])]。用的不是这一版的、看不出的，各另列一张。"""
    groups = (("", source.YES), ("下面这几次用的不是这一版，只能参考。", source.NO), ("下面这几次看不出用的是不是这一版，只能参考。", source.NOT_KNOWN))
    return [(words, report.runs_by_version(answer)) for words, answer in groups if report.runs_by_version(answer)]


def looked_at(report):
    text = "看了哪些记录：%s" % report.head[source.RECORDS]
    return text if report.head[source.RESULTS] == source.NONE else "%s\n\n看了哪些评测结果：%s" % (text, report.head[source.RESULTS])


def usage_lines(report):
    lines = ["## %s" % source.USAGE, "", report.usage_intro, "", looked_at(report), ""]
    for words, runs in usage_groups(report):
        lines += ([words, ""] if words else []) + runs_table(runs)
    return lines + ([report.usage_notes, ""] if report.usage_notes else [])


def place_text(places):
    return "、".join("`%s` 第 %s 行" % (path, start if start == end else "%d 到 %d" % (start, end)) for path, start, end in places)


def skill_file_lines(report):
    """SKILL.md 全文，带行号。太长时不放。"""
    lines = report.files.lines(cite.SKILL_FILE)
    out = ["## SKILL.md 全文", ""]
    if len(lines) > cite.WHOLE_FILE_LINES:
        return out + [too_long(lines), ""]
    fence = "`" * max(3, cite.longest_backticks("\n".join(lines)) + 1)
    width = len(str(len(lines)))
    rows = ["%*d | %s" % (width, number, cite.shown(line).expandtabs(4)) for number, line in enumerate(lines, 1)]
    return out + [fence + "text"] + [row.rstrip() for row in rows] + [fence, ""]


def too_long(lines):
    return "共 %d 行，这里不放全文，请看原文件。" % len(lines)


def rules_lines(report):
    """按块的规则数，和全部规则，一条一行。"""
    lines = ["## 规则", ""] + rule_counts(report) + ["检查用到的全部规则。这次有意见的标着编号。", ""]
    for block in report.catalog.blocks:
        lines += ["### %s" % catalogs.block_title(block), ""]
        for point in block["points"]:
            lines += ["#### %s" % point["name"], ""]
            for rule in report.catalog.of_point(point["name"]):
                items = report.items_of_rule(rule["id"])
                mark = "【%s】" % "、".join("%s %s" % (item.number, item.kind.name) for item in items) if items else ""
                lines.append("- %s**%s**（`%s`）：%s%s，最高标「%s」。依据：%s。出处：%s。" % (
                    mark, rule["title"], rule["id"], catalogs.explanation(rule), rule["checked_by"], rule["disposition"], rule["basis"],
                    "；".join(catalogs.source_text(one) for one in rule["sources"])))
            lines.append("")
    return lines


def last_parts(report):
    """最后一节：[(名字, 内容)]。不属于任何一块的没查的，和可以用评测验证的。都没有就不出这一节。"""
    others = "\n".join("- " + said for said in report.partly[source.OTHER])
    return [(name, text) for name, text in (("另外没查的", others), (source.EVALS, report.texts[source.EVALS])) if text]


def build(report, run, at):
    good = ["- %s：%s" % (place_text(one.places), one.text) for one in report.good] or ["没有写。"]
    lines = ["# %s 评估报告" % report.name, ""] + ["- " + line for line in facts(report) + [stamp_text(run, at)]]
    lines += ["", report.head["总评"], "", numbers_line(report), "", "## 概览", ""] + overview(report)
    lines += ["## %s" % source.CONCLUSIONS, "", report.texts[source.CONCLUSIONS], ""]
    for number, block in enumerate(report.catalog.blocks, 1):
        lines += block_lines(report, block, number)
    lines += ["## %s" % source.GOOD, ""] + good + [""] + usage_lines(report)
    parts = last_parts(report)
    if parts:
        lines += ["## %s" % "，和".join(name for name, _ in parts), ""]
        for name, text in parts:
            lines += (["### %s" % name, ""] if len(parts) > 1 else []) + [text, ""]
    lines += skill_file_lines(report) + rules_lines(report)
    # 取出来的原文里没有 [[短名字]] 要换：它们都在代码块里。
    return rich.replace_refs("\n".join(lines), report.number_of).rstrip() + "\n"
