#!/usr/bin/env python3
"""upgrade.py — 把 laodao-agent-tools 源码仓库更新到最新版，再跑它的 setup.sh 装到各家 Agent。

用法：
  upgrade.py [--repo <源码仓库>]

只从 main 快进。有没提交的改动、不在 main、和远端分叉时停下，不改仓库。
会联网取代码，会写 ~/.claude/skills 和 ~/.agents/skills。

退出码：0 完成 | 1 更新了，但有 Skill 没装上 | 2 停下了，没有更新，或参数错误（原因写在 stderr）
"""
import argparse
import os
import shutil
import subprocess
import sys

NAME = "laodao-agent-tools"
URL = "https://github.com/laodao-ai/laodao-agent-tools.git"
HERE = os.path.realpath(__file__)


class Stop(Exception):
    pass


def is_checkout(path):
    return os.path.exists(os.path.join(path, ".git")) and os.path.isfile(os.path.join(path, "setup.sh")) \
        and os.path.isdir(os.path.join(path, "skills", "laodao-agent-tools-upgrade"))


def find_repo(given):
    if given:
        path = os.path.realpath(os.path.expanduser(given))
        if not is_checkout(path):
            raise Stop("%s 不是 %s 的源码仓库" % (path, NAME))
        return path
    usual = os.path.join(os.path.expanduser("~"), ".skills", NAME)
    # 软链接指回仓库，从本文件往上四层就是它。
    linked = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
    # 插件的缓存目录里也可能有 .git，它归插件管，不能动。
    in_plugin = "/plugins/cache/" in HERE.replace(os.sep, "/")
    for path in [usual] + ([] if in_plugin else [linked]):
        if is_checkout(path):
            return os.path.realpath(path)
    raise Stop("找不到源码仓库。装在别处就用 --repo 指定；还没有就先装：\n"
               "  git clone %s ~/.skills/%s\n  bash ~/.skills/%s/setup.sh%s" % (
                   URL, NAME, NAME, "\n现在这份是按插件装的。改用上面的办法以后，把插件卸掉，免得装了两份" if in_plugin else ""))


def git(repo, *arguments):
    try:
        done = subprocess.run(["git", "-C", repo] + list(arguments), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, encoding="utf-8", errors="replace")
    except OSError as error:
        raise Stop("运行不了 git：%s" % error)
    if done.returncode:
        raise Stop("git %s 失败：\n%s" % (arguments[0], done.stderr.strip()))
    return done.stdout.strip()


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


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="把 laodao-agent-tools 更新到最新版，再装到 Claude Code 和 Codex。",
                                     epilog="退出码：0 完成；1 更新了，但有 Skill 没装上；2 停下了，或参数错误。")
    parser.add_argument("--repo", metavar="目录", help="源码仓库在哪，缺省 ~/.skills/%s" % NAME)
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
    print(flush=True)
    # setup.sh 只读仓库、写两个安装目录。没装上的它自己会列出来。
    return 1 if subprocess.run([bash, os.path.join(repo, "setup.sh").replace(os.sep, "/")], stdin=subprocess.DEVNULL).returncode else 0


if __name__ == "__main__":
    sys.exit(main())
