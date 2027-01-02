"""定义存放在目标项目里。只打包清单列出的运行时文件。"""

import json
import re
import tempfile
from datetime import date
from pathlib import Path

IDENTIFIER = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
DEFAULTS = {
    "model": None, "effort": None, "code_work": "default", "questions": "default",
    "look_around": None, "permissions": None, "memory_upkeep": None, "who_can_ask": None,
    "name": None, "workers": [], "skills": [],
}
DEFAULT_NEVER = (
    "## Never\n\n"
    "- Change anything (comments, labels, pull requests, posts anywhere but here) until my owner says I can. "
    "I start by reading and reporting only.\n"
)


def safe(path):
    if path.resolve() != path:
        raise ValueError(f"不沿符号链接读写：{path}")
    return path


def read(path):
    safe(path)
    if not path.is_file():
        raise ValueError(f"缺少普通文件：{path}")
    data = path.read_bytes()
    if not data.strip():
        raise ValueError(f"文件为空：{path}")
    return data


def identifier(value):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value) or len(value) > 64:
        raise ValueError("目录名只用小写字母、数字和中间的短横线，最长 64 字符")
    return value


def option(value):
    if (not isinstance(value, str) or not value.strip() or value != value.strip()
            or not value.isprintable() or value.startswith("-")):
        raise ValueError("名称或命令参数无效")
    return value


def validate(data):
    if not isinstance(data, dict) or set(data) - set(DEFAULTS) - {"name", "agent"}:
        raise ValueError("settings.json 格式或字段不正确")
    cfg = {**DEFAULTS, **data}
    option(cfg["agent"])
    if cfg["name"] is not None:
        option(cfg["name"])
    for key in ("model", "effort"):
        if cfg[key] is not None:
            option(cfg[key])
    choices = {"code_work": ("self", "workers", "default"), "questions": ("chat", "needs-you", "default"),
               "permissions": ("ask", "full", "accept-edits", "approve-for-me"), "who_can_ask": ("owner",)}
    for key, options in choices.items():
        if cfg[key] is not None and cfg[key] not in options:
            raise ValueError(f"{key} 无效")
    for key in ("look_around", "memory_upkeep"):
        if cfg[key] is not None and not isinstance(cfg[key], bool):
            raise ValueError(f"{key} 必须是布尔值或 null")
    for key in ("workers", "skills"):
        values = cfg[key]
        if not isinstance(values, (list, dict)):
            raise ValueError(f"{key} 应为列表或对象")
        for value in values:
            identifier(value)
        if len(set(values)) != len(values):
            raise ValueError(f"{key} 有重复项")
    if isinstance(cfg["workers"], dict):
        for worker, spec in cfg["workers"].items():
            if not isinstance(spec, dict) or set(spec) != {"model", "effort"}:
                raise ValueError(f"{worker} 需要 model 和 effort")
            option(spec["model"])
            option(spec["effort"])
    if isinstance(cfg["skills"], list):
        return cfg
    for skill, files in cfg["skills"].items():
        identifier(skill)
        if not isinstance(files, list) or "SKILL.md" not in files:
            raise ValueError(f"{skill} 必须显式列出 SKILL.md")
        seen = set()
        for file in files:
            if not isinstance(file, str) or any(
                    not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", part)
                    or part.lower() in {"auth.json", "memory", "memory.md", "bot.json", "id_rsa", "id_ed25519"}
                    or part.lower().endswith((".pem", ".key", ".env", ".p12"))
                    or ".env." in part.lower() for part in file.split("/")):
                raise ValueError(f"{skill} 包含不允许的路径")
            if file.casefold() in seen:
                raise ValueError(f"{skill} 重复列出 {file}")
            seen.add(file.casefold())
    return cfg


def create(folder, args):
    cfg = validate({"name": args.name, "agent": args.agent})
    purpose = args.purpose.strip()
    if not purpose:
        raise ValueError("需要说明 Bot 的职责")
    folder.mkdir(parents=True, exist_ok=False)
    soul = (f"# {args.role}\n\n{purpose}\n\n"
            "先核对作者给出的范围。未经授权，不修改项目、对外发消息或再派工。"
            "需要作者取舍时一次问一件事。\n\n"
            f"用中文交付结果、依据和未验证项。保留必要的命令和文件路径。\n\n{DEFAULT_NEVER}")
    (folder / "SOUL.md").write_text(soul, encoding="utf-8")
    (folder / "settings.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已创建仓库定义 {folder}，未连接 Orca。")


def load(folder):
    cfg = validate(json.loads(read(folder / "settings.json")))
    soul = read(folder / "SOUL.md")
    if not soul.decode("utf-8").strip():
        raise ValueError("角色说明为空")
    return cfg, soul


def payload(root, folder, cfg, soul):
    files = {Path("SOUL.md"): soul}
    if isinstance(cfg["workers"], dict):
        files[Path("ldt-workers.json")] = (json.dumps(cfg["workers"], indent=2, sort_keys=True) + "\n").encode()
    done = set()

    def include(skill, stack):
        identifier(skill)
        if skill in stack:
            raise ValueError("Skill 循环依赖：" + " → ".join([*stack, skill]))
        if skill in done:
            return
        candidates = (folder / "skills" / skill, root / "tools" / skill, root / "orca-tools" / skill,
                      root / "workflow/skills" / skill, root / ".agents/skills" / skill,
                      root / ".claude/skills" / skill)
        source = next((d for d in candidates if d.exists()), None)
        if source is None:
            raise ValueError(f"找不到 {skill} 的本地源目录")
        safe(source)
        if isinstance(cfg["skills"], dict) and skill in cfg["skills"]:
            names = cfg["skills"][skill]
        else:
            manifest = source / "runtime.json"
            if not manifest.exists():
                raise ValueError(f"{skill} 缺少 runtime.json，需提供运行清单或显式列文件")
            info = json.loads(read(manifest))
            if not isinstance(info, dict) or set(info) - {"files", "requires"} or not isinstance(info.get("requires", []), list):
                raise ValueError(f"{skill} 的 runtime.json 格式错误")
            names = info["files"]
            validate({"agent": cfg["agent"], "skills": {skill: names}})
            for required in info.get("requires", []):
                include(required, [*stack, skill])
        for name in names:
            path = safe(source / name)
            if name.startswith("lib/") and not path.exists():
                path = root / name
            files[Path("skills") / skill / name] = read(path)
        done.add(skill)

    for skill in cfg["skills"]:
        include(skill, [])
    return files


def output(root, slug):
    parent = safe(root / ".runs/bots" / date.today().isoformat())
    parent.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=slug + "-", dir=parent))


def pack(root, slug, files):
    dest = output(root, slug)
    for name, data in files.items():
        (dest / name).parent.mkdir(parents=True, exist_ok=True)
        (dest / name).write_bytes(data)
    print(dest)
