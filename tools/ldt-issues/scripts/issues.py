#!/usr/bin/env python3
"""LDT Issues 在项目的 .ldt/issues/ 中管理缺陷和待办。只读命令不初始化目录。"""
import argparse
from datetime import datetime
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from ldt_issues import Ledger, format as issue_format  # noqa: E402


def arguments():
    common = argparse.ArgumentParser(add_help=False, argument_default=argparse.SUPPRESS)
    common.add_argument("--root", help="从指定目录向上定位台账或 Git 根，默认从当前目录开始")
    common.add_argument("--json", action="store_const", dest="output", const="json", help="输出 JSON")
    common.add_argument("--format", dest="output", choices=("text", "json"), help="默认 text")
    parser = argparse.ArgumentParser(description=__doc__, parents=[common], allow_abbrev=False)
    commands = parser.add_subparsers(dest="action", required=True)

    def command(name, help_text):
        return commands.add_parser(name, parents=[common], help=help_text, description=help_text,
                                   argument_default=argparse.SUPPRESS, allow_abbrev=False)

    init = command("init", "建立工作区身份或绑定已有项目")
    init.add_argument("--project", help="稳定项目标识，首次初始化时可省略，由程序生成 UUID")
    init.add_argument("--fork", action="store_true", help="派生项目使用新身份，保留继承记录")
    init.add_argument("--from-project", help="复制了本地绑定时，用原身份确认改绑")
    create = command("add", "登记一条待核实的问题")
    create.add_argument("--allow-duplicate", action="store_true", help="已核实与同组件同名问题不同")
    create.add_argument("--created-at", help="迁移时保留原登记时间，须同时给 --legacy-id")
    listing = command("list", "按登记时间列出未关闭问题，筛选条件同时满足")
    listing.add_argument("--all", dest="include_closed", action="store_true", help="包括已关闭问题")
    listing.add_argument("--search", help="标题或正文包含的文字")
    listing.add_argument("--similar", help="按标题相似度列候选，不自动认定重复")
    listing.add_argument("--origin", help="只看某个来源")
    listing.add_argument("--task")
    listing.add_argument("--rule")
    show = command("show", "查看完整记录及内容版本")
    update = command("update", "核实问题、修改字段或追加说明")
    update.add_argument("--note", dest="comment", help="追加一条核实说明，保留正文")
    link = command("link", "关联其他问题、任务或提交")
    association = link.add_mutually_exclusive_group(required=True)
    association.add_argument("--task")
    association.add_argument("--commit")
    association.add_argument("--target", help="本地问题编号，外部问题须用完整 UUID")
    link.add_argument("--project", help="外部目标的来源标识")
    link.add_argument("--relation", choices=issue_format.RELATIONS, help="默认 related")
    close = command("close", "逐条关闭，解决须有证据，其他结论须有理由")
    close.add_argument("--resolution", required=True,
                       choices=("fixed", "done", "already-resolved", "rejected", "invalid", "duplicate"))
    close.add_argument("--evidence", help="可复验的解决依据")
    close.add_argument("--reason", help="不处理、误报或重复的理由")
    reopen = command("reopen", "记录原因并回到待核实")
    reopen.add_argument("--reason", required=True)
    command("check", "检查文件头、编号、状态、归属和本地关联")

    for sub in (create, update, listing):
        sub.add_argument("--kind", choices=("bug", "todo"), required=sub is create)
        sub.add_argument("--component")
        sub.add_argument("--category")
        sub.add_argument("--priority", choices=("P0", "P1", "P2", "P3"))
        sub.add_argument("--source")
    for sub in (create, listing):
        sub.add_argument("--legacy-id", help="迁移前的编号，结合来源查询")
    for sub in (create, update):
        sub.add_argument("--title", required=sub is create)
        sub.add_argument("--detected-commit")
        sub.add_argument("--discovered-at", help="首次发现的 UTC 时间")
        sub.add_argument("--occurred-at", help="发生的 UTC 时间")
        sub.add_argument("--rule", action="append", dest="rules", help="关联的规则，可重复，更新时整体替换")
        body = sub.add_mutually_exclusive_group()
        body.add_argument("--body", help="完整 Markdown 正文")
        body.add_argument("--body-file", help="从 UTF-8 文件读取完整正文，- 表示标准输入")
    listing.add_argument("--status", choices=("pending", "confirmed", "closed"))
    update.add_argument("--status", choices=("pending", "confirmed"))
    for sub in (show, update, link, close, reopen):
        sub.add_argument("ref", help="UUID、短编号（如 B-550e8400、T-5f87e2e0）或完整文件名")
        if sub is not show:
            sub.add_argument("--if-match", help="仅当内容版本与上次读取的 revision 相同时写入")
    return vars(parser.parse_args())


def local_time(timestamp):
    return datetime.fromisoformat(timestamp[:-1] + "+00:00").astimezone().strftime("%Y-%m-%d %H:%M:%S %z")


def print_result(action, result):
    if action == "init":
        print(f"项目 {result['project']}  目录 {result['root']}")
    elif action == "check":
        print(f"未关闭 {result['open']}，已关闭 {result['closed']}，外部引用未核验 {len(result['external'])}")
        for link in result["external"]:
            print(f"{link['source']} → {link['project']} / {link['issue']}")
    elif action == "list":
        print(f"当前项目 {result['project'] or '未绑定'}，共 {len(result['items'])} 条")
        for item in result["items"]:
            print(f"{item['short_id']}  {local_time(item['created_at'])}  {item['status']}  "
                  f"{item.get('priority', '-')}  {item['origin']}  {item.get('component', '-')}  {item['title']}")
    else:
        print(f"{result['short_id']}  {result['status']}  {result['title']}")
        print(result["path"])
        if action == "show":
            print(f"本地登记时间 {local_time(result['created_at'])}")
            print("revision", result["revision"])
            data = {k: v for k, v in result.items() if k in issue_format.FIELDS}
            print(issue_format.encode(data, result["body"]))


def main():
    args = arguments()
    action = args.pop("action")
    as_json = args.pop("output", "text") == "json"
    try:
        ledger = Ledger(args.pop("root", "."))
        if "body_file" in args:
            path = args.pop("body_file")
            args["body"] = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
        result = getattr(ledger, action)(**args)
    except (OSError, ValueError) as exc:
        message = json.dumps({"error": str(exc)}, ensure_ascii=False) if as_json else str(exc)
        print(message, file=sys.stderr)
        return 1 if action == "check" else 2
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print_result(action, result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
