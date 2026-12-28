"""查说明文字的篇幅和重复：正文长短、长参考文件的目录、重复的句子、几个 Skill 的描述是否相近。"""
import re

import checkup_common as common
import checkup_markdown as markdown

MAX_BODY_LINES = 500
MAX_BODY_TOKENS = 5000
# token 数是估的，超出这么多才报。
REPORT_BODY_TOKENS = 6000
WIDE_RE = re.compile(r"[\u3000-\u9fff\uac00-\ud7af\uff00-\uffef]")
LONG_REFERENCE_LINES = 100
# 目录要在开头这么多行里。
TOC_LINES = 30
TOC_RE = re.compile(r"^\W*(?:目录|内容|contents|table of contents|toc)\W*$", re.I)
ANCHOR_LINK_RE = re.compile(r"\]\(#")
# 去掉空格和标点后，至少这么多个字完全相同才算重复。
REPEAT_LENGTH = 40
REPEATS_SHOWN = 3
# 两段描述的用词，共有的占全部的比例到这么多就列出来。
OVERLAP = 0.3

DOC_NAME_RE = re.compile(r"^(?:readme|changelog|changes|history|install(?:ation)?(?:[-_]guide)?|quick[-_]?(?:start|reference))"
                         r"(?:[._-][a-z]{2}(?:[-_][a-z]{2})?)?(?:\.(?:md|markdown|txt|rst))?$", re.I)
CJK_RE = re.compile(r"[\u3400-\u9fff]+")
LATIN_RE = re.compile(r"[a-z][a-z0-9]+")


# 2026-12 拿中文、英文的 SKILL.md 和代码各发给 Claude Opus 5.6 量过，照这两个数估，说明文字差 4% 以内，代码少估一成。换个模型会不一样。
TOKENS_PER_WIDE = 1.16
OTHERS_PER_TOKEN = 2.65


def estimate_tokens(text):
    """估 token 数：一个汉字算 1.16 个，其余 2.65 个字符算一个。没有用分词器。"""
    wide = len(WIDE_RE.findall(text))
    return wide * TOKENS_PER_WIDE + (len(text) - wide) / OTHERS_PER_TOKEN


def check_body_length(report, body, first_line):
    lines = body.rstrip().split("\n")
    said = ["有 %d 行，官方建议不到 %d 行" % (len(lines), MAX_BODY_LINES)] if len(lines) >= MAX_BODY_LINES else []
    total, cut = 0, None
    for number, line in enumerate(lines, first_line):
        total += estimate_tokens(line + "\n")
        if cut is None and total > MAX_BODY_TOKENS:
            cut = number
    if total >= REPORT_BODY_TOKENS:
        said.append("约 %d 个 token（估的），官方建议不到 %d 个，从第 %d 行起是超出的部分" % (round(total, -2), MAX_BODY_TOKENS, cut))
    if said:
        report.add_finding("body-too-long", "正文", "正文" + "；".join(said), file="SKILL.md", line=first_line,
                           lines=len(lines), estimated_tokens=round(total))


def has_contents(lines):
    head = lines[:TOC_LINES]
    return any(TOC_RE.match(line) for line in head) or sum(bool(ANCHOR_LINK_RE.search(line)) for line in head) >= 3


def check_references(report, documents):
    """documents 是 {路径: 内容}。没有目录的合成一条。"""
    long_ones, missing = 0, []
    for path, text in documents.items():
        lines = text.rstrip().split("\n")
        if path == "SKILL.md" or DOC_NAME_RE.match(path.split("/")[-1]) or len(lines) <= LONG_REFERENCE_LINES:
            continue
        long_ones += 1
        if not has_contents(lines):
            missing.append((path, len(lines)))
    if missing:
        missing.sort(key=lambda item: (-item[1], item[0]))
        report.add_finding("reference-no-toc", "目录", "%d 份参考文件超过 %d 行，前 %d 行里没找到目录：%s" % (
            len(missing), LONG_REFERENCE_LINES, TOC_LINES, "、".join("%s（%d 行）" % item for item in missing)),
            file=missing[0][0], line=1, files=[path for path, _ in missing])
    report.add_completed("篇幅", "SKILL.md 正文的行数和估算的 token 数；%d 份超过 %d 行的参考文件有没有目录" % (long_ones, LONG_REFERENCE_LINES))


def sentences(text):
    """返回 [(行号, 原句, 去掉空格和标点的样子)]。代码块、表格不算，网址不计字数。"""
    found = []
    for number, line in markdown.prose_lines(text):
        if line.lstrip().startswith("|"):
            continue
        for sentence in re.split(r"(?<=[。！？!?])|(?<=\.)\s", line):
            plain = re.sub(r"[\W_]+", "", re.sub(r"https?://[^\s)>]+", "", sentence)).lower()
            if len(plain) >= REPEAT_LENGTH:
                found.append((number, sentence.strip(), plain))
    return found


def check_repeats(report, documents):
    """重复的句子合成一条，每句写出在哪几处。"""
    places = {}
    for path, text in documents.items():
        for number, sentence, plain in sentences(text):
            places.setdefault(plain, []).append((common.place(path, number), sentence))
    repeated = [found for found in places.values() if len(found) > 1]
    if repeated:
        listed = []
        for found in repeated[:REPEATS_SHOWN]:
            sentence = found[0][1]
            listed.append("「%s」在 %s" % (sentence if len(sentence) <= 40 else sentence[:40] + "…", "、".join(where for where, _ in found)))
        path, _, line = repeated[0][0][0].rpartition(":")
        report.add_finding("repeated-text", "重复", "%d 句话写了不止一处%s：%s" % (
            len(repeated), "，前 %d 句是" % REPEATS_SHOWN if len(repeated) > REPEATS_SHOWN else "", "；".join(listed)),
            file=path, line=int(line), repeated=[[where for where, _ in found] for found in repeated])
    report.add_completed("重复的句子", "%d 份说明" % len(documents))


def check_extra_docs(report, paths, instructions):
    """子目录里的 README，说明里提到了就是有用的，不报。"""
    for path in paths:
        if not DOC_NAME_RE.match(path.split("/")[-1]):
            continue
        used = "/" in path and any(path in text for other, text in instructions.items() if other != path)
        if not used:
            report.add_finding("extra-docs", path, "Skill 目录里有 %s" % path, file=path)
    report.add_completed("多余的文档", "%d 个文件的名字" % len(paths))


# ── 几个 Skill 的描述 ─────────────────────────────────────

def words(text):
    """中文按相邻两个字算，英文按单词算。"""
    text = text.lower()
    found = set(LATIN_RE.findall(text))
    for run in CJK_RE.findall(text):
        found.update(run[index:index + 2] for index in range(len(run) - 1))
    return found


def check_overlap(report, descriptions):
    """descriptions 是 [(Skill 名, 描述, 行号)]。"""
    known = [(name, words(text), line) for name, text, line in descriptions]
    for index, (name, mine, line) in enumerate(known):
        for other, theirs, other_line in known[index + 1:]:
            shared, total = mine & theirs, mine | theirs
            if not total or len(shared) / len(total) < OVERLAP:
                continue
            share = round(100 * len(shared) / len(total))
            report.add_finding(
                "description-overlap", other, "%s 和 %s 的描述，用词有 %d%% 相同。读两边的描述，看会不会抢同一个请求" % (
                    name, other, share),
                file=name + "/SKILL.md", line=line, evidence=common.INFERRED, other=common.place(other + "/SKILL.md", other_line),
                shared_percent=share)
    report.add_completed("描述重叠", "%d 个 Skill 两两比了用词，%d%% 以上相同才列出来" % (len(known), OVERLAP * 100))
