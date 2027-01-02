"""读报告的源文件：分节、分项、核对，给意见排编号。有一处不对就报错，一次说全。

源文件的写法见 assets/report-template.md。
"""
import collections
import re

import checkup.report.cite as cite
import checkup.base.markdown as markdown
import checkup.report.page as page_tools
import checkup.report.rich as rich

GRADES = ("非常好", "可以改进", "建议修改")
GRADE_KINDS = dict(zip(GRADES, (page_tools.GOOD, page_tools.SUGGEST, page_tools.MUST)))
KINDS = {kind.name: kind for kind in (page_tools.MUST, page_tools.SUGGEST, page_tools.VERIFY)}

RECORDS, RESULTS, EVAL_VERSION = "运行记录", "评测结果", "评测版本"
CURRENT_EVAL, OLD_EVAL = "本版", "旧版"
# 有记录，而且至少一次写着是这一版。别的版本用得好不好，说明不了这一版。
OWN_USES = "这一版的使用"
ONLY_OTHERS = "运行记录里没有一次确定用的是这一版，要等这一版用过"
# 规则和要点的 needs 里能写的材料。
MATERIALS = (RECORDS, OWN_USES, RESULTS)
HEAD_OPTIONAL = (RESULTS, EVAL_VERSION, "记录范围", "旧报告", "试用建议", "样本类型", "统计任务", "统计时段", "纳入条件")
HEAD_FIELDS = ("档次", "总评", "做什么", "目录", "版本", "规模", RECORDS, "评估日期") + HEAD_OPTIONAL
# 开头这两栏先写有或没有，后面跟标点再写细节。
HAVE, NONE = "有", "没有"
MATERIAL_RE = re.compile(r"(%s|%s)(?:[：:，,。；;、（(\n]|$)" % (NONE, HAVE))
IDENTITY = ("对应任务", "触发条件", "错误行为")
DETAILS = IDENTITY + ("这段在管什么", "有什么后果", "证据", "复验方法")
ITEM_OPTIONAL = ("理由", "证据原文", "复验方法") + IDENTITY
ITEM_FIELDS = ("级别", "依据", "原文", "这段在管什么", "有什么后果", "证据", "实际出现过", "建议") + ITEM_OPTIONAL
# 「实际出现过」写是或否，报告上标的字。
HAPPENED, FROM_READING = "实际出现过", "读出来的"
YES, NO = "是", "否"
# 「是这一版」还能写看不出，和 runs.py 分的三类对得上。
IS_THIS_VERSION, NOT_KNOWN = "是这一版", "看不出"
# 旧稿只有「评测结果」。只认开头明确肯定本版的写法，提到本版可能是在说没有本版结果。
CURRENT_EVAL_RE = re.compile(r"^(?:本版|这一?版|当前版本?)(?:的?(?:同题对照|评测结果|评测|有效评测|有效|对照|实测))?(?:[\s\d：:，,。；;、（）()]|$)")
OLD_EVAL_RE = re.compile(r"旧版|老版|上一版|历史版本?|旧评测")
UNCERTAIN_EVAL_RE = re.compile(
    r"看不出|不确定|不明|未知|无法确[认定]|未确认|[？?]|不是|并非|尚[未无]|不能用|不可用|无效|未执行|未重跑"
    r"|未完成|没有有效|只(?:跑了?|有)一组|没有对照|只有上个版本"
    r"|(?:非|没有|无)\s*(?:本版|这一?版|当前版|评测|结果)|(?:本版|这一?版|当前版)(?:评测)?(?:没有|未测|没跑)")
RECORD_NOTE_RE = re.compile(r"^(?:[只仅没]?有|无)?(?:本版|旧版)?(?:运行|使用|会话)记录")
# 「该用没用」的证据在没用上它的会话里，这时开头的运行记录照实写着没有。
MISSED_RULE = "missed-trigger"
RUN_OPTIONAL = ("所属任务", "核验结果", "记录序号", "核验依据", "应读资料", "反馈性质")
RUN_FIELDS = ("Agent", "让它做什么", "做成了没有", "用时", "写了多少", "读了多少", "出了什么状况", IS_THIS_VERSION) + RUN_OPTIONAL
NOTES = "说明"

CONCLUSIONS, ITEMS, UNCHECKED, HARMLESS, GOOD, USAGE, EVALS, JUDGMENTS = SECTIONS = (
    "结论", "意见", "没查的", "脚本报了、不用改的", "做得好的", "实际用起来怎么样", "可以用评测验证的", "逐项判断")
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
        self.names = [name]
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
        self.eval_version = NONE
        self.assessment = None
        self.judgments = {}
        self.semantic_plan = None
        self.semantic_files = {}
        self.unreviewed_rules = set()
        # {规则编号: 为什么不适用}。附了检查结果才判断得了，由 review.py 填。
        self.not_applicable = {}
        # check.py 结果里判断适用和数检查项要用的几样，没附时是 None。
        self.files_checked = None
        # 可用于判断的材料。历史评测保留在 head 里，不参与本版计分。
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

    def occurrence_label(self, kind):
        """漏触发可以有独立证据。其余零计数要区分没有观察材料和观察后没有发现。"""
        if kind is page_tools.VERIFY:
            return ""
        count = sum(item.happened for item in self.items_of_kind(kind))
        if not count and OWN_USES not in self.materials and RESULTS not in self.materials:
            return "实际情况未知"
        return f"{HAPPENED} {count}"

    def points_by_state(self):
        """{状态: [要点]}，六种状态都有，从重到轻。有问题的要点按它最重的意见算。"""
        groups = {kind: [] for kind in tuple(KINDS.values()) + (page_tools.UNCHECKED, page_tools.NOT_APPLICABLE, page_tools.GOOD)}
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
        if self.why_not_applicable(point):
            return page_tools.NOT_APPLICABLE
        return page_tools.UNCHECKED if point in self.unchecked else page_tools.GOOD

    def why_not_applicable(self, point):
        """这个要点的规则全都不适用时，为什么。有一条适用就是空的。"""
        reasons = [self.not_applicable.get(rule["id"]) for rule in self.catalog.of_point(point)]
        return "".join(dict.fromkeys(reasons)) if all(reasons) else ""

    def mentions(self, key):
        """意见或「脚本报了、不用改的」里写没写这个编号。"""
        texts = [text for item in self.items for text in item.fields.values()] + [said for _, said in self.harmless]
        return any(re.search(r"(?<![\w.-])%s(?![\w-])" % re.escape(key), text) for text in texts)

    def state_text(self, point):
        return " · ".join("%s %d" % (kind.name, count) for kind, count in self.counts(point)) or self.state(point).name

    def named(self, name):
        return next(item for item in self.items if name in item.names)

    def number_of(self, name):
        return self.named(name).number

    def run_fields(self):
        return [key for key in RUN_FIELDS if key != IS_THIS_VERSION and
                (key not in RUN_OPTIONAL or any(key in run.fields for run in self.runs))]

    def runs_by_version(self, answer):
        """「是这一版」写着 answer 的那几次使用。"""
        return [run for run in self.runs if run.fields[IS_THIS_VERSION] == answer]

    def each_text(self, change, items=None):
        """源文件里写的每一段文字，换成 change(哪一节, 在哪, 文字) 返回的。开头那几项，「哪一节」给的是这一项的名字。"""
        for name, text in self.head.items():
            self.head[name] = change(name, "开头", text)
        for name, text in self.texts.items():
            self.texts[name] = change(name, "「%s」" % name, text)
        for key, fields in self.judgments.items():
            for name in ("判断", "反例"):
                if name in fields:
                    fields[name] = change(JUDGMENTS, "逐项判断 " + key, fields[name])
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
    hint = False
    for number, prose in markdown.prose_lines(text):
        line = lines[number - 1]
        match = HEADING_RE.match(prose)
        if line.strip():
            # 模板里的提示是从行首写起的整行注释，可以有很多行。注释换成了空白，代码块里的行是空串。
            hint = bool(prose) and not prose.strip() and (hint or line.startswith("<!--"))
        if match:
            parts.append([len(match.group(1)), match.group(2), number, []])
        elif not (hint and line.strip()):
            parts[-1][3].append(line)
    return [(level, title, number, "\n".join(body).strip("\n")) for level, title, number, body in parts]


class Reader:
    def __init__(self, text, catalog, files):
        self.catalog, self.files, self.problems = catalog, files, []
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
        self.read_judgments(sections[JUDGMENTS])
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
        grade = self.report.head.get("档次")
        levels = {item.kind for item in self.report.items}
        if grade not in GRADES + (None, ""):
            self.problem("开头", "「档次」只能是：%s" % "｜".join(GRADES))
        elif grade != GRADES[-1] and page_tools.MUST in levels:
            self.problem("开头", "有严重的意见，「档次」要写「%s」" % GRADES[-1])
        elif grade == GRADES[0] and page_tools.SUGGEST in levels:
            self.problem("开头", "有一般的意见，「档次」不能写「%s」" % GRADES[0])
        if self.report.head.get("试用建议") == "可直接使用" and page_tools.MUST in levels:
            self.problem("开头", "有严重意见时不能写可直接使用")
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
        self.report.eval_version = self.read_eval_version()
        for field, choices in (("记录范围", ("未查", "指定", "检索")), ("旧报告", ("未读", "独立复查", "已对照")),
                               ("试用建议", ("可直接使用", "有条件试用", "暂缓")),
                               ("样本类型", ("个案", "统计", "合成个案", "合成统计"))):
            if field in self.report.head and self.report.head[field] not in choices:
                self.problem("开头", "%s 只能写%s" % (field, "、".join(choices)))
        if self.report.head.get("记录范围") == "未查" and RECORDS in self.given():
            self.problem("开头", "记录范围未查时不能声明有运行记录")

    def read_eval_version(self):
        declared = self.report.head.get(EVAL_VERSION)
        if declared and declared not in (CURRENT_EVAL, OLD_EVAL, NOT_KNOWN):
            self.problem("开头", "「%s」只能写本版、旧版或看不出" % EVAL_VERSION)
        results = self.report.head[RESULTS]
        match = MATERIAL_RE.match(results)
        if not match:
            return NONE
        detail = results[match.end():].strip()
        # 「本版同题对照，只有旧版运行记录」的后半句不描述评测。
        clauses = re.split(r"[，,。；;\n]", detail)
        notes = "，".join(part for part in clauses if not RECORD_NOTE_RE.match(part.strip()))
        old = OLD_EVAL_RE.search(notes)
        if match.group(1) == NONE:
            return OLD_EVAL if old or declared == OLD_EVAL else NONE
        current = CURRENT_EVAL_RE.match(detail)
        if UNCERTAIN_EVAL_RE.search(notes):
            return NOT_KNOWN
        if current and old:
            # 混合材料只有明确标明本版，且没有“仅旧版”之类的矛盾声明时才计入。
            if declared == CURRENT_EVAL and not re.search(r"(?:只有|仅有?|都是|全是)\s*旧版", notes):
                return CURRENT_EVAL
            return NOT_KNOWN
        if declared:
            if (old and declared == CURRENT_EVAL) or (current and declared == OLD_EVAL):
                return NOT_KNOWN
            return declared
        if current:
            return CURRENT_EVAL
        return OLD_EVAL if old else NOT_KNOWN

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
            elif current in (ITEMS, USAGE, JUDGMENTS):
                found[current].append(part)
            elif current is None or current in SECTIONS:  # 节名不认识的，上面已经报过
                self.problem("第 %d 行" % number, "「%s」这里不能用 ### 标题" % title)
        for name in SECTIONS:
            if name != JUDGMENTS and name not in found:
                self.problem("「%s」" % name, "缺这一节。没有内容也要留着标题")
        if found.get(ITEMS) and found[ITEMS][0][3].strip():
            self.problem("「意见」", "第一条意见前面不能有内容")
        return {name: found.get(name) or [(2, name, 0, "")] for name in SECTIONS}  # 行号 0 表示缺这一节

    def read_judgments(self, parts):
        """判断以检查编号定位。先保留源稿记录，合并时再核对本次计划和意见编号。"""
        if parts[0][3].strip():
            self.problem("「%s」" % JUDGMENTS, "每一项要用 ### 检查编号 起头")
        for _, key, number, body in parts[1:]:
            if not re.fullmatch("[a-z][a-z-]*", key) or key in self.report.judgments:
                self.problem("第 %d 行" % number, "检查编号无效或重复")
                continue
            fields = self.fields(body, ("结论", "位置", "判断", "反例", "意见"), ("位置", "反例", "意见"), key)
            self.report.judgments[key] = fields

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
        if not self.problems:
            self.merge_items()
        self.number_items()

    def merge_items(self):
        """只合并作者明确标识的同一行为。旧稿缺少身份字段，不能凭标题或规则号推断。"""
        grouped = {}
        items = []
        combined_fields = ("这段在管什么", "有什么后果", "证据", "复验方法", "建议", "理由")
        for item in self.report.items:
            fields = item.fields
            if ("触发条件" in fields) != ("错误行为" in fields):
                self.problem(item.name, "触发条件和错误行为要一起填写")
            if "触发条件" not in fields or "错误行为" not in fields:
                items.append(item)
                continue
            key = (fields.get("对应任务", self.report.head["做什么"]), fields["触发条件"], fields["错误行为"])
            if key not in grouped:
                grouped[key] = item, {name: [fields[name]] if fields.get(name) else [] for name in combined_fields}
                items.append(item)
                continue
            first, parts = grouped[key]
            first.names.append(item.name)
            for name in ("rules", "points"):
                values = getattr(first, name)
                values.extend(value for value in getattr(item, name) if value not in values)
            for name in combined_fields:
                if fields.get(name) and fields[name] not in parts[name]:
                    parts[name].append(fields[name])
                    first.fields[name] = "\n\n".join(parts[name])
            locations = {(c.path, c.start, c.end, c.evidence) for c in first.cites}
            first.cites.extend(c for c in item.cites if (c.path, c.start, c.end, c.evidence) not in locations)
            if item.happened:
                first.fields[HAPPENED] = YES
            first.kind = min((first.kind, item.kind), key=page_tools.KINDS.index)
        self.report.items = items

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
        """开头写着有的材料。判断是否实际出现过时，也可引用历史材料。"""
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
        names = {name for item in self.all_items for name in item.names}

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
        评测只有确认是本版的才能计分。"""
        report = self.report
        have = self.given()
        if RECORDS in have and report.head.get("样本类型", "").startswith("合成"):
            have.remove(RECORDS)
        if RESULTS in have and report.eval_version != CURRENT_EVAL:
            have.remove(RESULTS)
        own = RECORDS in have and bool(report.runs_by_version(YES))
        report.materials = have + ([OWN_USES] if own else [])
        for block in self.catalog.blocks:
            for point in block["points"]:
                name = point["name"]
                if "needs" not in point:
                    continue
                if not report.has_material(point) and not report.counts(name):
                    reason = point["missing"]
                    if RECORDS in have and OWN_USES in point["needs"]:
                        reason = ONLY_OTHERS
                    elif RESULTS in point["needs"] and report.eval_version != NONE:
                        reason = "没有可用于判断本版的评测结果" + ("，也没有运行记录" if OWN_USES in point["needs"] else "")
                    report.unchecked.setdefault(name, reason)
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
            fields = self.fields(body, RUN_FIELDS, RUN_OPTIONAL, "使用 %s" % title)
            if "核验结果" in fields and fields["核验结果"] not in ("通过", "失败", "未知"):
                self.problem(title, "核验结果只能写通过、失败或未知")
            if "反馈性质" in fields and fields["反馈性质"] not in ("纠正错误", "新增要求", "改变偏好", "未知"):
                self.problem(title, "反馈性质只能写纠正错误、新增要求、改变偏好或未知")
            said = fields.setdefault(IS_THIS_VERSION, "")
            if said and not PLACEHOLDER_RE.match(said) and said not in (YES, NO, NOT_KNOWN):
                self.problem("使用 %s" % title, "「%s」只能写是、否或看不出" % IS_THIS_VERSION)
            self.report.runs.append(Run(title, fields))


def split_names(text):
    return [part.strip(" `") for part in re.split(r"[,，、\n]", text) if part.strip(" `")]


def split_places(text):
    """几处位置分开。反引号里的路径可以带空格和逗号，所以那里面只在行号后面分。"""
    found = []
    for part in re.findall(r"(?:`[^`\n]*`|[^`,，、\s])+", text):
        found += re.findall(r".+?:\d+(?:-\d+)?(?=[,，、\s]|$)|.+", part.replace("`", "")) if "`" in part else [part]
    return [part.strip(" ,，、\t") for part in found if part.strip(" ,，、\t")]


def read(text, catalog, files):
    return Reader(text, catalog, files).read()
