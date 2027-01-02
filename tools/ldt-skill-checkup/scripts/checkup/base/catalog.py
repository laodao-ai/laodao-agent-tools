"""全部规则，按报告的六块和要点分好。rules.py 和 report.py 共用。"""
import re

import checkup.base.common as common


class Catalog:
    def __init__(self):
        self.rules = common.load_rules()
        self.blocks = common.load_blocks()
        self.points = [point["name"] for block in self.blocks for point in block["points"]]
        self._known = {squeezed(name): name for name in self.points}
        for block in self.blocks:
            for name in (block["name"], block["stage"], block_title(block)):
                if name:
                    self._known[squeezed(name)] = block["name"]

    def name_of(self, written):
        """源文件里写的块或要点，换成规则数据里的名字，不认识时返回 None。

        块写「能验证」「第四级 能验证」「第四级」都认，空格多少不管。
        """
        return self._known.get(squeezed(written))

    def names_text(self):
        """块和要点能怎么写，报错时给人看。"""
        return ["能写的块和要点，冒号前是块，后面是它的要点。块名前面的「第几级」写不写都行："] + [
            "- %s：%s" % (block_title(block), "、".join(point["name"] for point in block["points"])) for block in self.blocks]

    def block_named(self, name):
        return next(block for block in self.blocks if block["name"] == name)

    def of_point(self, name):
        return [rule for rule in self.rules.values() if rule["point"] == name]

    def of_block(self, block):
        return [rule for point in block["points"] for rule in self.of_point(point["name"])]


def squeezed(name):
    return re.sub(r"\s+", "", name)


def block_title(block):
    return ("%s %s" % (block["stage"], block["name"])).strip()


def explanation(rule):
    return rule.get("explanation", rule["impact"])


def source_text(source):
    parts = [source["title"], source["location"]]
    if source["url"]:
        parts.append("<%s>" % source["url"])
    return "，".join(parts)
