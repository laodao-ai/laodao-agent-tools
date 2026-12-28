"""读报告的源文件：分节、分项、核对，给意见排编号。有一处不对就报错，一次说全。

源文件的写法见 assets/report-template.md。
"""
import collections
import re

import checkup_cite as cite
import checkup_markdown as markdown
import checkup_page as page_tools
import checkup_rich as rich

GRADES = ("非常好", "可以改进", "建议修改")
GRADE_KINDS = dict(zip(GRADES, (page_tools.GOOD, page_tools.SUGGEST, page_tools.MUST)))
KINDS = {kind.name: kind for kind in (page_tools.MUST, page_tools.SUGGEST, page_tools.VERIFY)}

RECORDS, RESULTS = "运行记录", "评测结果"
CASES, NEIGHBOURS = "题库", "同目录的别的 Skill"
# 有记录，而且至少一次写着是这一版。别的版本用得好不好，说明不了这一版。
OWN_USES = "这一版的使用"
# 这一版在两家以上的 Agent 里用过。只在一家用过，说明不了别家。
SEVERAL_AGENTS = "几家 Agent 的使用"
ONLY_ONE_AGENT = "这一版只在 %s 里用过"
ONLY_OTHERS = "运行记录里没有一次确定用的是这一版，要等这一版用过"
# 规则和要点的 needs 里能写的材料。运行记录和评测结果看源文件开头，题库看被查的目录。
# 一份报告只讲一个 Skill，最后一样总是没有。
MATERIALS = (RECORDS, OWN_USES, SEVERAL_AGENTS, RESULTS, CASES, NEIGHBOURS)
HEAD_FIELDS = ("档次", "总评", "做什么", "目录", "版本", "规模", RECORDS, RESULTS, "评估日期")
HEAD_OPTIONAL = (RESULTS,)
# 开头这两栏先写有或没有，后面跟标点再写细节。
HAVE, NONE = "有", "没有"
MATERIAL_RE = re.compile(r"(%s|%s)(?:[：:，,。；;、（(\n]|$)" % (NONE, HAVE))
ITEM_FIELDS = ("级别", "依据", "理由", "原文", "证据原文", "这段在管什么", "有什么后果", "证据", "实际出现过", "建议")
ITEM_OPTIONAL = ("理由", "证据原文")
# 「实际出现过」写是或否，报告上标的字。
HAPPENED, FROM_READING = "实际出现过", "读出来的"
YES, NO = "是", "否"
# 「是这一版」还能写看不出，和 runs.py 分的三类对得上。
IS_THIS_VERSION, NOT_KNOWN = "是这一版", "看不出"
# 「该用没用」的证据在没用上它的会话里，这时开头的运行记录照实写着没有。
MISSED_RULE = "missed-trigger"
RUN_FIELDS = ("Agent", "让它做什么", "做成了没有", "用时", "写了多少", "读了多少", "出了什么状况", IS_THIS_VERSION)
NOTES = "说明"

CONCLUSIONS, ITEMS, UNCHECKED, HARMLESS, GOOD, USAGE, EVALS = SECTIONS = (
    "结论", "意见", "没查的", "脚本报了、不用改的", "做得好的", "实际用起来怎么样", "可以用评测验证的")
MUST_HAVE_TEXT = (CONCLUSIONS, USAGE)
# 「没查的」里不属于任何一块的，开头写它。
OTHER = "其他"

HEADING_RE = re.compile(r"^(#{1,3})[ \t]+(.*?)[ \t]*$")
PLACEHOLDER_RE = re.compile(r"^<[^<>]+>$")

Good = collections.namedtuple("Good", "places text")
Run = collections.namedtuple("Run", "title fields")


class SourceError(Exception):
    pass


class Item:
    """一条意见。points 的第一个是它归到的要点，其余是它另外碰到的。"""

    def __init__(self, name, title, order):
        self.name, self.title, self.order = name, title, order
        self.kind, self.rules, self.points, self.cites, self.fields = None, [], [], [], {}
        self.number = ""

    @property
    def happened(self):
        """这个毛病在运行记录或评测结果里出现过，不是只从文件里读出来的。"""
        return self.fields[HAPPENED] == YES

    @property
    def anchor(self):
        return "item-" + self.number.replace(".", "-")


class Report:
    """核对过的内容。items 按编号排好。"""

    def __init__(self, catalog, files):
        self.catalog, self.files = catalog, files
        self.name, self.head, self.items = "", {}, []
        self.texts = {}
        # 这次有哪几样材料，MATERIALS 里的名字。
        self.materials = []
        # {要点: 原因}。整个要点都没查的才在这里。
        self.unchecked = collections.OrderedDict()
        # 其中源文件里明写了没查的，不含由材料推出来的。
        self.written_unchecked = set()
        # {块: [没查的内容]}，不属于任何一块的放在 OTHER 下面。
        self.partly = collections.defaultdict(list)
        # [([块或要点], 说明)]。脚本报了、这里不用改的。
        self.harmless = []
        self.good, self.runs, self.usage_intro, self.usage_notes = [], [], "", ""

    def items_of(self, point):
        """归到这个要点的意见。"""
        return [item for item in self.items if item.points[0] == point]

    def items_of_block(self, block):
        """归到这一块的意见，按编号排，不按要点分开。"""
        points = {point["name"] for point in block["points"]}
        return [item for item in self.items if item.points[0] in points]

    def also_of(self, point):
        """归在别的要点、也碰到这个要点的意见。"""
        return [item for item in self.items if point in item.points[1:]]

    def items_of_rule(self, rule_id):
        return [item for item in self.items if rule_id in item.rules]

    def has_material(self, checked):
        """checked 是规则或要点。它要的材料有一样就行，没写要什么的只看文件就能查。"""
        return "needs" not in checked or any(need in self.materials for need in checked["needs"])

    def items_of_kind(self, kind):
        """这一级别的意见，按编号排。一条意见碰到几个要点也只算一条。"""
        return [item for item in self.items if item.kind is kind]

    def happened_of_kind(self, kind):
        """这一级别的意见里，实际出现过几条。待验证的不数，返回 None。"""
        return None if kind is page_tools.VERIFY else sum(item.happened for item in self.items_of_kind(kind))

    def points_by_state(self):
        """{状态: [要点]}，五种状态都有，从重到轻。有问题的要点按它最重的意见算。"""
        groups = {kind: [] for kind in tuple(KINDS.values()) + (page_tools.UNCHECKED, page_tools.GOOD)}
        for block in self.catalog.blocks:
            for point in block["points"]:
                groups[self.state(point["name"])].append(point)
        return groups

    def counts(self, point):
        """[(级别, 几条)]，从重到轻，没有的不列。"""
        here = [item.kind for item in self.items_of(point) + self.also_of(point)]
        return [(kind, here.count(kind)) for kind in KINDS.values() if kind in here]

    def state(self, point):
        counts = self.counts(point)
        if counts:
            return counts[0][0]
        return page_tools.UNCHECKED if point in self.unchecked else page_tools.GOOD

    def state_text(self, point):
        return " · ".join("%s %d" % (kind.name, count) for kind, count in self.counts(point)) or self.state(point).name

    def number_of(self, name):
        return next(item.number for item in self.items if item.name == name)

    def runs_by_version(self, answer):
        """「是这一版」写着 answer 的那几次使用。"""
        return [run for run in self.runs if run.fields[IS_THIS_VERSION] == answer]

    def each_text(self, change, items=None):
        """源文件里写的每一段文字，换成 change(哪一节, 在哪, 文字) 返回的。开头那几项，「哪一节」给的是这一项的名字。"""
        for name, text in self.head.items():
            self.head[name] = change(name, "开头", text)
        for name, text in self.texts.items():
            self.texts[name] = change(name, "「%s」" % name, text)
        for item in self.items if items is None else items:
            where = "意见 %s" % item.name
            item.title = change(ITEMS, where, item.title)
            for name, text in item.fields.items():
                item.fields[name] = change(ITEMS, where, text)
        for name, text in self.unchecked.items():
            self.unchecked[name] = change(UNCHECKED, "「%s」" % UNCHECKED, text)
        for name, texts in self.partly.items():
            self.partly[name] = [change(UNCHECKED, "「%s」" % UNCHECKED, text) for text in texts]
        self.harmless = [(names, change(HARMLESS, "「%s」" % HARMLESS, text)) for names, text in self.harmless]
        self.good = [one._replace(text=change(GOOD, "「%s」" % GOOD, one.text)) for one in self.good]
        self.usage_intro = change(USAGE, "「%s」" % USAGE, self.usage_intro)
        self.usage_notes = change(USAGE, "「%s」" % USAGE, self.usage_notes)
        self.runs = [Run(change(USAGE, "使用 %s" % run.title, run.title), {
            name: change(USAGE, "使用 %s" % run.title, text) for name, text in run.fields.items()}) for run in self.runs]


# ── 分节和分项 ──

def split_headings(text):
    """按标题切开，代码块里的不算。返回 [(级, 标题, 行号, 内容)]，第一段的级是 0。"""
    lines = text.split("\n")
    parts = [[0, "", 1, []]]
    for number, prose in markdown.prose_lines(text):
        line = lines[number - 1]
        match = HEADING_RE.match(prose)
        if match:
            parts.append([len(match.group(1)), match.group(2), number, []])
        elif not re.match(r"^<!--.*-->\s*$", line):  # 模板里的提示
            parts[-1][3].append(line)
    return [(level, title, number, "\n".join(body).strip("\n")) for level, title, number, body in parts]


class Reader:
    def __init__(self, text, catalog, files, has_cases):
        self.catalog, self.files, self.has_cases, self.problems = catalog, files, has_cases, []
        # 有不认识的块或要点。报错时在最后列一次能写哪些。
        self.unknown_names = False
        self.report = Report(catalog, files)
        self.parts = split_headings(text.lstrip("\ufeff").replace("\r\n", "\n"))

    def problem(self, where, words):
        self.problems.append("%s：%s" % (where, words))

    def fields(self, text, names, optional, where):
        """「名称：内容」。内容可以有很多行，到下一个名称为止，代码块里的不算。"""
        found, current, stray = {}, None, []
        starts = re.compile(r"^(%s)[：:][ \t]*(.*)$" % "|".join(sorted(names, key=len, reverse=True)))
        lines = text.split("\n")
        for number, prose in markdown.prose_lines(text):
            match = starts.match(prose)
            if match:
                current = match.group(1)
                if current in found:
                    self.problem(where, "「%s」写了两次" % current)
                found[current] = [lines[number - 1][match.start(2):]]
            elif current:
                found[current].append(lines[number - 1])
            elif lines[number - 1].strip():
                stray.append(lines[number - 1].strip())
        if stray:
            self.problem(where, "这一行不知道是哪一项：%s" % stray[0][:40])
        result = {name: "\n".join(body).strip() for name, body in found.items()}
        for name in names:
            value = result.get(name, "")
            if not value and (name not in optional or name in result):
                self.problem(where, "「%s」%s" % (name, "是空的" if name in result else "没写"))
            elif PLACEHOLDER_RE.match(value):
                self.problem(where, "「%s」还是模板里的占位" % name)
        return result

    def read(self):
        self.read_head()
        sections = self.sections()
        items = [part for part in sections[ITEMS] if part[0] == 3]
        self.read_items(items)
        self.read_unchecked(sections[UNCHECKED][0][3])
        self.report.harmless = self.placed(sections[HARMLESS][0][3], HARMLESS)
        self.read_good(sections[GOOD][0][3])
        self.read_usage(sections[USAGE])
        self.say_what_is_missing()
        for name in (CONCLUSIONS, EVALS):
            self.report.texts[name] = sections[name][0][3].strip()
        for name in MUST_HAVE_TEXT:
            if sections[name][0][2] and not any(body.strip() for _, _, _, body in sections[name]):
                self.problem("「%s」" % name, "没写内容")
        if self.report.head.get("档次") not in GRADES + (None, ""):
            self.problem("开头", "「档次」只能是：%s" % "｜".join(GRADES))
        elif self.report.head.get("档次") != GRADES[-1] and any(item.kind is page_tools.MUST for item in self.report.items):
            self.problem("开头", "有严重的意见，「档次」要写「%s」" % GRADES[-1])
        self.check_refs()
        if self.problems:
            lines = ["源文件有 %d 处不对：" % len(self.problems)] + ["- " + text for text in self.problems]
            raise SourceError("\n".join(lines + ([""] + self.catalog.names_text() if self.unknown_names else [])))
        return self.report

    def read_head(self):
        tops = [part for part in self.parts if part[0] == 1]
        if len(tops) != 1 or not tops[0][1]:
            self.problem("开头", "要有一个「# <Skill 名>」，现在有 %d 个" % len(tops))
            return
        if self.parts[0][3].strip():
            self.problem("开头", "「# <Skill 名>」前面不能有内容")
        self.report.name = tops[0][1].strip("`")
        if PLACEHOLDER_RE.match(self.report.name):
            self.problem("开头", "Skill 名还是模板里的占位")
        self.report.head = self.fields(tops[0][3], HEAD_FIELDS, HEAD_OPTIONAL, "开头")
        self.report.head.setdefault(RESULTS, NONE)
        for name, example in ((RECORDS, "%s：Claude Code 2 份" % HAVE), (RESULTS, "%s：3 道题，各 3 次" % HAVE)):
            said = self.report.head.get(name, "")
            if said and not PLACEHOLDER_RE.match(said) and not MATERIAL_RE.match(said):
                self.problem("开头", "「%s」要以「有」或「没有」开头，后面跟标点，例如「%s」「%s：找过，没找到」" % (name, example, NONE))

    def sections(self):
        """{节名: [这一节，和它下面的 ###]}。少了哪一节就补一个空的，后面的核对照常走。"""
        found, current = collections.OrderedDict(), None
        for part in self.parts:
            level, title, number, _ = part
            if level == 1 or level == 0:
                current = None
            elif level == 2:
                current = title
                if title not in SECTIONS:
                    self.problem("第 %d 行" % number, "没有「%s」这一节，只能是：%s" % (title, "、".join(SECTIONS)))
                elif title in found:
                    self.problem("第 %d 行" % number, "「%s」写了两次" % title)
                found[title] = [part]
            elif current not in (ITEMS, USAGE):
                self.problem("第 %d 行" % number, "「%s」这里不能用 ### 标题" % title)
            else:
                found[current].append(part)
        for name in SECTIONS:
            if name not in found:
                self.problem("「%s」" % name, "缺这一节。没有内容也要留着标题")
        if found.get(ITEMS) and found[ITEMS][0][3].strip():
            self.problem("「意见」", "第一条意见前面不能有内容")
        return {name: found.get(name) or [(2, name, 0, "")] for name in SECTIONS}  # 行号 0 表示缺这一节

    # ── 意见 ──

    def read_items(self, parts):
        seen = set()
        for order, (_, heading, number, body) in enumerate(parts):
            match = re.match(r"^([^：:\[\]`]+)[：:]\s*(.+)$", heading)
            if not match or not match.group(1).strip():
                self.problem("第 %d 行" % number, "意见的标题要写成「### <短名字>：<标题>」，短名字里不能有方括号和反引号")
                continue
            item = Item(rich.ref_name(match.group(1)), match.group(2), order)
            where = "意见 %s" % item.name
            if item.name in seen:
                self.problem(where, "短名字重复了")
            seen.add(item.name)
            # 「实际出现过」没写时由 read_happened 说，那里写明能写什么。
            item.fields = self.fields(body, ITEM_FIELDS, ITEM_OPTIONAL + (HAPPENED,), where)
            self.read_basis(item, where)
            self.read_kind(item, where)
            self.read_happened(item, where)
            for field, evidence in (("原文", False), ("证据原文", True)):
                item.cites += [cite.Cite(*place, evidence=evidence) for place in self.places(item.fields.get(field, ""), where, field)]
            self.report.items.append(item)
        self.number_items()

    def read_basis(self, item, where):
        """依据是规则编号，几条用顿号隔开。没有对应的规则时写要点的名字，再写「理由」。"""
        for name in split_names(item.fields.get("依据", "")):
            if name in self.catalog.rules:
                item.rules.append(name)
                point = self.catalog.rules[name]["point"]
            elif self.catalog.name_of(name) in self.catalog.points:
                point = self.catalog.name_of(name)
            else:
                self.unknown_names = True
                self.problem(where, "「依据」里没有这条规则或要点：%s。规则编号运行 rules.py 看，不能写块" % name)
                continue
            if point not in item.points:
                item.points.append(point)
        if item.points and not item.rules and not item.fields.get("理由"):
            self.problem(where, "「依据」没写规则编号，要写「理由」")

    def read_kind(self, item, where):
        name = item.fields.get("级别", "")
        item.kind = KINDS.get(name)
        if name and item.kind is None and not PLACEHOLDER_RE.match(name):
            self.problem(where, "「级别」只能是：%s" % "｜".join(KINDS))
        if item.kind is None or not item.rules:
            return
        highest = min((KINDS[self.catalog.rules[rule]["disposition"]] for rule in item.rules), key=page_tools.KINDS.index)
        if page_tools.KINDS.index(item.kind) < page_tools.KINDS.index(highest):
            self.problem(where, "依据的规则最高只能标「%s」，写成了「%s」" % (highest.name, item.kind.name))

    def read_happened(self, item, where):
        """证据是实际出现过的，还是读出来的。没有记录和评测结果时，只有「该用没用」的可以是出现过的。"""
        said = item.fields.setdefault(HAPPENED, "")
        if said not in (YES, NO):
            self.problem(where, "「%s」要写是或否：在运行记录或评测结果里出现过的写是，读文件得出的写否" % HAPPENED)
        elif said == YES and not self.given() and not self.is_about_missing(item):
            self.problem(where, "「%s」写了是，但开头的「%s」和「%s」都是没有。只有说它该用没用的意见可以这样写，依据的第一条写 %s" % (
                HAPPENED, RECORDS, RESULTS, MISSED_RULE))

    def is_about_missing(self, item):
        """这条意见说的是该用它的时候没用上：它归到的要点就是 missed-trigger 那个。"""
        return item.points[:1] == [self.catalog.rules[MISSED_RULE]["point"]]

    def given(self):
        """开头写着有的材料：运行记录、评测结果。"""
        said = {name: MATERIAL_RE.match(self.report.head.get(name, "")) for name in (RECORDS, RESULTS)}
        return [name for name, match in said.items() if match and match.group(1) == HAVE]

    def places(self, text, where, field):
        found = []
        for raw in split_places(text):
            try:
                found.append(self.files.place(raw))
            except cite.CiteError as error:
                self.problem(where, "「%s」的 %s 取不出来，%s" % (field, raw, error))
        return found

    def number_items(self):
        """先按块，再按级别从重到轻，同级的照源文件里的先后。编号是 <第几块>.<第几条>。"""
        report, listed = self.report, []
        ready = [item for item in report.items if item.points and item.kind]
        for block_number, block in enumerate(self.catalog.blocks, 1):
            points = {point["name"] for point in block["points"]}
            here = [item for item in ready if item.points[0] in points]
            here.sort(key=lambda item: (page_tools.KINDS.index(item.kind), item.order))
            for index, item in enumerate(here, 1):
                item.number = "%d.%d" % (block_number, index)
                for cite_index, one in enumerate(item.cites, 1):
                    one.number, one.index = item.number, cite_index
                    one.kind = page_tools.EVIDENCE if one.evidence else item.kind
            listed += here
        self.all_items = list(report.items)
        report.items = listed

    def check_refs(self):
        """[[短名字]] 指的意见要存在。"""
        names = {item.name for item in self.all_items}

        def check(_, where, text):
            for name in rich.refs(text):
                if name not in names:
                    self.problem(where, "[[%s]] 没有这条意见" % name)
            for name in rich.broken_refs(text):
                self.problem(where, "[[%s]] 折成了两行，要写在一行里" % name)
            return text
        self.report.each_text(check, self.all_items)

    # ── 其余几节 ──

    def bullets(self, text, name):
        """列表的每一条，折行的接起来。"""
        found = []
        for line in text.split("\n"):
            if re.match(r"^[-*] ", line):
                found.append(line[2:].strip())
            elif line.strip() and not found:
                self.problem("「%s」" % name, "要写成列表，这一行不是：%s" % line.strip()[:40])
            elif line.strip():
                found[-1] = rich.joined([found[-1], line])
        return found

    def placed(self, text, section, extra=()):
        """「- <块或要点>、<…>：<内容>」，返回 [([名字], 内容)]。名字不认识的报错。"""
        found = []
        for line in self.bullets(text, section):
            names, _, said = line.partition("：")
            names = split_names(names)
            known = {name: name if name in extra else self.catalog.name_of(name) for name in names}
            unknown = [name for name in names if not known[name]]
            if not said.strip() or not names:
                self.problem("「%s」" % section, "要写成「- <块或要点>：<内容>」，这一条不是：%s" % line[:40])
            elif unknown:
                self.unknown_names = True
                self.problem("「%s」" % section, "没有这个块或要点：%s%s" % (
                    "、".join(unknown), "。不属于任何一块的，开头写「%s：」" % OTHER if extra else ""))
            else:
                # 同一块用两种写法各写一次，只算一次。
                found.append((list(dict.fromkeys(known.values())), said.strip()))
        return found

    def read_unchecked(self, text):
        """开头写要点，是整个要点都没查；写块的名字，是这一块里有一部分没查。"""
        for names, said in self.placed(text, UNCHECKED, (OTHER,)):
            for name in names:
                if name in self.catalog.points:
                    self.report.unchecked[name] = said
                    self.report.written_unchecked.add(name)
                else:
                    self.report.partly[name].append(said)

    def say_what_is_missing(self):
        """有的要点要有运行记录或评测结果才能查。没有材料、又没有意见的，算没查，不算好；写明要什么才能查。
        记录都不是这一版的，也算没有材料。"""
        report = self.report
        have = self.given()
        own = RECORDS in have and bool(report.runs_by_version(YES))
        used_in = list(dict.fromkeys(run.fields["Agent"].strip() for run in report.runs_by_version(YES)))
        report.materials = (have + ([OWN_USES] if own else []) + ([SEVERAL_AGENTS] if own and len(used_in) > 1 else [])
                            + ([CASES] if self.has_cases else []))
        for block in self.catalog.blocks:
            for point in block["points"]:
                name = point["name"]
                if "needs" not in point:
                    continue
                if not report.has_material(point) and not report.counts(name):
                    of_this_version = {OWN_USES, SEVERAL_AGENTS} & set(point["needs"])
                    if own and of_this_version:
                        why = ONLY_ONE_AGENT % used_in[0]
                    else:
                        why = ONLY_OTHERS if RECORDS in have and of_this_version else point["missing"]
                    report.unchecked.setdefault(name, why)
                if name in report.unchecked:
                    report.unchecked[name] = "%s。%s" % (report.unchecked[name].rstrip("。"), point["to_check"])
                elif "only_records" in point and have == [RECORDS]:
                    report.partly[block["name"]].append(point["only_records"])

    def read_good(self, text):
        for line in self.bullets(text, GOOD):
            places, _, said = line.partition("：")
            if not said.strip():
                self.problem("「%s」" % GOOD, "要写成「- <文件>:<行>：<好在哪>」，这一条不是：%s" % line[:40])
                continue
            self.report.good.append(Good(self.places(places, "「%s」" % GOOD, "位置"), said.strip()))

    def read_usage(self, parts):
        self.report.usage_intro = parts[0][3].strip()
        for _, title, _, body in parts[1:]:
            if title == NOTES:
                self.report.usage_notes = body.strip()
                continue
            fields = self.fields(body, RUN_FIELDS, (), "使用 %s" % title)
            said = fields.setdefault(IS_THIS_VERSION, "")
            if said and not PLACEHOLDER_RE.match(said) and said not in (YES, NO, NOT_KNOWN):
                self.problem("使用 %s" % title, "「%s」只能写是、否或看不出" % IS_THIS_VERSION)
            self.report.runs.append(Run(title, fields))


def split_names(text):
    return [part.strip(" `") for part in re.split(r"[,，、\n]", text) if part.strip(" `")]


def split_places(text):
    return [part for part in re.split(r"[,，、\s]+", text.replace("`", "")) if part]


def read(text, catalog, files, has_cases):
    """has_cases：被查的目录里有没有题库。"""
    return Reader(text, catalog, files, has_cases).read()
