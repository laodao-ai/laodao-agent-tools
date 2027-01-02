#!/usr/bin/env python3
"""记下每一步用了哪个模型、什么思考等级、多少 token、多少时间。

明细写在项目的 .ldt/usage.jsonl，一行一次，只追加。主会话和派出去的用同一种格式：
  at 结束时间  skill  step  who（主会话，或 claude、codex、agy）  status  seconds
  models：[{model, effort, requests, tokens: {input, cached_input, output, thinking}}]
  input 含缓存，output 含思考。查不到的写 null。主会话还有 user_messages，用户说了几次话。

用法（在项目里的任何目录运行）：
  usage.py begin --skill <Skill> --step <步骤>     开始一步。已经开始过的不重置
  usage.py finish --skill <Skill> --step <步骤>    结束，追加一行
  usage.py summary [--json]                        按步骤和模型汇总

主会话的 token、模型和思考等级从 Claude Code 的会话记录里取。在别的工具里取不到，
finish 可以用 --model 和 --effort 写明。只取数字和模型名，不留会话里的文字。
退出码：0 成功；1 没有 .ldt/ 或没有开始过；2 读写失败；64 用法错误。
"""

import argparse
import glob
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

RECORDS = Path(".ldt/usage.jsonl")
# 还没结束的步骤。只在本机，不提交。
OPEN = Path(".runs/usage/open.json")
# 我们的字段名 → 会话记录里 message.usage 的字段名。这里的 input 不含缓存。
RAW_FIELDS = {"output": "output_tokens", "cache_read": "cache_read_input_tokens",
              "cache_write": "cache_creation_input_tokens", "input": "input_tokens"}


class NoTranscript(Exception):
    """取不到会话记录，内容是原因。"""


def parse_moment(stamp):
    """ISO 8601 → 带时区的时间。Python 3.9 的 fromisoformat 不认结尾的 Z。"""
    return datetime.fromisoformat(re.sub(r"Z$", "+00:00", stamp)).astimezone()


def now_text():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def transcript_files():
    """当前 Claude Code 会话的记录文件：主会话在前，后面是子代理的。"""
    session = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not session:
        raise NoTranscript("不在 Claude Code 里运行")
    config = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    # 会话号可能出现在不止一个项目目录下，项目目录用 * 匹配。
    base = os.path.join(glob.escape(config), "projects", "*", glob.escape(session))
    main_files = glob.glob(base + ".jsonl")
    if not main_files:
        # 只有子代理的记录时也算找不到：加出来的数会偏小，又看不出来。
        raise NoTranscript("找不到会话记录")
    return main_files + glob.glob(os.path.join(base, "subagents", "*.jsonl"))


def request_usage(row):
    """一行会话记录 → （请求 id, (模型, 思考等级), 各项 token）。不是模型请求就返回 None。"""
    if row["type"] != "assistant":
        return None
    message = row["message"]
    if message.get("model") == "<synthetic>":
        # Claude Code 自己写的占位消息（如报错提示），没有请求模型。
        return None
    usage = message["usage"]
    # 旧版 Claude Code 的记录没有 effort。
    used = str(message.get("model") or ""), str(row.get("effort") or "")
    counts = {name: int(usage.get(field) or 0) for name, field in RAW_FIELDS.items()}
    counts["thinking"] = int((usage.get("output_tokens_details") or {}).get("thinking_tokens") or 0)
    return message["id"], used, counts


def from_user(row):
    """用户说的一句话。模型忙的时候发的，记成排队的附件。"""
    if row["type"] == "attachment":
        row = row["attachment"]
        if row.get("type") != "queued_command":
            return False
    elif row["type"] != "user":
        return False
    return (row.get("origin") or {}).get("kind") == "human"


def add_up(usages):
    usages = list(usages)
    return {name: sum(usage[name] for usage in usages) for name in [*RAW_FIELDS, "thinking"]}


def session_usage(start, end):
    """这段时间里当前会话的用量：tokens、requests、models、user_messages。

    models 按模型和思考等级分开，请求多的在前。tokens 的 input 不含缓存。
    """
    requests, messages = {}, 0
    for path in transcript_files():
        with open(path, "rb") as file:
            for line in file:
                try:
                    row = json.loads(line)
                    if not start <= parse_moment(row["timestamp"]) <= end:
                        continue
                    messages += from_user(row)
                    found = request_usage(row)
                except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
                    # 坏行跳过。会话还在进行，最后一行可能只写了一半。
                    continue
                if found:
                    # 同一次请求拆成多行，每行带同样的用量，按 id 只留一份。
                    requests[found[0]] = found[1:]
    groups = {}
    for used, usage in requests.values():
        groups.setdefault(used, []).append(usage)
    models = [{"model": model, "effort": effort, "requests": len(usages), "tokens": add_up(usages)}
              for (model, effort), usages in sorted(groups.items(), key=lambda item: (-len(item[1]), item[0]))]
    return {"tokens": add_up(usage for _, usage in requests.values()), "requests": len(requests),
            "models": models, "user_messages": messages}


def unified(raw):
    cached = raw["cache_read"]
    return {"input": raw["input"] + raw["cache_write"] + cached, "cached_input": cached,
            "output": raw["output"], "thinking": raw["thinking"]}


def find_root(start):
    """往上找有 .ldt/ 的项目目录，没有返回 None。家目录下的 ~/.ldt 是全局配置，不算项目。"""
    start = Path(start).resolve()
    for path in [start, *start.parents]:
        if (path / ".ldt").is_dir() and path != Path.home().resolve():
            return path
    return None


def append(root, record):
    path = Path(root) / RECORDS
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(record, ensure_ascii=False) + "\n")


def read_open(root):
    try:
        data = json.loads((root / OPEN).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_open(root, data):
    path = root / OPEN
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def begin(root, args):
    data = read_open(root)
    key = f"{args.skill}/{args.step}"
    if key in data:
        print(f"{key}：已经在 {data[key]} 开始，接着算")
        return 0
    data[key] = now_text()
    write_open(root, data)
    print(f"{key}：从 {data[key]} 开始算")
    return 0


def finish(root, args):
    data = read_open(root)
    key = f"{args.skill}/{args.step}"
    if key not in data:
        print(f"{key} 没有开始过，先运行 begin。", file=sys.stderr)
        return 1
    start, end = parse_moment(data[key]), datetime.now().astimezone()
    record = {"at": end.isoformat(timespec="seconds"), "skill": args.skill, "step": args.step, "who": "主会话",
              "status": args.status, "seconds": max(0, round((end - start).total_seconds())),
              "user_messages": None, "models": [], "note": ""}
    try:
        found = session_usage(start, end)
        record["user_messages"] = found["user_messages"]
        record["models"] = [dict(item, tokens=unified(item["tokens"])) for item in found["models"]]
    except (NoTranscript, OSError) as reason:
        record["note"] = f"没取到 token：{reason}"
        if args.model:
            record["models"] = [{"model": args.model, "effort": args.effort or "", "requests": None, "tokens": None}]
    append(root, record)
    del data[key]
    write_open(root, data)
    print(f"{key}：{line_text(record)}")
    return 0


def number(value):
    if value is None:
        return "查不到"
    return f"{value:,}" if value < 10000 else f"{value / 10000:.1f} 万"


def line_text(record):
    parts = [f"{record['who']}，{record['status']}，{record['seconds']} 秒"]
    for item in record["models"]:
        tokens = item["tokens"] or {}
        parts.append(f"{item['model'] or '模型没记'} {item['effort'] or '思考等级没记'}："
                     f"输入 {number(tokens.get('input'))}，输出 {number(tokens.get('output'))}")
    if record.get("user_messages") is not None:
        parts.append(f"用户说了 {record['user_messages']} 次话")
    if record.get("note"):
        parts.append(record["note"])
    return "；".join(parts)


def read_records(root):
    path = root / RECORDS
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def totals(records):
    """按 Skill、步骤、谁、模型、思考等级合计。用时和介入次数只算在每条记录的第一个模型上，免得重复加。"""
    rows = {}
    for record in records:
        models = record["models"] or [{"model": "", "effort": "", "tokens": None}]
        for index, item in enumerate(models):
            key = (record["skill"], record["step"], record["who"], item["model"], item["effort"])
            row = rows.setdefault(key, dict(zip(("skill", "step", "who", "model", "effort"), key), runs=0, failed=0,
                                            seconds=0, user_messages=0, input=0, cached_input=0, output=0, thinking=0))
            row["runs"] += 1
            if index == 0:
                row["failed"] += record["status"] != "成功"
                row["seconds"] += record["seconds"]
                row["user_messages"] += record.get("user_messages") or 0
            for name, value in (item["tokens"] or {}).items():
                row[name] += value
    return list(rows.values())


def summary(root, args):
    rows = totals(read_records(root))
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    print("| Skill | 步骤 | 谁 | 模型 | 思考等级 | 次数 | 没成功 | 分钟 | 输入（其中缓存） | 输出（其中思考） | 用户说话 |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for row in rows:
        print(f"| {row['skill']} | {row['step']} | {row['who']} | {row['model']} | {row['effort']} | {row['runs']} "
              f"| {row['failed']} | {row['seconds'] / 60:.1f} | {number(row['input'])}（{number(row['cached_input'])}） "
              f"| {number(row['output'])}（{number(row['thinking'])}） | {row['user_messages']} |")
    return 0


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(64, f"用法错误：{message}\n")


def main(argv=None):
    parser = Parser(description="记下每一步的模型、思考等级、token 和用时")
    commands = parser.add_subparsers(dest="command", required=True, parser_class=Parser)
    for name, run in (("begin", begin), ("finish", finish)):
        sub = commands.add_parser(name)
        sub.set_defaults(run=run)
        sub.add_argument("--skill", required=True)
        sub.add_argument("--step", required=True)
        if name == "finish":
            sub.add_argument("--status", default="成功", help="默认「成功」。中途停下的写「没做完」")
            sub.add_argument("--model", help="取不到会话记录时，手工写明模型")
            sub.add_argument("--effort", help="取不到会话记录时，手工写明思考等级")
    sub = commands.add_parser("summary")
    sub.set_defaults(run=summary)
    sub.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = find_root(Path.cwd())
    if root is None:
        print("往上没有找到带 .ldt/ 的项目目录，没有记。", file=sys.stderr)
        return 1
    try:
        return args.run(root, args)
    except (OSError, ValueError) as error:
        print(f"用量读写失败：{error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
