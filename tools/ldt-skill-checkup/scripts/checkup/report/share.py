"""报告要给别人看时，把本机的绝对路径换掉。换不得的列出来，让写报告的人自己看。"""
import os
import re

import checkup.report.cite as cite
import checkup.report.source as source

# 被查目录在哪，写在这一项里。
FOLDER = "目录"
# 这几处的路径只说明东西放在哪，留最后一段就够。别处的路径可能正是意见说的那件事，不改。
LOCATIONS = (source.RECORDS, source.RESULTS, source.USAGE)
NO_NAME = "本机目录"

# 未加引号的目录可能带空格、括号和词内标点，如 Tom's Notes 和 A,B。
WORD = r"""(?:[^\s`"'<>(){}\[\]*|,;:，。；：、！？（）「」《》【】…/\\]|\([^()\r\n/\\]*\)|(?<=\w)[,'](?=\w))+"""
PART = rf"{WORD}(?:[ \t]+{WORD})*?"
DIRECTORY = rf"{PART}[\\/]+"
# 优先在记录文件的后缀处停下。任意点号可能属于目录，如 Demo.Team Logs。
FILE = rf"(?:{DIRECTORY})*?{PART}\.(?i:jsonl?|ndjson|log|txt|md|html)(?:\.zstd?)?(?![\w./\\])"
REST = rf"(?:{DIRECTORY})*{WORD}[\\/]*"
# 遇到空格就停。用户的原话里，路径后面多半接着说别的。
TIGHT = rf"(?:{WORD}[\\/]+)*{WORD}[\\/]*"
SAID = "让它做什么"
# 前面紧跟着字母、点、斜杠的是网址或相对路径的一部分，不算。
ALONE = r"(?<![A-Za-z0-9_.$}~\\/-])"
LOCAL = "|".join((
    # 系统里放个人文件和临时文件的几个地方。编译参数会和路径连着写，如 -I/Users/…。
    r"(?:%s|(?<=file://)|(?<=://file)|(?<=[\s`\"'(]-[A-Z]))/(?:Users|home|root|Volumes|private|tmp|var/(?:folders|tmp))/" % ALONE,
    ALONE + r"(?:[A-Za-z]:\\|[A-Za-z]:/(?!/))",
    # WSL、Cygwin、Git Bash 里看到的 Windows 目录，和 Windows 里看到的 WSL 目录。
    ALONE + r"/(?:mnt|cygdrive)/[A-Za-z]/",
    ALONE + r"/[A-Za-z]/Users/",
    ALONE + r"(?<!:)(?:\\\\|//)wsl(?:\$|\.localhost)[\\/]",
    # Claude Code 把工作目录写进名字的记录目录，里面有用户名。
    r"(?:~/\.claude/)?projects/-(?:Users|home)-",
    r"(?<![A-Za-z0-9_.-])-(?:Users|home)-",
    # 主目录下的项目目录。点开头的是各家工具的公用目录，不算。
    ALONE + r"(?:~|\$HOME|\$\{HOME\})/(?!\.)"))


def path_pattern(prefix, *ends):
    # 引号能确定路径边界，优先取完整的文件名和带空格、标点的目录。
    start = "(?:" + prefix + ")"
    quoted = [rf"(?<={q}){start}[^{q}\r\n]+(?={q})" for q in "`'\""]
    return re.compile("|".join(quoted + [start + end for end in ends or (FILE, REST)]))


LOCAL_RE = path_pattern(LOCAL)
# 记录和评测的位置允许任意目录。描述使用步骤时，/commit docs/file.md 等命令也可能带路径参数。
RECORD_ROOT = ALONE + r"(?:(?:file://|~|\$HOME|\$\{HOME\})?/|\\\\)"
LOCATION_RE = path_pattern(LOCAL + "|" + RECORD_ROOT + DIRECTORY)
USAGE = LOCAL + "|" + RECORD_ROOT + WORD + r"[\\/]+"
USAGE_RE, SAID_RE = path_pattern(USAGE), path_pattern(USAGE, TIGHT)
ABSOLUTE_RE = re.compile(r"`?(?:/|\\\\|[A-Za-z]:[\\/])")
# 链接的路径和查询参数里也可能出现 /tmp/ 等字样。保留捕获组，替换后原样拼回。
WEB_LINK = re.compile(r"""(https?://[^\s`"'<>()\[\]，。；、！？（）「」]+)""", re.I)


def local_paths(text):
    return [path for part in WEB_LINK.split(text)[::2] for path in LOCAL_RE.findall(part)]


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
    """就地改 report。返回 (没换的, 换了但分不清路径到哪里结束的)，都是 [(在哪, 路径)]。"""
    name, here = os.path.basename(os.path.abspath(folder)), folder_re(folder)
    shown = "目录 `%s`" % name
    left, unsure = [], []

    def replace(where, pattern, text):
        unsure.extend((where, match.group(0)) for match in USAGE_RE.finditer(text)
                      if " " in match.group(0) and text[:match.start()][-1:] not in tuple("`'\""))
        return pattern.sub(last_part, text)

    def change(section, where, text):
        parts = WEB_LINK.split(text)
        for index in range(0, len(parts), 2):
            parts[index] = change_local(section, where, parts[index])
        return "".join(parts)

    def change_local(section, where, text):
        if section == FOLDER:
            text = re.sub(r"`?%s[\\/]?`?" % here, lambda _: shown, text)
            if ABSOLUTE_RE.match(text):  # 写的和 --skill 给的不是同一个位置
                return shown
        if section in LOCATIONS:
            return replace(where, USAGE_RE if section == source.USAGE else LOCATION_RE, text)
        text = re.sub(here, lambda _: name, text)
        if section in (FOLDER, "版本"):
            return LOCAL_RE.sub(last_part, text)
        left.extend((where, path) for path in LOCAL_RE.findall(text))
        return text

    for run in report.runs:
        if SAID in run.fields:
            parts = WEB_LINK.split(run.fields[SAID])
            parts[::2] = [replace("使用 %s" % run.title, SAID_RE, part) for part in parts[::2]]
            run.fields[SAID] = "".join(parts)
    report.each_text(change)
    return list(dict.fromkeys(left)) + quoted(report), list(dict.fromkeys(unsure))


def quoted(report):
    """意见引用的原文里的绝对路径。原文要和文件一致，所以不换。"""
    places = []
    for item in report.items:
        for part in cite.fragments(item.cites, report.files):
            places += [(part.path, number) for number in range(part.first, part.last + 1)]
    return [("原文 %s:%d" % (path, number), found) for path, number in dict.fromkeys(places)
            for found in local_paths(cite.shown(report.files.lines(path)[number - 1]))]


def warning(left, unsure):
    """告诉写报告的人还剩哪些，哪些要核对。都没有的时候是空的。"""
    lines = []
    if unsure:
        lines = ["注意：有 %d 处本机路径没加反引号，后面又有空格，分不清到哪里结束。核对报告里这几处有没有少字、有没有留下目录名。给路径加上反引号就不会错" % len(unsure)] + [
            "- %s：%s" % place for place in unsure]
    if not left:
        return lines
    return lines + ["注意：还有 %d 处本机路径没有换。意见里的，改了源文件再出一次；原文里的是被查的文件自己写的，照原样引用，发出去之前看能不能给人看" % len(left)] + [
        "- %s：%s" % place for place in left]
