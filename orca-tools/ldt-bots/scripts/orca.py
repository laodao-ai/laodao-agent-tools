"""用本机 Orca 的 CLI 查询、提议创建或配置 Bot。"""

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

from definitions import read


def executable():
    cli = os.getenv("ORCA_CLI_COMMAND")
    if not cli:
        cli = "orca-ide" if sys.platform.startswith("linux") else "orca"
        if os.getenv("ORCA_DEV_REPO_ROOT"):
            cli = "orca-dev"
    return cli


def call(cli, args, apply=False):
    command = [cli, *args, "--environment", "local", "--json"]
    if apply:
        print("执行", shlex.join(command), flush=True)
    proc = subprocess.run(command, capture_output=True, text=True, timeout=30)
    try:
        reply = json.loads(proc.stdout)
    except ValueError:
        raise ValueError("没有收到有效 JSON，请检查 Orca 状态和 CLI 版本") from None
    if proc.returncode or not isinstance(reply, dict) or reply.get("ok") is not True:
        error = reply.get("error") if isinstance(reply, dict) else None
        raise ValueError(f"Orca 未确认成功：{error or proc.returncode}")
    return reply.get("result")


FIELDS = ("agent", "model", "effort", "code_work", "questions", "permissions",
          "look_around", "memory_upkeep", "who_can_ask")


def observed(row, args):
    values = {key: row.get(key) for key in FIELDS}
    if getattr(args, "observed", None):
        # CLI 不返回的字段只能由主持会话从刚核对过的 Bot 设置页补全。
        data = json.loads(read(args.observed.absolute()))
        if not isinstance(data, dict) or not row.get("id") or data.get("id") != row["id"] or data.get("name") != row["name"]:
            raise ValueError("界面读数与目标实例不符")
        for key in FIELDS[1:]:
            if key in data:
                values[key] = data[key]
        if "loaded_skills" in data:
            values["loaded_skills"] = data["loaded_skills"]
    return values


def compare(settings, values):
    return {key: {"expected": settings[key], "actual": values[key],
                  "state": ("unknown" if values[key] is None else
                            "match" if values[key] == settings[key] else "different")}
            for key in FIELDS if settings[key] is not None}


def plan(settings, values, args):
    changes = compare(settings, values)
    pending = {key for key, item in changes.items() if item["state"] != "match"}
    commands = []
    target = ["--bot", settings["name"]]
    launch = []
    switching = "agent" in pending
    for key in ("agent", "model", "effort"):
        if key not in changes:
            continue
        if switching or (key in pending and changes[key]["state"] == "different"):
            launch.extend(["--" + key, settings[key]])
            pending.discard(key)
    if launch:
        commands.append(["bot", "set", *target, *launch])
    if args.bot_chat:
        work = []
        for key in ("code_work", "questions"):
            if key in pending and changes[key]["state"] == "different":
                work.extend(["--" + key.replace("_", "-"), settings[key]])
                pending.remove(key)
        if work:
            commands.append(["bot", "set", *target, *work])
    if args.disable_look_around:
        if settings["look_around"] is not False:
            raise ValueError("当前配置没有要求关闭 Look around")
        if values["look_around"] is True:
            commands.append(["bot", "look-around", "set", *target, "--off"])
            pending.discard("look_around")
    return commands, sorted(pending)


def lookup(settings):
    name = settings["name"]
    bots = call(executable(), ["bot", "list"])["bots"]
    matches = [bot for bot in bots if bot["name"] == name]
    if len(matches) != 1:
        raise ValueError(f"本机找到 {len(matches)} 个「{name}」，请核对名称和 Bot 所在电脑")
    if settings.get("bound_id") and matches[0]["id"] != settings["bound_id"]:
        raise ValueError("实例 ID 已变化，请重新绑定")
    return matches[0]


def home(settings):
    # 显示名可改，不能从它猜磁盘目录名，也不能误用同名项目或远端工作区。
    name = settings["name"]
    bot_id = lookup(settings)["id"]
    result = call(executable(), ["worktree", "ps", "--limit", "500"])
    matches = [row for row in result["worktrees"]
               if row.get("hostId") == "local" and row.get("environment", {}).get("id") == "local"
               and row.get("botHome") is True and row.get("bot") == name]
    if result.get("truncated") or len(matches) != 1:
        raise ValueError("无法唯一确定本机 Bot 主目录，请在 Orca 核对")
    path = Path(matches[0]["path"])
    if (path.parent != Path.home() / ".orca/bots" or path.resolve() != path
            or not path.is_dir() or not (path / "bot.json").is_file()):
        raise ValueError("目标不是受支持的本机 Orca Bot 目录")
    if settings.get("bound_path") and str(path) != settings["bound_path"]:
        raise ValueError("Bot 主目录已变化，请重新核对绑定")
    return path, bot_id


def configure(settings, args):
    cli = executable()
    name = settings["name"]
    values = observed(lookup(settings), args)
    current = values["agent"]
    installed = {item["id"] for item in call(cli, ["agent", "installed"])["agents"]}
    missing = {settings["agent"], *settings["workers"]} - installed
    if missing:
        raise ValueError("本机缺少 Agent：" + "、".join(sorted(missing)))
    commands, pending = plan(settings, values, args)
    for key, detail in compare(settings, values).items():
        print(key, detail["actual"] if detail["actual"] is not None else "未知", "→", detail["expected"], detail["state"])
    if pending:
        print("需要在目标 Bot 设置页核对或处理，未写入：", "、".join(pending))
    print(f"本机「{name}」当前 Agent 为 {current}，已核对配置要求的 Agent。")
    if current != settings["agent"]:
        print("注意：切换 Agent 会清除旧的模型和选项。")
    if not args.apply:
        print("只预览，不写入。仅列出已核实的差异。")
        for command in commands:
            print(shlex.join([cli, *command, "--environment", "local", "--json"]))
    else:
        for command in commands:
            lookup(settings)
            call(cli, command, apply=True)
            print("Orca 已确认该命令成功。")
    if not commands:
        print("没有可直接应用的 CLI 差异。")
    print("在 Bot 设置里另核对审批、记忆整理和访问范围。未复制任何 Bot 文件。")


def offer(settings, purpose, apply):
    cli = executable()
    name = settings["name"]
    if any(bot["name"] == name for bot in call(cli, ["bot", "list"])["bots"]):
        raise ValueError(f"已有同名 Bot「{name}」，不要重复创建")
    command = ["bot", "create", "--offer", "--name", name, "--agent", settings["agent"], "--purpose", purpose]
    if apply:
        call(cli, command, apply=True)
        print("已提出创建请求。等待作者在 Orca 接受卡片后再核对 Bot。")
    else:
        print("只预览创建卡片，未发送。", shlex.join([cli, *command, "--environment", "local", "--json"]))
