"""读 .ldt/ 里 Markdown 文档的标题、表格和列表。只用标准库，不依赖别的工具。

给工作流的检查脚本共用。格式的定义在模板 README.md 的「供脚本读的格式」。
"""

import re


def strip_comments(text):
    return re.sub(r"<!--.*?-->", "", text, flags=re.S)


def section(text, title):
    """返回二级标题下的正文，没有这一节返回 None。代码块里的 ## 不算标题。"""
    found, fenced, lines = False, False, []
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        if not fenced and line.startswith("## "):
            if found:
                break
            found = line[3:].strip() == title
            continue
        if found:
            lines.append(line)
    return "\n".join(lines) if found else None


def first_table(body):
    """返回第一个表格的表头和数据行。"""
    rows = []
    for line in (body or "").splitlines():
        if line.startswith("|"):
            cells = re.split(r"(?<!\\)\|", line.strip().strip("|"))
            rows.append([cell.strip() for cell in cells])
        elif rows:
            break
    return (rows[0], rows[2:]) if len(rows) >= 2 else ([], [])


def names(cell):
    return [part.strip() for part in re.split(r"[,，、]", cell) if part.strip()]


def list_ids(body, prefix):
    return re.findall(rf"^- ({prefix}-\d{{2,}})：", body or "", flags=re.M)


def duplicates(items):
    return sorted({item for item in items if items.count(item) > 1})


def find_cycle(graph):
    """返回依赖绕成的圈，例如 [a, b, a]；没有返回 None。"""
    done = set()

    def visit(node, path):
        if node in path:
            return path[path.index(node):] + [node]
        if node in done:
            return None
        for target in graph.get(node, []):
            cycle = visit(target, path + [node])
            if cycle:
                return cycle
        done.add(node)
        return None

    for start in graph:
        cycle = visit(start, [])
        if cycle:
            return cycle
    return None


def subsections(body):
    """返回一节里的各个三级标题，每个是（标题，正文）。标题之前的文字不要，代码块里的 ### 不算。"""
    found, fenced = [], False
    for line in (body or "").splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        if not fenced and line.startswith("### "):
            found.append((line[4:].strip(), []))
        elif found:
            found[-1][1].append(line)
    return [(title, "\n".join(lines)) for title, lines in found]


def stage_report(base, folder, stage):
    """找一个阶段的报告。folder 是 tasks（在做）或 archived（做完）。

    归档以后再做一轮，目录叫 <stage>-2、<stage>-3。返回最新一轮的 review.md，没有返回 None。
    """
    found = {}
    for path in (base / folder).glob(f"{stage}*/review.md"):
        match = re.fullmatch(rf"{re.escape(stage)}(?:-(\d+))?", path.parent.name)
        if match:
            found[int(match[1] or 1)] = path
    return found[max(found)] if found else None
