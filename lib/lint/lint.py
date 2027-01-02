#!/usr/bin/env python3
"""独立文件检查。只有 init 可以安装依赖，doctor 和 check 始终离线。"""
import argparse
import json
import os
from pathlib import Path
import platform
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from ldt_lint import RULESET_VERSION, checks, environment, selection  # noqa: E402


IGNORED = {".git", ".hg", ".svn", "__pycache__", ".venv", "venv", "node_modules", "vendor",
           ".tox", ".ruff_cache", ".pytest_cache", ".mypy_cache", "dist", "build"}
CONFIG = {"pyproject.toml", ".ruff.toml", "ruff.toml", ".yamllint", ".yamllint.yml", ".yamllint.yaml",
          ".shellcheckrc", ".rumdl.toml", "rumdl.toml"}


def selected_tools(args):
    names = args.tool or [checks.TOOLS[kind] for kind in (args.only or [])]
    return list(dict.fromkeys(names or environment.VERSIONS))


def doctor(names, *, install=False, wheel_dir=None):
    tools = {}
    locks = environment.component_locks()
    for name in names:
        if name == "json":
            tools[name] = dict(status="ready", version=platform.python_version(), layout="stdlib",
                               environment=None, packages={})
            continue
        folder, layout = environment.location(name)
        try:
            if install:
                folder, layout = environment.env_dir(name), "component"
                folder = environment.initialize(wheel_dir, tool=name)
            state = checks.probe(name)[1]
        except (ValueError, OSError, RuntimeError, subprocess.CalledProcessError) as exc:
            state = dict(status="failed", version=None, expected=environment.VERSIONS[name], reason=str(exc))
        tools[name] = dict(state, environment=str(folder), layout=layout,
                           packages=locks[name]["packages"], lock_sha256=locks[name]["sha256"])
    paths = {item["environment"] for item in tools.values() if item["environment"]}
    shared = next(iter(paths)) if len(paths) == 1 else None
    return dict(ruleset=RULESET_VERSION, python=platform.python_version(), environment=shared,
                tools=tools, exit_code=0 if all(t["status"] == "ready" for t in tools.values()) else 2)


def sources(paths, only, errors, skipped, configs, chosen):
    """目录只遍历普通文件。只要有一个输入读不了，仍保留其余文件的诊断。"""
    seen = set()
    selected = set(only or checks.TOOLS)

    def read(file):
        if file.name in CONFIG:
            configs.append(str(file))
        kind = checks.SUFFIXES.get(file.suffix.lower())
        if file.suffix and kind not in selected:
            return
        if not file.suffix and selected.isdisjoint({"python", "shell"}):
            return
        if file.name.lower() in ("credentials.json", "auth.json", ".env", ".npmrc", ".netrc") or file.name.startswith(".env."):
            skipped.append(dict(file=str(file), reason="凭据文件"))
            return
        if file.is_symlink() or not file.is_file():
            skipped.append(dict(file=str(file), reason="链接或特殊文件"))
            return
        real = file.resolve()
        if real in seen:
            return
        seen.add(real)
        if kind and not chosen.accepts(file, kind):
            yield str(file), None
            return
        if not file.suffix and not any(chosen.accepts(file, k) for k in ("python", "shell")):
            return
        try:
            with file.open("rb") as stream:
                if not file.suffix:
                    header = stream.readline(512).decode("utf-8", "replace")
                    kind = checks.classify(str(file), header)[0]
                    if kind not in selected:
                        return
                    if not chosen.accepts(file, kind):
                        skipped.append(dict(file=str(file), reason="此脚本没有启用的公共规则"))
                        return
                    stream.seek(0)
                text = stream.read().decode("utf-8")
        except (OSError, ValueError):
            if kind is None:
                errors.append(dict(file=str(file), reason="无法读取脚本首行"))
            else:
                yield str(file), checks.Unreadable(kind)
            return
        yield str(file), text

    def unreadable(exc):
        errors.append(dict(file=exc.filename, reason="目录读不了"))

    for path in paths:
        if path.is_symlink():
            skipped.append(dict(file=str(path), reason="不跟随链接"))
        elif path.is_dir():
            for folder, folders, names in os.walk(path, onerror=unreadable):
                folders[:] = sorted(d for d in folders if d not in IGNORED and not (Path(folder) / d).is_symlink())
                for name in sorted(names):
                    yield from read(Path(folder) / name)
        elif not path.exists():
            errors.append(dict(file=str(path), reason="输入不存在"))
        else:
            yield from read(path)


def check_paths(args):
    errors, skipped, configs = [], [], []
    roots = {path if path.is_dir() else path.parent for path in args.paths}
    def files(chosen):
        return sources(args.paths, args.only, errors, skipped, configs, chosen)

    result = checks.check(files, mode=args.tools, only=args.only, roots=roots, consumer=args.consumer,
                          rules=args.rule, disable=args.disable, project=args.project)
    result["ignored_configs"] = configs
    result["skipped"].extend(skipped)
    if not result["errors"] and not any(tool["checked"] for tool in result["tools"].values()):
        errors.append(dict(file="", reason="没有实际检查任何文件，请核对输入范围和环境"))
    if errors:
        result["errors"].extend(errors)
        result["exit_code"] = 2
        result["status"] = "incomplete"
    return result


def show(result):
    print("规则集", result["ruleset"])
    if result.get("selection"):
        for line in selection.summary(result["selection"], result["overrides"], result["coverage"]):
            print(line)
    if "python" in result:
        print("Python", result["python"])
    for name, tool in result["tools"].items():
        count = "，检查 %d/%d" % (tool["checked"], tool["matched"]) if "checked" in tool else ""
        version = tool.get("version") or "未取得版本"
        if "expected" in tool and version != tool["expected"]:
            version += "（要求 %s）" % tool["expected"]
        print("%s %s %s%s %s" % (name, version, tool["status"], count, tool.get("reason", "")))
        if tool.get("environment"):
            print(" ", tool["layout"], tool["environment"])
    for item in result.get("diagnostics", []):
        location = ":%s" % item["line"] if item["line"] else ""
        if location and item["column"]:
            location += ":%s" % item["column"]
        print("%s%s [%s/%s] %s" % (item["file"], location, item["tool"], item["code"], item["message"]))
    for path in result.get("ignored_configs", []):
        print("未加载项目配置", path)
    for section, label in (("skipped", "跳过"), ("errors", "未完成")):
        for item in result.get(section, []):
            print(label, item["file"], item["reason"])


def show_plan(result):
    print("公共规则集", result["ruleset"], "· 预览调用，不启动工具")
    if result["path"] is not None:
        print("按路径匹配例外", result["path"])
    for line in selection.summary(result["selection"]):
        print(line)
    for name, tool in result["tools"].items():
        print(name, tool["expected"], "、".join(r["id"] for r in tool["rules"]))
        if name == "json":
            print("  json.loads", " ".join(tool["callbacks"]))
        for dialect, args in tool.get("arguments", {}).items():
            print(" ", dialect, json.dumps(args))
        for rule in tool["rules"]:
            if rule["kind"] in ("filter", "parser"):
                label = "过滤" if rule["kind"] == "filter" else "解析器"
                print(" ", label, rule["code"], rule.get("level", ""))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    init = commands.add_parser("init", help="按锁文件安装或复用隔离环境")
    init.add_argument("--wheel-dir", type=Path, help="只用本地 wheel，不联网")
    status = commands.add_parser("doctor", help="核对环境与工具版本")
    lock = commands.add_parser("lock", help="输出所选组件的带摘要依赖锁，不安装工具")
    for command in (init, status, lock):
        subset = command.add_mutually_exclusive_group()
        subset.add_argument("--only", action="append", choices=checks.TOOLS, help="按文件类型选择组件，可重复")
        subset.add_argument("--tool", action="append", choices=[*environment.VERSIONS, "json"],
                            help="按工具名选择组件，可重复")
    rules = commands.add_parser("rules", help="查看公共规则和使用方对照，不运行检查")
    plan = commands.add_parser("plan", help="预览公共规则生成的参数、回调和过滤条件")
    plan.add_argument("--path", type=Path, help="预览此路径命中的项目例外，不读取目标")
    check = commands.add_parser("check", help="只读检查文件或目录")
    for command in (rules, plan, check):
        command.add_argument("--consumer", type=Path, help="显式提供使用方的 lint.json")
    for command in (plan, check):
        command.add_argument("--project", type=Path, help="显式提供受信的项目例外 JSON 文件")
        command.add_argument("--only", choices=checks.TOOLS, action="append", help="限定文件类型，可重复")
        filters = command.add_mutually_exclusive_group()
        filters.add_argument("--rule", action="append", help="只选指定公共编号，可重复")
        filters.add_argument("--disable", action="append", help="本次排除指定公共编号，可重复")
    check.add_argument("--tools", choices=checks.MODES, default="required", help="缺工具时默认返回 2")
    check.add_argument("paths", nargs="+", type=Path)
    for command in (init, status, check, rules, plan):
        command.add_argument("--format", choices=("text", "json"), default="text")
    args = parser.parse_args()
    try:
        environment.require_lock()
        if args.action == "lock":
            sys.stdout.write(environment.requirements(selected_tools(args)))
            return 0
        if args.action == "rules":
            from ldt_lint import catalog
            result = catalog.compare(args.consumer)
        elif args.action == "plan":
            from ldt_lint import adapters
            result = adapters.preview(args.consumer, only=args.only, rules=args.rule, disable=args.disable,
                                      project=args.project, path=args.path)
        elif args.action == "check":
            result = check_paths(args)
        else:
            result = doctor(selected_tools(args), install=args.action == "init", wheel_dir=getattr(args, "wheel_dir", None))
    except environment.LockError as exc:
        if args.action != "lock" and args.format == "json":
            error = dict(tool="lock", file="requirements.lock", reason=str(exc))
            print(json.dumps(dict(status="incomplete", exit_code=2, errors=[error]), ensure_ascii=False))
        else:
            print(str(exc), file=sys.stderr)
        return 2
    except (ValueError, OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    if args.format == "json":
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.action == "rules":
        print(catalog.table(result))
    elif args.action == "plan":
        show_plan(result)
    else:
        show(result)
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
