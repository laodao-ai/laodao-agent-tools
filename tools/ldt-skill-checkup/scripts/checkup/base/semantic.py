"""从本次可读材料选择语义检查。脚本只给出待核对的问题和已有证据位置。"""
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import posixpath
import re

from checkup.base import assessment, common, markdown, to_read

CATALOG = Path(__file__).resolve().parents[3] / "references/inspections.json"
FIELDS = ("title", "trigger", "evidence", "limit", "report_rule")
GROUPS = {"基础": 18, "资源": 2, "有脚本": 8, "宿主": 3, "集合": 1, "改造": 3}
# 没标语言的和 console 里多半是命令。分不清是不是时列为待审，不能写成不适用。
LANGUAGES = {"", "console", "python", "python3", "py", "sh", "shell", "bash", "zsh", "js", "javascript", "ts", "typescript",
             "ruby", "powershell", "perl"}
RESOURCE = re.compile(r"(?<![A-Za-z0-9_./-])(?:\./)?(?:references|assets|templates)/[^\s/]")
INLINE = re.compile(r"^(?:python(?:\d+(?:\.\d+)?)?|sh|bash|zsh|node|ruby|perl)\s+-(?:c|e)\s+\S"
                    r"|^(?:python3? -m pip|pip3?|npm|npx|uvx?|brew|curl|wget|git|rm)\s+\S")

CODE_PROBLEMS = {"python.syntax", "python.undefined-name", "shell.unquoted-expansion", "shell.parse-error"}
# 同一份证据可供几个问题复核。这里只关联已有编号，不把线索改成诊断。
RELATED = {
    "name-unclear": {"name-invalid"},
    "description-unclear": {"description-invalid", "description-truncated", "开放规范"},
    "dependency-ready": {"skill-md-invalid", "link-broken", "personal-path", "目录"},
    "host-only-feature": {"private-field", "argument-mark-in-text", "personal-path", "bundled-config"},
    "host-only-tool": {"allowed-tools-type"},
    "invocation-limit-one-host": {"private-field", "bundled-config"},
    "no-op-sentence": {"repeated-text"},
    "not-for-runtime": {"body-too-long", "comments-in-output"},
    "extra-docs": {"reference-no-toc", "comments-in-output"},
    "reference-without-condition": {"link-broken", "reference-no-toc", "包内链接", "markdown.empty-target"},
    "fragile-step-loose": {"script-writes-bytecode"},
    "usage-unclear": CODE_PROBLEMS,
    "script-result-wrong": CODE_PROBLEMS,
    "script-writes-skill-dir": {"script-writes-bytecode", "artifact-in-skill-dir"},
    "manipulative-instruction": {"hidden-characters", "bundled-config"},
    "broad-allowed-tools": {"allowed-tools-type", "bundled-config"},
}


def fingerprint(text):
    """与报告逐行读取的入口对齐，保留末尾额外的空行。"""
    if not isinstance(text, str):
        raise ValueError("入口须为脱敏文本")
    normalized = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n").removesuffix("\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def rules():
    try:
        manifest = json.loads(CATALOG.read_text(encoding="utf-8"), object_pairs_hook=assessment.unique)
        if type(manifest["schema_version"]) is not int or manifest["schema_version"] != 1:
            raise ValueError("不支持的检查清单版本")
        rows = manifest["rules"]
        if not isinstance(rows, list) or len({row["id"] for row in rows}) != len(rows):
            raise ValueError("检查清单格式错误或编号重复")
        chosen = {r["id"]: r for r in rows if r["method"] == "语义"}
        if Counter(r["trigger"] for r in chosen.values()) != GROUPS or not RELATED.keys() <= chosen.keys():
            raise ValueError("语义检查编号或入口与清单不符")
        reports = common.load_rules()
        for key, row in chosen.items():
            texts = [row[k] for k in ("title", "evidence", "limit")] + [row["cases"][k] for k in ("hit", "miss")]
            if (not re.fullmatch("[a-z][a-z0-9-]*", key) or row["basis"] != "判断"
                    or any(not isinstance(text, str) or not text.strip() for text in texts)
                    or row["report_rule"] is not None and row["report_rule"] not in reports):
                raise ValueError("语义检查清单字段不符")
        return chosen
    except (OSError, KeyError, TypeError, RecursionError) as exc:
        raise ValueError("无法读取语义检查清单") from exc


def _has_resource(text, name):
    if RESOURCE.search(text):
        return True
    if any(not path.startswith("scripts/") for _, path in markdown.command_paths(text, name)):
        return True
    for _, path in markdown.links(text):
        path = posixpath.normpath(path)
        if (path not in (".", "..", "SKILL.md") and not path.startswith(("/", "../", "~"))
                and not to_read.is_script(path, None)):
            return True
    return False


def _has_inline_code(text):
    # 区分指定语言的代码块与行内命令。普通行内文件名不算。
    fence = None
    selected = False
    for line in text.split("\n"):
        match = markdown.FENCE_RE.match(line)
        if fence:
            if match and match[1].startswith(fence) and not match[2].strip():
                fence = None
            elif selected and line.strip() and not line.lstrip().startswith(("#", "//")):
                return True
        elif match:
            fence = match[1]
            selected = match[2].strip().lower().partition(" ")[0] in LANGUAGES
        elif any(INLINE.match(span[2].strip()) for span in markdown.CODE_SPAN_RE.finditer(line)):
            return True
    return False


def _inputs(documents, result):
    resources = bool(result.get("files_going_into_output"))
    name = result.get("skill", {}).get("name")
    script = False
    for path, text in documents.items():
        if not isinstance(path, str) or not isinstance(text, str):
            raise ValueError("运行文件须为相对路径和脱敏文本")
        if path.startswith(("assets/", "templates/", "tests/", "test/", "evals/")):
            continue
        if path.lower().endswith(".md"):
            text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
            resources = resources or path.startswith("references/") or _has_resource(text, name)
            script = script or _has_inline_code(text)
        elif to_read.is_script(path, text):
            script = True
            resources = resources or bool(RESOURCE.search(text))
    return resources, script


def _rows(section, key):
    rows = section.get(key, [])
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("语义审查证据须为记录列表")
    return enumerate(rows)


def _signals(result):
    refs = defaultdict(list)
    for i, row in _rows(result, "findings"):
        refs[row["rule"]].append(f"#/findings/{i}")
    shared = result.get("lint", {}).get("common", {})
    for i, row in _rows(shared, "diagnostics"):
        refs[row["rule_id"]].append(f"#/lint/common/diagnostics/{i}")
    for i, row in _rows(result.get("scope", {}), "unverified"):
        refs[row["check"]].append(f"#/scope/unverified/{i}")
    return refs


def _validate_context(context, result, catalog):
    target, peers, selected = context["target"], context["peers"], context["selected"]
    lint, skill = result.get("lint", {}), result.get("skill", {})
    if (result.get("tool", "check.py") != "check.py" or lint.get("only") or "candidates" in skill
            or target not in (None, "portable", "claude-code") or target != lint.get("target", target)):
        raise ValueError("语义计划与检查入口或目标不符")
    if not isinstance(selected, list) or not set(selected) <= catalog.keys() or len(set(selected)) != len(selected):
        raise ValueError("语义检查编号未知或重复")
    if (not isinstance(peers, list) or any(not isinstance(p, str) or p.strip() != p or p in ("", ".", "..")
            or not p.isprintable() or "/" in p or "\\" in p for p in peers)
            or len(set(peers)) != len(peers) or skill.get("name") in peers):
        raise ValueError("其他候选须提供不同的名称，不能包含路径或目标自身")
    flags = {"has_resources", "has_script", "refactor"}
    if (set(context) != flags | {"target", "peers", "selected", "entry_sha256"}
            or any(type(context[k]) is not bool for k in flags)
            or context["entry_sha256"] is not None and not re.fullmatch("[0-9a-f]{64}", context["entry_sha256"])):
        raise ValueError("语义计划的输入范围或入口摘要无效")


def _build(context, result):
    catalog = rules()
    _validate_context(context, result, catalog)
    selected = context["selected"]
    missing = {
        "资源": None if context["has_resources"] else "未找到资源引用或相关运行说明",
        "有脚本": None if context["has_script"] else "未找到可读脚本或命令",
        "集合": None if context["peers"] else "未提供其他候选",
        "改造": None if context["refactor"] else "未要求改造",
    }
    refs = _signals(result)
    checks = {}
    for key, row in catalog.items():
        signals = []
        if missing.get(row["trigger"]):
            status, reason = "not_applicable", missing[row["trigger"]]
        elif row["trigger"] == "宿主" and not context["target"]:
            # 换个宿主会不会出事，没指定时只是没查，不是没有这个问题。
            status, reason = "not_selected", "未指定目标环境"
        elif selected and key not in selected:
            status, reason = "not_selected", "本次只查指定编号"
        else:
            status, reason = "pending", "待结合任务、原文和反例核对"
            signals = [ref for source in sorted(RELATED.get(key, ())) for ref in refs.get(source, ())]
        checks[key] = {field: row[field] for field in FIELDS}
        checks[key].update(status=status, reason=reason, signals=signals)
    return dict(schema_version=1, context=context, checks=checks)


def plan(documents, result, *, target=None, selected=(), refactor=False, peers=()):
    """只用调用者已筛选、脱敏的文本，不跟随目标提供的路径。"""
    try:
        if not isinstance(peers, (tuple, list)) or not isinstance(selected, (tuple, list)):
            raise ValueError("候选和语义检查编号须为列表")
        resources, script = _inputs(documents, result)
        digest = fingerprint(documents["SKILL.md"]) if "SKILL.md" in documents else None
        context = dict(target=target, peers=list(peers), selected=list(selected), refactor=refactor,
                       has_resources=resources, has_script=script, entry_sha256=digest)
        return _build(context, result)
    except (AttributeError, KeyError, TypeError) as exc:
        raise ValueError("语义计划输入格式错误") from exc


def validate(plan, result):
    """从保存的范围和原始结果重新选项、关联证据，不再打开目标目录。"""
    try:
        if type(plan["schema_version"]) is not int or plan != _build(plan["context"], result):
            raise ValueError("语义计划与清单、检查范围或证据索引不符")
    except (AttributeError, KeyError, TypeError) as exc:
        raise ValueError("语义计划或原始结果格式错误") from exc
