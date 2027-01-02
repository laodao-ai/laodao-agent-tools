"""在项目 bots/ 中维护 Bot 定义，按需与本机 Orca 同步。"""

import argparse
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import orca  # noqa: E402
import bindings  # noqa: E402
import inspection  # noqa: E402
from definitions import create, identifier, load, option, pack, payload, safe  # noqa: E402
from sync_files import sync  # noqa: E402


def parse(argv):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--project", type=Path, default=Path.cwd(), help="含 bots/ 的项目根目录")
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("list", help="列出仓库定义，不访问 Orca")
    for action, help_text in (
        ("create", "新增仓库定义，不创建 Orca 实例"),
        ("check", "离线检查定义和清单"),
        ("pack", "生成可独立复制的目录"),
        ("bind", "按本机实例 ID 绑定，不修改 Orca"),
        ("unbind", "只解除本机绑定，保留实例和同步历史"),
        ("status", "检查项目全部定义或一个定义的绑定、文件和设置"),
        ("verify", "核对安装和模型，显式选择试用才发送任务"),
        ("offer", "在 Orca Bot Chat 提议创建实例"),
        ("configure", "设置已有 Bot 的 Agent 和工作方式"),
        ("sync", "仓库角色和清单文件 → 本机 Bot"),
        ("pull", "仅取回本机 SOUL.md → 仓库"),
    ):
        cmd = commands.add_parser(action, help=help_text, allow_abbrev=False)
        cmd.add_argument("slug", nargs="?" if action == "status" else None, help="bots/ 下的目录名")
        if action == "create":
            cmd.add_argument("--name", help="作者选定的 Orca 显示名，可暂不填")
            cmd.add_argument("--role", help="角色标题，默认使用目录名")
            cmd.add_argument("--agent", required=True, help="主持 Agent ID")
            cmd.add_argument("--purpose", required=True, help="一句话职责")
        if action == "offer":
            cmd.add_argument("--name", help="本次创建的显示名，不写回仓库")
        if action in ("bind", "unbind", "offer", "configure", "sync", "pull", "verify", "status"):
            cmd.add_argument("--bot", required=action in ("bind", "unbind"), help="本机 Bot 的显示名")
        if action in ("bind", "unbind", "offer", "configure", "sync", "pull", "verify"):
            cmd.add_argument("--apply", action="store_true", help="实际执行，默认只预览")
        if action in ("configure", "verify", "status"):
            cmd.add_argument("--observed", type=Path, help="本次从目标 Bot 设置页核对的读数文件")
        if action in ("status", "verify"):
            cmd.add_argument("--json", action="store_true")
            cmd.set_defaults(skill=None, level="install")
        if action == "status":
            cmd.add_argument("--skill", help="只列出依赖这个 Skill 的定义")
        if action == "verify":
            cmd.add_argument("--level", default="install", choices=("static", "install", "host", "workers", "full", "recovery"))
            cmd.add_argument("--chat", help="明确授权试用的空闲 Chat")
        if action == "configure":
            cmd.add_argument("--bot-chat", action="store_true", help="当前在本人发起的 Bot Chat 内操作")
            cmd.add_argument("--disable-look-around", action="store_true", help="额外关闭该 Bot 的 Look around")
        if action in ("sync", "pull"):
            cmd.add_argument("--diff", action="store_true", help="显示文本差异，注意私有信息")
            cmd.add_argument("--accept", help="已确认采用来源内容时，传入预览的版本码")
    return parser.parse_args(argv)


def run(args):
    root = args.project.resolve(strict=True)
    bots = safe(root / "bots")
    if getattr(args, "apply", False) and not args.bot:
        raise ValueError("实际执行必须指定 --bot")
    if args.action in ("status", "verify"):
        if getattr(args, "apply", False) and args.level in ("install", "static"):
            raise ValueError("静态和安装验证不需要 --apply")
        return inspection.run(root, bots, args)
    if args.action == "list":
        if bots.exists():
            for folder in sorted(bots.iterdir()):
                if folder.is_dir() and not folder.is_symlink() and (folder / "settings.json").is_file():
                    cfg, _ = load(folder)
                    print(folder.name, cfg["name"] or "未命名", cfg["agent"], ", ".join(cfg["skills"]) or "无 Skill")
        return
    folder = safe(bots / identifier(args.slug))
    if args.action == "create":
        args.role = option(args.role or args.slug)
        create(folder, args)
        return
    cfg, soul = load(folder)
    if args.action in ("bind", "unbind"):
        option(args.bot)
        return bindings.change(root, args)
    if args.action in ("sync", "pull", "configure"):
        cfg = bindings.resolve(root, args.slug, cfg, args.bot)
    if args.action == "offer":
        cfg["name"] = option(args.name or cfg["name"])
        if args.bot and args.bot != cfg["name"]:
            raise ValueError("目标名称与创建卡片不一致")
    if args.action == "configure":
        orca.configure(cfg, args)
    elif args.action == "offer":
        purpose = next((line.strip() for line in soul.decode().splitlines()
                        if line.strip() and not line.startswith("#")), "")
        orca.offer(cfg, option(purpose), args.apply)
    elif args.action == "pull":
        sync(root, folder, orca.home(cfg), {Path("SOUL.md"): soul}, args)
    else:
        files = payload(root, folder, cfg, soul)
        if args.action == "check":
            print(cfg["name"] or "未命名", "定义和清单可读，共", len(files), "份文件")
            for name in files:
                print(name)
        elif args.action == "pack":
            pack(root, args.slug, files)
        else:
            sync(root, folder, orca.home(cfg), files, args)


def main(argv=None):
    args = parse(argv)
    try:
        return run(args) or 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        print(f"未完成：{error}", file=sys.stderr)
        if getattr(args, "apply", False):
            print("若曾写入，先检查回执、备份和实际结果。未自动回滚。", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
