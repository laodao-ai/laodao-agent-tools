"""查说明文字的篇幅和重复：正文长短、长参考文件的目录、重复的句子。"""
import re

import checkup.base.common as common
import checkup.base.markdown as markdown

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
PERSONAL_DIR = re.compile(r"""(?:^|[\s="'(])(?:/(?:Users|home)/|[A-Za-z]:[\\/]Users[\\/])(?!Shared/|Public[\\/])[\w.-]+[\\/]""", re.I)
COMMAND = re.compile(r"^\s*(?:\$\s+)?(?:python[23]?(?:\.\d+)?|node|bash|sh|zsh|cd|cp|cat|source|exec)\s+")


def check_personal_paths(report, path, text):
    """只提示说明里明确的命令，不在诊断中复制个人路径。"""
    for line, code in markdown.code_lines(text, languages=("", "sh", "bash", "zsh", "shell", "powershell", "cmd")):
        if COMMAND.match(code) and PERSONAL_DIR.search(code):
            report.add_unverified("personal-path", "命令含固定的个人主目录，分发时需核对能否换机器运行",
                                  file=path, line=line)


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


def section_exists(text, anchor):
    """只认能对应上的简单 Markdown 标题和显式锚点。找不到仍照常检查目录。"""
    for _, line in markdown.prose_lines(text):
        heading = re.match(r"^ {0,3}#{1,6}\s+(.+?)(?:\s+#+)?\s*$", line)
        if heading and heading.group(1).lower().replace(" ", "-") == anchor.lower():
            return True
        if re.search(r"""<a\s+(?:name|id)=["']%s["']""" % re.escape(anchor), line, re.I):
            return True
    return False


def check_references(report, documents, direct_links):
    """documents 是 {路径: 内容}。没有目录的合成一条。"""
    long_ones, missing = 0, []
    for path, text in documents.items():
        lines = text.rstrip().split("\n")
        if path == "SKILL.md" or len(lines) <= LONG_REFERENCE_LINES:
            continue
        long_ones += 1
        if not has_contents(lines) and not any(section_exists(text, anchor) for anchor in direct_links.get(path, ())):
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
