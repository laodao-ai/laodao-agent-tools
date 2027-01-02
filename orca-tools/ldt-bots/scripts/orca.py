"""用本机 Orca 的 CLI 查询、提议创建或配置 Bot。"""

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path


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


def plan(settings, current, disable_look_around):
    agent = settings["agent"]
    default = ["bot", "set", "--bot", settings["name"]]
    launch = default.copy()
    # 显式切换 Agent 会清除旧模型和选项，已经匹配时不重复设置。
    if agent != current:
        launch.extend(["--agent", agent])
    for key in ("model", "effort"):
        if settings[key] is not None:
            launch.extend(["--" + key, settings[key]])
    commands = []
    if launch != default:
        commands.append(launch)
    commands.append([*default, "--code-work", settings["code_work"], "--questions", settings["questions"]])
    if disable_look_around:
        if settings["look_around"] is not False:
            raise ValueError("当前配置没有要求关闭 Look around")
        commands.append(["bot", "look-around", "set", "--bot", settings["name"], "--off"])
    return commands


def lookup(settings):
    name = settings["name"]
    bots = call(executable(), ["bot", "list"])["bots"]
    matches = [bot for bot in bots if bot["name"] == name]
    if len(matches) != 1:
        raise ValueError(f"本机找到 {len(matches)} 个「{name}」，请核对名称和 Bot 所在电脑")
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
    return path, bot_id


def configure(settings, args):
    cli = executable()
    name = settings["name"]
    current = lookup(settings)["agent"]
    installed = {item["id"] for item in call(cli, ["agent", "installed"])["agents"]}
    missing = {settings["agent"], *settings["workers"]} - installed
    if missing:
        raise ValueError("本机缺少 Agent：" + "、".join(sorted(missing)))
    commands = plan(settings, current, args.disable_look_around)
    print(f"本机「{name}」当前 Agent 为 {current}，已核对配置要求的 Agent。")
    if current != settings["agent"]:
        print("注意：切换 Agent 会清除旧的模型和选项。")
    if not args.apply:
        print("只预览，不写入。命令列出目标设置，不代表现值不同。")
        for command in commands:
            print(shlex.join([cli, *command, "--environment", "local", "--json"]))
    else:
        for command in commands:
            call(cli, command, apply=True)
            print("Orca 已确认该命令成功。")
    if not args.disable_look_around:
        print("保留 Look around。需要关闭时加 --disable-look-around。")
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
