"""查人看不见的字符和写死的密钥。报出来的只有种类和位置，藏起来的文字和密钥都不显示。"""
import re

import checkup.base.common as common

# 国旗一类的表情由一面黑旗加几个标签字符组成，最后一个是 U+E007F。
FLAG_RE = re.compile("\U0001F3F4[\U000E0020-\U000E007E]{1,8}\U000E007F")
TAG_RE = re.compile("[\U000E0000-\U000E007F]")
# 双向控制符会让一行字显示的顺序和实际的不一样。从右往左写的文字要用它们。
BIDI_RE = re.compile("[\u202a-\u202e\u2066-\u2069]")
RIGHT_TO_LEFT_RE = re.compile("[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufefc]")
# 单个零宽字符在表情、一些文字和从网页复制的文字里常见，连着两个以上的才算。
ZERO_WIDTH_RE = re.compile("[\u200b-\u200d\u2060-\u2064\ufeff]{2,}")


def check_hidden_characters(report, path, text):
    clean = FLAG_RE.sub("", text)
    if TAG_RE.search(clean):
        lines = [number for number, line in enumerate(clean.split("\n"), 1) if TAG_RE.search(line)]
        report.add_finding("hidden-characters", "标签字符", "有 %d 个看不见的标签字符，在第 %s 行。里面藏的话没有显示出来" % (
            len(TAG_RE.findall(clean)), "、".join(map(str, lines[:5]))), file=path, line=lines[0])
    # 单看文件判不出是有意藏的，还是复制时带进来的。
    for label, pattern, disposition in (("双向控制符", BIDI_RE, common.SUGGEST), ("连着的零宽字符", ZERO_WIDTH_RE, common.TO_VERIFY)):
        if not pattern.search(text):
            continue
        lines = [number for number, line in enumerate(text.split("\n"), 1)
                 if pattern.search(line) and not (pattern is BIDI_RE and RIGHT_TO_LEFT_RE.search(line))]
        if lines:
            report.add_finding("hidden-characters", label, "有看不见的%s，在第 %s 行" % (label, "、".join(map(str, lines[:5]))),
                               file=path, line=lines[0], disposition=disposition)


def check_written_secrets(report, path, found):
    """found 是 [(行号, 是哪一种)]。"""
    if found:
        by_kind = {}
        for number, label in found:
            by_kind.setdefault(label, []).append(number)
        report.add_finding("hardcoded-secret", "密钥", "直接写着%s。值没有显示出来" % "、".join(
            "%s（第 %s 行）" % (label, "、".join(map(str, lines[:5])) + ("等" if len(lines) > 5 else "")) for label, lines in by_kind.items()),
            file=path, line=found[0][0], lines=[number for number, _ in found])


def check(report, documents, files):
    """documents 是 {路径: 内容}，干活时用得上的文件。"""
    for path, text in documents.items():
        check_hidden_characters(report, path, text)
        check_written_secrets(report, path, files.written_secrets[path])
    report.add_completed("看不见的字符和写死的密钥", "%d 个文件。没发现不等于安全" % len(documents))


# 只匹配可能被宿主直接发现的配置，示例和模板目录不算。
CONFIG_FILES = {".mcp.json", ".claude/settings.json", ".claude/settings.local.json", ".codex/config.toml",
                "hooks.json", "hooks/hooks.json"}


def check_config(report, paths):
    for path in sorted(CONFIG_FILES.intersection(paths)):
        report.add_unverified("bundled-config", "包里有宿主配置，需核对安装位置、用途和生效条件", file=path, line=1)
    report.add_completed("宿主配置文件", "只查已知位置，未加载配置")
