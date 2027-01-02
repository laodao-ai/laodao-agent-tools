#!/usr/bin/env python3
"""检查 .ldt/roadmap.md 有没有漏、先后成不成立，和 spec.md、design.md 对不对得上。

报告还在 .ldt/tasks/roadmap/ 里的话，也查它的总览。作者同意以后要归档，归档了就不查。
标了「已完成」的，查前置、归档的文档和试验的结论齐不齐。试验的文档由 ldt-spike 写。

只读文件，只用标准库。格式的定义在模板 README.md 的
「供脚本读的格式」，改格式时两边一起改。
退出码：0 没有问题，1 有问题，2 文件读不了，64 用法错误。
"""

import argparse
import re
import sys
from pathlib import Path

# Skill 常以软链接装进项目，要从真实位置往上找 lib/。复制安装的，lib/ 就在 Skill 目录里。
sys.path.insert(0, str(next(folder / "lib/mdtables" for folder in Path(__file__).resolve().parents
                            if (folder / "lib/mdtables").is_dir())))
from mdtables import (duplicates, first_table, list_ids, names,  # noqa: E402
                      section, stage_report, strip_comments, subsections)

NONE = "无"
ALL = "全部"
WAITING, DOING, DONE, LATER = "未开始", "进行中", "已完成", "以后再说"
TRY, SPLIT = "先试", "先拆开"
ITEMS, STAGES = "先后和做法", "分成几段"
STANDINS, PREPARE = "先用什么顶着", "要作者准备的"
TABLES = {
    STAGES: ["段", "包括哪几项", "做完后能用的场景"],
    ITEMS: ["项", "做完后有什么", "涉及的领域", "要改的模块", "必须等哪几项", "大约几条行为", "怎么做", "状态"],
    STANDINS: ["项", "还缺什么", "先用什么顶着", "哪一项做好后换掉"],
    PREPARE: ["项", "要什么", "本机查到什么"],
}
TASK_ENDS = ("做完", "没做成")
# ldt-spike 的 review.md 里「结论」那张表的列。
CONCLUSION = ["问题", "在哪里", "结论", "怎么做到的，或卡在哪里"]
STATES = (WAITING, DOING, DONE, LATER)
# 初定的数，还没有用实际做过的块校准。只用来提醒，不算问题。
MANY = 8


def agreed(text):
    return re.search(r"^状态：作者已同意（\d{4}-\d{2}-\d{2}）$", text, flags=re.M) is not None


def read_tables(text, problems):
    tables = {}
    for title, columns in TABLES.items():
        body = section(text, title)
        if body is None:
            problems.append(f"roadmap.md 缺「{title}」一节")
            continue
        if title in (STANDINS, PREPARE) and re.match(r"无：\S", body.strip()):
            tables[title] = []
            continue
        header, rows = first_table(body)
        if header != columns:
            problems.append(f"「{title}」的列应为：{'、'.join(columns)}")
            continue
        for row in rows:
            if len(row) != len(columns):
                problems.append(f"「{title}」里 {row[0]} 一行的格数不对")
            elif not all(row):
                problems.append(f"「{title}」里 {row[0] or '某'} 一行有空格子")
        tables[title] = [row for row in rows if len(row) == len(columns)]
    return tables


def kind_of(how):
    """返回「怎么做」冒号前的那个词，格式不对或写「无」的返回空。"""
    match = re.match(rf"(直接做|先细化|{TRY}|{SPLIT})：\S", how)
    return match[1] if match else ""


def mentions(text, number):
    return re.search(rf"(?<![A-Za-z0-9-]){re.escape(number)}(?!\d)", text) is not None


def ancestors(waits, item):
    """返回 item 直接或间接要等的各项。waits 里没有绕圈的。"""
    found, todo = set(), list(waits[item])
    while todo:
        name = todo.pop()
        if name not in found:
            found.add(name)
            todo += waits[name]
    return found


def folder(item, state):
    """返回这一项的文档该在的目录，相对 .ldt/。"""
    return f"{'archived' if state == DONE else 'tasks'}/{item}"


def spike_gap(text):
    """返回试验的 review.md 离「有结论」还差什么，不差返回空。"""
    text = strip_comments(text)
    if not re.search(r"^状态：有结论（\d{4}-\d{2}-\d{2}）$", text, flags=re.M):
        return "状态行不是「状态：有结论（年-月-日）」"
    header, rows = first_table(section(text, "结论"))
    if header != CONCLUSION or not rows:
        return f"「结论」里要有一张表，列是：{'、'.join(CONCLUSION)}"
    for row in rows:
        if len(row) != len(CONCLUSION) or row[2] not in ("做得到", "做不到"):
            return f"「{row[0]}」的结论要写「做得到」或「做不到」"
    return ""


def task_gap(item, name, text):
    """返回归档的任务哪里不对，没有返回空。"""
    head = re.match(r"---\n(.*?)\n---\n", text, flags=re.S)
    fields = dict(re.findall(r"^(\w+):[ \t]*(.*?)[ \t]*$", head[1], flags=re.M)) if head else {}
    if fields.get("id") != f"{item}-{name}":
        return f"{name}.md 的 id 应为 {item}-{name}"
    if fields.get("status") not in TASK_ENDS:
        return f"{name}.md 的状态应为「{'」或「'.join(TASK_ENDS)}」"
    return ""


def archive_gaps(base, roadmap_raw):
    """返回标了「已完成」的各项，归档的文档有哪些问题。没有 review.md 的由 check_progress 报。"""
    problems = []
    for row in item_rows(roadmap_raw):
        item, kind = row[0], kind_of(row[6])
        place = base / folder(item, DONE)
        if row[7] != DONE or not (place / "review.md").is_file():
            continue
        tasks = sorted(path for path in place.glob("T*.md") if re.fullmatch(r"T\d+", path.stem))
        gaps = [task_gap(item, path.stem, path.read_text(encoding="utf-8")) for path in tasks]
        if kind == TRY:
            gaps.append(spike_gap((place / "review.md").read_text(encoding="utf-8")))
            gaps.append("" if tasks else "没有任务，至少要有 T1.md")
        if (base / folder(item, DOING)).exists():
            gaps.append(f".ldt/{folder(item, DOING)}/ 还在，要整个挪到 archived/")
        problems += [f"{item} 标了「{DONE}」：{gap}" for gap in gaps if gap]
    return problems


def check_progress(rows, waits, feasibility, recorded):
    """查状态和事实对不对得上，以及试验有没有排晚。"""
    problems, notes = [], []
    states = {row[0]: row[7] for row in rows}
    kinds = {row[0]: kind_of(row[6]) for row in rows}
    trials = {row[0]: row[1] + row[6] for row in rows if kinds[row[0]] == TRY}
    open_questions = [row[0] for row in feasibility if len(row) > 2 and row[2].startswith("待验证")]
    order = list(states)
    for item, state in states.items():
        if state not in (DOING, DONE):
            continue
        unfinished = [name for name in waits[item] if states[name] != DONE]
        if unfinished:
            problems.append(f"{item} 标了「{state}」，必须等的 {'、'.join(unfinished)} 还没做完")
        if kinds[item] == SPLIT:
            problems.append(f"{item} 标了「{state}」，却还没拆开")
        if state == DONE and item not in recorded:
            problems.append(f"{item} 标了「{DONE}」，没有 .ldt/{folder(item, state)}/review.md")
        if state == DOING and kinds[item] == TRY and item not in recorded:
            notes.append(f"{item} 在试，还没有计划 .ldt/{folder(item, state)}/review.md。用 ldt-spike 先写计划")
    for number in open_questions:
        tried = [item for item, text in trials.items() if mentions(text, number)]
        if not tried:
            problems.append(f"{number} 还没验证，没有哪一项「{TRY}」写了它的编号")
        elif all(states[item] == DONE for item in tried):
            problems.append(f"{number} 的试验（{'、'.join(tried)}）都做完了，spec.md 里还是「待验证」")
    for item in trials:
        if states[item] in (DONE, LATER):
            continue
        needed = ancestors(waits, item)
        early = [name for name in order[:order.index(item)]
                 if kinds[name] not in ("", TRY) and states[name] not in (DONE, LATER) and name not in needed]
        if early:
            shown = "、".join(early[:5]) + (" 等" if len(early) > 5 else "")
            notes.append(f"{item} 要试的还没结论，前面却排了 {len(early)} 个功能块：{shown}。"
                         "逐个问用不用得到这个结论，用得到的排到它后面")
    return problems, notes


def check_splitting(rows, stages):
    """还没拆开的大块，只能留在两段以后。只有试验和准备的段不算。"""
    problems, notes = [], []
    info = {row[0]: (kind_of(row[6]), row[7]) for row in rows}
    near = []
    for stage, cell, _ in stages:
        blocks = [name for name in names(cell) if name in info and info[name][0] not in ("", TRY)
                  and info[name][1] not in (DONE, LATER)]
        if blocks:
            near.append((stage, [name for name in blocks if info[name][0] == SPLIT]))
    for index, (stage, coarse) in enumerate(near[:2]):
        if coarse and index == 0:
            problems.append(f"「{stage}」是最近要做的一段，{'、'.join(coarse)} 还没拆开")
        elif coarse:
            notes.append(f"「{stage}」是再下一段，{'、'.join(coarse)} 该拆开了")
    return problems, notes


def blocked_by(waits, item):
    """返回直接或间接要等 item 的各项。waits 是 {项: 必须等的各项}，里面没有绕圈的。"""
    found = {item}
    for name, targets in waits.items():
        if found & set(targets):
            found.add(name)
    return [name for name in waits if name in found and name != item]


def check(roadmap_raw, spec_raw, design_raw, recorded=()):
    """recorded 是已经有记录的各项的编号。"""
    problems, notes = [], []
    roadmap, spec, design = (strip_comments(t) for t in (roadmap_raw, spec_raw, design_raw))

    if "<!--" in roadmap_raw:
        problems.append("roadmap.md 里还有模板的注释")
    left = re.findall(r"<[^<>\n]*[\u4e00-\u9fff][^<>\n]*>", roadmap)
    if left:
        problems.append(f"roadmap.md 里还有没填的模板提示：{left[0]}，共 {len(left)} 处")
    if not agreed(roadmap) and not re.search(r"^状态：草稿$", roadmap, flags=re.M):
        problems.append("开头要有一行「状态：草稿」或「状态：作者已同意（年-月-日）」")
    whole = section(roadmap, "整个项目怎么做") or ""
    for name in ("技术路线细化", "测试环境", "并行"):
        if not re.search(rf"^- {name}：\S", whole, flags=re.M):
            problems.append(f"「整个项目怎么做」没有写「- {name}：」")

    tables = read_tables(roadmap, problems)
    if ITEMS not in tables:
        return problems, notes
    rows = tables[ITEMS]
    order = [row[0] for row in rows]
    if not rows:
        problems.append("「先后和做法」是空的")
    for item in duplicates(order):
        problems.append(f"{item} 写了两行")

    domains = [row[0] for row in first_table(section(spec, "领域"))[1] if row[0]]
    module_rows = [row for row in first_table(section(design, "模块"))[1] if len(row) == 5]
    modules = [row[0] for row in module_rows]
    owners = {}
    for name, _, _, behaviors, _ in module_rows:
        for domain in re.findall(r"RB-([A-Z0-9]+)-", behaviors):
            owners.setdefault(domain, set()).add(name)

    later = {row[0] for row in rows if row[7] == LATER}
    used_domains, used_modules, waits, blocks = set(), set(), {}, []
    for index, (item, _, domain_cell, module_cell, wait, count, how, state) in enumerate(rows):
        if not re.fullmatch(r"P-\d{2,}", item):
            problems.append(f"「{item}」要写成 P-01 这样的编号")
        if state not in STATES:
            problems.append(f"{item}：状态只能是{'、'.join(STATES)}")
        waits[item] = []
        for target in [] if wait == NONE else names(wait):
            if target not in order:
                problems.append(f"{item} 必须等的「{target}」不存在")
            elif target not in order[:index]:
                problems.append(f"{item} 必须等 {target}，{target} 却排在它后面")
            else:
                waits[item].append(target)
                if target in later and state != LATER:
                    problems.append(f"{item} 必须等 {target}，{target} 却标了「{LATER}」")
        listed = [] if domain_cell == NONE else names(domain_cell)
        touched = [] if module_cell in (NONE, ALL) else names(module_cell)
        problems.extend(f"{item}：spec.md 没有领域「{name}」" for name in listed if name not in domains)
        problems.extend(f"{item}：design.md 没有模块「{name}」" for name in touched if name not in modules)

        kind = kind_of(how)
        if not kind and how != NONE:
            problems.append(f"{item}：「怎么做」要以「直接做：」「先细化：」「{TRY}：」或「{SPLIT}：」开头，"
                            "后面写理由；准备项写「无」")
        if kind and kind != TRY:
            blocks.append((item, kind))
            used_domains.update(listed)
            used_modules.update(modules if module_cell == ALL else touched)
            if re.fullmatch(r"\d+", count):
                if int(count) > MANY and kind != SPLIT:
                    notes.append(f"{item} 大约有 {count} 条行为，超过 {MANY} 条。能拆就拆，不拆的说明为什么")
            elif state != LATER and kind != SPLIT:
                problems.append(f"{item}：「大约几条行为」要写一个数字")
            unchanged = [f"{name}（{'、'.join(sorted(owners[name]))}）" for name in listed
                         if module_cell != ALL and owners.get(name) and not owners[name] & set(touched)]
            if unchanged:
                notes.append(f"{item} 涉及这些领域，却不改负责它们的模块：{'、'.join(unchanged)}。确认不是漏了")

    for name in domains:
        if name not in used_domains:
            problems.append(f"领域 {name} 没有排到哪个功能块")
    for name in modules:
        if name not in used_modules:
            problems.append(f"模块 {name} 没有哪个功能块要改它")
    for found in (check_progress(rows, waits, first_table(section(spec, "可行性"))[1], recorded),
                  check_splitting(rows, tables.get(STAGES, []))):
        problems.extend(found[0])
        notes.extend(found[1])
    if len(blocks) > 2 and all(how == "先细化" for _, how in blocks):
        notes.append("功能块全是「先细化」。逐项再对一遍「直接做」的四条")

    scenarios = list_ids(section(spec, "使用场景"), "RS")
    if STAGES in tables:
        placed = [name for row in tables[STAGES] for name in names(row[1])]
        for name in duplicates(placed):
            problems.append(f"{name} 属于不止一段")
        problems.extend(f"{name} 不属于任何一段" for name in order if name not in placed)
        problems.extend(f"「{STAGES}」里的「{name}」不存在" for name in placed if name not in order)
        if sorted(placed) == sorted(order) and placed != order:
            problems.append(f"「{STAGES}」里各项的先后和「{ITEMS}」不一样")
        usable = []
        for stage, _, cell in tables[STAGES]:
            if re.match(r"无：\S", cell):
                continue
            found = names(cell)
            usable += found
            problems.extend(f"「{stage}」做完后能用的「{name}」，spec.md 里没有" for name in found if name not in scenarios)
        problems.extend(f"场景 {name} 没有写从哪一段起能用" for name in scenarios if name not in usable)

    for item, missing, _, replaced in tables.get(STANDINS, []):
        for name in [item, *names(replaced)]:
            if name not in order:
                problems.append(f"「{STANDINS}」里的「{name}」不存在")
            elif name != item and item in order and order.index(name) <= order.index(item):
                problems.append(f"{item} 缺的「{missing}」，{name} 排在它前面，不用顶着，或者编号写错了")
    for item, what, _ in tables.get(PREPARE, []):
        if item not in order:
            problems.append(f"「{PREPARE}」里的「{item}」不存在")
            continue
        waiting = blocked_by(waits, item)
        if waiting:
            notes.append(f"{item} 要作者先准备（{what}），挡着后面 {len(waiting)} 项：{'、'.join(waiting)}。确认它们都真的等不了")
    return problems, notes


def item_rows(roadmap_raw):
    rows = first_table(section(strip_comments(roadmap_raw), ITEMS))[1]
    return [row for row in rows if len(row) == len(TABLES[ITEMS]) and re.fullmatch(r"P-\d+", row[0])]


def recorded_items(base, roadmap_raw):
    """返回该在的目录里已经有 review.md 的各项。做完的看 archived/，别的看 tasks/。"""
    return {row[0] for row in item_rows(roadmap_raw) if (base / folder(row[0], row[7]) / "review.md").is_file()}


def check_report(report_raw, roadmap_raw):
    problems = []
    report, roadmap = strip_comments(report_raw), strip_comments(roadmap_raw)
    count = len(first_table(section(roadmap, ITEMS))[1])
    stages = [row[0] for row in first_table(section(roadmap, STAGES))[1]]
    blocks = subsections(section(report, "总览"))
    if not blocks or blocks[0][0] != STAGES:
        return [f"报告的「总览」第一块要是「### {STAGES}」"]
    body = blocks[0][1]
    if not re.search(rf"(?<!\d){count} 项", body):
        problems.append(f"报告的总览里没有写「{count} 项」")
    if [row[0] for row in first_table(body)[1]] != stages:
        problems.append(f"报告的总览里各段和 roadmap.md 不一样，应为：{'、'.join(stages)}")
    return problems


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(64, f"用法错误：{message}\n")


def main(argv=None):
    parser = Parser(description="检查 .ldt/roadmap.md")
    parser.add_argument("root", nargs="?", default=".", help="项目根目录，默认当前目录")
    args = parser.parse_args(argv)
    base = Path(args.root) / ".ldt"
    try:
        texts = [(base / name).read_text(encoding="utf-8") for name in ("roadmap.md", "spec.md", "design.md")]
        path = stage_report(base, "tasks", "roadmap")
        report = path.read_text(encoding="utf-8") if path else None
        gaps = archive_gaps(base, texts[0])
    except (OSError, UnicodeDecodeError) as error:
        print(f"读不了：{error}", file=sys.stderr)
        return 2
    problems, notes = check(*texts, recorded=recorded_items(base, texts[0]))
    problems += gaps
    if agreed(texts[0]):
        if path:
            problems.append(f"作者已同意，.ldt/tasks/{path.parent.name}/ 还在，要整个挪到 .ldt/archived/")
    elif report is None:
        notes.append("还没有报告，没查它的总览。写好报告再跑一次")
    else:
        problems.extend(check_report(report, texts[0]))
    print(f"问题（{len(problems)}）")
    for line in problems:
        print(f"- {line}")
    print(f"提醒（{len(notes)}）")
    for line in notes:
        print(f"- {line}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
