#!/usr/bin/env python3
"""machine.py — 查本机三家 Agent 的全局规则、模型档位、密钥守卫和环境，再按写明的几项配置。

用法：
  machine.py status [--from <目录> | --builtin] [--repo <工具包仓库>] [--no-environment] [--json]
  machine.py apply  [--from <目录> | --builtin] [--repo <工具包仓库>] [--rules claude,codex,antigravity|all]
                    [--models] [--secret-guard <名字,逗号隔开>|all] [--remove-rules 同上] [--force] [--dry-run] [--json]

规则来源是一个目录：common.md 三家共用，必有；only-claude.md、only-codex.md、only-antigravity.md 各给一家；
agents.json 是模型档位。
apply 用过 --from 就记在 ~/.ldt/init.json，以后不写也用它。--builtin 改回自带的那份，并去掉记录。
status 只读，也不调用模型。查环境要运行三家的命令，它们第一次运行时会自己建配置目录。
apply 只做写明的几项，改已有的文件前备份到 ~/.ldt/backups/。规则只写在带标记的一段里，段外的内容不动。
守卫由 ldt-secret-guard 的安装器装，支持哪几家由它定，备份在各家的配置旁边。这里只装和更新，去掉要用安装器的 uninstall。
apply 的 results 是这次要做的每一项，left 是结束时仍然没有配置好的。

退出码：0 完成 | 1 有跳过的 | 2 读写失败 | 64 参数或规则来源不对，什么也没改
"""
import difflib
import importlib.util
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

# -I 去掉了脚本所在的目录，要自己加回来。不在 Skill 目录里留 __pycache__。
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from shared import END, HOME, SKILL, START, Failure, Parser, Usage, accounted, clean_env, find_section, find_toolkit, gap, item  # noqa: E402
from shared import plan_section, print_results, read, settle, text_of, tidy, why_not_touch, write  # noqa: E402
import shared  # noqa: E402

BUILTIN = os.path.join(SKILL, "references", "global-rules")
MEMORY = os.path.join(HOME, ".ldt", "init.json")
MODELS = os.path.join(HOME, ".ldt", "agents.json")
BACKUPS = os.path.join(HOME, ".ldt", "backups")
ABOUT = "由 ldt-init 从规则来源生成。别改这一段，改了就不再更新。要改就改来源里的文件，再对 Agent 说「更新本机规则」"
# 写在开始标记里，去掉这一段时靠它恢复成原样。
NO_FILE, NO_NEWLINE = "原文=无文件", "原文=缺末尾换行"
DIFF_LINES = 200
TIMEOUT = 30


def config_dir(variable, default):
    return os.path.abspath(os.path.expanduser(os.environ.get(variable) or os.path.join(HOME, default)))


class Agent:
    def __init__(self, title, command, folder, file, traces=()):
        self.title, self.command, self.folder = title, command, folder
        self.path = os.path.join(folder, file)
        self.target = os.path.realpath(self.path)
        self.installed = any(os.path.isdir(path) for path in (folder, *traces)) or shutil.which(command) is not None


AGENTS = {
    "claude": Agent("Claude Code", "claude", config_dir("CLAUDE_CONFIG_DIR", ".claude"), "CLAUDE.md"),
    "codex": Agent("Codex", "codex", config_dir("CODEX_HOME", ".codex"), "AGENTS.md"),
    # ~/.gemini 可能只属于 Gemini CLI，不能当作装了 Antigravity。
    "antigravity": Agent("Antigravity", "agy", os.path.join(HOME, ".gemini", "config"), "GEMINI.md",
                         [os.path.join(HOME, ".gemini", name) for name in ("antigravity", "antigravity-cli")]),
}
# 不叫 claude.md：不分大小写的文件系统上，Claude Code 会把它当成 CLAUDE.md 自动加载，在存放它的仓里误生效。
OWN = {name: "only-%s.md" % name for name in AGENTS}
SOURCE_FILES = ("common.md", *OWN.values(), "agents.json")
WRONG_NAMES = {"claude.md", "codex.md", "antigravity.md", "agents.md", "gemini.md"}


# ── 借用别的 Skill 的代码 ──

def load_secrets(toolkit):
    """ldt-skill-checkup 认密钥的模块，找不到返回 None。它只用标准库，按文件单独载入。"""
    path = os.path.join(toolkit or "", "tools", "ldt-skill-checkup", "scripts", "checkup", "base", "secrets.py")
    if not toolkit or not os.path.isfile(path):
        return None
    spec = importlib.util.spec_from_file_location("ldt_secrets", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def models_problem(text, toolkit):
    """模型档位写错的地方，没有就返回空串。格式由 ldt-agent-run 自己的 check_shape 判断。"""
    try:
        data = json.loads(text)
    except ValueError as error:
        return "不是合法的 JSON：%s" % error
    folder = os.path.join(toolkit or "", "tools", "ldt-agent-run", "scripts")
    if not toolkit or not os.path.isfile(os.path.join(folder, "choose.py")):
        return "找不到 ldt-agent-run，没法核对格式。用 --repo 指定工具包仓库"
    sys.path.insert(0, folder)
    try:
        import adapters
        import choose
        return choose.check_shape(data, adapters.load_all())
    finally:
        sys.path.remove(folder)


# ── 规则来源 ──

def read_memory():
    text = read(MEMORY)
    try:
        data = json.loads(text) if text else {}
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise Failure("%s 读不懂，改好或删掉它再试" % MEMORY)
    return data


class Source:
    """problems 里有一条，就不能拿它写任何东西。agents.json 的问题和名字不对的文件单独放，不影响写规则。"""

    def __init__(self, args, toolkit):
        remembered = read_memory().get("rules_from")
        if args.source is not None:
            if not args.source.strip():
                raise Usage("--from 后面写规则来源目录。要改回自带的，用 --builtin")
            self.kind, self.path = "given", os.path.abspath(os.path.expanduser(args.source))
            if not os.path.isdir(self.path):
                raise Usage("没有这个目录：%s" % self.path)
        elif remembered and not args.builtin:
            self.kind, self.path = "remembered", str(remembered)
        else:
            self.kind, self.path = "builtin", BUILTIN
        self.files, self.problems, self.misnamed, self.models_problem = {}, [], [], ""
        self.secrets = load_secrets(toolkit)
        if not os.path.isdir(self.path):
            self.problems.append("%s不在了：%s。用 --from 换一个目录，或用 --builtin 改回自带的" % (
                "以前用 --from 记下的目录" if self.kind == "remembered" else "自带的规则目录", self.path))
            return
        for name in SOURCE_FILES:
            self.load(name)
        self.misnamed = ["没有读 %s。只给一家的规则要改名为 %s" % (name, "、".join(OWN.values()))
                         for name in sorted(os.listdir(self.path)) if name.lower() in WRONG_NAMES]
        if not self.files.get("common.md") and not any(one.startswith("common.md") for one in self.problems):
            self.problems.append("common.md 没有，或是空的")
        if "agents.json" in self.files:
            self.models_problem = models_problem(self.files["agents.json"], toolkit)

    def load(self, name):
        path = os.path.join(self.path, name)
        if self.secrets and self.secrets.is_secret_file(path):
            self.problems.append("%s 指向一个放密钥的文件，没有读" % name)
            return
        try:
            text = read(path)
        except Failure as error:
            self.problems.append("%s %s" % (name, error))
            return
        if text is None:
            return
        for line, kind in self.secrets.hide(text)[1] if self.secrets else []:
            self.problems.append("%s 第 %d 行像是%s" % (name, line, kind))
        if name.endswith(".md"):
            text = tidy(text.lstrip("\ufeff"))
            if START.search(text) or END.search(text):
                self.problems.append("%s 里有 ldt-init 的开始或结束标记，要去掉" % name)
        self.files[name] = text

    def body(self, name):
        """这一家的规则全文。来源有问题时返回 None。"""
        if self.problems:
            return None
        return "\n\n".join(filter(None, (self.files["common.md"], self.files.get(OWN[name]))))

    def report(self):
        return {"path": self.path, "kind": self.kind, "files": [name for name in SOURCE_FILES if name in self.files],
                "problems": self.problems + self.misnamed + (["agents.json " + self.models_problem] if self.models_problem else [])}


def diff(before, after, names, secrets):
    """统一格式的差异，最多 DIFF_LINES 行，遮住认得出的密钥。"""
    if secrets:
        before, after = secrets.hide(before)[0], secrets.hide(after)[0]
    lines = list(difflib.unified_diff(before.splitlines(), after.splitlines(), names[0], names[1], lineterm=""))
    if len(lines) > DIFF_LINES:
        lines[DIFF_LINES - 1:] = ["（后面还有 %d 行，没有列出）" % (len(lines) - DIFF_LINES + 1)]
    return "\n".join(lines)


# ── status：规则和模型档位 ──

def sharing(name, source=None):
    """和它是同一个文件的其他家。给了 source 就只列规则不同的。"""
    return [other for other, agent in AGENTS.items() if other != name and agent.target == AGENTS[name].target
            and (source is None or source.body(other) != source.body(name))]


def titles(names):
    return "、".join(AGENTS[name].title for name in names)


def override_note():
    """Codex 有 AGENTS.override.md 时只读它。"""
    path = os.path.join(AGENTS["codex"].folder, "AGENTS.override.md")
    try:
        return "%s 不是空的，Codex 只读它，不读 AGENTS.md" % path if os.path.getsize(path) else ""
    except OSError:
        return ""


def rule_status(name, source):
    agent, body = AGENTS[name], source.body(name)
    result = {"name": name, "title": agent.title, "path": agent.path, "installed": agent.installed, "exists": False,
              "link": agent.target if agent.target != agent.path else None, "section": None, "other_lines": None, "diff": None, "notes": []}
    if name == "codex" and override_note():
        result["notes"].append(override_note())
    if sharing(name):
        result["notes"].append("和 %s 是同一个文件" % titles(sharing(name)))
    try:
        text = read(agent.path)
    except Failure as error:
        result["notes"].append(str(error))
        return result
    section = find_section(text, body)
    result["exists"] = text is not None
    # 不知道该是什么内容时，说不出它是不是旧的。
    result["section"] = "unknown" if body is None and section.state == "outdated" else section.state
    if section.state == "modified" and section.span is None:
        result["notes"].append(why_not_touch(section, True))
        return result
    outside = (text or "") if section.span is None else text[:section.span[0]] + text[section.span[1]:]
    result["other_lines"] = sum(1 for line in outside.lstrip("\ufeff").splitlines() if line.strip())
    if body is not None and section.state == "modified":
        result["diff"] = diff(body, section.text, ("规则来源", "现在的"), source.secrets)
    elif body is not None and section.state == "outdated":
        result["diff"] = diff(section.text, body, ("现在的", "规则来源"), source.secrets)
    return result


def same_json(one, other):
    try:
        return json.loads(one) == json.loads(other)
    except ValueError:
        return one == other


def models_status(source, toolkit):
    wanted, result = source.files.get("agents.json"), {"path": MODELS, "exists": False, "state": None, "problem": "", "diff": None}
    try:
        text = read(MODELS)
    except Failure as error:
        result["problem"] = str(error)
        return result
    result["exists"] = text is not None
    if text is not None:
        result["problem"] = models_problem(text, toolkit)
    if wanted is None:
        result["state"] = "no_source"
    elif text is None:
        result["state"] = "missing"
    elif same_json(text, wanted):
        result["state"] = "same"
    else:
        result.update(state="different", diff=diff(text, wanted, ("现在的", "规则来源"), source.secrets))
    return result


# ── status：环境 ──

def kill_tree(pid):
    """连同子孙进程一起结束。run_agents.py 起的命令在自己的进程组里，只杀进程组会漏。"""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return
    children = {}
    for line in text_of(shared.run(["ps", "-A", "-o", "pid=,ppid="], HOME).stdout).splitlines():
        child, parent = map(int, line.split())
        children.setdefault(parent, []).append(child)
    found = [pid]
    for each in found:
        found += children.get(each, [])
    for each in found:
        try:
            os.kill(each, signal.SIGKILL)
        except OSError:
            pass


def call(command):
    """返回 (状态, 退出码, 输出, 错误输出)。状态是 done、failed 或 timeout。

    输出写进文件，不用管道：命令留下的后台进程会一直占着管道，读不到头。
    在 HOME 里跑，免得读到某个项目的配置。
    """
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        try:
            process = subprocess.Popen(command, cwd=HOME, env=clean_env(), stdin=subprocess.DEVNULL, stdout=out, stderr=err)
        except OSError as error:
            return "failed", None, "", str(error)
        state = "done"
        try:
            process.wait(TIMEOUT)
        except subprocess.TimeoutExpired:
            state = "timeout"
            try:
                kill_tree(process.pid)
            finally:
                process.kill()
                process.wait()
        for stream in (out, err):
            stream.seek(0)
        return state, process.returncode, text_of(out.read()).strip(), text_of(err.read()).strip()


def last_line(text):
    return (text.splitlines() or [""])[-1]


def command_status(name):
    path = shutil.which(name)
    result = {"name": name, "path": path, "version": None, "reason": "" if path else "没有这个命令"}
    if path:
        state, code, output, error = call([path, "--version"])
        if state == "done" and code == 0 and output:
            result["version"] = output.splitlines()[0]
        else:
            result["reason"] = "%d 秒没有回应" % TIMEOUT if state == "timeout" else "查不出版本：%s" % last_line(error or output)
    return result


def check_status(toolkit, script, arguments):
    """跑一个现成的检查脚本。result 是它的 JSON，没有 JSON 的是各行输出。"""
    result = {"status": "failed", "reason": "", "exit_code": None, "result": None}
    path = os.path.join(toolkit or "", *script.split("/"))
    if not toolkit or not os.path.isfile(path):
        result["reason"] = "工具包仓库里没有 %s" % script if toolkit else "找不到工具包仓库，用 --repo 指定"
        return result
    state, code, output, error = call([sys.executable, "-I", "-B", path] + arguments)
    result.update(status=state, exit_code=code)
    if state == "timeout":
        result["reason"] = "%d 秒没有跑完" % TIMEOUT
    elif "--json" in arguments or "json" in arguments:
        try:
            result["result"] = json.loads(output)
        except ValueError:
            result.update(status="failed", reason=last_line(error or output) or "没有输出")
    elif output:
        result["result"] = output.splitlines()
    else:
        result.update(status="failed", reason=last_line(error) or "没有输出")
    return result


GUARD = "hooks/secret-guard/scripts/install.py"
GUARD_STATES = {"not_detected": "本机没有", "not_installed": "没装", "current": "最新", "outdated": "守卫文件是旧版", "modified": "守卫文件被改过",
                "script_missing": "配置里有条目，守卫文件不在", "other_location": "条目指向别的位置", "entry_differs": "条目和现在的写法不同", "error": "配置读不了"}


def guard_status(toolkit):
    """只读配置，不运行三家的命令。"""
    return check_status(toolkit, GUARD, ["status", "--json"])


CHECKS = {
    "agents": ("tools/ldt-agent-run/scripts/run_agents.py", ["--check"]),
    "lint": ("lib/lint/lint.py", ["doctor", "--format", "json"]),
}


def environment_status(toolkit):
    with ThreadPoolExecutor(max_workers=8) as pool:
        commands = [pool.submit(command_status, name) for name in ("git", "claude", "codex", "agy")]
        checks = {name: pool.submit(check_status, toolkit, *check) for name, check in CHECKS.items()}
        return {"python": {"version": "%d.%d.%d" % sys.version_info[:3], "basic": sys.version_info >= (3, 9),
                           "external_checkers": sys.version_info >= (3, 10)},
                "commands": [one.result() for one in commands], "checks": {name: one.result() for name, one in checks.items()}}


def status(args, toolkit):
    source = Source(args, toolkit)
    return {"toolkit": toolkit, "source": source.report(), "rules": [rule_status(name, source) for name in AGENTS],
            "models": models_status(source, toolkit), "secret_guard": guard_status(toolkit),
            "environment": None if args.no_environment else environment_status(toolkit)}


def indent(text):
    return "\n".join("    " + line for line in text.splitlines())


def print_status(result):
    source, models, environment = result["source"], result["models"], result["environment"]
    print("规则来源：%s（%s）" % (source["path"], {"given": "--from 指定", "remembered": "以前记下的", "builtin": "自带的"}[source["kind"]]))
    print("  文件：%s" % ("，".join(source["files"]) or "没有"))
    for problem in source["problems"]:
        print("  问题：" + problem)
    print("全局规则：")
    shown = {"none": "没有规则段", "current": "最新", "outdated": "旧版", "modified": "被改过", "unknown": "有，来源有问题，不知道是不是最新", None: "读不了"}
    for one in result["rules"]:
        print("  %s：%s，%s%s  %s" % (one["title"], "装了" if one["installed"] else "没装", shown[one["section"]] if one["exists"] or one["section"] is None
                                     else "没有文件", "，段外有 %d 行" % one["other_lines"] if one["other_lines"] else "", one["path"]))
        for note in (["实际文件是 " + one["link"]] if one["link"] else []) + one["notes"]:
            print("    " + note)
        if one["diff"]:
            print(indent(one["diff"]))
    print("模型档位：%s  %s" % ({"no_source": "本机%s，来源没有" % ("有" if models["exists"] else "没有"), "missing": "本机没有，来源有", "same": "和来源一样",
                             "different": "和来源不同", None: "读不了"}[models["state"]], models["path"]))
    if models["problem"]:
        print("    " + models["problem"])
    if models["diff"]:
        print(indent(models["diff"]))
    guard = result["secret_guard"]
    print("密钥守卫：%s" % guard["reason"])
    for one in (guard["result"] or {}).get("agents", []):
        print("  %s：%s  %s" % (one["title"], GUARD_STATES.get(one["state"], one["state"]), one["config"]))
        for note in [one["error"]] if "error" in one else one["notes"]:
            print("    " + note)
    if not environment:
        return
    python = environment["python"]
    print("环境：\n  python %s%s" % (python["version"], "" if python["external_checkers"] else "，外部检查器要 3.10" if python["basic"] else "，太旧，至少要 3.9"))
    for one in environment["commands"]:
        print("  %s：%s" % (one["name"], one["version"] or one["reason"]))
    for name, one in environment["checks"].items():
        print("  %s：%s" % ({"agents": "登录和模型", "lint": "外部检查器"}[name], one["reason"] or "查过了"))
        if name == "agents":
            lines = one["result"] or []
        else:
            lines = ["%s %s" % (tool, each["status"]) for tool, each in (one["result"] or {}).get("tools", {}).items()]
        for line in lines:
            print("    " + line)


# ── apply ──

def names_in(text, option):
    names = [name.strip() for name in (text or "").split(",")]
    if text is None:
        return []
    for name in names:
        if name not in AGENTS and name != "all":
            raise Usage("%s 后面写 %s 或 all，用逗号隔开" % (option, "、".join(AGENTS)))
    return [name for name in AGENTS if name in names or "all" in names]


def backup(text, label):
    """把原内容存到 ~/.ldt/backups/<时间>-<短名>，返回路径。同名的已经有了就加序号。"""
    try:
        os.makedirs(BACKUPS, mode=0o700, exist_ok=True)
        os.chmod(BACKUPS, 0o700)
        base = os.path.join(BACKUPS, "%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), label))
        path, number = base, 1
        while True:
            try:
                handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                break
            except FileExistsError:
                number += 1
                path = "%s-%d" % (base, number)
        with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
            stream.write(text)
        return path
    except OSError as error:
        raise Failure("备份不了，没有改原文件：%s" % error)


def change(path, before, after, label, dry_run):
    """备份后写入，返回备份路径。before 是 None 表示原来没有文件，after 是 None 表示删掉文件。"""
    if dry_run:
        return None
    saved = None if before is None else backup(before, label)
    if after is not None:
        write(path, after)
        return saved
    try:
        os.remove(path)
    except OSError as error:
        raise Failure("删不掉 %s：%s" % (path, error))
    return saved


def about_for(text):
    """返回一个函数，由原来的开始标记得出新标记里的说明。更新时沿用原来的「原文=」。"""
    def about(marker):
        if marker is not None:
            found = re.search("%s|%s" % (NO_FILE, NO_NEWLINE), marker)
            origin = found.group() if found else ""
        else:
            origin = NO_FILE if text is None else NO_NEWLINE if text and not text.endswith("\n") else ""
        return (origin + " " if origin else "") + ABOUT
    return about


def without_section(text, section):
    """去掉规则段和写入时补的换行。返回 None 表示文件原来没有，现在也空了。"""
    before, after = text[:section.span[0]], re.sub(r"\A\r?\n", "", text[section.span[1]:])
    newline = "\r\n" if before.endswith("\r\n") else "\n"
    # 段前的空行是写入时加的。用户已经删掉它时，剩下的那个换行属于上一行，要留着。
    if before.endswith(newline) and before[:-len(newline)].endswith("\n"):
        before = before[:-len(newline)]
        if NO_NEWLINE in section.marker and not after:
            before = before[:-len(newline)]
    rest = before + after
    return None if NO_FILE in section.marker and not rest else rest


def plan_write(name, source, text, force):
    agent = AGENTS[name]
    if not os.path.isdir(os.path.dirname(agent.target)):
        reason = "先运行一次 %s。还没有这个目录时，自己建好再来" % agent.title if agent.installed else "没装 %s" % agent.title
        return "skipped", "没有目录 %s。%s" % (os.path.dirname(agent.target), reason), None
    others = sharing(name, source)
    if others:
        return "skipped", "和 %s 是同一个文件，两家的规则不一样。先拆成两个文件" % titles(others), None
    return plan_section(text, source.body(name), about_for(text), force)


def plan_remove(text, force):
    # 改没改过只看标记里的摘要，所以来源不在了也能去掉。
    section = find_section(text, None)
    if section.state == "none":
        return "unchanged", "没有规则段", None
    reason = why_not_touch(section, force)
    return ("skipped", reason, None) if reason else ("done", "", without_section(text, section))


def apply_rules(action, name, source, args):
    agent = AGENTS[name]
    saved = None
    try:
        text = read(agent.path)
        state, reason, after = plan_write(name, source, text, args.force) if action == "rules" else plan_remove(text, args.force)
        paths = []
        if state == "done":
            saved = change(agent.target, text, after, "%s-%s" % (name, os.path.basename(agent.path)), args.dry_run)
            paths = [agent.target]
            reasons = ["%s 是软链接，实际文件是 %s" % (agent.path, agent.target)] if agent.target != agent.path else []
            if after is None:
                reasons.append("文件是写规则时建的，现在空了，删掉")
            reason = "；".join(reasons)
        result = item(action, name, state, reason, paths)
    except Failure as error:
        result = item(action, name, "failed", str(error))
    return dict(result, backup=saved)


def apply_models(source, args):
    saved, target = None, os.path.realpath(MODELS)
    wanted = source.files.get("agents.json")
    try:
        text = read(MODELS)
        if wanted is None:
            result = item("models", "agents.json", "skipped", "规则来源里没有 agents.json")
        elif source.models_problem:
            raise Failure("来源里的 agents.json 有问题，没有写：%s" % source.models_problem)
        elif text is not None and same_json(text, wanted):
            result = item("models", "agents.json", "unchanged")
        elif text is not None and not args.force:
            result = item("models", "agents.json", "skipped", "本机的和来源不同。要换成来源的就加 --force")
        else:
            if not args.dry_run:
                make_folder(os.path.dirname(target))
            saved = change(target, text, wanted, "agents.json", args.dry_run)
            result = item("models", "agents.json", "done", "%s 是软链接" % MODELS if target != MODELS else "", [target])
    except Failure as error:
        result = item("models", "agents.json", "failed", str(error))
    return dict(result, backup=saved)


def make_folder(path):
    try:
        os.makedirs(path, exist_ok=True)
    except OSError as error:
        raise Failure("建不了 %s：%s" % (path, error))


def remember(source, dry_run):
    """记下或去掉来源目录。返回结果，不用改时返回 None。"""
    data, target = read_memory(), os.path.realpath(MEMORY)
    wanted = source.path if source.kind == "given" else None
    if source.kind == "remembered" or data.get("rules_from") == wanted:
        return None
    data.pop("rules_from", None)
    if wanted:
        data["rules_from"] = wanted
    if not dry_run:
        make_folder(os.path.dirname(target))
        write(target, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return dict(item("source", "init.json", "done", "以后用 %s" % wanted if wanted else "改回自带的规则", [target]), backup=None)


def guard_names(text, toolkit):
    """要装守卫的几家。在改任何东西之前调用，名字不对或找不到安装器就报参数错误。"""
    if text is None:
        return []
    if os.name == "nt":
        raise Usage("密钥守卫不支持 Windows")
    report = guard_status(toolkit)
    if report["reason"]:
        raise Usage("装不了密钥守卫：%s" % report["reason"])
    states = {one["agent"]: one["state"] for one in report["result"]["agents"]}
    names = [name.strip() for name in text.split(",")]
    if any(name not in states and name != "all" for name in names):
        raise Usage("--secret-guard 后面写 %s 或 all，用逗号隔开" % "、".join(states))
    chosen = [name for name in states if name in names or "all" in names and states[name] != "not_detected"]
    if not chosen:
        raise Usage("本机没有检测到守卫支持的 Agent")
    return chosen


def apply_guard(toolkit, names, args):
    """返回 (各条结果, 提醒)。"""
    # 写了 all 就由安装器自己检测：只剩下配置、程序已经没了的，它会略过，按名字装则会报错。
    everything = "all" in [name.strip() for name in args.secret_guard.split(",")]
    target = ["--all"] if everything else [word for name in names for word in ("--agent", name)]
    done = check_status(toolkit, GUARD, ["install", *target, *(["--dry-run"] if args.dry_run else []), "--json"])
    if done["reason"]:
        return [dict(item("secret-guard", name, "failed", "安装器没有跑完：%s" % done["reason"]), backup=None) for name in names], []
    guard, agents = done["result"]["guard"], done["result"]["agents"]
    results = [dict(guard_item("守卫文件", guard, guard["dir"]), backup=None)]
    results += [dict(guard_item(one["agent"], one, one["config"]), backup=one["backup"]) for one in agents]
    return results, ["%s：%s" % (one["title"], note) for one in agents for note in one["notes"]]


def guard_item(name, one, path):
    if one["error"]:
        return item("secret-guard", name, "failed", one["error"])
    return item("secret-guard", name, "done", "；".join(one["changes"]), [path]) if one["changes"] else item("secret-guard", name, "unchanged")


# ── 结束时还没有配置好的 ──

def rules_left(source, results):
    if source.problems:
        return [gap("规则来源", "；".join(source.problems), "没法查各家的规则。修好它，或用 --from、--builtin 换一个")]
    left, skip = [], accounted(results)
    for name, agent in AGENTS.items():
        # 刚按用户说的去掉的，不算没配好。
        if not agent.installed or ("rules", name) in skip or any((one["action"], one["name"]) == ("remove-rules", name) for one in results):
            continue
        one = rule_status(name, source)
        if one["section"] == "current":
            continue
        if one["other_lines"] is None:
            # 文件读不了，或标记配不上，原因在最后一条说明里。
            found = one["notes"][-1], "修好 %s 再写" % one["path"]
        else:
            found = {"none": ("没有写", "要写就加 --rules %s" % name), "outdated": ("是旧版", "要更新就加 --rules %s" % name),
                     "modified": ("被改过，和来源不一样", "先看 status 里的差别。要放弃那些改动就加 --rules %s --force" % name)}[one["section"]]
        left.append(gap("%s 的全局规则" % agent.title, *found))
    return left


def models_left(source, toolkit, results):
    if source.problems or "agents.json" not in source.files or ("models", "agents.json") in accounted(results):
        return []
    one = models_status(source, toolkit)
    if one["state"] == "same":
        return []
    reason = {"missing": "来源里有，本机没有", "different": "本机的和来源不同", None: one["problem"]}[one["state"]]
    how = {"missing": "要写就加 --models", "different": "要换成来源的就加 --models --force", None: "修好 %s 再写" % MODELS}[one["state"]]
    return [gap("模型档位", reason, "先改好来源里的 agents.json：%s" % source.models_problem if source.models_problem else how)]


def guard_left(toolkit, results):
    if os.name == "nt":
        return []
    report = guard_status(toolkit)
    if report["reason"]:
        return [gap("密钥守卫", "查不了：%s" % report["reason"], "用 --repo 指定完整的工具包仓库")]
    left, skip = [], accounted(results)
    chosen = {one["name"] for one in results if one["action"] == "secret-guard"}
    # 守卫文件是几家共用的，预演里要更新它，就当成这几种状态都会变好。
    fine = {"current", "not_detected"} | ({"outdated", "modified"} if ("secret-guard", "守卫文件") in skip else set())
    for one in report["result"]["agents"]:
        name, state = one["agent"], one["state"]
        if state in fine or ("secret-guard", name) in skip:
            continue
        reason = GUARD_STATES.get(state, state)
        if state == "error":
            reason, how = "%s：%s" % (reason, one["error"]), "修好 %s 再装" % one["config"]
        elif name in chosen:
            how = "装过了还是这样，照提醒手工改 %s" % one["config"]
        else:
            how = "要%s就加 --secret-guard %s" % ("装" if state == "not_installed" else "更新", name)
        left.append(gap("%s 的密钥守卫" % one["title"], reason, how))
    return left


def find_left(args, toolkit, source, results):
    """写完以后重新查。这时不能再让整个命令失败，来源读不了也列成一条。"""
    try:
        source = source or Source(args, toolkit)
        left = rules_left(source, results) + models_left(source, toolkit, results)
    except (Failure, OSError) as error:
        left = [gap("规则来源", str(error), "修好以后用 status 再看")]
    return left + guard_left(toolkit, results) + [gap("环境", "这次没有查命令版本、登录和外部检查器", "用 status 看")]


def apply(args, toolkit):
    rules, remove = names_in(args.rules, "--rules"), names_in(args.remove_rules, "--remove-rules")
    if not (rules or remove or args.models or args.secret_guard is not None):
        raise Usage("写明要做哪几项：--rules、--models、--secret-guard、--remove-rules")
    if set(rules) & set(remove):
        raise Usage("同一家不能又写又去掉：%s" % " ".join(sorted(set(rules) & set(remove))))
    guards = guard_names(args.secret_guard, toolkit)
    source, results, notes = None, [], []
    # 只去掉规则段、只装守卫时用不着来源。来源目录丢了，也要做得了。
    if rules or args.models or args.source is not None or args.builtin:
        source = Source(args, toolkit)
        if source.problems:
            raise Usage("规则来源用不了，什么也没改：%s\n  %s" % (source.path, "\n  ".join(source.problems)))
        notes += source.misnamed
        if not source.secrets:
            notes.append("找不到 ldt-skill-checkup，规则来源里有没有密钥没查")
        # 先记下来。写完规则却没记成，下次会拿自带的当来源。
        results += filter(None, [remember(source, args.dry_run)])
    results += [apply_rules("remove-rules", name, None, args) for name in remove]
    results += [apply_rules("rules", name, source, args) for name in rules]
    if args.models:
        results.append(apply_models(source, args))
    if guards:
        guard_results, guard_notes = apply_guard(toolkit, guards, args)
        results += guard_results
        notes += guard_notes
    if "codex" in rules and override_note():
        notes.append(override_note())
    code = settle(results, args.dry_run)
    return {"source": source.path if source else None, "dry_run": args.dry_run, "results": results,
            "left": find_left(args, toolkit, source, results), "notes": notes}, code


def print_apply(result):
    print_results("规则来源：" + result["source"] if result["source"] else "没有用到规则来源", result)


# ── 入口 ──

def parse(arguments):
    parser = Parser(description="查本机三家 Agent 的全局规则、模型档位、密钥守卫和环境，再按写明的几项配置。",
                    epilog="退出码：0 完成；1 有跳过的；2 读写失败；64 参数或规则来源不对，什么也没改。")
    commands = parser.add_subparsers(dest="command", required=True, metavar="status|apply")
    status_command = commands.add_parser("status", help="只看现状，不改任何东西")
    apply_command = commands.add_parser("apply", help="只做写明的几项")
    for command in (status_command, apply_command):
        source = command.add_mutually_exclusive_group()
        source.add_argument("--from", dest="source", metavar="目录", help="规则来源。apply 会记住它，以后不写也用它")
        source.add_argument("--builtin", action="store_true", help="用自带的规则。apply 会去掉记住的目录")
        command.add_argument("--repo", metavar="目录", help="工具包仓库在哪，缺省自己找")
        command.add_argument("--json", action="store_true", help="输出 JSON")
    status_command.add_argument("--no-environment", action="store_true", help="不查命令、登录和检查器")
    names = "%s，用逗号隔开，或 all" % "、".join(AGENTS)
    apply_command.add_argument("--rules", metavar="a,b", help="写入或更新这几家的全局规则：" + names)
    apply_command.add_argument("--remove-rules", metavar="c,d", help="去掉这几家的规则段：" + names)
    apply_command.add_argument("--models", action="store_true", help="把来源里的 agents.json 写到 ~/.ldt/")
    apply_command.add_argument("--secret-guard", metavar="e,f", help="给这几家装上或更新密钥守卫，用逗号隔开。all 是本机检测到的全部")
    apply_command.add_argument("--force", action="store_true", help="覆盖或去掉被改过的规则段，替换不同的 agents.json")
    apply_command.add_argument("--dry-run", action="store_true", help="只列出会改什么")
    return parser.parse_args(arguments)


def work(args):
    toolkit = find_toolkit(args.repo)
    if args.command == "status":
        return status(args, toolkit), 0, print_status
    return (*apply(args, toolkit), print_apply)


if __name__ == "__main__":
    sys.exit(shared.main(parse, work))
