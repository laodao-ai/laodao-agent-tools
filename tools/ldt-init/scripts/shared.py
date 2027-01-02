"""init.py 和 machine.py 共用的：读写文件、规则段、找工具包仓库、结果格式和退出码。"""
import argparse
import collections
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

SKILL = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
HOME = os.path.realpath(os.path.expanduser("~"))
# 改名前的 clone 目录还在用，见 ldt-upgrade。
USUAL = [os.path.join(HOME, ".skills", name) for name in ("laodao-agent-toolkit", "laodao-agent-tools")]
START = re.compile(r"^<!-- ldt-init 开始[^\n]*-->[ \t]*(?=\r?$)", re.M)
END = re.compile(r"^<!-- ldt-init 结束 -->[ \t]*(?=\r?$)", re.M)


class Usage(Exception):
    """参数不对。这时还没有改任何东西。"""


class Failure(Exception):
    """读写失败，或调用的程序出错。"""


# ── 读写文件和调用程序 ──

def clean_env():
    """GIT_DIR 这类变量会让 git 读写别的仓库，去掉。"""
    return {key: value for key, value in os.environ.items() if key not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}


def run(command, cwd, data=None):
    source = {"stdin": subprocess.DEVNULL} if data is None else {"input": data}
    try:
        return subprocess.run(command, cwd=cwd, env=clean_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, **source)
    except OSError as error:
        raise Failure("运行不了 %s：%s" % (command[0], error))


def text_of(data):
    return data.decode("utf-8", "replace")


def read(path):
    """文件内容，没有就返回 None。保留换行符。"""
    try:
        with open(path, encoding="utf-8", newline="") as handle:
            return handle.read()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as error:
        raise Failure("读不了 %s：%s" % (path, error))


def write(path, text):
    """先写到旁边再替换，中途出错时原文件还在。保留权限。"""
    temporary = None
    try:
        handle, temporary = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".ldt-init.")
        with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
            stream.write(text)
        if os.path.exists(path):
            shutil.copymode(path, temporary)
        else:
            # mkstemp 建的文件只有自己能读，改成平常新建文件的权限。
            umask = os.umask(0)
            os.umask(umask)
            os.chmod(temporary, 0o666 & ~umask)
        os.replace(temporary, path)
    except OSError as error:
        if temporary and os.path.exists(temporary):
            os.remove(temporary)
        raise Failure("写不了 %s：%s" % (path, error))


def newline_of(text):
    return "\r\n" if "\r\n" in text else "\n"


def append(text, addition):
    """接在末尾。原来末尾没有换行时先补上。沿用原来的换行符。"""
    newline = newline_of(text)
    if text and not text.endswith("\n"):
        text += newline
    return text + addition.replace("\n", newline)


# ── 工具包仓库 ──

def parents(path):
    while True:
        yield path
        above = os.path.dirname(path)
        if above == path:
            return
        path = above


def is_toolkit(path):
    return os.path.isfile(os.path.join(path, "setup.sh")) and os.path.isdir(os.path.join(path, "tools", "ldt-init"))


def find_toolkit(given):
    """工具包仓库的路径，找不到返回 None。"""
    if given:
        path = os.path.realpath(os.path.expanduser(given))
        if not is_toolkit(path):
            raise Usage("%s 不是 laodao-agent-toolkit 的仓库" % path)
        return path
    # Windows 上本 Skill 是复制出来的，往上找不到仓库。
    return next((os.path.realpath(path) for path in list(parents(SKILL)) + USUAL if is_toolkit(path)), None)


# ── 规则段：开始标记、正文、结束标记 ──

# state 是 none、current、outdated 或 modified。标记配不上时是 modified，后三项为 None。
Section = collections.namedtuple("Section", "state span marker text")


def tidy(text):
    return text.replace("\r\n", "\n").strip()


def short_digest(body):
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


def section_block(body, about):
    """about 写在开始标记里，不能有换行。"""
    return "<!-- ldt-init 开始 摘要=%s %s -->\n%s\n<!-- ldt-init 结束 -->\n" % (short_digest(body), about, body)


def find_section(text, body):
    """规则段的状态和位置。body 是 None 时不知道该是什么内容，没被改过的都算 outdated。"""
    text = text or ""
    starts, ends = list(START.finditer(text)), list(END.finditer(text))
    if not starts and not ends:
        return Section("none", None, None, None)
    if len(starts) != 1 or len(ends) != 1 or ends[0].start() < starts[0].end():
        return Section("modified", None, None, None)
    marker, now = starts[0].group(), tidy(text[starts[0].end():ends[0].start()])
    recorded = re.search(r"摘要=([0-9a-f]+)", marker)
    state = "current" if now == body else "outdated" if recorded and recorded.group(1) == short_digest(now) else "modified"
    return Section(state, (starts[0].start(), ends[0].end()), marker, now)


def why_not_touch(section, force):
    """不能改这一段的原因，能改就返回空串。"""
    if section.state != "modified":
        return ""
    if section.span is None:
        # 不知道这一段到哪为止，--force 也不能动。
        return "规则段的开始和结束标记配不上，请先手工修好"
    return "" if force else "规则段被改过。要放弃那些改动就加 --force"


def plan_section(text, body, about_of, force):
    """算出写入以后的全文，返回 (状态, 原因, 全文)。about_of 收到原来的开始标记，没有就是 None。"""
    section = find_section(text, body)
    if section.state == "none":
        return "done", "", append(append(text, "\n") if text else "", section_block(body, about_of(None)))
    if section.state == "current":
        return "unchanged", "", None
    reason = why_not_touch(section, force)
    if reason:
        return "skipped", reason, None
    block = section_block(body, about_of(section.marker)).rstrip("\n").replace("\n", newline_of(text))
    return "done", "", text[:section.span[0]] + block + text[section.span[1]:]


# ── 结果和入口 ──

def item(action, name, state, reason="", paths=()):
    return {"action": action, "name": name, "status": state, "reason": reason, "paths": list(paths)}


def settle(results, dry_run):
    """返回退出码。预演时把 done 改成 planned。"""
    states = {one["status"] for one in results}
    if dry_run:
        for one in results:
            one["status"] = "planned" if one["status"] == "done" else one["status"]
    return 2 if "failed" in states else 1 if "skipped" in states else 0


def gap(name, reason, how):
    """left 里的一条：结束时仍然没有配置好的。"""
    return {"name": name, "reason": reason, "how": how}


def accounted(results):
    """不用再列进 left 的 (action, name)：跳过和失败的 results 里已经有，预演时要写的当成已经写好。在 settle 之后调用。"""
    return {(one["action"], one["name"]) for one in results if one["status"] in ("planned", "skipped", "failed")}


def print_results(title, result):
    print(title + ("（只预演，没有改动）" if result["dry_run"] else ""))
    shown = {"done": "改了", "planned": "会改", "unchanged": "没有变化", "skipped": "跳过", "failed": "失败"}

    def show(wanted):
        for one in result["results"]:
            if one["status"] not in wanted:
                continue
            print("  %s %s：%s%s" % (one["action"], one["name"], shown[one["status"]], "。" + one["reason"] if one["reason"] else ""))
            if one["paths"]:
                print("    文件：" + "，".join(one["paths"]))
            if one.get("backup"):
                print("    备份：" + one["backup"])

    print("会做什么：" if result["dry_run"] else "做了什么：")
    show(("done", "planned", "unchanged"))
    print("没做什么：")
    show(("skipped", "failed"))
    for one in result["left"]:
        print("  %s：%s。%s" % (one["name"], one["reason"], one["how"]))
    if result["notes"]:
        print("提醒：")
    for note in result["notes"]:
        print("  " + note)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Usage(message)


def main(parse, work):
    """work 收到参数，返回 (结果, 退出码, 打印结果的函数)。"""
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        args = parse(sys.argv[1:])
        result, code, show = work(args)
    except Usage as error:
        print("错误：%s" % error, file=sys.stderr)
        return 64
    except (Failure, OSError) as error:
        print("错误：%s" % error, file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        show(result)
    return code
