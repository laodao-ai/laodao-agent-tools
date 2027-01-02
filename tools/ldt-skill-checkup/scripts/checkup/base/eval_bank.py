"""只核对题面与评分条件，不加载目标配置、不运行目标评分器。"""
from collections import defaultdict
import json
from pathlib import Path
import re

from checkup.base import assessment, frontmatter


CATALOG = Path(__file__).resolve().parents[3] / "references/inspections.json"
NEAR, NAMED, COPY, LOOSE = ("evals-no-near-miss", "eval-names-skill", "eval-answer-in-prompt", "eval-grader-too-loose")
TRANSFORM = re.compile(r"逐字|转写|转录|照抄|原样|格式转换|转换(?:为|成)|\b(?:transcribe|verbatim|convert)\b", re.I)
FORCED = re.compile(r"(?:必须|强制|务必)(?:先)?(?:调用|使用)\s*Skill(?![a-z0-9_-])|\bmust\s+(?:use|invoke)\s+(?:the\s+)?skill\b", re.I)
ANY_TEXT = {"", ".*", "^.*$", ".+", "^.+$", r"[\s\S]*", r"^[\s\S]*$", r"[\s\S]+", r"^[\s\S]+$"}


def rules():
    data = json.loads(CATALOG.read_text(encoding="utf-8"), object_pairs_hook=assessment.unique)
    rows = [r for r in data["rules"] if r["method"] == "评测" and r["trigger"] == "题库"]
    if type(data["schema_version"]) is not int or data["schema_version"] != 1:
        raise ValueError("题库检查清单版本无效")
    if len(rows) != 4 or {r["id"] for r in rows} != {NEAR, NAMED, COPY, LOOSE}:
        raise ValueError("题库检查清单与入口不符")
    return {r["id"]: {key: r[key] for key in ("title", "evidence", "limit", "report_rule")} for r in rows}


def metadata(text):
    if not text.lstrip("\ufeff").startswith("---"):
        return {}, text, 1
    lines, body, start = frontmatter.split_document(text)
    fields, skipped = frontmatter.parse_known(lines)
    values = {key: f.value for key, f in fields.items()}
    for key in ("target", "focus"):
        if key in skipped:
            # 原生题库常用行内映射。只认 source，不解释 path，更不打开它。
            line = lines[skipped[key].line - 2]
            found = re.search(r"[{,]\s*source:\s*['\"]?(file|files)['\"]?\s*[,}]", line)
            values[key] = found[1] if found else "unknown"
        elif isinstance(values.get(key), dict):
            source = values[key].get("source")
            values[key] = source.value if source else "unknown"
    return values, body, start


def entry(files, folder):
    text = files.text("SKILL.md") if "SKILL.md" in files.files else None
    try:
        fields = metadata(text or "")[0]
    except frontmatter.FrontmatterError:
        return folder, False
    name = fields.get("name")
    return (name.strip() if isinstance(name, str) and name.strip() else folder,
            str(fields.get("disable-model-invocation")).lower() == "true")


def purpose(fields, graders, manual):
    if manual or fields.get("mode") in ("manual", "explicit", "named"):
        return "manual"
    expected = fields.get("should_trigger")
    if expected is True or expected == "true":
        return "natural"
    if expected is False or expected == "false":
        return "negative"
    for grader, _ in graders:
        if grader.get("type") == "tool_used" and grader.get("tool") == "Skill":
            return "negative" if str(grader.get("max")) == "0" else "natural"
    return "natural" if fields.get("mode") in ("natural", "trigger") else "delivery"


def literal(pattern):
    # 只还原简单字面模式可直接匹配的一种文本。未转义的点也可以匹配点本身。
    if not re.fullmatch(r"(?:[^\\^$*+?()\[\]{}|]|\\[./])+", pattern):
        return None
    return pattern.replace(r"\.", ".").replace(r"\/", "/")


class Bank:
    def __init__(self, name, manual):
        self.name = re.compile(r"(?<![A-Za-z0-9_-])" + re.escape(name) + r"(?![A-Za-z0-9_-])", re.I)
        self.manual = manual
        self.cases = []
        self.observations = []
        self.unknown = []

    def note(self, kind, place, reason):
        self.unknown.append(dict(place, kind=kind, reason=reason))

    def observe(self, key, kind, place, reason, **extra):
        self.observations.append(dict(place, id=key, kind=kind, reason=reason, **extra))

    def inspect(self, place, prompt, fields, graders):
        if not isinstance(prompt, str) or not prompt.strip():
            self.note("invalid", place, "未找到可读题面")
            return
        mode = purpose(fields, graders, self.manual)
        first = self.prompt_place(place, prompt, len(prompt) - len(prompt.lstrip()))
        case = dict(first, purpose=mode, graders=[])
        self.cases.append(case)
        if mode == "natural":
            named = self.name.search(prompt)
            found = named or FORCED.search(prompt)
            if found:
                where = self.prompt_place(place, prompt, found.start())
                self.observe(NAMED, "named" if named else "forced", where,
                             "考查触发的请求直接点名或要求调用 Skill，核实是否有意测试点名调用")
        expected = fields.get("expected_output")
        if isinstance(expected, str) and expected.strip() and expected in prompt and not TRANSFORM.search(prompt):
            self.observe(COPY, "expected_output", self.prompt_place(place, prompt, prompt.index(expected)),
                         "题面含有完整的预期输出，仍需核实评分器实际读取的内容")
        for grader, position in graders:
            kind = grader.get("type")
            target = grader.get("target", grader.get("focus", "reply"))
            if isinstance(target, dict):
                target = target.get("source")
            if target not in ("reply", "file", "files"):
                target = "unknown"
            if kind == "file_exists":
                target = "exists"
            if kind in ("tool_used", "tool_order"):
                target = "tool"
            if kind not in ("file_exists", "tool_used", "tool_order", "regex", "contains", "llm", "baseline"):
                self.note("unsupported", position, "无法识别评分器类型")
                continue
            case["graders"].append(dict(position, type=kind, target=target))
            if kind in ("llm", "baseline"):
                self.note("manual", position, "须核对实际裁判或基准，未运行评分器")
            elif kind in ("regex", "contains"):
                self.inspect_pattern(place, prompt, grader, position, target)

    @staticmethod
    def prompt_place(place, prompt, offset):
        if "index" in place:
            return place
        return dict(place, line=place["line"] + prompt[:offset].count("\n"))

    def inspect_pattern(self, place, prompt, grader, position, target):
        pattern = grader.get("pattern", grader.get("value"))
        if not isinstance(pattern, str):
            self.note("invalid", position, "缺少可读的匹配条件")
            return
        if target not in ("reply", "file") or grader.get("match") not in (None, "contains") or grader.get("flags"):
            self.note("manual", position, "核实评分目标和匹配方式，未推断反例能否得分")
            return
        if grader["type"] == "regex" and pattern in ANY_TEXT:
            self.observe(LOOSE, "any_reply", position, "任意一行非空文字都能满足这条条件，核对是否另有内容判据")
            return
        token = literal(pattern) if grader["type"] == "regex" else pattern
        if not token:
            self.note("manual", position, "复杂模式未执行，请用缺关键结果的反例核实")
            return
        if re.fullmatch(r"[\w./-]+\.[a-zA-Z][a-zA-Z0-9]{0,9}", token):
            self.observe(LOOSE, "path_only", position, "只列文件名或在路径后写“没有问题”也能满足这条条件，不能证明内容正确")
        if token in prompt and not TRANSFORM.search(prompt):
            where = self.prompt_place(place, prompt, prompt.index(token))
            self.observe(COPY, "copy", where, "题面已经包含匹配文字，照抄到评分目标即可满足这条条件",
                         grader=position["file"], grader_line=position["line"])

    def result(self):
        natural = [case for case in self.cases if case["purpose"] == "natural"]
        negative = any(case["purpose"] == "negative" for case in self.cases)
        # 有读得出的题就照审。读不出的那几个留在 unknown 里，整份结果仍算没查完。
        incomplete = not self.cases and any(item["kind"] != "manual" for item in self.unknown)
        if natural and not negative:
            self.observe(NEAR, "missing_negative", {k: v for k, v in natural[0].items() if k in ("file", "line", "index")},
                         "已识别的自然触发题中未见不应触发的对照，请核对相近请求和适用条件")
        checks = rules()
        for key, row in checks.items():
            applicable = bool(natural) if key in (NEAR, NAMED) else bool(self.cases)
            status = "incomplete" if incomplete else "pending" if applicable else "not_applicable"
            row.update(status=status, signals=[i for i, item in enumerate(self.observations) if item["id"] == key])
        return dict(schema_version=1, cases=self.cases, checks=checks,
                    observations=self.observations, unknown=self.unknown)


def read_native(files, bank, place, text, paths):
    fields, prompt, start = metadata(text)
    graders = []
    for path in paths:
        source = files.text(path)
        if source is None or "\x00" in source:
            bank.note("unreadable", dict(file=path, line=1), "评分器不可读")
            continue
        try:
            grader = metadata(source)[0]
        except frontmatter.FrontmatterError as exc:
            bank.note("invalid", dict(file=path, line=exc.line), "评分器信息无法解析")
            continue
        line = next((i for i, row in enumerate(source.splitlines(), 1) if row.startswith("pattern:")), 1)
        graders.append((grader, dict(file=path, line=line)))
    if not paths:
        bank.note("invalid", place, "没有找到同题的评分器")
    bank.inspect(dict(place, line=start), prompt, fields, graders)


def read_json(bank, place, text):
    try:
        obj = json.loads(text, object_pairs_hook=assessment.unique)
    except (ValueError, RecursionError):
        bank.note("invalid", place, "题目无法解析，检查 JSON 语法与重复键")
        return
    if isinstance(obj, dict):
        obj = obj.get("evals", obj.get("cases", [obj]))
    if not isinstance(obj, list) or not obj:
        bank.note("unsupported", place, "未识别到 JSON 题目列表")
        return
    for index, item in enumerate(obj):
        where = dict(place, index=index)
        if not isinstance(item, dict):
            bank.note("unsupported", where, "题目应为对象")
            continue
        graders = item.get("graders", item.get("assertions", []))
        if not isinstance(graders, list):
            bank.note("unsupported", where, "不能识别评分条件")
            graders = []
        if any(not isinstance(g, dict) for g in graders):
            bank.note("manual", where, "文字判据需逐条核对")
        bank.inspect(where, item.get("prompt", item.get("query")), item,
                     [(g, dict(where, grader_index=i)) for i, g in enumerate(graders) if isinstance(g, dict)])


def review(files, name, candidates):
    allowed = set(files.files)
    candidates = [p for p in candidates if p.startswith("evals/") and p in allowed]
    bank = Bank(*entry(files, name)) if candidates else Bank(name, False)
    graders = defaultdict(list)
    for path in files.files:
        folder, _, filename = path.rpartition("/")
        if folder.endswith("/graders") and filename.endswith(".md"):
            graders[folder[:-len("/graders")]].append(path)
    for path in candidates:
        text = files.text(path)
        place = dict(file=path, line=1)
        if text is None or "\x00" in text:
            bank.note("unreadable", place, "题目不可读或不是 UTF-8 文本")
            continue
        text = text.lstrip("\ufeff")
        if not text.strip():
            bank.note("invalid", place, "题目为空")
            continue
        try:
            if path.lower().endswith("/prompt.md"):
                read_native(files, bank, place, text, graders[path.rpartition("/")[0]])
            elif path.lower().endswith(".json"):
                read_json(bank, place, text)
            elif path.lower().endswith(".jsonl"):
                for number, line in enumerate(text.splitlines(), 1):
                    if line.strip():
                        read_json(bank, dict(file=path, line=number), line)
            else:
                bank.note("unsupported", place, "只识别 prompt.md、JSON 和 JSONL 题目")
        except frontmatter.FrontmatterError as exc:
            bank.note("invalid", dict(place, line=exc.line), "题目信息无法解析")
    return bank.result()
