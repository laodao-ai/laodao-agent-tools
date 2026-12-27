"""全部规则，按报告的六块和要点分好。rules.py 和 report.py 共用。"""
import checkup_common as common


class Catalog:
    def __init__(self):
        self.rules = common.load_rules()
        self.blocks = common.load_blocks()
        self.points = [point["name"] for block in self.blocks for point in block["points"]]

    def of_point(self, name):
        return [rule for rule in self.rules.values() if rule["point"] == name]

    def of_block(self, block):
        return [rule for point in block["points"] for rule in self.of_point(point["name"])]


def block_title(block):
    return ("%s %s" % (block["stage"], block["name"])).strip()


def explanation(rule):
    return rule.get("explanation", rule["impact"])


def source_text(source):
    parts = [source["title"], source["location"]]
    if source["url"]:
        parts.append("<%s>" % source["url"])
    return "，".join(parts)
