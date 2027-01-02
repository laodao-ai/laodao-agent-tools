#!/usr/bin/env python3
"""读 .ldt/roadmap.md，说出做到哪了，或者画出谁必须等谁。

不带参数时列出进度。--svg 输出依赖图，一份不靠外部文件的 SVG，可以直接打开，也可以嵌进报告的页面。
只读文件，只用标准库。表格有问题时先用 check_roadmap.py 查。
退出码：0 正常，2 文件读不了或表格不合格式，64 用法错误。
"""

import html
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_roadmap import (DOING, DONE, ITEMS, LATER, PREPARE, SPLIT,  # noqa: E402
                           STAGES, STANDINS, WAITING, Parser, agreed, ancestors,
                           kind_of, read_tables)
from mdtables import duplicates, names, section, stage_report, strip_comments, subsections  # noqa: E402

READY, BLOCKED, ASK = "现在能开始", "还在等", "等作者准备"
# 状态对应的底色、框线和文字颜色，和审阅页的配色一致。
COLORS = {
    DONE: ("#e3e8ea", "#9aa7ad", "#56636b"),
    DOING: ("#43a0ed", "#12609f", "#ffffff"),
    READY: ("#e6f2fd", "#43a0ed", "#12609f"),
    ASK: ("#fdf1e5", "#f29b50", "#8a4b08"),
    BLOCKED: ("#ffffff", "#9aa7ad", "#1b2226"),
    LATER: ("#ffffff", "#d9dfe2", "#56636b"),
}
WIDTH, HEIGHT, GAP_X, GAP_Y, LEFT, TOP = 148, 46, 44, 12, 118, 56


class Roadmap:
    def __init__(self, text, report=""):
        text = strip_comments(text)
        self.agreed, problems = agreed(text), []
        tables = read_tables(text, problems)
        if problems:
            raise ValueError("；".join(problems))
        rows = tables[ITEMS]
        self.order = [row[0] for row in rows]
        if duplicates(self.order):
            raise ValueError(f"{'、'.join(duplicates(self.order))} 写了两行")
        self.result = {row[0]: row[1] for row in rows}
        self.state = {row[0]: row[7] for row in rows}
        self.coarse = {row[0] for row in rows if kind_of(row[6]) == SPLIT}
        self.waits = {}
        for row in rows:
            self.waits[row[0]] = [name for name in names(row[4]) if name != "无"]
            wrong = [name for name in self.waits[row[0]] if name not in self.waits or name == row[0]]
            if wrong:
                raise ValueError(f"{row[0]} 必须等的 {'、'.join(wrong)} 不在它前面")
        self.stages = [(row[0], [name for name in names(row[1]) if name in self.result]) for row in tables[STAGES]]
        self.standins = tables[STANDINS]
        self.prepare = {row[0]: row[1] for row in tables[PREPARE]}
        # 简称只从报告总览的第一块取，别的表里同一个编号前面写的是别的话。新加的项可能还没有
        overview = [body for title, body in subsections(section(strip_comments(report), "总览")) if title == STAGES]
        self.short = {number: name.strip("，、 ") for name, number in re.findall(r"([^，、|（）]+)（(P-\d+)）", "\n".join(overview))}

    def now(self, item):
        """未开始的再分三种：能开始，等作者准备，还在等别的项。"""
        if self.state[item] != WAITING:
            return self.state[item]
        if any(self.state[name] != DONE for name in self.waits[item]):
            return BLOCKED
        return ASK if item in self.prepare else READY

    def label(self, item, size=24):
        text = self.short.get(item) or re.split(r"[，。：；]", self.result[item])[0]
        return text if len(text) <= size else text[:size - 1] + "…"


def progress(road):
    groups = {name: [item for item in road.order if road.now(item) == name] for name in COLORS}
    counted = len(road.order) - len(groups[LATER])
    lines = [] if road.agreed else ["roadmap 还是草稿，作者没有同意"]
    later = f"，另有 {len(groups[LATER])} 项以后再说" if groups[LATER] else ""
    lines.append(f"做完 {len(groups[DONE])} 项，共 {counted} 项{later}")
    for stage, items in road.stages:
        left = [item for item in items if road.state[item] not in (DONE, LATER)]
        if left:
            active = [item for item in items if road.state[item] != LATER]
            lines.append(f"当前一段：{stage}，做完 {len(active) - len(left)} / {len(active)} 项")
            break
    for name in (DOING, READY, ASK):
        lines.append(f"{name}：" + ("" if groups[name] else "无"))
        for item in groups[name]:
            extra = f"。要：{road.prepare[item]}" if name == ASK else "。先拆开" if item in road.coarse else ""
            lines.append(f"- {item} {road.label(item)}{extra}")
    replaced = [f"- {item} 做完后，换掉 {row[0]} 顶着用的：{row[2]}"
                for item in groups[DOING] for row in road.standins if item in names(row[3])]
    if replaced:
        lines += ["要换掉的：", *replaced]
    if groups[READY]:
        lines.append(f"按先后，下一项是 {groups[READY][0]}")
    return "\n".join(lines)


def direct(road):
    """去掉能从别的线推出来的，只留直接的依赖。"""
    above = {item: ancestors(road.waits, item) for item in road.order}
    return {item: [name for name in road.waits[item]
                   if not any(name in above[other] for other in road.waits[item])] for item in road.order}


def wrap(text, size):
    """按宽度折成最多两行。中文算 2，别的算 1。"""
    lines, width = [""], 0
    for char in text:
        step = 1 if ord(char) < 0x2E80 else 2
        if width + step > size:
            if len(lines) == 2:
                lines[1] = lines[1][:-1] + "…"
                break
            lines.append("")
            width = 0
        lines[-1] += char
        width += step
    return lines


def link(source, target, span, index):
    """相邻两列直接连。隔着几列的走方块之间的空隙，从方块底下穿过去会看成连到了中间那些项。"""
    start, a = source[0] + WIDTH, source[1] + HEIGHT / 2
    x, b = target[0], target[1] + HEIGHT / 2
    if span == 1:
        bend = GAP_X * 0.8
        return f"M{start} {a:g}C{start + bend:g} {a:g} {x - bend:g} {b:g} {x} {b:g}"
    # 不同来源的线错开几个像素，不叠成一条
    out, back = start + 5 + index % 5 * 4, x - 6 - index % 4 * 4
    lane = target[1] - GAP_Y + 2 + index % 4 * 3
    return f"M{start} {a:g}H{out}V{lane}H{back}V{b:g}H{x}"


def svg(road):
    """一段一条横带，从左到右是要等几层。线都从左往右，不会绕回来。"""
    edges = direct(road)
    column = {}
    for item in road.order:
        column[item] = max((column[name] + 1 for name in edges[item]), default=0)
    place, bands, top = {}, [], TOP
    for stage, items in road.stages:
        used = {}
        for item in items:
            row = used.get(column[item], 0)
            used[column[item]] = row + 1
            place[item] = (LEFT + column[item] * (WIDTH + GAP_X), top + GAP_Y + row * (HEIGHT + GAP_Y))
        height = max(used.values(), default=1) * (HEIGHT + GAP_Y) + GAP_Y
        bands.append((stage, top, height))
        top += height
    lost = [item for item in road.order if item not in place]
    if lost:
        raise ValueError(f"{'、'.join(lost)} 不属于任何一段")
    wide = max(LEFT + (max(column.values(), default=0) + 1) * (WIDTH + GAP_X), 760)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {wide} {top + 8}" width="{wide}" height="{top + 8}" '
           'role="img" aria-label="roadmap 各项谁必须等谁" '
           'font-family="PingFang SC, Hiragino Sans GB, Microsoft YaHei, sans-serif" font-size="12">',
           f'<rect width="{wide}" height="{top + 8}" fill="#fff"/>']
    for index, name in enumerate(COLORS):
        fill, line, _ = COLORS[name]
        x = LEFT + index * 104
        out.append(f'<rect x="{x}" y="18" width="14" height="14" rx="3" fill="{fill}" stroke="{line}"/>'
                   f'<text x="{x + 20}" y="30" fill="#56636b">{name}</text>')
    for index, (stage, y, height) in enumerate(bands):
        out.append(f'<rect x="0" y="{y}" width="{wide}" height="{height}" fill="{"#f4f6f7" if index % 2 == 0 else "#fff"}"/>')
        for number, line in enumerate(wrap(stage, 16)):
            out.append(f'<text x="12" y="{y + 30 + number * 17}" font-weight="bold" fill="#1b2226">{html.escape(line)}</text>')
    for item in road.order:
        for name in edges[item]:
            color = "#d9dfe2" if road.state[name] == DONE else "#9aa7ad"
            path = link(place[name], place[item], column[item] - column[name], road.order.index(name))
            out.append(f'<path d="{path}" fill="none" stroke="{color}" stroke-width="1.5" stroke-linejoin="round"/>')
    for item in road.order:
        x, y = place[item]
        fill, line, ink = COLORS[road.now(item)]
        dash = ' stroke-dasharray="4 3"' if item in road.coarse or road.state[item] == LATER else ""
        mark = "（没拆开）" if item in road.coarse else ""
        tip = html.escape(f"{item}，{road.now(item)}：{road.result[item]}")
        out.append(f'<g><title>{tip}</title><rect x="{x}" y="{y}" width="{WIDTH}" height="{HEIGHT}" rx="6" '
                   f'fill="{fill}" stroke="{line}"{dash}/><text x="{x + 8}" y="{y + 14}" font-size="10" fill="{ink}">{item}{mark}</text>')
        for number, text in enumerate(wrap(road.label(item, 40), 22)):
            out.append(f'<text x="{x + 8}" y="{y + 27 + number * 13}" font-size="11" fill="{ink}">{html.escape(text)}</text>')
        out.append("</g>")
    return "\n".join([*out, "</svg>"])


def main(argv=None):
    parser = Parser(description="列出 roadmap 的进度，或画出依赖图")
    parser.add_argument("root", nargs="?", default=".", help="项目根目录，默认当前目录")
    parser.add_argument("--svg", action="store_true", help="输出依赖图的 SVG")
    args = parser.parse_args(argv)
    base = Path(args.root) / ".ldt"
    report = stage_report(base, "tasks", "roadmap") or stage_report(base, "archived", "roadmap")
    try:
        road = Roadmap((base / "roadmap.md").read_text(encoding="utf-8"),
                       report.read_text(encoding="utf-8") if report else "")
        print(svg(road) if args.svg else progress(road))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        print(f"读不了：{error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
