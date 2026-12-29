"""参考分：每条规则算过、有意见还是没查，过的加分，意见扣分。

分数只给人参考，不参与定档次。
"""
import collections
import fractions
import math

import checkup_catalog as catalogs
import checkup_page as page_tools

PASSED, WITH_ITEMS, UNCHECKED = STATES = ("过", "有意见", "没查")

# 过一条规则加几分。
GAIN = 2
# 一条意见扣几分。扣分按意见算，它的依据写了几条规则都只扣一次。
COST = {page_tools.MUST: 5, page_tools.SUGGEST: 1, page_tools.VERIFY: 0}
SAFETY = "安全"
SAFETY_MUST_COST = 10
# 有安全类的严重意见时，参考分最高给到这里。
SAFETY_MUST_LIMIT = 39
# 同一个要点下的意见，扣分加起来最多扣这么多。同一处多写几条，分数不会大幅变低。
POINT_LIMIT = 10

# value 是参考分，raw 是原始分，total 是规则总数，full 是满分，passed 是过的条数，lost 是一共扣了几分，limited 是有没有安全类的严重意见。
# capped 是扣分触到上限的要点：[(要点, 原本该扣几分)]，lost 里已经按上限算。
Score = collections.namedtuple("Score", "value raw total full passed lost limited capped")


def rule_state(report, rule):
    """只看这条规则自己，和源文件里明写了没查的要点。

    要点因为没有材料算没查的，不往下传：它下面有的规则不靠材料也查得了。
    传下去的话，多写一条意见，要点不再算没查，分数反而会变高。
    """
    if report.items_of_rule(rule["id"]):
        return WITH_ITEMS
    if rule["point"] in report.written_unchecked or not report.has_material(rule):
        return UNCHECKED
    return PASSED


def block_counts(report, block):
    """这一块的规则，三种状态各几条：{状态: 几条}。"""
    states = [rule_state(report, rule) for rule in report.catalog.of_block(block)]
    return {state: states.count(state) for state in STATES}


def is_safety_must(report, item):
    """依据落在安全这一块就算，写的是规则还是要点都一样。"""
    return item.kind is page_tools.MUST and any(point["name"] in item.points for point in report.catalog.block_named(SAFETY)["points"])


def percent(raw, full):
    """四舍五入取整，低于 0 记 0。round() 遇到 .5 会取偶数，不用它。"""
    return max(0, math.floor(fractions.Fraction(raw * 100, full) + fractions.Fraction(1, 2)))


def point_costs(report):
    """{要点: 它的意见一共该扣几分}，还没按上限算。意见算在它归到的要点上，就是依据里写的第一条。"""
    costs = collections.OrderedDict()
    for item in report.items:
        cost = SAFETY_MUST_COST if is_safety_must(report, item) else COST[item.kind]
        costs[item.points[0]] = costs.get(item.points[0], 0) + cost
    return costs


def score(report):
    rules = report.catalog.rules
    passed = sum(rule_state(report, rule) == PASSED for rule in rules.values())
    costs = point_costs(report)
    lost = sum(min(cost, POINT_LIMIT) for cost in costs.values())
    full = GAIN * len(rules)
    raw, limited = GAIN * passed - lost, any(is_safety_must(report, item) for item in report.items)
    value = percent(raw, full)
    capped = [(point, cost) for point, cost in costs.items() if cost > POINT_LIMIT]
    return Score(min(value, SAFETY_MUST_LIMIT) if limited else value, raw, len(rules), full, passed, lost, limited, capped)


def rows(report):
    """按块的规则数：[(块的标题, [规则, 过, 有意见, 没查])]。"""
    found = []
    for block in report.catalog.blocks:
        counts = block_counts(report, block)
        found.append((catalogs.block_title(block), [sum(counts.values())] + [counts[state] for state in STATES]))
    return found


def rules_text(total):
    """算法，首屏的问号里用：[(什么, 怎么计分)]。"""
    return [("过的规则", "一条 +%d" % GAIN), ("一般", "一条 −%d" % COST[page_tools.SUGGEST]), ("严重", "一条 −%d" % COST[page_tools.MUST]),
            ("安全类的严重", "一条 −%d，参考分最高 %d" % (SAFETY_MUST_COST, SAFETY_MUST_LIMIT)), ("待验证、没查", "不计分"),
            ("同一个要点", "最多扣 %d 分" % POINT_LIMIT),
            ("满分", "%d 条规则都过，共 %d 分，折成 100 分" % (total, GAIN * total))]


CAUTION = "这是参考分，同一个 Skill 两次查会差几分。档次不看它。"
ABOUT_LEVELS = "级别说的是出错的性质，不说影响有多大。影响要看评测和运行记录。"


def this_time_text(result):
    """这次的算式。"""
    folded = "低于 0，记 0。" if result.raw < 0 else "除以满分 %d，折成 %d。" % (result.full, percent(result.raw, result.full))
    capped = "同一个要点最多扣 %d 分：%s。" % (POINT_LIMIT, "；".join(
        "「%s」原本该扣 %d 分，按 %d 分算" % (point, cost, POINT_LIMIT) for point, cost in result.capped)) if result.capped else ""
    limit = "有安全类的严重意见，参考分最高 %d。" % SAFETY_MUST_LIMIT if result.limited else ""
    return "参考分 %d。过的规则一条加 %d 分，共 %d 分。一般扣 %d 分，严重扣 %d 分，安全类的严重扣 %d 分，共扣 %d 分。%s待验证和没查的不计分。原始分 %d，%s%s" % (
        result.value, GAIN, GAIN * result.passed, COST[page_tools.SUGGEST], COST[page_tools.MUST], SAFETY_MUST_COST, result.lost, capped, result.raw, folded, limit)
