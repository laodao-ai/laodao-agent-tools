#!/usr/bin/env python3
"""upgrade.py — 把 laodao-agent-toolkit 源码仓库更新到最新版，刷新全局安装，再更新当前项目里装的那份。

用法：
  upgrade.py [--repo <源码仓库>] [--all-projects | --no-project]

先找 ~/.skills/laodao-agent-toolkit，再找改名前的 ~/.skills/laodao-agent-tools，都没有就用本脚本所在的仓库。选仓库不看当前目录。
只从 main 快进。origin 不是公开仓、有没提交的改动、不在 main、和远端分叉时停下，不改仓库。
会联网取代码，会写 ~/.claude/skills 和 ~/.agents/skills，只刷新已经装着的和全局必有的两个。

当前项目是从当前目录往上第一个有本工具副本的目录，不算 HOME。只更新它已经装的，不提交。
装过的项目记在 ~/.ldt/projects。已经不在的、不再有副本的，从里面去掉。别的项目还是旧版时列出来，
--all-projects 才逐个更新，副本目录里有没提交的改动就跳过。--no-project 不看也不改任何项目。

本机的全局规则是 ldt-init 写的，而且来源有了更新时，只提示，不改。装着的密钥守卫是旧版时也一样。

退出码：0 完成 | 1 更新了，但有 Skill 没装上或有项目跳过 | 2 停下了，没有更新，或参数错误（原因写在 stderr）
"""
import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

NAME = "laodao-agent-toolkit"
# 公开仓改名前的名字。以前的 clone 目录和 origin 还是它，GitHub 会转到新地址。
OLD_NAME = "laodao-agent-tools"
URL = "https://github.com/laodao-ai/laodao-agent-toolkit.git"
# 升级 Skill 在仓库里的位置：现在的，和 v0.6.1 及更早的。
OWN_SKILL = ("tools/ldt-upgrade", "skills/ldt-upgrade", "skills/%s-upgrade" % OLD_NAME)
HERE = os.path.realpath(__file__)
HOME = os.path.realpath(os.path.expanduser("~"))
USUAL, OLD_USUAL = (os.path.join(os.path.expanduser("~"), ".skills", name) for name in (NAME, OLD_NAME))
# 下面三样和 setup.sh 里的一致。
MARK = ".laodao-agent-tools"
PLACES = (".claude/skills", ".agents/skills")
PROJECTS = os.path.join(os.path.expanduser("~"), ".ldt", "projects")


class Stop(Exception):
    pass


def is_checkout(path):
    return os.path.exists(os.path.join(path, ".git")) and os.path.isfile(os.path.join(path, "setup.sh")) \
        and any(os.path.isfile(os.path.join(path, skill, "SKILL.md")) for skill in OWN_SKILL)


def how_to_clone(rejected=None):
    """给出 clone 命令。固定目录被占用时 clone 会失败，要先说明移走。"""
    text = "还没有公开仓的 clone，就先装：\n  git clone %s ~/.skills/%s\n  bash ~/.skills/%s/setup.sh" % (URL, NAME, NAME)
    if os.path.exists(USUAL) and (os.path.realpath(USUAL) == rejected or not is_checkout(USUAL)):
        text = "固定目录 ~/.skills/%s 已被占用，先把它移到别处。\n%s" % (NAME, text)
    return text


def find_repo(given):
    if given:
        path = os.path.realpath(os.path.expanduser(given))
        if not is_checkout(path):
            raise Stop("%s 不是 %s 的源码仓库" % (path, NAME))
        return path
    # 软链接指回仓库，从本文件往上四层就是它。
    linked = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
    # 插件的缓存目录里也可能有 .git，它归插件管，不能动。
    in_plugin = "/plugins/cache/" in HERE.replace(os.sep, "/")
    for path in [USUAL, OLD_USUAL] + ([] if in_plugin else [linked]):
        if is_checkout(path):
            return os.path.realpath(path)
    raise Stop("找不到源码仓库。装在别处就用 --repo 指定。\n%s%s" % (
        how_to_clone(), "\n现在这份是按插件装的。改用上面的办法以后，把插件卸掉，免得装了两份" if in_plugin else ""))


def git(repo, *arguments):
    try:
        done = subprocess.run(["git", "-C", repo] + list(arguments), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, encoding="utf-8", errors="replace")
    except OSError as error:
        raise Stop("运行不了 git：%s" % error)
    if done.returncode:
        raise Stop("git %s 失败：\n%s" % (arguments[0], done.stderr.strip()))
    return done.stdout.strip()


def origin_is(url, name):
    # 公开仓名是开发仓名的前缀，所以锚在串尾，不能只看是否包含。
    return re.search(r"[/:]laodao-ai/%s(\.git)?/?$" % re.escape(name), url) is not None


def check_origin(repo):
    """origin 不是公开仓就停下，避免对开发仓或别的项目执行 fetch 和 setup.sh。"""
    # 不用 git remote get-url：它会套用用户的 insteadOf 改写，读不到原值。
    # 没有 origin 时 --default 返回空串，不当成命令失败。
    url = git(repo, "config", "--get", "--default", "", "remote.origin.url")
    if any(origin_is(url, name) for name in (NAME, OLD_NAME)):
        return
    if any(origin_is(url, name + "-dev") for name in (NAME, OLD_NAME)):
        reason = "这是开发仓，升级只针对公开仓 laodao-ai/%s" % NAME
    else:
        reason = "origin 不是公开仓 laodao-ai/%s" % NAME
    # 地址里可能带用户名和令牌，不打印出来。
    shown = re.sub(r"//[^/]*@", "//", url) or "没有 origin"
    raise Stop("%s，没有更新：%s\n远端地址：%s\n%s" % (reason, repo, shown, how_to_clone(repo)))


def find_bash():
    # Windows 自带的 bash.exe 是 WSL 的入口，认不得 Windows 路径，要用 Git 带的那个。
    if os.name == "nt":
        for root in filter(None, map(os.environ.get, ("ProgramFiles", "ProgramFiles(x86)", "LocalAppData"))):
            for path in (os.path.join(root, "Git", "bin", "bash.exe"), os.path.join(root, "Programs", "Git", "bin", "bash.exe")):
                if os.path.isfile(path):
                    return path
        raise Stop("找不到 Git Bash。先装 Git for Windows")
    found = shutil.which("bash")
    if not found:
        raise Stop("找不到 bash")
    return found


def update(repo):
    """快进到远端的 main。返回 (原来的提交, 现在的提交)。"""
    check_origin(repo)
    changed = git(repo, "status", "--porcelain")
    if changed:
        raise Stop("仓库里有没提交的改动，没有更新：\n" + changed)
    branch = git(repo, "branch", "--show-current")
    if branch != "main":
        raise Stop("仓库不在 main 上（现在是 %s），没有更新" % (branch or "游离的提交"))
    before = git(repo, "rev-parse", "HEAD")
    git(repo, "fetch", "--tags", "origin", "main")
    ahead, behind = git(repo, "rev-list", "--left-right", "--count", "HEAD...FETCH_HEAD").split()
    if int(ahead):
        raise Stop("本地的 main 有 %s 个提交不在远端，没有更新" % ahead)
    if int(behind):
        git(repo, "merge", "--ff-only", "FETCH_HEAD")
    return before, git(repo, "rev-parse", "HEAD")


def run_setup(bash, repo, *arguments):
    """跑 setup.sh。没装上的它自己会列出来。返回有没有全部装上。"""
    sys.stdout.flush()
    return subprocess.run([bash, os.path.join(repo, "setup.sh").replace(os.sep, "/")] + list(arguments), stdin=subprocess.DEVNULL).returncode == 0


# ── 项目 ──

def copies_in(project):
    """项目里本工具装的副本：{相对路径: 标记文件的内容}。"""
    found = {}
    for place in PLACES:
        for mark in glob.glob(os.path.join(glob.escape(project), place, "*", MARK)):
            folder = os.path.dirname(mark)
            if not os.path.islink(folder):
                with open(mark, encoding="utf-8", errors="replace") as handle:
                    found["%s/%s" % (place, os.path.basename(folder))] = handle.read()
    return found


def numbers(version):
    """按数字逐段比较用的。不看 - 后面的，末尾的 0 不算。和 setup.sh 的 is_newer 一致。"""
    parts = [int(part) if re.fullmatch(r"[0-9]+", part) else 0 for part in version.split("-")[0].split(".")]
    while parts and not parts[-1]:
        parts.pop()
    return parts


def is_outdated(copies, version):
    # 空的标记是 v0.6.1 写的，取不到版本，算旧版。
    found = (re.search(r"^version=(.*)$", mark, re.M) for mark in copies.values())
    return any(numbers(match.group(1).strip() if match else "") < numbers(version) for match in found)


def current_project():
    try:
        path = os.path.realpath(os.getcwd())
    except OSError:  # 当前目录已经被删掉
        return None
    while True:
        if path != HOME and copies_in(path):
            return path
        above = os.path.dirname(path)
        if above == path:
            return None
        path = above


def update_project(bash, repo, project):
    print("\n── 项目 %s" % project)
    before = copies_in(project)
    complete = run_setup(bash, repo, "--project", project.replace(os.sep, "/"))
    after = copies_in(project)
    changed = {os.path.basename(path) for path in set(before) | set(after) if before.get(path) != after.get(path)}
    # 两处的副本可能只更新了一处，另一处被用户改过，跳过了。
    half = changed & {os.path.basename(path) for path in after if before.get(path) == after[path]}
    if changed - half:
        print("  更新了 %s。改动没有提交" % "、".join(sorted(changed - half)))
    if half:
        print("  只更新了一处：%s。另一处见上面的「没装」" % "、".join(sorted(half)))
    if not changed:
        print("  没有要更新的")
    return complete


def known_projects():
    """~/.ldt/projects 里还有副本的项目。没有副本的顺便从文件里去掉。"""
    try:
        with open(PROJECTS, encoding="utf-8") as handle:
            lines = [line.strip("\r\n") for line in handle]
    except FileNotFoundError:
        return []
    kept = [path for path in dict.fromkeys(lines) if os.path.isabs(path) and copies_in(path)]
    if kept != lines:
        # 先写到旁边再替换，写到一半出错时原来的还在。
        handle, temporary = tempfile.mkstemp(dir=os.path.dirname(PROJECTS))
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.writelines(path + "\n" for path in kept)
        os.replace(temporary, PROJECTS)
    return kept


def why_not(project):
    """--all-projects 时不更新这个项目的原因，能更新就返回空串。"""
    path = project
    while not os.path.lexists(os.path.join(path, ".git")):
        if os.path.dirname(path) == path:
            return ""  # 不归 Git 管，没有提交这回事。用户改过的副本由 setup.sh 跳过。
        path = os.path.dirname(path)
    try:
        return "副本目录里有没提交的改动" if git(project, "status", "--porcelain", "--", *copies_in(project)) else ""
    except Stop as error:
        return str(error)


def update_projects(bash, repo, everything):
    """更新当前项目，再看记下来的别的项目。返回是不是全做完了。"""
    with open(os.path.join(repo, ".claude-plugin", "plugin.json"), encoding="utf-8") as handle:
        version = json.load(handle)["version"]
    current = current_project()
    complete = update_project(bash, repo, current) if current else True
    others = [path for path in known_projects() if os.path.realpath(path) != current and is_outdated(copies_in(path), version)]
    if others and not everything:
        print("\n这些项目里装的还是旧版。进到项目里再升级一次，或加 --all-projects 一起更新：")
        for path in others:
            print("  " + path)
        return complete
    for path in others:
        reason = why_not(path)
        if reason:
            print("\n── 项目 %s\n  跳过：%s" % (path, reason))
            complete = False
        else:
            complete = update_project(bash, repo, path) and complete
    return complete


# ── 本机规则和密钥守卫 ──

def machine_outdated(repo):
    """本机配置里的旧版：(全局规则, 密钥守卫)。查不出来就当作不是，不影响升级。"""
    script = os.path.join(repo, "tools", "ldt-init", "scripts", "machine.py")
    if not os.path.isfile(script):
        return False, False
    try:
        done = subprocess.run([sys.executable, "-I", "-B", script, "status", "--no-environment", "--json"], stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30)
        status = json.loads(done.stdout.decode("utf-8"))
        # v0.8.0 和更早的 machine.py 没有 secret_guard。
        guard = (status.get("secret_guard") or {}).get("result") or {"guard": {"files": {}}, "agents": []}
        # 条目的写法也变了时，各家的 state 是 entry_differs，所以看守卫文件自己的状态。
        in_use = any(one["state"] not in ("not_detected", "not_installed") for one in guard["agents"])
        return any(one["section"] == "outdated" for one in status["rules"]), in_use and "outdated" in guard["guard"]["files"].values()
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError):
        return False, False


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="把 laodao-agent-toolkit 更新到最新版，刷新全局安装，再更新当前项目里装的那份。",
                                     epilog="退出码：0 完成；1 更新了，但有 Skill 没装上或有项目跳过；2 停下了，或参数错误。")
    parser.add_argument("--repo", metavar="目录", help="源码仓库在哪，缺省 ~/.skills/%s" % NAME)
    projects = parser.add_mutually_exclusive_group()
    projects.add_argument("--all-projects", action="store_true", help="别的还是旧版的项目也更新。有没提交的改动就跳过")
    projects.add_argument("--no-project", action="store_true", help="只更新全局，不碰任何项目")
    args = parser.parse_args()
    try:
        repo = find_repo(args.repo)
        bash = find_bash()
        print("源码仓库：%s" % repo)
        before, after = update(repo)
        old, new = (git(repo, "describe", "--tags", "--always", commit) for commit in (before, after))
        print("已经是最新版：%s" % new if before == after else "从 %s 更新到 %s" % (old, new))
        if before != after:
            for tag in git(repo, "tag", "--sort=-version:refname", "--merged", after, "--no-merged", before).split():
                print("\n── " + git(repo, "tag", "--list", "--format=%(contents)", tag))
    except Stop as error:
        print("错误：%s" % error, file=sys.stderr)
        return 2
    print()
    complete = run_setup(bash, repo)
    if not args.no_project:
        try:
            complete = update_projects(bash, repo, args.all_projects) and complete
        except (OSError, ValueError, KeyError) as error:
            print("错误：全局更新了，项目没有更新完：%s" % error, file=sys.stderr)
            complete = False
    rules, guard = machine_outdated(repo)
    if rules:
        print("\n本机规则有更新，对 Agent 说「更新本机规则」")
    if guard:
        print("\n密钥守卫有更新，对 Agent 说「配置这台电脑，更新密钥守卫」")
    sys.stdout.flush()
    return 0 if complete else 1


if __name__ == "__main__":
    sys.exit(main())
