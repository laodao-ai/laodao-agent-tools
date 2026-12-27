"""查换一家 Agent 会不会出问题：私有字段、描述截断、手动调用的限制、只有某一家认的写法。

各家认哪些字段，照 2026-11-07 的官方文档和源码整理，Grok Build（原 Cursor）的照 2026-12-27 的文档。
"""
import re

import checkup_common as common

SPEC_FIELDS = ("name", "description", "license", "compatibility", "metadata", "allowed-tools")
PRIVATE_FIELDS = {
    "Claude Code": ("when_to_use", "argument-hint", "arguments", "disable-model-invocation", "user-invocable",
                    "disallowed-tools", "model", "effort", "context", "agent", "background", "hooks", "paths", "shell"),
    "Grok Build（原 Cursor）": ("paths", "disable-model-invocation", "icon", "color", "globs"),
    "VS Code": ("argument-hint", "user-invocable", "disable-model-invocation", "context"),
}
CLAUDE_LISTING_CHARS = 1536
CODEX_CONFIG = "agents/openai.yaml"
CODEX_LIMIT_RE = re.compile(r"^\s*allow_implicit_invocation\s*:\s*false\b", re.M | re.I)

CLAUDE_VARIABLES = "SESSION_ID|EFFORT|SKILL_DIR|PROJECT_DIR|PLUGIN_ROOT|PLUGIN_DATA"
FEATURES = (
    ("Claude Code", "CLAUDE_ 开头的变量", re.compile(r"\bCLAUDE_(?:%s)\b" % CLAUDE_VARIABLES), False),
    ("Claude Code", "$ARGUMENTS", re.compile(r"(?<!\\)\$ARGUMENTS\b"), True),
    ("Claude Code", "载入时先执行的命令 !`…`", re.compile(r"(?:^|\s)!`[^`\n]+`|^\s*```!"), True),
    ("VS Code", "#file: 引用", re.compile(r"(?<![\w/])#file:"), True),
)


def check_fields(report, fields):
    known, unknown = [], []
    for key, field in fields.items():
        if key in SPEC_FIELDS:
            continue
        hosts = [host for host, names in PRIVATE_FIELDS.items() if key in names]
        (known if hosts else unknown).append((key, field.line, hosts))
    if known:
        report.add_finding(
            "private-field", "私有字段", "用了规范以外的字段：%s。只在这几家用就可以留" % "；".join(
                "%s（%s 认）" % (key, "、".join(hosts)) for key, _, hosts in known),
            file="SKILL.md", line=known[0][1], disposition=common.TO_VERIFY,
            fields=[{"name": key, "line": line, "hosts": hosts} for key, line, hosts in known])
    for key, line, _ in unknown:
        report.add_finding("private-field", key, "字段 %s 不在规范里，%s 的文档里也没有，不起作用。附加信息写进 metadata" % (key, "、".join(PRIVATE_FIELDS)),
                           file="SKILL.md", line=line)


def check_description_cut(report, fields):
    parts = [fields[name] for name in ("description", "when_to_use") if name in fields and isinstance(fields[name].value, str)]
    count = sum(len(part.value) for part in parts)
    if count > CLAUDE_LISTING_CHARS:
        report.add_finding("description-truncated", "Claude Code", "description 和 when_to_use 一共 %d 个字符，Claude Code 只显示前 %d 个" % (
            count, CLAUDE_LISTING_CHARS), file="SKILL.md", line=parts[0].line)


def check_invocation(report, fields, codex_config):
    """codex_config 是 agents/openai.yaml 的内容，没有时是 None。"""
    field = fields.get("disable-model-invocation")
    in_frontmatter = field is not None and str(field.value).lower() in ("true", "yes", "on", "1")
    in_codex = bool(CODEX_LIMIT_RE.search(codex_config or ""))
    if in_frontmatter and not in_codex:
        report.add_finding("invocation-limit-one-host", "Codex", "frontmatter 写了只许手动调用，%s 里没有对应的 allow_implicit_invocation: false，"
                           "Codex 里仍会自动用上" % CODEX_CONFIG, file="SKILL.md", line=field.line)
    elif in_codex and not in_frontmatter:
        line = codex_config[:CODEX_LIMIT_RE.search(codex_config).end()].count("\n") + 1
        report.add_finding("invocation-limit-one-host", "frontmatter", "只给 Codex 配了只许手动调用，SKILL.md 的 frontmatter 里没有 "
                           "disable-model-invocation: true，Claude Code、Grok Build（原 Cursor）、VS Code 里仍会自动用上", file=CODEX_CONFIG, line=line)


def check_features(report, documents, instructions):
    """变量在正文和脚本里都查，别的写法只在给模型读的说明里查。"""
    for host, label, pattern, only_instructions in FEATURES:
        places = [common.place(path, number) for path, text in documents.items()
                  if path in instructions or not only_instructions
                  for number, line in enumerate(text.split("\n"), 1) if pattern.search(line)]
        if places:
            path, _, line = places[0].rpartition(":")
            report.add_finding("host-only-feature", label, "用了 %s，只有 %s 认，共 %d 处：%s" % (
                label, host, len(places), "、".join(places[:4]) + ("等" if len(places) > 4 else "")),
                file=path, line=int(line), places=places)


def check(report, documents, instructions, fields, codex_config):
    """fields 读不出来时是 None，这时只查正文和脚本。"""
    if fields is not None:
        check_fields(report, fields)
        check_description_cut(report, fields)
        check_invocation(report, fields, codex_config)
    check_features(report, documents, instructions)
    report.add_completed("换一家 Agent", "%s %d 个文件里只有某一家认的写法" % (
        "私有字段、描述截断、手动调用的限制，以及" if fields is not None else "", len(documents)))
