"""记录里用到的那一份，是不是被查的这个 Skill，是哪个插件的、哪一版。

看两样：放在哪（路径和插件清单），和 SKILL.md 的内容有多少行一样。
"""
import collections
import json
import os
import re

# 插件装好以后的位置：<插件>/<版本号>/skills/<Skill>，中间可以多一层分类目录。
INSTALLED_RE = re.compile(r"(?:^|/)([^/]+)/v?(\d+(?:\.\d+)+[\w.+-]*)/skills/(?:[^/]+/)?[^/]+$")
MANIFESTS = (".claude-plugin/plugin.json", ".codex-plugin/plugin.json", "plugin.json")
# 从 Skill 目录往上找插件清单，最多找几层：skills/<Skill> 上面是两层，有分类目录的是三层。
MANIFEST_LEVELS = 3

# Codex 把自带的 Skill 放在 skills/.system/ 下。
BUNDLED_RE = re.compile(r"(?:^|/)skills/\.system/[^/]+$")

# plugin 和 version 不知道时是 None。installed 为真，说明版本号写在路径里，这一份是装好的成品。bundled 是 Codex 自带的。
Place = collections.namedtuple("Place", "plugin version installed bundled")
NOWHERE = Place(None, None, False, False)

THIS_SKILL, ANOTHER_SKILL, NOT_SURE = "是它", "同名的另一个", "拿不准"
Verdict = collections.namedtuple("Verdict", "result reason")
# 同一个 Skill 的两版，多半的行一样；同名的两个，几乎没有一样的。中间的说不准。
SAME_SHARE, ANOTHER_SHARE = 0.3, 0.1
# 太短的行哪里都有，太少的行比不出来。
LINE_LENGTH, FEWEST_LINES = 20, 5
LINE_NUMBER_RE = re.compile(r"^\s*\d+[\t:|→]")


def place_of(root):
    """从路径上看得出的。"""
    match = INSTALLED_RE.search(root or "")
    if match:
        return Place(match.group(1), match.group(2), True, False)
    return NOWHERE._replace(bundled=True) if BUNDLED_RE.search(root or "") else NOWHERE


def place_of_directory(directory):
    """被查的目录。路径上没写版本号时，看它所在插件的清单。"""
    place = place_of(directory)
    folder = directory
    for _ in range(MANIFEST_LEVELS):
        if place is not NOWHERE:
            break
        folder = os.path.dirname(folder)
        place = _from_manifest(folder)
    return place


def _from_manifest(folder):
    for name in MANIFESTS:
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as handle:
                manifest = json.load(handle)
        except (OSError, ValueError):
            continue
        if isinstance(manifest, dict) and isinstance(manifest.get("name"), str):
            version = manifest.get("version")
            return Place(manifest["name"], version.lstrip("v") if isinstance(version, str) else None, False, False)
    return NOWHERE


def compare_places(used, checked):
    """同一个插件的两份，版本号一不一样。返回 (一样是 True、不一样是 False、说不准是 None, 说明)。"""
    if not (used.version and checked.version) or used.plugin != checked.plugin:
        return None, ""
    if used.version != checked.version:
        return False, "记录里的路径写着 %s %s，被查的是 %s" % (used.plugin, used.version, checked.version)
    words = "记录里的路径写着 %s %s，和被查的版本号一样" % (used.plugin, used.version)
    # 被查的是源码时，版本号没改、内容可能已经改了。
    return (True, words) if checked.installed else (None, words + "。被查的不是装好的那份，可能改过")


# ── 同名的是不是同一个 ────────────────────────────────────

def judge(root, texts, target):
    """root 是记录里那一份在哪，texts 是从那里载入的内容。凭据不够时算是它；内容对不上、位置又看不出的，算拿不准。"""
    if target.directory is None:
        return Verdict(THIS_SKILL, "")
    used, checked = place_of(root), target.place
    if used.bundled != checked.bundled:
        where = "记录里的是 Codex 自带的，被查的不是" if used.bundled else "被查的是 Codex 自带的，记录里的不是"
    elif used.plugin and checked.plugin and used.plugin != checked.plugin:
        where = "记录里的属于插件 %s，被查的属于插件 %s" % (used.plugin, checked.plugin)
    else:
        where = ""
    shares = [share for share in (shared_lines(text, target) for text in texts) if share is not None]
    if shares and max(shares) >= SAME_SHARE:
        return Verdict(THIS_SKILL, "")
    different = bool(shares) and max(shares) <= ANOTHER_SHARE
    what = "两份 SKILL.md 几乎没有相同的行" if different else "两份 SKILL.md 相同的行很少" if shares else "没有内容可比"
    # 没有内容可比时，只有记录里的在自带目录下才认定。插件改过名的，还是同一个 Skill。
    if where and (different or used.bundled and not shares):
        return Verdict(ANOTHER_SKILL, "%s；%s" % (where, what))
    if different or where:
        return Verdict(NOT_SURE, "；".join(filter(None, (where, what))))
    return Verdict(THIS_SKILL, "")


def shared_lines(text, target):
    """两份 SKILL.md 相同的行，占短的那份的几成。没法比时返回 None。"""
    loaded, current = _long_lines(text), _long_lines(target.skill_text)
    if min(len(loaded), len(current)) < FEWEST_LINES:
        return None
    return len(loaded & current) / min(len(loaded), len(current))


def _long_lines(text):
    lines = (LINE_NUMBER_RE.sub("", line).strip() for line in (text or "").split("\n"))
    return {line for line in lines if len(line) >= LINE_LENGTH}


def shows_skill_md(text, names):
    """命令的输出里有没有这个 Skill 的 SKILL.md 开头。没有的话，输出可能是别的文件。"""
    return any(re.search(r"^\s*(?:\d+[\t:|→]\s*)?name:\s*[\"']?%s[\"']?\s*$" % re.escape(name), text or "", re.M) for name in names)
