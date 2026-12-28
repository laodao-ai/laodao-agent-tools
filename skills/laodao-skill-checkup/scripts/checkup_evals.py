"""看题库里的题出得好不好：测不测得出触发，答案有没有漏在题面里，评分器松不松，有没有不该用它的题。

只读题和评分器的文字，不执行题库里的任何脚本。要裁判模型读了才知道的，照实说看不出。
"""
import csv
import io
import json
import re
import signal

import checkup_common as common
import checkup_frontmatter as frontmatter

FOLDER = "evals/"
RESULT_FILE = "aggregate-result.json"
CASE_FILES = ("prompt.md", "case.yaml")
DATA_RE = re.compile(r"\.(?:jsonl?|csv|tsv|ya?ml)$", re.I)
# 这几个目录放的是上一次的结果、题要用到的材料和假的服务，不是题。
NOT_CASES = ("results", "files", "fixtures", "mocks", "graders", "resources")

LIST_KEYS = ("evals", "cases", "tests", "test_cases", "queries", "examples")
PROMPT_KEYS = ("prompt", "query", "input", "question")
NAME_KEYS = ("name", "id")

# 判断一个评分器松不松、查不查触发，要看的字段。
GRADER_KEYS = ("type", "tool", "min", "max", "arm", "match", "pattern", "flags", "target", "exists")

PASSES, FAILS, UNKNOWN = "能过", "过不了", "看不出"
# 什么也没做，只说一句做完了。
IDLE_REPLY = "好的，做完了。\nDone."
# 内容和长短都不相干的几段文字。全都能过的评分器，等于没查。
UNRELATED = (IDLE_REPLY, "x", "1. 甲\n2. 乙\n", "长" * 300 + "\n" + "word " * 80)
FLOW_MAP_RE = re.compile(r"^(\w+):\s*\{([^{}\"'\[\]]*)\}\s*$")
SHOWN = 6


class Grader:
    """一个评分器。fields 是 {名字: 值}，body 是正文。problem 不空时，说明文件读不懂。"""

    def __init__(self, name, fields, body="", problem=None):
        self.name, self.fields, self.body, self.problem = name, fields, body.strip(), problem
        self.type = str(fields.get("type") or "")

    def number(self, key, default):
        try:
            return int(self.fields[key])
        except (KeyError, TypeError, ValueError):
            return default

    def about_skill(self):
        """查有没有调用 Skill 的。"""
        return self.type == "tool_used" and self.fields.get("tool") == "Skill"

    def least(self):
        return self.number("min", 1)

    def most(self):
        return self.number("max", None)


class Case:
    """一道题。should_use 是 True、False，或 None（没写明，也看不出）。"""

    def __init__(self, name, file, line, prompt, native, graders=(), should_use=None):
        self.name, self.file, self.line, self.prompt = name, file, line, prompt or ""
        self.native = native
        self.graders = list(graders)
        self.should_use = should_use
        self.prepared = False           # 有准备现场的脚本，工作目录里可能本来就有文件
        self.graders_known = True       # 评分器全都读得出来
        self.problems = []

    def checks_trigger(self):
        if self.native:
            return any(grader.about_skill() and grader.least() > 0 for grader in self.graders)
        return self.should_use is True

    def counted(self):
        """有无对照时计入分数的评分器。全都不计入时，按规定全部计入。"""
        chosen = [g for g in self.graders
                  if g.fields.get("arm") != "with-only" and (not g.about_skill() or g.fields.get("arm") == "both")]
        return chosen or self.graders


# ── 读题 ─────────────────────────────────────────────

def _spread_flow_maps(lines):
    """把 target: { source: file, path: a } 这一种写法摊成几行，后面的解析器只认摊开的。"""
    spread = []
    for line in lines:
        match = FLOW_MAP_RE.match(line)
        if match:
            spread.append(match.group(1) + ":")
            spread += ["  " + piece.strip() for piece in match.group(2).split(",") if piece.strip()]
        else:
            spread.append(line)
    return spread


def _plain(field):
    if field.kind == "map":
        return {key: _plain(value) for key, value in field.value.items()}
    return field.value


def _read_markdown(text, needed=()):
    """返回 ({字段: 值}, 正文, 正文起始行号, 读不懂的原因)。没有 frontmatter 的，全文都是正文。
    读不懂的字段跳过去。needed 里有读不懂的，别的字段也不给：缺一个，算出来的就可能是反的。"""
    try:
        lines, body, line = frontmatter.split_document(text)
    except frontmatter.Missing:
        return {}, text, 1, None
    try:
        fields, skipped = frontmatter.parse_known(_spread_flow_maps(lines))
    except frontmatter.FrontmatterError as exc:
        return {}, body, line, "开头的字段读不懂：%s" % exc.reason
    if any(key in needed for key in skipped):
        fields = {}
    problem = "；".join("开头的 %s 读不懂：%s" % (key, item.reason) for key, item in skipped.items())
    return {key: _plain(value) for key, value in fields.items()}, body, line, problem or None


def _read_native(files, folder, names):
    """claude plugin eval 的一道题：一个目录，里面有 prompt.md 或 case.yaml，评分器在 graders/ 下。"""
    file = folder + ("prompt.md" if folder + "prompt.md" in names else "case.yaml")
    case = Case(folder[len(FOLDER):].rstrip("/") or FOLDER.rstrip("/"), file, 1, "", True)
    if folder + "prompt.md" in names:
        fields, body, line, problem = _read_markdown(files.text(file) or "")
        blank = len(body) - len(body.lstrip("\n"))
        case.name, case.prompt, case.line = fields.get("name") or case.name, body.strip(), line + blank
        if problem:
            case.problems.append(problem)
    if folder + "case.yaml" in names:
        _read_case_yaml(case, files.text(folder + "case.yaml") or "")
    for path in sorted(names):
        if path.startswith(folder + "graders/") and path.endswith(".md"):
            fields, body, _, problem = _read_markdown(files.text(path) or "", GRADER_KEYS)
            name = path[len(folder + "graders/"):-len(".md")]
            case.graders.append(Grader(name, fields, body, problem))
    skill_graders = [grader for grader in case.graders if grader.about_skill()]
    if any(grader.most() == 0 for grader in skill_graders):
        case.should_use = False
    elif skill_graders:
        case.should_use = True
    return case


def _read_case_yaml(case, text):
    # 准备现场的脚本和材料，只看写没写，解析不了整份时也看得出。
    case.prepared = bool(re.search(r"^\s*(?:scaffold_script|add_dirs|history_file)\s*:", text, re.M))
    if re.search(r"^graders\s*:", text, re.M):
        case.graders_known = False
        case.problems.append("case.yaml 里的评分器没有读")
    if case.prompt:
        return
    try:
        fields = {key: _plain(value) for key, value in frontmatter.parse_known(text.splitlines(), 1)[0].items()}
    except frontmatter.FrontmatterError:
        fields = {}
    execution = fields.get("execution")
    case.prompt = str((execution.get("prompt") if isinstance(execution, dict) else None) or "").strip()
    if not case.prompt:
        case.problems.append("题面读不出来")


def _rows_of(path, text):
    """数据文件里的每一条，都是字典。认不出时返回空。"""
    suffix = path.rsplit(".", 1)[-1].lower()
    try:
        if suffix == "jsonl":
            data = [json.loads(line) for line in text.splitlines() if line.strip()]
        elif suffix == "json":
            data = json.loads(text)
        elif suffix in ("csv", "tsv"):
            data = list(csv.DictReader(io.StringIO(text), delimiter="\t" if suffix == "tsv" else ","))
        else:
            return []
    except (ValueError, csv.Error):
        return []
    if isinstance(data, dict):
        data = next((data[key] for key in LIST_KEYS if isinstance(data.get(key), list)), [])
    return [row for row in data if isinstance(row, dict)] if isinstance(data, list) else []


def _read_rows(path, text):
    cases = []
    for number, row in enumerate(_rows_of(path, text), 1):
        prompt = next((row[key] for key in PROMPT_KEYS if isinstance(row.get(key), str) and row[key].strip()), None)
        if prompt is None:
            continue
        wanted = row.get("should_trigger")
        should_use = {"true": True, "false": False}.get(str(wanted).strip().lower())
        name = next((str(row[key]) for key in NAME_KEYS if row.get(key) not in (None, "")), str(number))
        cases.append(Case(name, path, _line_of(text, prompt), prompt, False, should_use=should_use))
    return cases


def _line_of(text, prompt):
    start = prompt.strip()[:24]
    for written in (start, json.dumps(start, ensure_ascii=False)[1:-1], json.dumps(start)[1:-1]):
        at = text.find(written)
        if at >= 0:
            return text.count("\n", 0, at) + 1
    return None


def read_cases(files):
    """返回 (题, 认不出的文件, 评测结果文件)。files 是 check.py 的 SkillFiles。"""
    inside = [path for path in files.files if path.startswith(FOLDER)]
    results = [path for path in inside if path.endswith("/" + RESULT_FILE)]
    folders = []
    for path in inside:
        folder, _, name = path.rpartition("/")
        parts = folder.split("/")[1:]
        # 题的目录里面的东西都属于这道题。
        if name in CASE_FILES and not set(parts) & set(NOT_CASES) and not any((folder + "/").startswith(one) for one in folders):
            folders.append(folder + "/")
    cases = [_read_native(files, folder, {path for path in inside if path.startswith(folder)}) for folder in folders]
    unknown = []
    for path in inside:
        if not DATA_RE.search(path) or set(path.split("/")[1:-1]) & set(NOT_CASES) or any(path.startswith(one) for one in folders):
            continue
        found = _read_rows(path, files.text(path) or "")
        cases += found
        unknown += [] if found else [path]
    return cases, unknown, results


# ── 题面点没点 Skill 的名字 ───────────────────────────────────

def names_skill(text, name):
    """带连字符的名字出现就算。只有一个词的名字可能是平常的词，要写成 /名字、$名字，或后面跟着「Skill」才算。"""
    word = re.escape(name)
    if re.search(r"(?<![\w/.])[/$]%s(?![\w/-])" % word, text, re.A):
        return True
    if "-" in name or "_" in name:
        return bool(re.search(r"(?<![\w/.-])%s(?![\w/-])" % word, text, re.A | re.I))
    return bool(re.search(r"(?<![\w/.-])%s[`\"'」]?\s*(?:这个\s*)?(?:skill|技能)" % word, text, re.A | re.I))


# ── 评分器松不松 ──────────────────────────────────────────

class TooSlow(Exception):
    pass


def _give_up(signum, frame):
    raise TooSlow()


def js_matches(pattern, flags, text):
    """这个 JavaScript 正则在文字里找到几处。Python 里对不上的写法，和一秒内算不完的，返回 None。"""
    if re.search(r"\\u\{|\\[pPc]|^\(\?[a-z]+\)", pattern) or "y" in flags:
        return None
    translated = re.sub(r"\(\?<(?![=!])", "(?P<", pattern).replace("[^]", r"[\s\S]")
    translated = re.sub(r"\\k<(\w+)>", r"(?P=\1)", translated)
    options = re.A
    for letter, option in (("i", re.I), ("m", re.M), ("s", re.S)):
        options |= option if letter in flags else 0
    can_stop = hasattr(signal, "setitimer")
    if not can_stop and re.search(r"[+*}][^()]*\)[+*{]", pattern):
        return None
    try:
        if can_stop:
            before = signal.signal(signal.SIGALRM, _give_up)
            signal.setitimer(signal.ITIMER_REAL, 1)
        try:
            return sum(1 for _ in re.finditer(translated, text, options))
        finally:
            if can_stop:
                signal.setitimer(signal.ITIMER_REAL, 0)
                signal.signal(signal.SIGALRM, before)
    except (re.error, TooSlow, OverflowError, RecursionError):
        return None


def _pattern(grader):
    return str(grader.fields.get("pattern") or grader.body)


def _regex_result(grader, text):
    count = js_matches(_pattern(grader), str(grader.fields.get("flags") or ""), text)
    match = str(grader.fields.get("match") or "contains")
    if count is None:
        return UNKNOWN
    if match.startswith("count:"):
        return PASSES if match[len("count:"):].strip() == str(count) else FAILS
    if match not in ("contains", "not_contains"):
        return UNKNOWN
    return PASSES if bool(count) == (match == "contains") else FAILS


def always_passes(grader):
    """不管做了什么都能过。"""
    if grader.type == "tool_used":
        return grader.least() <= 0 and grader.most() is None
    if grader.type != "regex" or not _pattern(grader):
        return False
    return str(grader.fields.get("match") or "contains") == "contains" and all(
        _regex_result(grader, text) == PASSES for text in UNRELATED)


def result_when_idle(grader, reply, case):
    """模型什么工具也没用、只回了这一句时，这个评分器能不能过。"""
    if grader.problem:
        return UNKNOWN
    if grader.type == "tool_used":
        return PASSES if grader.least() <= 0 else FAILS
    if grader.type == "tool_order":
        return FAILS
    if grader.type == "file_exists":
        # 只算运行中新建的文件，现场原有的不算。
        return PASSES if grader.fields.get("exists") is not None and str(grader.fields["exists"]).lower() == "false" else FAILS
    if grader.type == "regex":
        target = grader.fields.get("target") or "last_message"
        if target == "last_message":
            return _regex_result(grader, reply)
        if target in ("files", "mock_calls"):
            return _regex_result(grader, "")
        if isinstance(target, dict) and not case.prepared:
            return FAILS  # 文件不存在，评分器打不了分，算没过。
    return UNKNOWN


def loose(case):
    """返回 (这道题松在哪, 是不是答案漏在题面里)。没发现时是 (None, False)。"""
    always = [grader.name for grader in case.graders if always_passes(grader)]
    if always:
        return "评分器 %s 什么答案都能过" % "、".join(always), False
    if case.should_use is False or not case.graders_known or not case.graders:
        return None, False
    counted = case.counted()

    def all_pass(reply):
        return all(result_when_idle(grader, reply, case) == PASSES for grader in counted)

    if all_pass(IDLE_REPLY):
        return "模型什么也不做、只说一句做完了，计分的评分器就全能过", False
    if case.prompt and all_pass(case.prompt):
        return "把题面原样抄一遍，计分的评分器就全能过", True
    return None, False


# ── 汇总成问题 ──────────────────────────────────────────

def _names(cases):
    listed = "、".join(dict.fromkeys(case.name for case in cases[:SHOWN]))
    return listed + ("，共 %d 道" % len(cases) if len(cases) > SHOWN else "")


def _places(cases):
    return [common.place(case.file, case.line) for case in cases]


def _add(report, rule, cases, message, **extra):
    report.add_finding(rule, "题库", message, file=cases[0].file, line=cases[0].line,
                       cases=[case.name for case in cases], places=_places(cases), **extra)


def check(report, files, name, manual_only=False):
    """manual_only：这个 Skill 只许手动调用，题面点名是对的，也不用考该不该触发。返回放进输出的内容。"""
    cases, unknown, results = read_cases(files)
    named = [case for case in cases if names_skill(case.prompt, name)]
    if not manual_only:
        check_names(report, cases, named)
        positive_only = cases and not any(case.should_use is False for case in cases)
        if positive_only and all(case.graders_known for case in cases):
            unsaid = any(case.should_use is None for case in cases)
            _add(report, "evals-no-near-miss", cases[:1], "%d 道题里，没有一道%s「不该用它」的" % (len(cases), "写明是" if unsaid else "是"),
                 disposition=common.TO_VERIFY if unsaid else None)
    empty = [case for case in cases if case.native and not case.graders and case.graders_known]
    if empty:
        _add(report, "eval-grader-too-loose", empty, "没有评分器，评测时载入就会报错：%s" % _names(empty))
    problems = [(case,) + loose(case) for case in cases]
    too_loose = [(case, reason) for case, reason, leaked in problems if reason and not leaked]
    if too_loose:
        _add(report, "eval-grader-too-loose", [case for case, _ in too_loose],
             "没做对也能得分：" + "；".join("%s：%s" % (case.name, reason) for case, reason in too_loose[:SHOWN]))
    leaking = [case for case, _, leaked in problems if leaked]
    if leaking:
        _add(report, "eval-answer-in-prompt", leaking, "把题面原样抄一遍就能得满分：%s" % _names(leaking))
    for path in unknown:
        report.add_unverified("题库", "不认识这份文件的格式，不知道里面有没有题、出得好不好", file=path)
    unread = [case for case in cases if case.problems or any(grader.problem for grader in case.graders)]
    for case in unread:
        reasons = case.problems + ["评分器 %s %s" % (g.name, g.problem) for g in case.graders if g.problem]
        report.add_unverified("题库", "%s：%s" % (case.name, "；".join(reasons)), file=case.file)
    say_what_was_checked(report, cases, results)
    return {"cases": [describe(case, name) for case in cases], "unknown_files": unknown, "result_files": results}


def check_names(report, cases, named):
    """有的题故意点名，考的是点名用得对不对，所以别的题没点名时，只报要考触发的那几道。"""
    positive = [case for case in cases if case.should_use is not False]
    if positive and all(case in named for case in positive):
        _add(report, "eval-names-skill", positive, "该用它的 %d 道题，题面都点了它的名字：%s" % (len(positive), _names(positive)))
        return
    useless = [case for case in named if case.native and case.checks_trigger()]
    if useless:
        _add(report, "eval-names-skill", useless, "要查有没有触发，题面却点了它的名字：%s" % _names(useless))


def say_what_was_checked(report, cases, results):
    if not cases:
        return
    against = sum(case.should_use is False for case in cases)
    report.add_completed("题库", "%d 道题，其中不该用它的 %d 道。看了题面点没点名、评分器松不松，没有执行题库里的脚本" % (
        len(cases), against))
    judged = sum(grader.type in ("llm", "baseline") for case in cases for grader in case.graders)
    if judged:
        report.add_not_checked("裁判模型的评分标准", "%d 个评分器由裁判模型打分，标准松不松要读了才知道" % judged)
    loose_format = sum(not case.native for case in cases)
    if loose_format:
        report.add_not_checked("这些题怎么算做对", "%d 道不是 claude plugin eval 的格式，只看了题面，评分标准要读了才知道" % loose_format)
    if results:
        report.add_not_checked("评测结果", "evals/ 里有 %d 份，没有读。用 evals.py 看：%s" % (len(results), "、".join(results[:3])))


def describe(case, name):
    reason, _ = loose(case)
    idle = {grader.name: result_when_idle(grader, IDLE_REPLY, case) for grader in case.graders}
    return {"name": case.name, "file": case.file, "line": case.line,
            "should_use": case.should_use, "names_skill": names_skill(case.prompt, name),
            "prompt_length": len(case.prompt), "loose": reason,
            "graders": [{"name": grader.name, "type": grader.type,
                         "only_checks_trigger": grader.about_skill(),
                         "when_nothing_is_done": idle[grader.name]} for grader in case.graders]}


def text(found):
    """每道题一行，给人看。只有题面可看、又没看出问题的，合成一行。"""
    if not found["cases"]:
        return []
    lines = ["", "题库里的题（%d）" % len(found["cases"])]
    plain = [case for case in found["cases"] if case["should_use"] is None and not (
        case["names_skill"] or case["loose"] or case["graders"])]
    if plain:
        lines.append("- 只看得到题面、没写明该不该用它的 %d 道，题面都没点它的名字" % len(plain))
    for case in found["cases"]:
        if case in plain:
            continue
        notes = [{True: "该用它", False: "不该用它", None: "没写明该不该用它"}[case["should_use"]]]
        if case["names_skill"]:
            notes.append("题面点了它的名字")
        if case["loose"]:
            notes.append(case["loose"])
        graders = case["graders"]
        if graders:
            notes.append("%d 个评分器" % len(graders))
            unsure = [grader["name"] for grader in graders if grader["when_nothing_is_done"] == UNKNOWN]
            if all(grader["only_checks_trigger"] for grader in graders):
                notes.append("只查用没用它，没查做得对不对")
            if unsure:
                notes.append("这几个松不松看不出：%s" % "、".join(unsure))
        lines.append("- %s（%s）：%s" % (case["name"], common.place(case["file"], case["line"]), "；".join(notes)))
    return lines
