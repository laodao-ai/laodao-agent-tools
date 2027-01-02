"""检查入口标记、元数据和指定宿主的兼容性。宿主差异只给复核线索。"""
import re

import checkup.base.frontmatter as frontmatter
import checkup.lint.text as text_check

SPEC_FIELDS_CHECKED = ("name", "description", "compatibility", "metadata")
SPEC_FIELDS = set(SPEC_FIELDS_CHECKED) | {"license", "allowed-tools"}
# 文档快照，只用于定位要核对的写法。不能由此断定用户的版本接受哪些字段。
CLAUDE_FIELDS = {"when_to_use", "argument-hint", "arguments", "disable-model-invocation", "user-invocable",
                 "disallowed-tools", "model", "effort", "context", "agent", "background", "hooks", "paths", "shell"}
CLAUDE_LISTING_CHARS = 1536
ARGUMENT_MARK = re.compile(r"(?<![\\A-Z])\$[0-9](?![0-9])")


def check_spec(report, files, folder_name, target):
    if "SKILL.md" not in files.entry_names:
        similar = next(iter(files.entry_names), None)
        message = "文件名是 %s，要改成 SKILL.md，大小写要一致" % similar if similar else "目录里没有 SKILL.md"
        report.add_finding("skill-md-invalid", "SKILL.md", message, lint_id="skill-md-missing", file=similar)
        report.add_completed("开放规范", "没有 SKILL.md，其余条款不适用")
        return
    text = files.text("SKILL.md")
    if text is None or "\0" in text:
        reason = "SKILL.md 读不了，或不是 UTF-8" if text is None else "SKILL.md 里有 NUL 字符，不是正常的文本，没有往下查"
        report.add_unverified("开放规范", reason, file="SKILL.md", blocks_pass=True)
        return
    try:
        lines, body, body_line = frontmatter.split_document(text)
    except frontmatter.Missing as exc:
        report.add_finding("skill-md-invalid", "frontmatter", exc.reason, lint_id="frontmatter-missing", file="SKILL.md", line=exc.line)
        report.add_completed("开放规范", "没有 frontmatter，字段的条款不适用")
        return
    if not body.strip():
        report.add_finding("skill-md-invalid", "正文", "frontmatter 后面没有正文", lint_id="body-missing", file="SKILL.md")
    text_check.check_body_length(report, body, body_line)
    try:
        fields, skipped = frontmatter.parse_known(lines)
    except frontmatter.InvalidYaml as exc:
        report.add_finding("skill-md-invalid", "frontmatter", exc.reason, lint_id="frontmatter-invalid", file="SKILL.md", line=exc.line)
        report.add_unverified("开放规范", "frontmatter 不是合法的 YAML，字段的条款没法查，改好后重跑",
                              file="SKILL.md", line=exc.line, blocks_pass=True)
        return
    except frontmatter.Unsupported as exc:
        report.add_unverified("开放规范", "frontmatter 解析不了：%s。字段的条款没查" % exc.reason,
                              file="SKILL.md", line=exc.line, blocks_pass=True)
        return
    hooks = fields.get("hooks") or skipped.get("hooks")
    if hooks:
        report.add_unverified("bundled-config", "入口声明了 hooks，需核对宿主、触发时机和授权",
                              file="SKILL.md", line=hooks.line)
    if target:
        check_target(report, target, fields, skipped, body, body_line)
    else:
        report.add_not_checked("宿主兼容性", "未指定 --target，不套用特定宿主的字段、参数和显示限制")
    parsed_all = not skipped
    # 宿主自己的字段也要列。文件头有一处不合法，宿主就可能不载入整个 Skill，这里又判不出是不是写错。
    for key, item in skipped.items():
        if key == "hooks":  # 正常就是多层的写法，前面已经单独列为需核对
            continue
        report.add_unverified("开放规范", "字段 %s 的值没读懂（第 %d 行：%s），只跳过了这一个字段" % (key, item.reason_line, item.reason),
                              file="SKILL.md", line=item.line, blocks_pass=True)
    if "name" not in skipped:
        check_name(report, fields.get("name"), folder_name)
    if "description" not in skipped:
        check_description(report, fields.get("description"))
    check_optional_fields(report, fields)
    checked = ["SKILL.md"] + (["frontmatter"] if parsed_all else []) + [
        name for name in SPEC_FIELDS_CHECKED if name not in skipped and (name in fields or name in ("name", "description"))]
    report.add_completed("开放规范", "、".join(checked), skipped_fields=list(skipped))


def has_text(field):
    return field is not None and field.kind in ("str", "ambiguous") and bool(field.value.strip())


def check_name(report, field, folder_name):
    if not has_text(field):
        report.add_finding("name-invalid", "name", "没有写 name，或不是文字", lint_id="name-missing", file="SKILL.md",
                           line=field.line if field else 1)
        return
    name, line = field.value, field.line
    if len(name) > 64:
        report.add_finding("name-invalid", "name", "name 有 %d 个字符，上限 64" % len(name), lint_id="name-length", file="SKILL.md", line=line)
    wrong = sorted({char for char in name if not (char == "-" or char.isalnum()) or char.lower() != char})
    unusual = sorted({char for char in name if char not in wrong and not re.match(r"[a-z0-9-]", char)})
    if wrong:
        report.add_finding("name-invalid", "name", "name 里有不允许的字符：%s" % " ".join(map(repr, wrong)),
                           lint_id="name-charset", file="SKILL.md", line=line)
    if unusual:
        report.add_unverified("开放规范", "name 里有 a-z 以外的字母：%s。规范同时写了 unicode 和 a-z，是否允许有歧义"
                              % " ".join(unusual), file="SKILL.md", line=line)
    if name.startswith("-") or name.endswith("-") or "--" in name:
        report.add_finding("name-invalid", "name", "name 以连字符开头或结尾，或连用了连字符：%s" % name,
                           lint_id="name-hyphen", file="SKILL.md", line=line)
    if name != folder_name:
        report.add_finding("name-invalid", "name", "name 是 %s，目录名是 %s" % (name, folder_name),
                           lint_id="name-dir-mismatch", file="SKILL.md", line=line)


def check_description(report, field):
    if not has_text(field):
        report.add_finding("description-invalid", "description", "没有写 description，或是空的，或不是文字",
                           lint_id="description-missing", file="SKILL.md", line=field.line if field else 1)
    elif len(field.value) > 1024:
        report.add_finding("description-invalid", "description",
                           "description 有 %d 个字符，上限 1024" % len(field.value), lint_id="description-length", file="SKILL.md", line=field.line)


def check_optional_fields(report, fields):
    compatibility = fields.get("compatibility")
    if compatibility:
        value = compatibility.value if isinstance(compatibility.value, str) else ""
        if not has_text(compatibility) or len(value) > 500:
            report.add_finding("skill-md-invalid", "compatibility",
                               "compatibility 要写成 1 到 500 个字符的非空文本，当前类型 %s，长度 %d" % (compatibility.kind, len(value)),
                               lint_id="compatibility-length", file="SKILL.md", line=compatibility.line)
    metadata = fields.get("metadata")
    if not metadata:
        return
    if metadata.kind != "map":
        report.add_finding("skill-md-invalid", "metadata", "metadata 应为字符串到字符串的映射",
                           lint_id="metadata-type", file="SKILL.md", line=metadata.line)
        return
    for key, field in metadata.value.items():
        kinds = {field.key_kind, field.kind}
        if kinds - {"str", "ambiguous"}:
            report.add_finding("skill-md-invalid", "metadata." + key, "metadata 的键和值都要写成字符串，数字和布尔值需要引号",
                               lint_id="metadata-type", file="SKILL.md", line=field.line)
        elif "ambiguous" in kinds:
            report.add_unverified("metadata-type", "不同 YAML 版本对这个键或值的类型判断不同，可用引号明确为字符串",
                                  file="SKILL.md", line=field.line)


def check_target(report, target, fields, skipped, body, body_line):
    claude = target == "claude-code"
    known = SPEC_FIELDS | CLAUDE_FIELDS if claude else SPEC_FIELDS
    for key, field in {**fields, **skipped}.items():
        if key not in known:
            report.add_unverified("private-field", "字段 %s 不在 %s 的已核对清单，需确认目标环境是否支持" % (key, target),
                                  file="SKILL.md", line=field.line)
    tools = fields.get("allowed-tools")
    if "allowed-tools" in skipped:
        report.add_unverified("allowed-tools-type", "工具声明未能解析", file="SKILL.md", line=skipped["allowed-tools"].line)
    elif tools:
        if claude:
            valid = has_text(tools) or (tools.kind == "list" and tools.value and
                                        all(s.strip() for s in tools.value) and set(tools.item_kinds) == {"str"})
            expected = "工具名字符串或字符串列表"
        else:
            valid = has_text(tools) and "," not in re.sub(r"\([^()]*\)", "", tools.value)
            expected = "空格分隔的工具名字符串"
        if not valid:
            report.add_unverified("allowed-tools-type", "%s 按%s核对 allowed-tools，当前写法需复核" % (target, expected),
                                  file="SKILL.md", line=tools.line)
    report.add_completed("宿主兼容性", "%s 字段和工具声明，按 2026-11-07 资料核对，未运行宿主" % target)
    if not claude:
        return
    # 参数提示说明用了位置参数。没有声明也不能认定替换违背作者意图。
    if {"argument-hint", "arguments"}.isdisjoint(skipped.keys() | fields.keys()):
        for line, text in enumerate(body.split("\n"), body_line):
            if ARGUMENT_MARK.search(text):
                report.add_unverified("argument-mark-in-text", "有未转义的 $ 加数字，核对金额或 Shell 参数是否应保留原文",
                                      file="SKILL.md", line=line)
    parts = ("description", "when_to_use")
    unknown = next((key for key in parts if key in skipped or key in fields and not has_text(fields[key])), None)
    if unknown:
        report.add_unverified("description-truncated", "%s 无法按文本计数" % unknown, file="SKILL.md",
                              line=(skipped.get(unknown) or fields[unknown]).line)
    elif "description" in fields:
        count = sum(len(fields[key].value) for key in parts if key in fields)
        if count > CLAUDE_LISTING_CHARS:
            report.add_unverified("description-truncated",
                                  "描述和使用时机共 %d 字符，超过参考值 %d，需核对当前版本和显示设置" % (count, CLAUDE_LISTING_CHARS),
                                  file="SKILL.md", line=fields.get("when_to_use", fields["description"]).line)
