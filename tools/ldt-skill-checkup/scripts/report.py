#!/usr/bin/env python3
"""report.py — 把评估的内容排成 Markdown 报告和 HTML 页面。

用法：
  report.py <名字>.source.md --skill <被查的 Skill 目录> [--out <目录>] [--open] [--no-intro] [--share]
  report.py <名字>.source.md --skill <被查的 Skill 目录> --check

源文件只写内容，写法见 assets/report-template.md。脚本负责编号、取原文、画概览图、算参考分、排版、列规则。
输出 <名字>.md 和 <名字>.html，缺省和源文件放在一起。重跑时先核对两份旧报告的归属，确认后才替换并续号。
输出目录名叫 skill-checkup 时，在里面放一个 .gitignore，报告不会跟着 git add . 提交。已经有就不动。
页面是单个文件，断网能打开，可以划选文字写意见、复制意见。--open 出完就在浏览器里打开它。
页面打开时先放一段开场动画，点一下跳过，--no-intro 不放。地址后面加 ?intro=wait 会停在第一帧，按空格才开始，录屏用。
页面里记着源文件的绝对路径，复制意见时带上。报告要给别人看就加 --share：源文件和页面只写文件名，被查的目录只写目录名，不附 SKILL.md 全文。
意见和引用的原文里的本机路径不改，列在输出最后。

被查的 Skill 只读，输出不能放在它的目录里。不联网。

退出码：0 完成 | 2 源文件有错、输出写不了，或参数错误（原因写在 stderr）。源文件有错时什么也不写
"""
import argparse
import datetime
import json
import os
import pathlib
import stat
import sys
import tempfile
import webbrowser

# 本脚本会导入 checkup/ 里的模块。先关掉字节码缓存，才不会在 Skill 目录里生成文件。
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import checkup.base.catalog as catalogs  # noqa: E402
import checkup.report.cite as cite  # noqa: E402
import checkup.report.review as review  # noqa: E402
import checkup.base.common as common  # noqa: E402
import checkup.report.score as scoring  # noqa: E402
import checkup.base.secrets as secrets  # noqa: E402
import checkup.report.share as share  # noqa: E402
import checkup.report.source as source  # noqa: E402
import checkup.report.to_markdown as to_markdown  # noqa: E402
import checkup.report.to_page as to_page  # noqa: E402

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


def keep_out_of_git(*folders):
    """报告和 runs.json 会引用会话原话。缺省的目录里放一个 .gitignore，里面的文件都不提交。返回要告诉用户的话。
    给的是它下面的目录时，往上找到它为止。仓库根目录正好叫这个名字的不算。"""
    lines = []
    for folder in folders:
        while os.path.basename(folder) != DEFAULT_FOLDER and folder != os.path.dirname(folder):
            folder = os.path.dirname(folder)
        path = os.path.join(folder, ".gitignore")
        if (os.path.basename(folder) != DEFAULT_FOLDER or os.path.lexists(os.path.join(folder, ".git"))
                or os.path.lexists(path)):
            continue
        write_text(path, "*\n")
        lines.append("放了 %s：这个目录里的文件不会提交。想提交报告，删掉它" % path)
    return lines


def next_run(markdown_path, page_path, source_path, shared):
    """两个目标一起核对。链接即使内容吻合，原地写入也会改动其他位置的文件。shared 是这次出不出分享版。"""
    existing = [path for path in (markdown_path, page_path) if os.path.lexists(path)]
    if not existing:
        return 1, None
    for path in existing:
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise source.SourceError("%s 不是独立的普通文件，没有覆盖" % path)
    if len(existing) == 2:
        page, markdown = read_text(page_path), read_text(markdown_path)
        last = to_page.last_run(page, markdown, source_path, os.path.dirname(page_path))
        if last is not None:
            run, was_shared = last
            if was_shared and not shared:
                raise source.SourceError("%s 是分享版，这次没加 --share，会写进本机路径，没有覆盖。"
                                         "请加 --share，或用 --out 换输出目录" % " 和 ".join(existing))
            previous = None if to_page.DIGEST_META in page else {markdown_path: markdown, page_path: page}
            return run + 1, previous
    raise source.SourceError("%s 已经有了，不是本脚本出的同一对报告或内容已修改，没有覆盖。请换输出目录或核对原文件" %
                             " 和 ".join(existing))


def save_legacy(out, previous):
    """旧格式没有摘要，不能排除正文手改。两份都保存成功后才允许续写。"""
    folder = tempfile.mkdtemp(prefix=".ldt-report-backup-", dir=out)
    write_text(os.path.join(folder, ".gitignore"), "*\n")
    for path, text in previous.items():
        write_text(os.path.join(folder, os.path.basename(path)), text)
    return os.path.basename(folder)


def open_page(path):
    """在缺省浏览器里打开页面。返回要告诉用户的话。打不开不算出错，报告已经写好了。"""
    if webbrowser.open(pathlib.Path(path).as_uri()):
        return "已经在浏览器里打开页面"
    return "浏览器打不开，要用户自己打开上面的页面"


def summary(report):
    kinds = ["%s %d 条" % (name, sum(item.kind.name == name for item in report.items)) for name in source.KINDS]
    result = scoring.score(report)
    return ["%s%s（%s）" % ("" if result.value is None else "参考分 ", scoring.value_text(result), scoring.basis_text(result)), "意见 %d 条：%s" % (len(report.items), "，".join(kinds))] + [
        "- %s %s　%s（%s）" % (item.number, item.kind.name, item.title, item.name) for item in report.items]


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(allow_abbrev=False,
        description="把评估的内容排成 Markdown 报告和 HTML 页面。源文件的写法见 assets/report-template.md。",
        epilog="退出码：0 完成；2 源文件有错、输出写不了或参数错误。源文件有错时什么也不写。")
    parser.add_argument("source", metavar="名字.source.md", help="源文件")
    parser.add_argument("--skill", required=True, metavar="目录", help="被查的 Skill 目录，原文从这里取。要和评估时是同一版")
    parser.add_argument("--out", metavar="目录", help="输出放哪，缺省和源文件放在一起")
    parser.add_argument("--check", action="store_true", help="只核对源文件，列出编号，不写文件")
    parser.add_argument("--format", choices=("text", "json"), default="text", help="命令输出格式，默认文本")
    parser.add_argument("--independent", action="store_true", help="独立复查，不参考旧报告或检索历史")
    parser.add_argument("--evidence", action="append", default=[], metavar="文件", help="指定脚本的 JSON 结果，每个入口限一份。runs.py 的分析和 --missed 可以各附一份")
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
        left = share.warning(*share.hide(report, skill)) if args.share else []
        report.assessment = review.build(report, args.evidence, args.independent)
        report.files.hide_named_secrets = args.share
        if args.check:
            output(report, args, ["源文件能出报告，还有脚本的发现没交代" if report.unsettled else "源文件没有问题"], left)
            return common.EXIT_OK
        shown_source = name if args.share else os.path.abspath(args.source)
        if report.assessment["scope"]["previous_report"] == "独立复查" and any(
                os.path.lexists(path) for path in (markdown_path, page_path)):
            parser.error("独立复查不读取旧报告，请用 --out 指定新的输出目录")
        run, previous = next_run(markdown_path, page_path, args.source, args.share)
        at = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        # 两样都拼好了再写。
        markdown = to_markdown.build(report, run, at, args.share)
        page = to_page.build(report, run, at, shown_source, markdown_path, not args.no_intro, args.share,
                             to_page.origin_mark(args.source, out) if args.share else "")
        page = to_page.mark_pair(page, markdown)
        os.makedirs(out, exist_ok=True)
        backup = save_legacy(out, previous) if previous else None
        ignored = keep_out_of_git(out, os.path.dirname(os.path.abspath(args.source)))
        write_text(markdown_path, markdown)
        write_text(page_path, page)
        lines = [to_markdown.stamp_text(run, at), "Markdown：%s" % markdown_path,
                 "页面：%s，%d KB" % (page_path, round(os.path.getsize(page_path) / 1024))] + ignored
        if backup:
            lines.append(f"旧报告没有内容摘要，两份原件已保存在输出目录的 {backup}，请勿一并分享。")
        if args.open:
            lines.append(open_page(page_path))
    except (source.SourceError, cite.CiteError) as error:
        parser.error(str(error))
    except (OSError, UnicodeDecodeError) as error:
        parser.error("读写不了：%s" % error)
    output(report, args, lines, left, backup)
    return common.EXIT_OK


def output(report, args, lines, warnings, backup=None):
    if report.unsettled:
        warnings = ["注意：脚本报了、源文件没交代的有 %d 条。写成意见，或写进「%s」" % (len(report.unsettled), source.HARMLESS)] + [
            "- " + text for text in report.unsettled] + warnings
    if args.format == "json":
        if warnings:
            print("\n".join(warnings), file=sys.stderr)
        result = dict(tool="report.py", format_version=2, exit_code=0, assessment=report.assessment,
                      written=not args.check, warning_count=sum(line.startswith("- ") for line in warnings))
        if backup:
            result["legacy_backup"] = backup
        common.print_text([json.dumps(result, ensure_ascii=False, indent=2)])
    else:
        common.print_text(lines + summary(report) + review.summary(report.assessment) + warnings)


if __name__ == "__main__":
    sys.exit(main())
