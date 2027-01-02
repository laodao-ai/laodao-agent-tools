"""区分文件同步、运行设置、模型目录和实际试用，查询时不发送消息。"""

import json

import bindings
import orca
from definitions import identifier, load, output, payload, read, safe
from sync_files import current, never_sections


def check_models(cfg):
    requests = [("host", cfg["agent"], cfg)]
    if isinstance(cfg["workers"], dict):
        requests.extend(("worker", key, value) for key, value in cfg["workers"].items())
    catalogs = {}
    checks = []
    for role, agent, spec in requests:
        if spec.get("model") in (None, "default"):
            continue
        if agent not in catalogs:
            result = orca.call(orca.executable(), ["agent", "models", "--agent", agent])
            catalogs[agent] = {item["id"]: item for item in result["models"]}
        model = catalogs[agent].get(spec["model"])
        effort = spec.get("effort")
        ok = model is not None and (effort in (None, "default") or
                                    any(item["value"] == effort for item in model.get("efforts", [])))
        checks.append({"role": role, "agent": agent, "model": spec["model"], "effort": effort, "available": ok})
    return checks


def installed(cfg, files, args):
    if cfg.get("missing"):
        raise ValueError("原实例已不存在，不匹配新建的同名实例")
    home, identity = orca.home(cfg)
    row = orca.lookup(cfg)
    if identity != row["id"]:
        raise ValueError("检查期间实例已变化")
    agents = {item["id"] for item in orca.call(orca.executable(), ["agent", "installed"])["agents"]}
    values = orca.observed(row, args)
    report = {"id": identity, "path": str(home), "paused": row.get("paused"),
              "settings": orca.compare(cfg, values),
              "agents": {key: key in agents for key in sorted({cfg["agent"], *cfg["workers"]})},
              "files": {}, "loaded": "unknown", "live_test": "not_run"}
    for name, data in files.items():
        actual = current(home / name)
        report["files"][name.as_posix()] = ("match" if data == actual else
                                            "missing" if actual is None else "different")
    if isinstance(values.get("loaded_skills"), list):
        expected = {p.parts[1] for p in files if p.parts[0] == "skills"}
        report["loaded"] = "match" if expected.issubset(values["loaded_skills"]) else "missing"
    if args.action == "verify":
        report["catalog"] = check_models(cfg)
    return report


def inspect(root, folder, args):
    cfg, soul = load(folder)
    files = payload(root, folder, cfg, soul)
    base = {"slug": folder.name, "definition": "ok", "never": bool(never_sections(soul)),
            "skills": sorted({p.parts[1] for p in files if p.parts[0] == "skills"}),
            "files_total": len(files)}
    if args.skill and args.skill not in base["skills"]:
        return []
    if args.level == "static":
        return [base]
    if not bindings.records(root, folder.name) and (
            not cfg["name"] or bindings.location(root, folder.name).exists()):
        return [dict(base, instance="unbound")]
    reports = []
    for target in bindings.targets(root, folder.name, cfg, args.bot):
        report = dict(base, name=target["name"], binding=target.get("bound_name"))
        try:
            report.update(installed(target, files, args))
            report["instance"] = "found"
        except (OSError, ValueError, KeyError, TypeError) as error:
            report.update(instance="unavailable", error=str(error))
        reports.append(report)
    return reports


def usable(report):
    if report.get("instance") != "found":
        return False
    return (report["paused"] is False and report["never"] and report["loaded"] != "missing"
            and all(report["agents"].values())
            and all(state == "match" for state in report["files"].values())
            and all(item["available"] for item in report.get("catalog", []))
            and all(info["state"] != "different" for key, info in report["settings"].items()
                    if key in ("agent", "model", "effort", "permissions", "who_can_ask")))


def trial(root, folder, args, report):
    case = read(folder / "evals" / (args.level + ".md")).decode("utf-8")
    report["trial"] = {"level": args.level, "prompt": case, "sent": False}
    if not args.apply:
        return
    if not usable(report):
        raise ValueError("安装或型号未通过检查，未发出试用任务")
    if not args.chat or not args.chat.startswith("orca_session_id:"):
        raise ValueError("实际试用需要 --chat orca_session_id:<目标 Bot 的空闲 Chat ID>")
    cfg, _ = load(folder)
    target = bindings.resolve(root, folder.name, cfg, args.bot)
    home, identity = orca.home(target)
    if identity != report["id"]:
        raise ValueError("试用前实例 ID 变化")
    sessions = orca.call(orca.executable(), ["agent", "list", "--worktree", "path:" + str(home)])
    valid = [a for a in sessions["agents"] if a.get("hostId") == "local" and a.get("kind") == "chat"
             and a.get("state") == "done" and a.get("agent") == cfg["agent"]
             and a["orcaSessionId"].removeprefix("orca_session_id:") == args.chat.split(":", 1)[1]]
    if len(valid) != 1 or sessions.get("truncated"):
        raise ValueError("无法核对空闲的本机目标 Chat，未发送")
    directory = output(root, folder.name + "-verify")
    (directory / "prompt.md").write_text(case, encoding="utf-8")
    receipt = orca.call(orca.executable(), ["agent", "send", args.chat, case])
    (directory / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False), encoding="utf-8")
    report["trial"].update(sent=True, receipt=str(directory / "receipt.json"))
    report["live_test"] = "sent_not_verified"


def run(root, bots, args):
    if args.slug:
        folders = [safe(bots / identifier(args.slug))]
    else:
        folders = sorted(p for p in bots.glob("*") if not p.is_symlink() and (p / "settings.json").is_file())
    if (args.observed or args.bot) and not args.slug:
        raise ValueError("指定实例或界面读数时须指定定义目录名")
    reports = []
    for folder in folders:
        try:
            reports.extend(inspect(root, folder, args))
        except (OSError, TypeError, KeyError, ValueError) as error:
            reports.append({"slug": folder.name, "error": str(error)})
    if args.level in ("host", "workers", "full", "recovery"):
        if len(reports) != 1 or "error" in reports[0]:
            raise ValueError("请检查定义并指定唯一实例：" + str([r.get("error") for r in reports]))
        trial(root, folders[0], args, reports[0])
    if args.json:
        print(json.dumps(reports, ensure_ascii=False, indent=2))
    else:
        for row in reports:
            print(row["slug"], row.get("name", ""), row.get("instance", ""), row.get("error", ""))
            if "definition" not in row:
                continue
            print("定义可读，Never", row["never"], "Skill", ", ".join(row["skills"]) or "无")
            if "files" in row:
                print("目录", row["path"], "暂停", row["paused"])
                for key, state in row["files"].items():
                    print(state, key)
                for key, detail in row["settings"].items():
                    print(key, detail["state"], detail["actual"], "→", detail["expected"])
                print("Agent 已安装", row["agents"])
                for item in row.get("catalog", []):
                    print(item["role"], item["model"], item["effort"], "目录可用", item["available"])
                print("界面加载状态", row["loaded"], "实际试用", row["live_test"])
            if "trial" in row:
                print(row["trial"])
    if args.action == "verify":
        return int(not reports or any("error" in row or not row["never"] or
                                      (args.level != "static" and not usable(row)) for row in reports))
    return int(any("error" in row for row in reports))
