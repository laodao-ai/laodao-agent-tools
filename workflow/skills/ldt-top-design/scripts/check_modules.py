#!/usr/bin/env python3
"""检查 .ldt/design.md 的模块划分和图，和 .ldt/spec.md 对不对得上。

报告还在 .ldt/tasks/top-design/ 里的话，也查报告。作者批准以后要归档，归档了就不查。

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
from mdtables import (duplicates, find_cycle, first_table, list_ids, names,  # noqa: E402
                      section, stage_report, strip_comments, subsections)

NONE = "无"
PENDING = "待定"
TABLES = {
    "技术路线": ["编号", "方面", "选了什么", "对应", "影响哪些模块", "试过没有", "理由"],
    "长期数据怎么存": ["数据", "谁写，几个同时写", "谁能读", "会涨多大，怎么清理", "怎么存"],
    "子系统": ["子系统", "责任", "怎么运行", "包含的模块", "和谁配合，怎么配合", "对应"],
    "模块": ["模块", "路径", "责任", "负责的行为", "可依赖"],
    "模块之间的契约": ["编号", "谁找谁", "给什么", "返回什么", "出错时怎么说"],
    "场景经过的模块": ["场景", "依次经过的模块", "说明"],
    "约束落实": ["约束", "相关模块", "靠什么保证", "怎么验收"],
    "状态归属": ["状态", "归谁", "说明"],
    "待验证的事做不到时改哪里": ["编号", "做不到时怎么变", "要改的模块"],
}
FALLBACK = "待验证的事做不到时改哪里"
STORAGE = "长期数据怎么存"
LIMITS = "比需求多加的限制"
ASPECTS = ["语言和运行环境", "程序和进程", "部件之间的通信", "数据存储", "关键库", "界面", "安装和升级"]
UNUSED = "不涉及："
# 长的写在前面，否则 -->> 会被认成 -->。
MESSAGE = re.compile(r"(.+?)\s*(-->>|->>|--x|-x|--\)|-\)|-->|->)\s*[+-]?(.+?)\s*:(.*)")
# 前面不能是字母、数字或连字符，免得从别的长编号中间认起。
REFERENCE = re.compile(r"(?<![A-Za-z0-9-])(?:ADR|R[SNCV]|D[TIFS])-\d{2,}(?!\d)")
SPEC_ID = re.compile(r"(?<![A-Za-z0-9-])R[SNCV]-\d{2,}(?!\d)")


def diagrams(body, kind):
    """返回一节里某种 Mermaid 图的列表，每张是（所在的三级标题，去掉首行的各行）。"""
    found, heading, block = [], "", None
    for line in (body or "").splitlines():
        text = line.strip()
        if text.startswith("```"):
            if block is None:
                block = [] if text == "```mermaid" else [None]
            else:
                if block and block[0] and block[0].split()[0] == kind:
                    found.append((heading, block[1:]))
                block = None
        elif block is None:
            if text.startswith("### "):
                heading = text[4:]
        elif text and not text.startswith("%%"):
            block.append(text)
    return found


def flow_edges(lines):
    """返回（实线集合，虚线集合，认不得的行）。节点带标签时用标签第一行当名字。"""
    labels, solid, dashed, strange = {}, set(), set(), []
    for line in lines:
        if re.match(r"(subgraph|direction|classDef|class|style|linkStyle)\b|end$", line):
            continue
        for name, label in re.findall(r"([\w-]+)[\[({]+\"?([^\"\])}]+)\"?[\])}]+", line):
            labels[name] = re.split(r"<br\s*/?>", label)[0].strip()
        bare = re.sub(r"([\w-]+)[\[({]+\"?[^\"\])}]+\"?[\])}]+", r"\1", line.rstrip(";"))
        parts = re.split(r"\s*(-->|-\.->)\s*", re.sub(r"\|[^|]*\|", " ", bare))
        groups = [[name.strip() for name in part.split("&")] for part in parts[::2]]
        if any(not re.fullmatch(r"[\w-]+", name) for group in groups for name in group):
            strange.append(line)
            continue
        for index, arrow in enumerate(parts[1::2]):
            pairs = {(a, b) for a in groups[index] for b in groups[index + 1]}
            (solid if arrow == "-->" else dashed).update(pairs)
    named = lambda pairs: {(labels.get(a, a), labels.get(b, b)) for a, b in pairs}
    return named(solid), named(dashed), strange


def count_text(systems, modules):
    """总览里该写的那一句，如「3 个子系统，9 个模块」。"""
    return (f"{len(systems)} 个子系统" if systems else "不分子系统") + f"，{len(modules)} 个模块"


def has_count(body, systems, modules):
    return re.search(r"(?<!\d)" + re.escape(count_text(systems, modules)), body) is not None


def heading_ids(body, prefix, where):
    """返回（各个三级标题的编号，没写编号的问题）。"""
    ids, problems = [], []
    for title, _ in subsections(body):
        match = re.match(rf"({prefix}-\d{{2,}}) \S", title)
        if match:
            ids.append(match[1])
        else:
            problems.append(f"「{where}」里「{title}」要以 {prefix}-01 这样的编号开头")
    return ids, problems


def check_sequence(title, lines, known, allowed):
    """allowed 是契约表里的（谁，找谁）。"""
    problems, people, people_names = [], {}, set()
    for line in lines:
        match = re.fullmatch(r"(?:create )?(participant|actor)\s+(.+?)(?:\s+as\s+(.+))?", line)
        if match:
            people[match[2]] = name = match[3] or match[2]
            if match[1] == "actor":
                people_names.add(name)
            elif name not in known:
                problems.append(f"{title}：模块表里没有「{name}」，外面的人和系统要用 actor")
            continue
        if re.match(r"(Note|note|alt|else|opt|break|loop|par|and|critical|option|rect|box)\b", line):
            continue
        match = MESSAGE.fullmatch(line)
        if not match:
            if ">>" in line:
                problems.append(f"{title}：认不得这一行，冒号要用半角：{line}")
            continue
        source, target = (people.get(match[i].strip(), match[i].strip()) for i in (1, 3))
        if not match[4].strip():
            problems.append(f"{title}：{source} 到 {target} 的箭头没写给的是什么")
        for name in (source, target):
            if name not in people.values() and name not in known:
                problems.append(f"{title}：「{name}」没有声明")
        if source == target or not {source, target} <= known:
            continue
        back = match[2].startswith("--")
        if ((target, source) if back else (source, target)) not in allowed:
            what = "还结果给" if back else "找"
            problems.append(f"{title}：{source} {what} {target}，契约表里没有对应的一行")
    if not any(re.match(r"(alt|opt|break|critical)\b", line) for line in lines):
        problems.append(f"{title}：没有画不成或中断时怎么走，用 alt、opt 或 break")
    return problems


def check_states(title, lines, known):
    problems, arrows = [], []
    for line in lines:
        match = re.fullmatch(r"(\[\*\]|[\w-]+)\s*-->\s*(\[\*\]|[\w-]+)\s*(?::\s*(.*))?", line)
        if not match:
            if "-->" in line:
                problems.append(f"{title}：认不得这一行：{line}")
            continue
        source, target, label = match.groups()
        arrows.append((source, target))
        who = re.split(r"[：:]", label or "")[0].strip()
        if who not in known and not (target == "[*]" and not label):
            problems.append(f"{title}：{source} 到 {target} 要写成「模块：什么事」，说明由谁来变")
    sources = {a for a, b in arrows if a != b}
    targets = {b for a, b in arrows if a != b}
    if "[*]" not in sources:
        problems.append(f"{title}：没有从 [*] 开始")
    for state in sorted((sources | targets) - {"[*]"}):
        if state not in sources:
            problems.append(f"{title}：状态「{state}」进去就出不来")
        if state not in targets:
            problems.append(f"{title}：没有办法到状态「{state}」")
    return problems


def check(spec_raw, design_raw, adr_raw):
    problems, notes = [], []
    spec, design, adr = (strip_comments(t) for t in (spec_raw, design_raw, adr_raw))

    if "<!--" in design_raw:
        problems.append("design.md 里还有模板的注释")
    # Mermaid 用 <br/> 换行，所以只认尖括号里含中文的。
    left = re.findall(r"<[^<>\n]*[\u4e00-\u9fff][^<>\n]*>", design)
    if left:
        problems.append(f"design.md 里还有没填的模板提示：{left[0]}，共 {len(left)} 处")

    tables = {}
    for title, columns in TABLES.items():
        body = section(design, title)
        if body is None:
            if title != "子系统":
                problems.append(f"design.md 缺「{title}」一节")
            continue
        if title in (FALLBACK, STORAGE) and re.match(r"无：\S", body.strip()):
            tables[title] = []
            continue
        header, rows = first_table(body)
        if header != columns:
            problems.append(f"「{title}」的列应为：{'、'.join(columns)}")
            continue
        bad = [row for row in rows if len(row) != len(columns)]
        for row in bad:
            problems.append(f"「{title}」里 {row[0]} 一行的格数不对")
        tables[title] = [row for row in rows if len(row) == len(columns)]
        for row in tables[title]:
            if not all(row):
                problems.append(f"「{title}」里 {row[0] or '某'} 一行有空格子，没有写「无」，没定写「待定」")

    modules = [row[0] for row in tables.get("模块", [])]
    known = set(modules)
    if "模块" in tables and not modules:
        problems.append("模块表是空的")
    for name in duplicates(modules):
        problems.append(f"模块 {name} 写了两行")

    def unknown(where, items, allowed=()):
        for item in items:
            if item not in known and item not in allowed:
                problems.append(f"{where}：模块表里没有「{item}」")

    overview = section(design, "总览")
    if overview is None:
        problems.append("design.md 缺「总览」一节")
    elif "模块" in tables:
        if not has_count(overview, tables.get("子系统", []), modules):
            problems.append(f"「总览」里没有写「{count_text(tables.get('子系统', []), modules)}」")
        drawn = " ".join(line for _, lines in diagrams(overview, "flowchart") for line in lines)
        if not drawn:
            problems.append("「总览」一节没有图")
        else:
            absent = [name for name in modules if not re.search(rf"(?<!\w){re.escape(name)}(?!\w)", drawn)]
            if absent:
                problems.append(f"「总览」的图里少了模块：{'、'.join(absent)}")

    tech = []
    if "技术路线" in tables:
        rows = tables["技术路线"]
        for number, aspect, choice, serves, affected, tried, _ in rows:
            tech.append(number)
            if not re.fullmatch(r"DT-\d{2,}", number):
                problems.append(f"「技术路线」里「{number}」要写成 DT-01 这样的编号")
            if choice.startswith(UNUSED):
                continue
            if not SPEC_ID.search(serves):
                problems.append(f"{number} {aspect}：「对应」没有写是 spec.md 的哪一条要它这样")
            if affected != NONE:
                unknown(f"{number} 影响哪些模块", names(affected), allowed=("全部",))
            if not re.match(r"试过|查过|没试", tried):
                problems.append(f"{number} {aspect}：「试过没有」要以「试过」「查过」或「没试」开头")
        absent = [name for name in ASPECTS if name not in [row[1] for row in rows]]
        if absent:
            problems.append(f"「技术路线」少了：{'、'.join(absent)}。不涉及的写「{UNUSED}<为什么>」")
        untried = [f"{row[0]} {row[1]}" for row in rows if row[5].startswith("没试") and not row[2].startswith(UNUSED)]
        if untried:
            notes.append(f"还没试过的技术选择：{'、'.join(untried)}。确认现在跑一下得不出答案，报告里要写明")

    domains = [row[0] for row in first_table(section(spec, "领域"))[1] if row[0]]
    owners = {}
    graph = {}
    for name, path, _, behaviors, depends in tables.get("模块", []):
        if path != PENDING and not re.fullmatch(r"`[^`]+/`", path):
            problems.append(f"模块 {name} 的路径要写成 `目录/`，没定写「待定」")
        for item in [] if behaviors == NONE else names(behaviors):
            match = re.fullmatch(r"RB-([A-Z0-9]+)-(\*|\d{2,})", item)
            if not match:
                problems.append(f"模块 {name} 负责的行为「{item}」写法不对")
            elif match[1] not in domains:
                problems.append(f"模块 {name} 负责的 {item}：spec.md 没有这个领域")
            else:
                owners.setdefault(match[1], []).append((match[2], name))
        graph[name] = [] if depends == NONE else names(depends)
        unknown(f"模块 {name} 的可依赖", graph[name])
    if "模块" in tables:
        for domain in domains:
            owned = owners.get(domain, [])
            numbers = [number for number, _ in owned]
            if not owned:
                problems.append(f"领域 {domain} 没有归到模块")
            elif duplicates(numbers) or ("*" in numbers and len(numbers) > 1):
                who = "、".join(name for _, name in owned)
                problems.append(f"领域 {domain} 的行为重复归属：{who}")
        cycle = find_cycle(graph)
        if cycle:
            problems.append("依赖绕成了圈：" + " → ".join(cycle))

    home = {name: row[0] for row in tables.get("子系统", []) for name in names(row[3])}

    def across(pair):
        return home.get(pair[0]) != home.get(pair[1])

    depends_on = {(name, target) for name, targets in graph.items() for target in targets}
    pairs, contract_ids = [], []
    for number, between, *_ in tables.get("模块之间的契约", []):
        contract_ids.append(number)
        if not re.fullmatch(r"DI-\d{2,}", number):
            problems.append(f"契约「{between}」的编号要写成 DI-01")
        sides = [side.strip() for side in between.split("→")]
        if len(sides) != 2:
            problems.append(f"契约「{between}」要写成「模块 → 模块」")
            continue
        unknown(f"契约「{between}」", sides)
        pairs.append(tuple(sides))
    contracts = set(pairs)
    if "模块之间的契约" in tables:
        for a, b in duplicates(pairs):
            problems.append(f"契约 {a} → {b} 写了两行")
        for a, b in sorted(depends_on - contracts):
            problems.append(f"{a} 依赖 {b}，契约表里没有这一行")
        for pair in sorted(contracts - depends_on):
            if set(pair) <= known and not across(pair):
                problems.append(f"契约 {pair[0]} → {pair[1]} 不在「可依赖」里")

    if "模块" in tables and len(modules) > 1:
        charts = diagrams(section(design, "模块"), "flowchart")
        if not charts:
            problems.append("「模块」一节没有模块关系图")
        solid, dashed = set(), set()
        for _, lines in charts:
            part = flow_edges(lines)
            solid |= part[0]
            dashed |= part[1]
            problems.extend(f"模块关系图：认不得这一行：{line}" for line in part[2])
        if charts:
            crossing = {pair for pair in contracts if across(pair)}
            for drawn, real, kind in ((solid, depends_on, "实线"), (dashed, crossing, "虚线")):
                for a, b in sorted(real - drawn):
                    problems.append(f"模块关系图少了{kind} {a} → {b}")
                for a, b in sorted(drawn - real):
                    problems.append(f"模块关系图多了{kind} {a} → {b}")

    flow_ids, state_ids = [], []
    flows = section(design, "关键流程")
    covered = re.findall(r"^- 场景：(.*)$", flows or "", flags=re.M)
    if flows is None:
        problems.append("design.md 缺「关键流程」一节")
    else:
        flow_ids, wrong = heading_ids(flows, "DF", "关键流程")
        problems.extend(wrong)
        charts = diagrams(flows, "sequenceDiagram")
        if not charts:
            problems.append("「关键流程」一节没有时序图")
        if len(covered) != len(charts):
            problems.append("「关键流程」里每张时序图要有一行「- 场景：」")
        for title, lines in charts:
            problems.extend(check_sequence(f"时序图「{title}」", lines, known, contracts))

    changes = section(design, "状态变化")
    if changes is None:
        problems.append("design.md 缺「状态变化」一节")
    elif not re.match(r"无：\S", changes.strip()):
        state_ids, wrong = heading_ids(changes, "DS", "状态变化")
        problems.extend(wrong)
        for title, text in subsections(changes):
            serves = re.search(r"^- 对应：(.*)$", text, flags=re.M)
            if not serves or not SPEC_ID.search(serves[1]):
                problems.append(f"状态图「{title}」下面要有一行「- 对应：」，写 spec.md 的编号")
        charts = diagrams(changes, "stateDiagram-v2")
        if not charts:
            problems.append("「状态变化」一节没有状态图，没有要画的写「无：<为什么>」")
        for title, lines in charts:
            problems.extend(check_states(f"状态图「{title}」", lines, known))

    if "子系统" in tables:
        for row in tables["子系统"]:
            if not SPEC_ID.search(row[5]):
                problems.append(f"子系统 {row[0]}：「对应」没有写是 spec.md 的哪一条要把它分出来")
        placed = [name for row in tables["子系统"] for name in names(row[3])]
        unknown("「子系统」", placed)
        for name in duplicates(placed):
            problems.append(f"模块 {name} 属于不止一个子系统")
        for name in modules:
            if name not in placed:
                problems.append(f"模块 {name} 不属于任何子系统")
        if "```" not in (section(design, "子系统") or ""):
            problems.append("「子系统」一节没有图")

    scenarios = list_ids(section(spec, "使用场景"), "RS")
    if not scenarios:
        problems.append("spec.md 的「使用场景」里没有找到 RS-01 这样的编号")
    plain = [item for item in scenarios if item not in names(",".join(covered))]
    if flows is not None and plain:
        notes.append(f"没有时序图的场景：{'、'.join(plain)}。确认走法简单，不用画")
    if "场景经过的模块" in tables:
        rows = tables["场景经过的模块"]
        used = set()
        for scenario, path, _ in rows:
            steps = [step.strip() for step in path.split("→") if step.strip()]
            unknown(f"场景 {scenario}", steps)
            used.update(steps)
        for scenario in scenarios:
            if scenario not in [row[0] for row in rows]:
                problems.append(f"场景 {scenario} 没有写经过哪些模块")
        for name in modules:
            if name not in used:
                notes.append(f"没有场景经过模块 {name}，对不上需求，确认不是多分的")

    constraints = list_ids(section(spec, "约束"), "RC")
    if "约束落实" in tables:
        rows = tables["约束落实"]
        listed = [row[0] for row in rows]
        for item in constraints:
            if item not in listed:
                problems.append(f"约束 {item} 没有写进「约束落实」")
        for item in duplicates(listed):
            problems.append(f"约束 {item} 在「约束落实」里不止一行")
        for item, related, _, _ in rows:
            unknown(f"约束 {item}", names(related), allowed=("全部",))

    if "状态归属" in tables:
        rows = tables["状态归属"]
        for state, owner, _ in rows:
            if owner != "外部" and owner not in known:
                problems.append(f"状态「{state}」归「{owner}」：要写一个模块名，或「外部」")
        for state in duplicates([row[0] for row in rows]):
            problems.append(f"状态「{state}」写了两行")
        for name in [row[0] for row in tables.get(STORAGE, [])]:
            if name not in [row[0] for row in rows]:
                problems.append(f"「{STORAGE}」里的「{name}」，「状态归属」里没有同名的一行")
        text = " ".join(" ".join(row) for row in rows)
        listed = [row[0] for row in first_table(section(spec, "外部系统和数据"))[1]]
        absent = [name for name in listed if name and name not in text]
        if absent:
            notes.append(f"「状态归属」没提到：{'、'.join(absent)}。长期数据要补上，外部系统可以不写")

    feasible = first_table(section(spec, "可行性"))[1]
    if FALLBACK in tables:
        listed = [row[0] for row in tables[FALLBACK]]
        for item in [row[0] for row in feasible if len(row) > 2 and row[2].startswith("待验证")]:
            if item not in listed:
                problems.append(f"{item} 还没验证，「{FALLBACK}」里没有写退路")
        for item in duplicates(listed):
            problems.append(f"{item} 在「{FALLBACK}」里不止一行")
        for item, _, related in tables[FALLBACK]:
            if related != NONE:
                unknown(f"{item} 做不到时要改的模块", names(related), allowed=("全部",))

    own = tech + contract_ids + flow_ids + state_ids
    for item in duplicates(own):
        problems.append(f"{item} 定义了两次")

    defined = set(scenarios) | set(constraints) | set(own)
    defined.update(list_ids(section(spec, "不做什么"), "RN"))
    defined.update(row[0] for row in feasible)
    defined.update(re.findall(r"^### (ADR-\d{3})\b", adr, flags=re.M))
    for item in sorted(set(REFERENCE.findall(design)) - defined):
        problems.append(f"design.md 引用的 {item} 找不到定义")

    involved = re.findall(r"^- 涉及：(.*)$", adr, flags=re.M)
    if modules and not any(known & set(names(line)) for line in involved):
        problems.append("adr.md 里没有哪条决定的「涉及」写了模块名，选这种分法的理由要记下来")
    return problems, notes


def check_report(report_raw, design_raw):
    """查报告的总览有没有先说分成了什么，和 design.md 一不一致。"""
    problems = []
    report, design = strip_comments(report_raw), strip_comments(design_raw)
    modules = [row[0] for row in first_table(section(design, "模块"))[1]]
    systems = [row for row in first_table(section(design, "子系统"))[1] if len(row) > 3]
    home = {name: row[0] for row in systems for name in names(row[3])}

    blocks = subsections(section(report, "总览"))
    if not blocks or blocks[0][0] != "分成了什么":
        problems.append("报告的「总览」第一块要是「### 分成了什么」")
    body = dict(blocks).get("分成了什么")
    if body is not None:
        if not has_count(body, systems, modules):
            problems.append(f"报告的总览里没有写「{count_text(systems, modules)}」")
        if not diagrams(body, "flowchart"):
            problems.append("报告的「分成了什么」没有图")
        header, rows = first_table(body)
        if header != ["模块", "属于", "管什么"]:
            problems.append("报告的「分成了什么」要有一张表，列是：模块、属于、管什么")
        else:
            listed = [row[0] for row in rows]
            for name in duplicates(listed):
                problems.append(f"报告的总览里，模块 {name} 写了两行")
            for name in modules:
                if name not in listed:
                    problems.append(f"报告的总览里少了模块 {name}")
            for row in rows:
                if row[0] not in modules:
                    problems.append(f"报告的总览里多了模块 {row[0]}，design.md 里没有")
                elif len(row) != 3 or not row[2]:
                    problems.append(f"报告的总览里，模块 {row[0]} 没写管什么")
                elif row[1] != home.get(row[0], NONE):
                    problems.append(f"报告的总览里，模块 {row[0]} 属于「{row[1]}」，design.md 里是「{home.get(row[0], NONE)}」")

    if len(blocks) < 2 or blocks[1][0] != "用什么做":
        problems.append("报告的「总览」第二块要是「### 用什么做」")
    body = dict(blocks).get("用什么做")
    if body is not None:
        header, rows = first_table(body)
        if header != ["方面", "选了什么", "试过没有"]:
            problems.append("报告的「用什么做」要有一张表，列是：方面、选了什么、试过没有")
        else:
            listed = [row[0] for row in rows]
            chosen = [row for row in first_table(section(design, "技术路线"))[1] if len(row) == 7]
            for aspect in dict.fromkeys(row[1] for row in chosen if not row[2].startswith(UNUSED)):
                if aspect not in listed:
                    problems.append(f"报告的「用什么做」少了「{aspect}」")

    for index, (title, what) in enumerate((("怎么用", "第三块"), ("装完以后有什么", "第四块")), start=2):
        if len(blocks) <= index or blocks[index][0] != title:
            problems.append(f"报告的「总览」{what}要是「### {title}」")
    if dict(blocks).get("怎么用") is not None and not diagrams(dict(blocks)["怎么用"], "flowchart"):
        problems.append("报告的「怎么用」没有图")
    installed = dict(blocks).get("装完以后有什么")
    if installed is not None and first_table(installed)[0] != ["东西", "有几份", "做什么用", "谁能改"]:
        problems.append("报告的「装完以后有什么」要有一张表，列是：东西、有几份、做什么用、谁能改")

    limits = dict(subsections(section(report, "替你先定的"))).get(LIMITS)
    if limits is None:
        problems.append(f"报告的「替你先定的」里没有「### {LIMITS}」")
    elif not re.match(r"无：\S", limits.strip()):
        header, rows = first_table(limits)
        if header != ["限制", "谁会受影响", "为哪条需求加的", "去掉会怎样"]:
            problems.append(f"「{LIMITS}」要有一张表，列是：限制、谁会受影响、为哪条需求加的、去掉会怎样。没有就写「无：<为什么>」")
        for row in rows if header else []:
            if len(row) != 4 or not SPEC_ID.search(row[2]):
                problems.append(f"「{LIMITS}」里「{row[0]}」说不出为哪条需求加的，设计里去掉它")

    for title, text in subsections(section(report, "候选的分法")):
        if not re.search(r"^- 技术路线：\S", text, flags=re.M):
            problems.append(f"候选的分法「{title}」没有写「- 技术路线：」")
        if not re.search(r"(?:\d+ 个子系统|不分子系统)，(?:约 )?\d+ 个模块", text):
            problems.append(f"候选的分法「{title}」没有写几个子系统、几个模块")
    return problems


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(64, f"用法错误：{message}\n")


def main(argv=None):
    parser = Parser(description="检查 .ldt/design.md 的模块划分")
    parser.add_argument("root", nargs="?", default=".", help="项目根目录，默认当前目录")
    args = parser.parse_args(argv)
    base = Path(args.root) / ".ldt"
    try:
        texts = [(base / name).read_text(encoding="utf-8") for name in ("spec.md", "design.md", "adr.md")]
        path = stage_report(base, "tasks", "top-design")
        report = path.read_text(encoding="utf-8") if path else None
    except (OSError, UnicodeDecodeError) as error:
        print(f"读不了：{error}", file=sys.stderr)
        return 2
    problems, notes = check(*texts)
    if re.search(r"^状态：已批准", texts[1], flags=re.M):
        if path:
            problems.append(f"design.md 已批准，.ldt/tasks/{path.parent.name}/ 还在，要整个挪到 .ldt/archived/")
    elif report is None:
        notes.append("还没有报告，没查它的总览。写好报告再跑一次")
    else:
        problems.extend(check_report(report, texts[1]))
    print(f"问题（{len(problems)}）")
    for line in problems:
        print(f"- {line}")
    print(f"提醒（{len(notes)}）")
    for line in notes:
        print(f"- {line}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
