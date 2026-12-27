"""把 --missed 找到的用户原话整理成触发题的候选。只做确定的事：去重、去掉不能当题的、标出像隐私的内容。

候选里是原话。脱敏、挑哪几条、该不该触发，由模型和用户来定。
"""
import os
import re

import checkup_evals as evals
import checkup_records as records
import checkup_secrets as secrets

SUFFIX = ".trigger-drafts.md"
# 比这长的多半贴了材料，离开当时的场景就看不懂。
LONGEST = 400
MOST = 40
PRIVATE_RES = (
    ("邮箱", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+", re.A)),
    ("网址", re.compile(r"\b\w+://|\bwww\.", re.A)),
    ("路径", re.compile(r"(?<![\w:/])(?:~|\.{1,2})?/[\w.-]+/|\b[A-Za-z]:\\|[\w.-]+/[\w./-]*\.[A-Za-z]\w{0,5}\b", re.A)),
    ("IP 地址", re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])")),
    ("长串数字", re.compile(r"(?<!\d)\d{7,}(?!\d)")),
    ("遮住的密钥", re.compile(r"\*\*\*|%s" % secrets.MASK)),
)
DROPPED = (("named", "点了它的名字，测不出触发"), ("long", "超过 %d 个字，多半贴了材料" % LONGEST),
           ("not_typed", "模型干活途中插的话，或者采用了界面的建议"), ("current", "当前会话里的"))
NOTICE = """**下面是会话里的用户原话，没有脱敏，只给用户本人看。** 候选由脚本按词找出来，没判断该不该触发。

- 「用上了」的，多半该触发。「没用上」的要读：是要它做的事，就是漏掉的；只是用词像、要的是别的事，可以当「不该用它」的题。
- 写进题库之前：去掉人名、公司名、项目名、路径这些内容，说法和语气照原样；给用户逐条看过、同意了再写。
- 不写进被查的 Skill 目录。题出完，这份文件可以删掉。"""


def place_for(name, folder):
    """候选写到哪个文件。不能放时抛 ValueError。"""
    folder = os.path.abspath(os.path.expanduser(folder))
    above = os.path.realpath(folder)
    while True:
        if os.path.isfile(os.path.join(above, "SKILL.md")):
            raise ValueError("候选里是用户原话，不能放进 Skill 目录：%s" % above)
        if os.path.dirname(above) == above:
            break
        above = os.path.dirname(above)
    path = os.path.join(folder, name + SUFFIX)
    if os.path.exists(path):
        raise ValueError("%s 已经有了，没有覆盖。换个目录，或者先挪走它" % path)
    return path


def why_not(hit, text, names):
    if hit["current_session"]:
        return "current"
    if hit["while_working"] or hit["accepted_suggestion"]:
        return "not_typed"
    if any(evals.names_skill(text, name) for name in names):
        return "named"
    return "long" if len(text) > LONGEST else None


def collect(hits, names):
    """返回 (候选, {为什么没要: 几句})。hits 里最近的在前，同一句话只留最近的那次。"""
    kept, dropped = {}, {key: 0 for key, _ in DROPPED}
    for hit in hits:
        text = secrets.hide(records.hide_secrets(hit["full"].strip()))[0]
        reason = why_not(hit, text, names)
        if reason:
            dropped[reason] += 1
            continue
        same = re.sub(r"[\s，。！？,.!?]+", "", text).lower()
        draft = kept.setdefault(same, {"text": text, "at": hit["at"], "agent": hit["agent"], "times": 0, "used": 0,
                                       "loaded_before": bool(hit["loaded_before"]),
                                       "private": [label for label, pattern in PRIVATE_RES if pattern.search(text)]})
        draft["times"] += 1
        draft["used"] += bool(hit["used_this_turn"])
    return list(kept.values()), dropped


def to_markdown(name, words, drafts, dropped):
    used = [draft for draft in drafts if draft["used"]]
    unused = [draft for draft in drafts if not draft["used"]]
    lines = ["# %s 的触发题候选" % name, "", NOTICE, "", "找的词：%s" % "、".join(words), ""]
    left_out = "；".join("%s %d 句" % (label, dropped[key]) for key, label in DROPPED if dropped[key])
    lines += ["没列进来的：%s。" % left_out, ""] if left_out else []
    number = 0
    for title, group in (("当时用上了它", used), ("当时没用上它", unused)):
        lines += ["## %s（%d）" % (title, len(group)), ""]
        for draft in group[:MOST]:
            number += 1
            lines += draft_lines(number, draft)
        if len(group) > MOST:
            lines += ["另有 %d 句更早的没列。" % (len(group) - MOST), ""]
        if not group:
            lines += ["没有。", ""]
    return "\n".join(lines)


def draft_lines(number, draft):
    notes = ["%s，%s" % (draft["at"] or "时间不明", draft["agent"])]
    if draft["times"] > 1:
        notes.append("说过 %d 次，用上 %d 次" % (draft["times"], draft["used"]))
    if draft["loaded_before"]:
        notes.append("这场会话里之前已经载入过它")
    if draft["private"]:
        notes.append("里面像是有：%s" % "、".join(draft["private"]))
    return ["### %d" % number, "", "；".join(notes), ""] + [("> " + line).rstrip() for line in draft["text"].split("\n")] + [""]


def write(path, text):
    """只许本人读写。"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as handle:
        handle.write(text)
