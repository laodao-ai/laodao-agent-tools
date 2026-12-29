#!/usr/bin/env python3
"""report.py — 把评估的内容排成 Markdown 报告和 HTML 页面。

用法：
  report.py <名字>.source.md --skill <被查的 Skill 目录> [--out <目录>] [--open] [--no-intro] [--share]
  report.py <名字>.source.md --skill <被查的 Skill 目录> --check

源文件只写内容，写法见 assets/report-template.md。脚本负责编号、取原文、画概览图、算参考分、排版、列规则。
输出 <名字>.md 和 <名字>.html，缺省和源文件放在一起。改了源文件就重跑，替换上一次的，接着记第几次出。
输出目录名叫 skill-checkup 时，在里面放一个 .gitignore，报告不会跟着 git add . 提交。已经有就不动。
页面是单个文件，断网能打开，可以划选文字写意见、复制意见。--open 出完就在浏览器里打开它。
页面打开时先放一段开场动画，点一下跳过，--no-intro 不放。地址后面加 ?intro=wait 会停在第一帧，按空格才开始，录屏用。
页面里记着源文件的绝对路径，复制意见时带上。报告要给别人看就加 --share：源文件和页面只写文件名，被查的目录只写目录名。
意见和引用的原文里的本机路径不改，列在输出最后。

被查的 Skill 只读，输出不能放在它的目录里。不联网。

退出码：0 完成 | 2 源文件有错、输出写不了，或参数错误（原因写在 stderr）。源文件有错时什么也不写
"""
import argparse
import datetime
import os
import pathlib
import sys
import webbrowser

# 本脚本会导入同目录的模块。先关掉字节码缓存，才不会在 Skill 目录里生成文件。
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import checkup_catalog as catalogs  # noqa: E402
import checkup_cite as cite  # noqa: E402
import checkup_common as common  # noqa: E402
import checkup_score as scoring  # noqa: E402
import checkup_secrets as secrets  # noqa: E402
import checkup_share as share  # noqa: E402
import checkup_source as source  # noqa: E402
import checkup_to_markdown as to_markdown  # noqa: E402
import checkup_to_page as to_page  # noqa: E402

SOURCE_SUFFIX = ".source.md"
# 用户没指定位置时，报告放当前目录下的这个目录。
DEFAULT_FOLDER = "skill-checkup"


def read_text(path):
    """文件的内容，没有这个文件时返回 None。保住原来的换行符。"""
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8", newline="") as handle:
        return handle.read()


def write_text(path, text):
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)


def keep_out_of_git(folder):
    """报告会引用会话原话。缺省的目录里放一个 .gitignore，里面的文件都不提交。返回要告诉用户的话。"""
    path = os.path.join(folder, ".gitignore")
    if os.path.basename(folder) != DEFAULT_FOLDER or os.path.lexists(path):
        return []
    write_text(path, "*\n")
    return ["放了 %s：这个目录里的文件不会提交。想提交报告，删掉它" % path]


def next_run(markdown_path, page_path):
    """这是第几次出，接着已有的页面数。同名文件不是本脚本出的，就不覆盖。"""
    page = read_text(page_path)
    run = to_page.last_run(page) if page is not None else None
    if run is None and (page is not None or os.path.exists(markdown_path)):
        raise source.SourceError("%s 已经有了，不是本脚本出的，没有覆盖。给源文件换个名字，或者先挪走它" % (
            page_path if page is not None else markdown_path))
    return (run or 0) + 1


def open_page(path):
    """在缺省浏览器里打开页面。返回要告诉用户的话。打不开不算出错，报告已经写好了。"""
    if webbrowser.open(pathlib.Path(path).as_uri()):
        return "已经在浏览器里打开页面"
    return "浏览器打不开，要用户自己打开上面的页面"


def summary(report):
    kinds = ["%s %d 条" % (name, sum(item.kind.name == name for item in report.items)) for name in source.KINDS]
    return ["参考分 %d" % scoring.score(report).value, "意见 %d 条：%s" % (len(report.items), "，".join(kinds))] + [
        "- %s %s　%s（%s）" % (item.number, item.kind.name, item.title, item.name) for item in report.items]


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(
        description="把评估的内容排成 Markdown 报告和 HTML 页面。源文件的写法见 assets/report-template.md。",
        epilog="退出码：0 完成；2 源文件有错、输出写不了或参数错误。源文件有错时什么也不写。")
    parser.add_argument("source", metavar="名字.source.md", help="源文件")
    parser.add_argument("--skill", required=True, metavar="目录", help="被查的 Skill 目录，原文从这里取。要和评估时是同一版")
    parser.add_argument("--out", metavar="目录", help="输出放哪，缺省和源文件放在一起")
    parser.add_argument("--check", action="store_true", help="只核对源文件，列出编号，不写文件")
    parser.add_argument("--open", action="store_true", help="出完在浏览器里打开页面。和 --check 一起用时不起作用")
    parser.add_argument("--no-intro", action="store_true", help="页面里不放开场动画")
    parser.add_argument("--share", action="store_true", help="报告要给别人看：不写本机的绝对路径，换不了的列出来")
    args = parser.parse_args()

    name = os.path.basename(args.source)
    if not name.endswith(SOURCE_SUFFIX) or name == SOURCE_SUFFIX:
        parser.error("源文件要叫 <名字>%s" % SOURCE_SUFFIX)
    skill = os.path.abspath(args.skill)
    if not os.path.isfile(os.path.join(skill, cite.SKILL_FILE)):
        parser.error("%s 里没有 SKILL.md" % args.skill)
    out = os.path.abspath(args.out or os.path.dirname(os.path.abspath(args.source)))
    markdown_path = os.path.join(out, name[:-len(SOURCE_SUFFIX)] + ".md")
    page_path = markdown_path[:-len(".md")] + ".html"
    if cite.inside(skill, markdown_path):
        parser.error("输出不能放在被查的 Skill 目录里：%s" % out)
    try:
        text = read_text(args.source)
        if text is None:
            parser.error("没有这个文件：%s" % args.source)
        report = source.read(secrets.hide(text)[0], catalogs.Catalog(), cite.Files(skill))
        left = share.warning(share.hide(report, skill)) if args.share else []
        if args.check:
            common.print_text(["源文件没有问题"] + summary(report) + left)
            return common.EXIT_OK
        shown_source = name if args.share else os.path.abspath(args.source)
        run, at = next_run(markdown_path, page_path), datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        # 两样都拼好了再写。
        markdown = to_markdown.build(report, run, at)
        page = to_page.build(report, run, at, shown_source, not args.no_intro, args.share)
        os.makedirs(out, exist_ok=True)
        ignored = keep_out_of_git(out)
        write_text(markdown_path, markdown)
        write_text(page_path, page)
        lines = [to_markdown.stamp_text(run, at), "Markdown：%s" % markdown_path,
                 "页面：%s，%d KB" % (page_path, round(os.path.getsize(page_path) / 1024))] + ignored
        if args.open:
            lines.append(open_page(page_path))
    except (source.SourceError, cite.CiteError) as error:
        parser.error(str(error))
    except (OSError, UnicodeDecodeError) as error:
        parser.error("读写不了：%s" % error)
    common.print_text(lines + summary(report) + left)
    return common.EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
