"""同步清单内的文件，用两边上一次相同的内容识别本机修改。"""

import difflib
import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from definitions import output, safe


def digest(data):
    return None if data is None else hashlib.sha256(data).hexdigest()


def current(path):
    safe(path)
    if not path.exists():
        return None
    if not path.is_file():
        raise ValueError(f"目标不是普通文件：{path}")
    return path.read_bytes()


def write(path, data, expected):
    path.parent.mkdir(parents=True, exist_ok=True)
    if current(path) != expected:
        raise ValueError(f"执行期间文件已改变，请重新比较：{path}")
    if expected is None:
        with path.open("xb") as stream:
            stream.write(data)
    else:
        # 同目录替换，避免改写硬链接指向的其他文件。已有内容已在本轮备份。
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            tmp.write(data)
        os.chmod(tmp.name, path.stat().st_mode & 0o777)
        os.replace(tmp.name, path)
    if current(path) != data:
        raise ValueError(f"写入后复核失败：{path}")


def change(old, src, dst):
    if src == dst:
        return "一致", False
    if old is None:
        return ("新增", False) if dst is None else ("首次发现差异", True)
    if dst == old:
        return "更新", False
    return ("目标已改", True) if src == old else ("双方已改", True)


def show_diff(name, before, after):
    try:
        left = (before or b"").decode("utf-8").splitlines()
        right = after.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        print("二进制文件，略过正文")
        return
    for line in difflib.unified_diff(left, right, f"目标/{name}", f"来源/{name}", lineterm=""):
        print(line)


def never_sections(data):
    """按整段保留目标已有的限制，不能用接受普通差异的参数跳过。"""
    lines = (data or b"").decode("utf-8").splitlines()
    sections = []
    section = None
    for line in lines:
        if re.match(r"^\s*#{1,2}(?:\s|$)", line):
            section = None
            if re.fullmatch(r"\s*##\s+never\s*#*\s*", line, re.I):
                section = []
                sections.append(section)
        elif section is not None and line.strip():
            section.append(line.rstrip())
    return ["\n" + "\n".join(block) + "\n" for block in sections if block]


def sync(root, folder, instance, files, args):
    pull = args.action == "pull"
    # 删除后重建的同名 Bot 可能复用旧目录，不能继承上一个实例的覆盖许可。
    home, bot_id = instance
    key = digest(json.dumps([str(home), bot_id]).encode())[:16]
    state = safe(root / ".runs/bots/state" / f"{folder.name}-{key}.json")
    previous = current(state)
    base = json.loads(previous) if previous is not None else {}
    if not isinstance(base, dict):
        raise ValueError(f"同步记录损坏：{state}")
    print("方向", home if pull else folder, "→", folder if pull else home)
    changes = []
    conflicts = False
    snapshot = {}
    for relative, data in files.items():
        name = relative.as_posix()
        local = current(home / relative)
        if pull:
            if not local or not local.decode("utf-8").strip():
                raise ValueError("本机 SOUL.md 缺失或为空，不能取回")
            src, dst, target = local, data, folder / relative
        else:
            src, dst, target = data, local, home / relative
        if name == "SOUL.md":
            incoming = never_sections(src)
            if any(not any(old in new for new in incoming) for old in never_sections(dst)):
                if args.diff:
                    show_diff(name, dst, src)
                raise ValueError("目标 SOUL.md 的 Never 限制未完整保留。先人工合并限制，不能用 --accept 覆盖")
        label, blocked = change(base.get(name), digest(src), digest(dst))
        print(label, name)
        conflicts |= blocked
        snapshot[name] = [digest(src), digest(dst)]
        if src != dst:
            changes.append((relative, target, src, dst))
            if args.diff:
                show_diff(name, dst, src)
    if not pull:
        for name in sorted(set(base) - set(snapshot)):
            print("已移出清单，保留本机文件", name)
    token = digest(json.dumps([args.action, str(folder), key, snapshot], sort_keys=True).encode())[:16]
    if conflicts:
        print(f"存在覆盖风险。确认采用来源版本后才可加 --accept {token}")
    if not args.apply:
        print("只预览，未写入。")
        return
    if (conflicts or args.accept) and args.accept != token:
        raise ValueError("未确认差异或版本已变化，未写入，请重新预览")
    if (root / ".git").exists():
        check = subprocess.run(["git", "-C", str(root), "check-ignore", "-q", ".runs/bots/state/"])
        if check.returncode:
            raise ValueError("先让 Git 忽略 /.runs/，避免本机备份进入版本库")
    if changes:
        backup = output(root, folder.name + "-backup")
        print("同步前备份和新增清单", backup)
        added = []
        for relative, target, src, dst in changes:
            if dst is None:
                added.append(relative.as_posix())
            else:
                copy = backup / relative
                copy.parent.mkdir(parents=True, exist_ok=True)
                copy.write_bytes(dst)
        (backup / "changes.json").write_text(json.dumps({"action": args.action, "added": added}), encoding="utf-8")
        for relative, target, src, dst in changes:
            write(target, src, dst)
            print("已写入并复核", relative)
    base.update({name: pair[0] for name, pair in snapshot.items()})
    updated = json.dumps(base, sort_keys=True, indent=2).encode()
    if previous != updated:
        write(state, updated, previous)
    print(f"完成，共写入 {len(changes)} 个定义文件。")
