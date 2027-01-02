"""只在项目忽略的运行目录中保存本机实例的 ID 和上次看到的名称。"""

import json
import subprocess

import orca
from definitions import option, safe
from sync_files import current, write


def location(root, slug):
    return safe(root / ".runs/bots/bindings" / f"{slug}.json")


def records(root, slug):
    raw = current(location(root, slug))
    items = json.loads(raw) if raw is not None else []
    if not isinstance(items, list):
        raise ValueError("绑定文件格式错误")
    for item in items:
        option(item["id"])
        option(item["name"])
    return items


def change(root, args):
    path = location(root, args.slug)
    before = current(path)
    items = records(root, args.slug)
    if args.action == "bind":
        home, identity = orca.home({"name": args.bot})
        if any(item["id"] == identity and item["path"] != str(home) for item in items):
            raise ValueError("实例目录已变，核对后先解除原绑定")
        if any(item["id"] == identity for item in items):
            print("已绑定", args.bot)
            return
        if any(item["name"] == args.bot for item in items):
            raise ValueError("同名绑定对应其他 ID，请先核对并解除旧绑定")
        for other in path.parent.glob("*.json"):
            if other != path and any(row["id"] == identity for row in records(root, other.stem)):
                raise ValueError(f"实例已经绑定到 {other.stem}")
        items.append({"id": identity, "name": args.bot, "path": str(home)})
        print("绑定", args.slug, "→", args.bot, home)
    else:
        keep = [item for item in items if item["name"] != args.bot and item["id"] != args.bot]
        if len(keep) != len(items) - 1:
            raise ValueError("请用绑定时的名称或 ID 唯一指定要解除的绑定")
        items = keep
        print("只解除本机绑定，不删除实例和文件", args.bot)
    if not args.apply:
        print("只预览，未写入。")
        return
    if (root / ".git").exists() and subprocess.run(
            ["git", "-C", str(root), "check-ignore", "-q", str(path)]).returncode:
        raise ValueError("请先在项目中忽略 /.runs/")
    write(path, (json.dumps(items, ensure_ascii=False, indent=2) + "\n").encode(), before)


def targets(root, slug, cfg, selected=None):
    items = records(root, slug)
    if not items:
        if location(root, slug).exists() or not cfg["name"]:
            raise ValueError("尚未绑定实例。请先 bind，未连接 Orca")
        if selected and selected != cfg["name"]:
            raise ValueError("目标名称与 settings.json 不一致")
        return [cfg]
    by_id = {row["id"]: row for row in orca.call(orca.executable(), ["bot", "list"])["bots"]}
    found = []
    for item in items:
        live = by_id.get(item["id"])
        name = live["name"] if live else item["name"]
        if not selected or selected == name:
            found.append(dict(cfg, name=name, bound_id=item["id"], bound_path=item["path"],
                              bound_name=item["name"], missing=not live))
    if not found:
        raise ValueError("没有匹配的绑定，请用 status 核对当前名称和 ID")
    return found


def resolve(root, slug, cfg, selected):
    matches = targets(root, slug, cfg, selected)
    if len(matches) != 1:
        raise ValueError("有多个绑定，请用 --bot 指定其中一个")
    if matches[0].get("missing"):
        raise ValueError("绑定的实例已不存在，同名重建也必须重新绑定")
    return matches[0]
