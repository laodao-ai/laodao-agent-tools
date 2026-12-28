"""报告要给别人看时，把本机的绝对路径换掉。换不得的列出来，让写报告的人自己看。"""
import os
import re

import checkup_cite as cite
import checkup_source as source

# 被查目录在哪，写在这一项里。
FOLDER = "目录"
# 这几处的路径只说明东西放在哪，留最后一段就够。别处的路径可能正是意见说的那件事，不改。
ONLY_WHERE = (FOLDER, "版本", source.RECORDS, source.RESULTS, source.USAGE)
NO_NAME = "本机目录"

# 路径写到这些字符为止。
REST = r"[^\s`\"'<>(){}\[\]*|,;，。；：、！？（）「」《》【】…]+"
# 前面紧跟着字母、点、斜杠的是网址或相对路径的一部分，不算。
ALONE = r"(?<![A-Za-z0-9_.$}~\\/-])"
LOCAL_RE = re.compile("|".join((
    # 系统里放个人文件和临时文件的几个地方。编译参数会和路径连着写，如 -I/Users/…。
    r"(?:%s|(?<=file://)|(?<=://file)|(?<=[\s`\"'(]-[A-Z]))/(?:Users|home|root|Volumes|private|var/folders)/" % ALONE + REST,
    ALONE + r"(?:[A-Za-z]:\\|[A-Za-z]:/(?!/))" + REST,
    # WSL、Cygwin、Git Bash 里看到的 Windows 目录，和 Windows 里看到的 WSL 目录。
    ALONE + r"/(?:mnt|cygdrive)/[A-Za-z]/" + REST,
    ALONE + r"/[A-Za-z]/Users/" + REST,
    ALONE + r"(?<!:)(?:\\\\|//)wsl(?:\$|\.localhost)[\\/]" + REST,
    # Claude Code 把工作目录写进名字的记录目录，里面有用户名。
    r"(?:~/\.claude/)?projects/-(?:Users|home)-" + REST,
    r"(?<![A-Za-z0-9_.-])-(?:Users|home)-" + REST,
    # 主目录下的项目目录。点开头的是各家工具的公用目录，不算。
    ALONE + r"(?:~|\$HOME|\$\{HOME\})/(?!\.)" + REST)))
ABSOLUTE_RE = re.compile(r"`?(?:/|\\\\|[A-Za-z]:[\\/])")


def last_part(match):
    """路径的最后一段。最后一段就是用户名的，不留。"""
    parts = [part for part in re.split(r"[\\/]+", match.group(0)) if part]
    if any(part in ("Users", "home") for part in parts[-2:]) or re.match(r"-(?:Users|home)-", parts[-1]):
        return NO_NAME
    return parts[-1]


def folder_re(folder):
    """这个目录的几种写法，后面跟着别的字的是另一个目录。"""
    ways = sorted({os.path.abspath(folder), os.path.realpath(folder)}, key=len, reverse=True)
    return r"(?:%s)(?![\w-])" % "|".join(re.escape(way) for way in ways)


def hide(report, folder):
    """就地改 report。返回没换的：[(在哪, 路径)]。"""
    name, here = os.path.basename(os.path.abspath(folder)), folder_re(folder)
    shown = "目录 `%s`" % name
    left = []

    def change(section, where, text):
        if section == FOLDER:
            text = re.sub(r"`?%s[\\/]?`?" % here, lambda _: shown, text)
            if ABSOLUTE_RE.match(text):  # 写的和 --skill 给的不是同一个位置
                return shown
        text = re.sub(here, lambda _: name, text)
        if section in ONLY_WHERE:
            return LOCAL_RE.sub(last_part, text)
        left.extend((where, path) for path in LOCAL_RE.findall(text))
        return text

    report.each_text(change)
    return list(dict.fromkeys(left)) + quoted(report)


def quoted(report):
    """放进报告的原文里的绝对路径。原文要和文件一致，所以不换。"""
    places = [(cite.SKILL_FILE, number) for number in range(1, len(report.files.lines(cite.SKILL_FILE)) + 1)]
    if len(places) > cite.WHOLE_FILE_LINES:
        places = []
    for item in report.items:
        for part in cite.fragments(item.cites, report.files):
            places += [(part.path, number) for number in range(part.first, part.last + 1)]
    return [("原文 %s:%d" % (path, number), found) for path, number in dict.fromkeys(places)
            for found in LOCAL_RE.findall(cite.shown(report.files.lines(path)[number - 1]))]


def warning(left):
    """告诉写报告的人还剩哪些。没有剩的时候是空的。"""
    if not left:
        return []
    return ["注意：还有 %d 处本机路径没有换。意见里的，改了源文件再出一次；原文里的是被查的文件自己写的，照原样引用，发出去之前看能不能给人看" % len(left)] + [
        "- %s：%s" % place for place in left]
