#!/usr/bin/env python3
"""init.py — 查一个项目配了哪些 ldt- Skill 和约定，再按写明的几项配置它。

用法：
  init.py status [--project <目录>] [--repo <工具包仓库>] [--json]
  init.py apply  [--project <目录>] [--repo <工具包仓库>] [--skills a,b] [--remove c,d]
                 [--gitignore] [--rules] [--claude-import] [--force] [--dry-run] [--json]

status 只读。apply 只做写明的几项，不提交。装 Skill 由工具包的 setup.sh 做。
项目是给定目录往上第一个有 .git 的目录，没有就用给定目录本身。
工具包仓库先从本脚本往上找，再找 ~/.skills 下的 clone。

退出码：0 完成 | 1 有跳过的 | 2 读写失败 | 64 参数不对，什么也没改
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.realpath(__file__)
RULES = os.path.join(os.path.dirname(os.path.dirname(HERE)), "references", "project-rules.md")
HOME = os.path.realpath(os.path.expanduser("~"))
# 改名前的 clone 目录还在用，见 ldt-upgrade。
USUAL = [os.path.join(HOME, ".skills", name) for name in ("laodao-agent-toolkit", "laodao-agent-tools")]
# 下面两样和 setup.sh 里的一致。
MARK = ".laodao-agent-tools"
PLACES = (".claude/skills", ".agents/skills")
IGNORES = (".runs", ".worktree")
KINDS = {".py": "py", ".sh": "sh", ".md": "md", ".json": "json", ".yaml": "yaml", ".yml": "yaml"}
# 没有 Git 时，遍历目录要跳过的。点开头的也跳过。
HEAVY = {"node_modules", "vendor", "venv", "__pycache__", "build", "dist", "target"}
WALK_LIMIT = 20000
ENV_NAME = re.compile(r"\.env|\.env\..+|\..+\.env", re.I)
IMPORT = re.compile(r"(?:^|(?<=\s))@(?:\./)?AGENTS\.md(?![\w/-])", re.M)
NOT_IMPORT = re.compile(r"<!--.*?-->|^ {0,3}(`{3,}|~{3,}).*?(?:^ {0,3}\1|\Z)|`[^`\n]+`", re.M | re.S)
START = re.compile(r"^<!-- ldt-init 开始[^\n]*-->[ \t]*(?=\r?$)", re.M)
END = re.compile(r"^<!-- ldt-init 结束 -->[ \t]*(?=\r?$)", re.M)


class Usage(Exception):
    """参数不对。这时还没有改任何东西。"""


class Failure(Exception):
    """读写失败，或调用的程序出错。"""


# ── 读文件和调用程序 ──

def run(command, cwd, data=None):
    # GIT_DIR 这类变量会让 git 读写别的仓库。
    env = {key: value for key, value in os.environ.items() if key not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
    source = {"stdin": subprocess.DEVNULL} if data is None else {"input": data}
    try:
        return subprocess.run(command, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **source)
    except OSError as error:
        raise Failure("运行不了 %s：%s" % (command[0], error))


def text_of(data):
    return data.decode("utf-8", "replace")


def read(path):
    """文件内容，没有就返回 None。保留换行符。"""
    try:
        with open(path, encoding="utf-8", newline="") as handle:
            return handle.read()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as error:
        raise Failure("读不了 %s：%s" % (path, error))


def write(path, text):
    """先写到旁边再替换，中途出错时原文件还在。保留权限。"""
    temporary = None
    try:
        handle, temporary = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".ldt-init.")
        with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
            stream.write(text)
        if os.path.exists(path):
            shutil.copymode(path, temporary)
        else:
            # mkstemp 建的文件只有自己能读，改成平常新建文件的权限。
            umask = os.umask(0)
            os.umask(umask)
            os.chmod(temporary, 0o666 & ~umask)
        os.replace(temporary, path)
    except OSError as error:
        if temporary and os.path.exists(temporary):
            os.remove(temporary)
        raise Failure("写不了 %s：%s" % (path, error))


def find_bash():
    # Windows 自带的 bash.exe 是 WSL 的入口，认不得 Windows 路径，要用 Git 带的那个。
    if os.name == "nt":
        for root in filter(None, map(os.environ.get, ("ProgramFiles", "ProgramFiles(x86)", "LocalAppData"))):
            for path in (os.path.join(root, "Git", "bin", "bash.exe"), os.path.join(root, "Programs", "Git", "bin", "bash.exe")):
                if os.path.isfile(path):
                    return path
        raise Failure("找不到 Git Bash。先装 Git for Windows")
    found = shutil.which("bash")
    if not found:
        raise Failure("找不到 bash")
    return found


def is_within(path, folder):
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def parents(path):
    while True:
        yield path
        above = os.path.dirname(path)
        if above == path:
            return
        path = above


# ── 工具包 ──

def is_toolkit(path):
    return os.path.isfile(os.path.join(path, "setup.sh")) and os.path.isdir(os.path.join(path, "tools", "ldt-init"))


class Toolkit:
    def __init__(self, given):
        if given:
            path = os.path.realpath(os.path.expanduser(given))
            if not is_toolkit(path):
                raise Usage("%s 不是 laodao-agent-toolkit 的仓库" % path)
            self.path = path
        else:
            # Windows 上本脚本是复制出来的，往上找不到仓库。
            self.path = next((os.path.realpath(path) for path in list(parents(os.path.dirname(HERE))) + USUAL if is_toolkit(path)), None)
        self.version, self.skills = None, {}
        if self.path:
            try:
                with open(os.path.join(self.path, ".claude-plugin", "plugin.json"), encoding="utf-8") as handle:
                    self.version = str(json.load(handle)["version"])
            except (OSError, ValueError, KeyError) as error:
                raise Failure("读不到工具包的版本：%s" % error)
            self.load_skills()

    def setup(self, *arguments):
        return run([find_bash(), os.path.join(self.path, "setup.sh").replace(os.sep, "/")] + list(arguments), self.path)

    def load_skills(self):
        done = self.setup("--list")
        if done.returncode:
            raise Failure("setup.sh --list 失败：\n" + text_of(done.stderr).strip())
        for line in text_of(done.stdout).splitlines():
            name, folder, uses = line.split("\t")
            head = (read(os.path.join(self.path, folder, "SKILL.md")) or "").split("\n---", 1)[0]
            found = re.search(r"^description:[ \t]*(.*?)\s*$", head, re.M)
            self.skills[name] = {"category": folder.split("/")[0], "uses": uses.split(),
                                 "description": found.group(1).strip("\"'") if found else ""}

    def with_uses(self, names):
        """连同它们用到的，不重复。"""
        wanted = list(names)
        for name in wanted:
            wanted += [used for used in self.skills.get(name, {"uses": []})["uses"] if used not in wanted]
        return wanted


def numbers(version):
    """按数字逐段比较用的。不看 - 后面的，末尾的 0 不算。和 setup.sh 的 is_newer 一致。"""
    parts = [int(part) if re.fullmatch(r"[0-9]+", part) else 0 for part in (version or "").split("-")[0].split(".")]
    while parts and not parts[-1]:
        parts.pop()
    return parts


# ── 项目 ──

def find_project(given, toolkit):
    start = os.path.realpath(os.path.expanduser(given or os.getcwd()))
    if not os.path.isdir(start):
        raise Usage("没有这个目录：%s" % start)
    # HOME 自己可能是 Git 仓库，用来管配置文件。里面的项目不归它。
    root = next((path for path in parents(start) if path != HOME and os.path.lexists(os.path.join(path, ".git"))), start)
    if root == HOME:
        raise Usage("这是 HOME，不是项目。用 --project 指定项目目录")
    if is_toolkit(root) or (toolkit.path and is_within(root, toolkit.path)):
        raise Usage("这是工具包仓库自己，不是要配置的项目：%s" % root)
    return root


def digest_of(folder):
    """目录内容的摘要，算不出就返回 None。算法和 setup.sh 的 digest_of 一样，要一起改。"""
    files = []
    for base, folders, names in os.walk(folder):
        folders[:] = [name for name in folders if name != "__pycache__"]
        links = [name for name in folders if os.path.islink(os.path.join(base, name))]
        files += [os.path.relpath(os.path.join(base, name), folder).replace(os.sep, "/") for name in names + links
                  if name not in (MARK, ".DS_Store", "__pycache__")]
    names = sorted(os.fsencode(name) for name in files)
    listing = b"".join(b"./" + name + b"\n" for name in names)
    paths = b"".join(os.fsencode(os.path.abspath(folder)) + b"/" + name + b"\n" for name in names)
    top = os.path.abspath(os.sep)
    hashes = run(["git", "-c", "core.autocrlf=input", "-c", "core.safecrlf=false", "hash-object", "--stdin-paths"], top, paths)
    if hashes.returncode:
        return None
    return text_of(run(["git", "hash-object", "--stdin"], top, listing + hashes.stdout).stdout).strip()


class Project:
    def __init__(self, root):
        self.root = root
        self.git = os.path.lexists(os.path.join(root, ".git"))

    def path(self, *parts):
        return os.path.join(self.root, *parts)

    def git_out(self, *arguments, data=None):
        done = run(["git", "-C", self.root] + list(arguments), self.root, data)
        # check-ignore 没有匹配时返回 1。
        if done.returncode and not (arguments[0] == "check-ignore" and done.returncode == 1):
            raise Failure("git %s 失败：%s" % (arguments[0], text_of(done.stderr).strip()))
        return [text_of(item) for item in done.stdout.split(b"\0") if item]

    def uncommitted(self, paths):
        """paths 里有没提交改动的。不是 Git 项目时返回空。"""
        if not self.git or not paths:
            return []
        entries = iter(self.git_out("status", "--porcelain", "-z", "--untracked-files=all", "--", *(":(literal)" + path for path in paths)))
        changed = []
        for entry in entries:
            changed.append(entry[3:])
            if "R" in entry[:2] or "C" in entry[:2]:
                # 改名的下一段是原来的路径。
                changed.append(next(entries, ""))
        return [path for path in paths if any(one == path or one.startswith(path + "/") for one in changed)]

    def walk(self):
        """有限地遍历，返回相对路径。"""
        found = []
        for base, folders, names in os.walk(self.root):
            folders[:] = sorted(name for name in folders if not name.startswith(".") and name not in HEAVY)
            found += [os.path.relpath(os.path.join(base, name), self.root).replace(os.sep, "/") for name in names]
            if len(found) > WALK_LIMIT:
                break
        return found

    def leaves(self, place):
        """这个位置经软链接指到了项目外。"""
        return not is_within(os.path.realpath(self.path(place)), self.root)

    def copies(self, name):
        """两处各是什么：{位置: 标记里的版本和改没改过}。不是本工具装的，值是 None。没有的不列。"""
        found = {}
        for place in PLACES:
            folder = self.path(place, name)
            if not os.path.lexists(folder):
                continue
            mark = None if os.path.islink(folder) or self.leaves(place) else read(os.path.join(folder, MARK))
            if mark is None:
                found[place] = None
                continue
            values = dict(line.split("=", 1) for line in mark.splitlines() if "=" in line)
            # 空的标记是 v0.6.1 写的，当成没改过。
            found[place] = {"version": values.get("version") or None, "mark": mark,
                            "modified": bool(mark) and digest_of(folder) != values.get("digest", "")}
        return found

    def installed_names(self):
        names = set()
        for place in PLACES:
            folder = self.path(place)
            if os.path.isdir(folder) and not self.leaves(place):
                names |= {name for name in os.listdir(folder)
                          if not os.path.islink(os.path.join(folder, name)) and os.path.isfile(os.path.join(folder, name, MARK))}
        return names


def skill_status(name, project, toolkit):
    known = toolkit.skills.get(name, {"category": None, "description": "", "uses": []})
    copies = project.copies(name)
    ours = [one for one in copies.values() if one]
    versions = sorted((one["version"] for one in ours), key=numbers)
    return {
        "name": name, "category": known["category"], "description": known["description"], "uses": known["uses"],
        "installed": bool(ours), "places": [place for place, one in copies.items() if one],
        # 两处不一样时取旧的那个。
        "version": versions[0] if ours else None,
        "modified": any(one["modified"] for one in ours),
        "outdated": bool(ours) and numbers(versions[0]) < numbers(toolkit.version),
        "newer": bool(ours) and bool(toolkit.version) and numbers(versions[-1]) > numbers(toolkit.version),
        "foreign": [place for place, one in copies.items() if not one],
        "global": any(os.path.isfile(os.path.join(HOME, place, name, "SKILL.md")) for place in PLACES),
    }


# ── .gitignore、AGENTS.md、CLAUDE.md。plan_ 开头的只算出新内容，不写 ──

def newline_of(text):
    return "\r\n" if "\r\n" in text else "\n"


def append(text, addition):
    """接在末尾。原来末尾没有换行时先补上。沿用原来的换行符。"""
    newline = newline_of(text)
    if text and not text.endswith("\n"):
        text += newline
    return text + addition.replace("\n", newline)


def missing_ignores(text):
    lines = {line.strip() for line in (text or "").splitlines()}
    return [name for name in IGNORES if not lines & {prefix + name + suffix for prefix in ("", "/") for suffix in ("", "/")}]


def plan_gitignore(project, force):
    text = read(project.path(".gitignore"))
    missing = missing_ignores(text)
    return ("unchanged", "", None) if not missing else ("done", "", append(text or "", "".join("/%s/\n" % name for name in missing)))


def rules_body():
    text = read(RULES)
    if text is None:
        raise Failure("没有 %s" % RULES)
    return text.replace("\r\n", "\n").strip()


def short_digest(body):
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


def rules_block(body):
    return "<!-- ldt-init 开始 摘要=%s 由 ldt-init 更新。这一段被改过以后，不再自动更新 -->\n%s\n<!-- ldt-init 结束 -->\n" % (short_digest(body), body)


def find_rules(text, body):
    """AGENTS.md 里规则段的状态和位置。开始和结束标记配不上时，状态是 modified，没有位置。"""
    text = text or ""
    starts, ends = list(START.finditer(text)), list(END.finditer(text))
    if not starts and not ends:
        return "none", None
    if len(starts) != 1 or len(ends) != 1 or ends[0].start() < starts[0].end():
        return "modified", None
    span = (starts[0].start(), ends[0].end())
    now = text[starts[0].end():ends[0].start()].replace("\r\n", "\n").strip()
    if now == body:
        return "current", span
    recorded = re.search(r"摘要=([0-9a-f]+)", starts[0].group())
    return ("outdated" if recorded and recorded.group(1) == short_digest(now) else "modified"), span


def plan_rules(project, force):
    text, body = read(project.path("AGENTS.md")), rules_body()
    state, span = find_rules(text, body)
    if state == "none":
        return "done", "", append(append(text, "\n") if text else "", rules_block(body))
    if state == "current":
        return "unchanged", "", None
    if state == "modified" and span is None:
        return "skipped", "规则段的开始和结束标记配不上，请先手工修好", None
    if state == "modified" and not force:
        return "skipped", "规则段被改过。要放弃那些改动就加 --force", None
    return "done", "", text[:span[0]] + rules_block(body).rstrip("\n").replace("\n", newline_of(text)) + text[span[1]:]


def imports_agents(project):
    agents, claude = project.path("AGENTS.md"), project.path("CLAUDE.md")
    if os.path.lexists(claude) and os.path.realpath(claude) == os.path.realpath(agents):
        return True
    return IMPORT.search(NOT_IMPORT.sub("", (read(claude) or "").lstrip("\ufeff"))) is not None


def plan_claude_import(project, force):
    if imports_agents(project):
        return "unchanged", "", None
    text = read(project.path("CLAUDE.md"))
    if not text:
        return "done", "", "@AGENTS.md\n"
    bom = "\ufeff" if text.startswith("\ufeff") else ""
    return "done", "", bom + "@AGENTS.md\n\n".replace("\n", newline_of(text)) + text[len(bom):]


# ── status ──

def status(project, toolkit):
    walked = project.walk()
    listed = walked
    if project.git:
        listed = [path for path in project.git_out("ls-files", "-z", "--cached", "--others", "--exclude-standard")
                  if not path.startswith(tuple(place + "/" for place in PLACES))]
    files = dict.fromkeys(KINDS.values(), 0)
    for path in listed:
        kind = KINDS.get(os.path.splitext(path)[1].lower())
        if kind:
            files[kind] += 1
    ignored = []
    if project.git:
        # 拿一个不存在的名字试：常见的是整个目录被排除，或只排除了 lib/。
        # 路径中间有软链接时 git check-ignore 会报错，那样的目录不查。
        places = [place for place in PLACES if not any(os.path.islink(project.path(path)) for path in (os.path.dirname(place), place))]
        probes = [(place + tail, place + "/ldt-any/" + file) for place in places
                  for tail, file in (("", "SKILL.md"), ("/*/lib", "lib/usage/usage.py"))]
        hit = set(project.git_out("check-ignore", "-z", "--stdin", data="\0".join(path for _, path in probes).encode()))
        ignored = [shown for shown, path in probes if path in hit]
    gitignore, agents = read(project.path(".gitignore")), read(project.path("AGENTS.md"))
    missing = missing_ignores(gitignore)
    names = list(toolkit.skills) + sorted(project.installed_names() - set(toolkit.skills))
    return {
        "toolkit": {"path": toolkit.path, "version": toolkit.version, "setup_sh": toolkit.path is not None},
        "project": {
            "path": project.root, "git": project.git,
            "dirty": bool(project.git_out("status", "--porcelain", "-z")) if project.git else None,
            "files": files,
            "ldt": {name: os.path.isfile(project.path(".ldt", name + ".md")) for name in ("spec", "design", "roadmap")},
            "env_files": sorted(path for path in walked if ENV_NAME.fullmatch(os.path.basename(path)) and not path.lower().endswith(".example")),
        },
        "skills": [skill_status(name, project, toolkit) for name in names],
        "gitignore": {"exists": gitignore is not None, "runs": ".runs" not in missing, "worktree": ".worktree" not in missing,
                      "ignored_copies": ignored},
        "rules": {"agents_md": agents is not None, "claude_md": os.path.lexists(project.path("CLAUDE.md")),
                  "claude_imports_agents": imports_agents(project), "section": find_rules(agents, rules_body())[0],
                  # 全局安装在项目外，有的 Agent 读那里的文件要另外授权，所以把全文带出来。
                  "text": rules_body()},
        "issues": {"exists": os.path.isdir(project.path(".ldt", "issues")),
                   "bound": os.path.isfile(project.path(".ldt", "issues", ".local", "project"))},
    }


def print_status(result):
    toolkit, project, rules = result["toolkit"], result["project"], result["rules"]
    yes = lambda value: "有" if value else "没有"
    print("工具包：%s" % ("%s %s" % (toolkit["version"], toolkit["path"]) if toolkit["path"] else "找不到仓库，装不了 Skill"))
    print("项目：%s%s" % (project["path"], "" if project["git"] else "（不是 Git 仓库）"))
    if project["dirty"]:
        print("  有没提交的改动")
    print("  文件：%s" % "，".join("%s %d" % item for item in project["files"].items()))
    print("  .ldt/：%s" % ("，".join(name + ".md" for name, found in project["ldt"].items() if found) or "没有工作流文档"))
    print("  含密钥的文件：%s" % ("，".join(project["env_files"]) or "没看到"))
    print("Skill：")
    for one in result["skills"]:
        notes = []
        if one["installed"]:
            notes.append("已装 %s" % (one["version"] or "v0.6.1 或更早"))
        notes += [text for key, text in (("modified", "被改过"), ("outdated", "旧版"), ("newer", "比工具包新"),
                                         ("foreign", "有同名的，不是本工具装的"), ("global", "全局也有")) if one[key]]
        print("  %s：%s" % (one["name"], "，".join(notes) or "没装"))
    print(".gitignore：/.runs/ %s，/.worktree/ %s" % (yes(result["gitignore"]["runs"]), yes(result["gitignore"]["worktree"])))
    if result["gitignore"]["ignored_copies"]:
        print("  装进去的文件会被排除：%s" % "，".join(result["gitignore"]["ignored_copies"]))
    print("AGENTS.md：%s，规则段：%s" % (yes(rules["agents_md"]), {"none": "没有", "current": "最新", "outdated": "旧版", "modified": "被改过"}[rules["section"]]))
    print("CLAUDE.md：%s，%s AGENTS.md" % (yes(rules["claude_md"]), "已导入" if rules["claude_imports_agents"] else "没导入"))
    print("问题台账：%s" % ("已绑定" if result["issues"]["bound"] else "没绑定"))


# ── apply ──

def item(action, name, state, reason="", paths=()):
    return {"action": action, "name": name, "status": state, "reason": reason, "paths": list(paths)}


def names_in(text, option):
    names = [name.strip() for name in (text or "").split(",")]
    if text is not None and not all(names):
        raise Usage("%s 后面写 Skill 名，用逗号隔开" % option)
    return list(dict.fromkeys(name for name in names if name))


def guess_skip(project, copies, toolkit, force):
    """预演时判断 setup.sh 会不会跳过，返回原因。"""
    if any(project.leaves(place) for place in PLACES):
        return "装 Skill 的目录是软链接，指到了项目外"
    if any(one is None for one in copies.values()):
        return "已经有同名的，不是本工具装的"
    if any(numbers(one["version"]) > numbers(toolkit.version) for one in copies.values()):
        return "项目里的比工具包新。先升级全局安装"
    if not force and any(one["modified"] for one in copies.values()):
        return "装好以后被改过。要放弃那些改动就加 --force"
    return ""


def apply_skills(project, toolkit, names, force, dry_run):
    wanted = toolkit.with_uses(names)
    before = {name: project.copies(name) for name in wanted}
    used = lambda name: "" if name in names else "别的 Skill 要用，一起装"
    paths = lambda name: ["%s/%s" % (place, name) for place in PLACES]
    if dry_run:
        results = []
        for name in wanted:
            reason = guess_skip(project, before[name], toolkit, force)
            same = len(before[name]) == len(PLACES) and all(
                numbers(one["version"]) == numbers(toolkit.version) and not one["modified"] for one in before[name].values() if one)
            results.append(item("skill", name, "skipped", reason) if reason else item("skill", name, "unchanged", used(name)) if same
                           else item("skill", name, "done", used(name), paths(name)))
        return results
    done = toolkit.setup("--project", project.root.replace(os.sep, "/"), *(["--force"] if force else []), *names)
    output = text_of(done.stdout)
    if done.returncode not in (0, 1):
        raise Failure("setup.sh 失败（退出码 %d）：\n%s%s" % (done.returncode, output, text_of(done.stderr)))
    results = []
    for name in wanted:
        # setup.sh 每处没装上的打印一行「没装 <路径>：<原因>」。整个 skills 目录跳过时，路径里没有 Skill 名。
        reasons = list(dict.fromkeys(re.findall(r"^  没装 .*/skills(?:/%s)?：(.*)$" % re.escape(name), output, re.M)))
        now = project.copies(name)
        changed = [place + "/" + name for place in now if now[place] and now[place] != before[name].get(place)]
        if reasons or not any(now.values()):
            results.append(item("skill", name, "skipped", "；".join(reasons) or "setup.sh 没有装上：\n" + output + text_of(done.stderr), changed))
        else:
            results.append(item("skill", name, "done" if changed else "unchanged", used(name), changed))
    return results


def apply_remove(project, toolkit, names, installing, dry_run):
    copies = {name: project.copies(name) for name in names}
    refused = {}
    for name, found in copies.items():
        if any(one and one["modified"] for one in found.values()):
            refused[name] = "装好以后被改过。要放弃那些改动，先用 --skills %s --force 装回原样，再去掉" % name
        elif found and not any(found.values()):
            refused[name] = "不是本工具装的"
    # 一个去不掉，它要用的也就去不掉，所以查到没有新的为止。
    while True:
        staying = (project.installed_names() | set(installing)) - (set(names) - set(refused))
        needed = {used: name for name in sorted(staying) for used in toolkit.skills.get(name, {"uses": []})["uses"]
                  if used in names and used not in refused and copies[used]}
        if not needed:
            break
        refused.update((used, "%s 还要用它" % name) for used, name in needed.items())
    results = []
    for name in names:
        ours = ["%s/%s" % (place, name) for place, one in copies[name].items() if one]
        if name in refused:
            results.append(item("remove", name, "skipped", refused[name]))
        elif not ours:
            results.append(item("remove", name, "unchanged", "没装"))
        else:
            try:
                for path in [] if dry_run else ours:
                    # 两处可能是同一个目录，第一次就删掉了。
                    if os.path.isdir(project.path(path)):
                        shutil.rmtree(project.path(path))
                results.append(item("remove", name, "done", "", ours))
            except OSError as error:
                results.append(item("remove", name, "failed", "删不掉：%s" % error, ours))
    return results


def apply_file(project, action, name, plan, force, dry_run):
    try:
        state, reason, text = plan(project, force)
        if state != "done":
            return item(action, name, state, reason)
        target = os.path.realpath(project.path(name))
        if not is_within(target, project.root):
            return item(action, name, "skipped", "它是软链接，指到了项目外：%s" % target)
        if not dry_run:
            write(target, text)
        return item(action, name, "done", "", [os.path.relpath(target, project.root).replace(os.sep, "/")])
    except Failure as error:
        return item(action, name, "failed", str(error))


def apply(project, toolkit, args):
    skills, remove = names_in(args.skills, "--skills"), names_in(args.remove, "--remove")
    files = [(flag, name, plan) for flag, name, plan in (("gitignore", ".gitignore", plan_gitignore), ("rules", "AGENTS.md", plan_rules),
                                                         ("claude_import", "CLAUDE.md", plan_claude_import)) if getattr(args, flag)]
    if not (skills or remove or files):
        raise Usage("写明要做哪几项：--skills、--remove、--gitignore、--rules、--claude-import")
    if (skills or remove) and not toolkit.path:
        raise Usage("找不到 laodao-agent-toolkit 仓库，装不了也去不掉 Skill。用 --repo 指定")
    for name in skills + remove:
        if name in ("ldt-init", "ldt-upgrade"):
            raise Usage("%s 只在全局用，不装进项目" % name)
    for name in skills:
        if name not in toolkit.skills:
            raise Usage("没有叫「%s」的 Skill。有这些：%s" % (name, " ".join(toolkit.skills)))
    for name in remove:
        # 工具包里不再有的，装着就能去掉。
        if name not in toolkit.skills and name not in project.installed_names():
            raise Usage("没有叫「%s」的 Skill，项目里也没装" % name)
    if set(skills) & set(remove):
        raise Usage("同一个 Skill 不能又装又去掉：%s" % " ".join(sorted(set(skills) & set(remove))))

    # 在写之前看：写完以后，要改的文件都算有没提交的改动。
    touched = [os.path.relpath(os.path.realpath(project.path(name)), project.root).replace(os.sep, "/") for _, name, _ in files
               if is_within(os.path.realpath(project.path(name)), project.root)]
    touched += ["%s/%s" % (place, name) for place in PLACES for name in toolkit.with_uses(skills) + remove]
    uncommitted = set(project.uncommitted(touched))

    results = []
    if skills:
        try:
            results += apply_skills(project, toolkit, skills, args.force, args.dry_run)
        except Failure as error:
            results += [item("skill", name, "failed", str(error)) for name in skills]
    if remove:
        results += apply_remove(project, toolkit, remove, toolkit.with_uses(skills), args.dry_run)
    results += [apply_file(project, flag.replace("_", "-"), name, plan, args.force, args.dry_run) for flag, name, plan in files]

    notes = []
    changed = [path for one in results if one["status"] == "done" for path in one["paths"]]
    if changed and not project.git:
        notes.append("项目不是 Git 仓库，这些改动没法用 Git 撤回")
    mixed = [path for path in dict.fromkeys(changed) if path in uncommitted]
    if mixed:
        notes.append("这些在改之前就有没提交的内容：%s" % "，".join(mixed))
    if args.claude_import and not args.rules and not os.path.exists(project.path("AGENTS.md")):
        notes.append("项目里没有 AGENTS.md，CLAUDE.md 导入的是一个不存在的文件")
    states = {one["status"] for one in results}
    if args.dry_run:
        for one in results:
            one["status"] = "planned" if one["status"] == "done" else one["status"]
    return {"project": project.root, "dry_run": args.dry_run, "results": results, "notes": notes}, 2 if "failed" in states else 1 if "skipped" in states else 0


def print_apply(result):
    print("项目：%s%s" % (result["project"], "（只预演，没有改动）" if result["dry_run"] else ""))
    shown = {"done": "改了", "planned": "会改", "unchanged": "没有变化", "skipped": "跳过", "failed": "失败"}
    for one in result["results"]:
        print("  %s %s：%s%s" % (one["action"], one["name"], shown[one["status"]], "。" + one["reason"] if one["reason"] else ""))
    for note in result["notes"]:
        print("  提醒：" + note)


# ── 入口 ──

class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Usage(message)


def parse(arguments):
    parser = Parser(description="查一个项目配了哪些 ldt- Skill 和约定，再按写明的几项配置它。",
                    epilog="退出码：0 完成；1 有跳过的；2 读写失败；64 参数不对，什么也没改。")
    commands = parser.add_subparsers(dest="command", required=True, metavar="status|apply")
    status_command = commands.add_parser("status", help="只看现状，不改任何东西")
    apply_command = commands.add_parser("apply", help="只做写明的几项")
    for command in (status_command, apply_command):
        command.add_argument("--project", metavar="目录", help="缺省是当前目录所在的项目")
        command.add_argument("--repo", metavar="目录", help="工具包仓库在哪，缺省自己找")
        command.add_argument("--json", action="store_true", help="输出 JSON")
    apply_command.add_argument("--skills", metavar="a,b", help="装进项目或更新，连同它们用到的")
    apply_command.add_argument("--remove", metavar="c,d", help="从项目里去掉")
    apply_command.add_argument("--gitignore", action="store_true", help="补上 /.runs/ 和 /.worktree/")
    apply_command.add_argument("--rules", action="store_true", help="把通用约定写进 AGENTS.md")
    apply_command.add_argument("--claude-import", action="store_true", help="让 CLAUDE.md 导入 AGENTS.md")
    apply_command.add_argument("--force", action="store_true", help="覆盖被改过的 Skill 副本和规则段")
    apply_command.add_argument("--dry-run", action="store_true", help="只列出会改什么")
    return parser.parse_args(arguments)


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        args = parse(sys.argv[1:])
        toolkit = Toolkit(args.repo)
        project = Project(find_project(args.project, toolkit))
        result, code = (status(project, toolkit), 0) if args.command == "status" else apply(project, toolkit, args)
    except Usage as error:
        print("错误：%s" % error, file=sys.stderr)
        return 64
    except (Failure, OSError) as error:
        print("错误：%s" % error, file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.command == "status":
        print_status(result)
    else:
        print_apply(result)
    return code


if __name__ == "__main__":
    sys.exit(main())
