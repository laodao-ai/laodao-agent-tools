#!/usr/bin/env python3
"""把密钥守卫装进各 Agent 的用户级钩子配置，或查看、移除。

守卫文件复制到 ~/.local/share/ldt-secret-guard/，配置里的命令指向那里。只动自己的条目，写之前先备份。
退出码：0 成功，1 至少一个 Agent 失败，2 参数错误。需兼容 macOS 自带的 Python 3.9。
"""
import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import sys
import tempfile
import time

WRAPPER = "ldt-secret-guard.sh"
GUARD_FILES = {"ldt-secret-guard.py": 0o644, WRAPPER: 0o755}
OPENCODE_PLUGIN = "opencode-plugin.js"
SOURCE_DIR = os.path.dirname(os.path.realpath(__file__))
# 命令里写 $HOME 而不是展开后的路径，配置复制到另一个账户也能用。
HOME_RELATIVE_DIR = ".local/share/ldt-secret-guard"
MANIFEST = "manifest.json"

WRAPPER_MENTION = re.compile(r"(?<![\w.-])" + re.escape(WRAPPER) + r"(?![\w.-])")
SHELL_OPERATOR = re.compile(r"[;&|<>`\n]|\$\(")
MATCH_ALL = (None, "", "*", ".*")


def guard_path(name=""):
    return os.path.join(os.path.expanduser("~"), HOME_RELATIVE_DIR, name)


# ---------------------------------------------------------------- 识别自己的条目


def script_of(command):
    """命令只是「运行守卫」时返回脚本路径，否则返回 None。

    还带有其他动作的命令（如 a.sh && ldt-secret-guard.sh）不算，整条替换会丢掉别人的部分。
    """
    if not isinstance(command, str) or SHELL_OPERATOR.search(command):
        return None
    try:
        words = shlex.split(command)
    except ValueError:
        return None
    if words and os.path.basename(words[0]) in ("bash", "sh", "zsh"):
        words = words[1:]
    if len(words) not in (1, 2) or os.path.basename(words[0]) != WRAPPER:
        return None
    if len(words) == 2 and not re.fullmatch(r"[a-z][a-z-]*", words[1]):
        return None
    return words[0]


def expand(script):
    return os.path.abspath(os.path.expanduser(os.path.expandvars(script)))


def mentions_wrapper(value, own_hooks):
    """除自己的条目外，还有没有地方提到守卫脚本。"""
    if any(value is hook for hook in own_hooks):
        return False
    if isinstance(value, dict):
        return any(mentions_wrapper(child, own_hooks) for child in value.values())
    if isinstance(value, list):
        return any(mentions_wrapper(child, own_hooks) for child in value)
    return isinstance(value, str) and WRAPPER_MENTION.search(value) is not None


# ---------------------------------------------------------------- 各 Agent


class Plan:
    """一次安装或卸载对配置文件的改动。after 为 None 表示删除文件。"""

    def __init__(self, after, changes=(), notes=(), backup=True):
        self.after = after
        self.changes = list(changes)
        self.notes = list(notes)
        self.backup = backup


class Agent:
    """一个 Agent 的登记。子类提供 scripts 和 plan。

    config：返回配置文件路径。
    markers：返回证明本机装了它的路径，有一个存在就算检测到。
    program：命令名，在 PATH 里找得到也算检测到。
    """

    follow_link = True  # 配置是软链接时改它指向的文件

    def __init__(self, title, argument, config, markers, hint, program=None):
        self.title = title
        self.argument = argument
        self.config = config
        self.markers = markers
        self.hint = hint
        self.program = program

    def detected(self):
        return any(os.path.exists(path) for path in self.markers()) or bool(
            self.program and shutil.which(self.program))

    def missing_message(self):
        paths = "、".join(self.markers())
        if self.program is None:
            return "没有找到它的配置目录：" + paths
        return f"没有找到它的安装痕迹：{paths}、命令 {self.program}"

    def command(self):
        command = f'bash "$HOME/{HOME_RELATIVE_DIR}/{WRAPPER}"'
        return f"{command} {self.argument}" if self.argument else command

    def scripts(self, raw):
        """返回配置里自己的条目指向的脚本路径，没有安装时返回空列表。"""
        raise NotImplementedError

    def plan(self, action, raw):
        """action 是 install 或 uninstall，raw 是配置的原内容，文件不存在时为 None。返回 Plan。"""
        raise NotImplementedError


class Entry:
    """配置里一条自己的钩子。containers 由外到内列出它所在的各层 (容器, 键或元素)，卸载时逐层收拾。"""

    def __init__(self, event, group, hook, containers):
        self.event = event
        self.group = group
        self.hook = hook
        self.containers = containers
        self.script = script_of(hook["command"])

    def remove(self):
        for container, item in reversed(self.containers):
            if isinstance(container, dict):
                del container[item]
            else:
                container[:] = [other for other in container if other is not item]
            if container:
                return  # 还有别人的内容，外层都要留着


class JsonHooks(Agent):
    """钩子写在 JSON 配置里的 Agent。子类说明布局：find、check_event、new_group、matcher_holder。

    section：事件表所在的顶层键。
    wanted：[(事件, matcher 或 None, 钩子的其他字段)]。
    """

    def __init__(self, *, section, wanted, **common):
        super().__init__(**common)
        self.section = section
        self.wanted = wanted

    def scripts(self, raw):
        return [entry.script for entry in self.find({} if raw is None else parse_json(raw))]

    def plan(self, action, raw):
        doc = {} if raw is None else parse_json(raw)
        changes, notes = getattr(self, action)(doc)
        if not changes:
            return Plan(raw, notes=notes)
        layout = find_layout(raw) if raw is not None else (LAYOUTS[0], "\n")
        if layout is None:
            notes.append("原文件的排版无法原样保留，写回时统一为 2 空格缩进，内容不变")
        return Plan(dump_json(doc, *(layout or (LAYOUTS[0], "\n"))), changes, notes)

    def events(self, doc):
        if not isinstance(doc, dict):
            raise ValueError("顶层不是 JSON 对象")
        events = doc.get(self.section, {})
        if not isinstance(events, dict):
            raise ValueError(f"{self.section} 不是对象")
        return events

    def reject_unknown_mentions(self, value, found):
        """守卫脚本出现在认不出的位置时抛 ValueError，避免重复安装或漏删。"""
        if mentions_wrapper(value, [entry.hook for entry in found]):
            raise ValueError(f"有条目提到 {WRAPPER}，但写法认不出，请先手工处理")

    def install(self, doc):
        """就地修改 doc，返回 (改动说明, 提示)。"""
        changes, notes = [], []
        found = self.find(doc)
        command = self.command()
        for entry in found:
            old = entry.hook["command"]
            if old != command:
                entry.hook["command"] = command
                changes.append(f"{entry.event}：在原位置替换命令 {old} → {command}")
        for event, matcher, extra in self.wanted:
            self.check_event(event, self.events(doc).get(event, []))
            own = [entry for entry in found if entry.event == event]
            if not own:
                # 追加到末尾。Codex 按位置记录信任，插到前面会让后面的钩子都要重新确认。
                doc.setdefault(self.section, {}).setdefault(event, []).append(
                    self.new_group(matcher, {"command": command, **extra}))
                changes.append(f"{event}：在末尾追加 {command}")
            elif not any(entry.group.get("matcher") in (matcher, *MATCH_ALL) for entry in own):
                if len(own) == 1 and self.is_alone(own[0]):
                    if matcher is None:
                        del own[0].group["matcher"]
                    else:
                        own[0].group["matcher"] = matcher
                    changes.append(f"{event}：matcher 改为 {matcher or '匹配全部'}")
                else:
                    notes.append(f"{event}：所在分组还有别的条目，matcher 没有改。推荐值是 {matcher or '匹配全部'}")
        return changes, notes

    def uninstall(self, doc):
        """就地修改 doc，返回 (改动说明, 提示)。因此变空的分组、事件和事件表一并移除。"""
        changes = []
        for entry in self.find(doc):
            entry.remove()
            changes.append(f"{entry.event}：移除 {entry.hook['command']}")
        return changes, []


class GroupedHooks(JsonHooks):
    """钩子按「事件 → 分组列表 → hooks 列表」存放，matcher 在分组上。

    named：顶层每个键各是一张事件表，section 是自己用的那张。
    """

    def __init__(self, *, named=False, **common):
        super().__init__(**common)
        self.named = named

    def find(self, doc):
        self.events(doc)
        tables = {key: doc[key] for key in (doc if self.named else [self.section]) if isinstance(doc.get(key), dict)}
        found = []
        for key, events in tables.items():
            for event, groups in events.items():
                for group in groups if isinstance(groups, list) else []:
                    hooks = group.get("hooks") if isinstance(group, dict) else None
                    for hook in hooks if isinstance(hooks, list) else []:
                        if isinstance(hook, dict) and script_of(hook.get("command")):
                            containers = [(doc, key), (events, event), (groups, group), (hooks, hook)]
                            found.append(Entry(event, group, hook, containers))
        self.reject_unknown_mentions(doc if self.named else tables, found)
        return found

    def check_event(self, event, groups):
        if not isinstance(groups, list) or not all(
            isinstance(group, dict) and isinstance(group.get("hooks"), list) for group in groups
        ):
            raise ValueError(f"{self.section}.{event} 不是由含 hooks 列表的分组组成")

    def new_group(self, matcher, hook):
        group = {} if matcher is None else {"matcher": matcher}
        return {**group, "hooks": [{"type": "command", **hook}]}

    def is_alone(self, entry):
        return len(entry.group["hooks"]) == 1


class FlatHooks(JsonHooks):
    """Cursor 的布局：条目直接放在事件列表里，matcher 在条目上，顶层必须有 version。"""

    def find(self, doc):
        events = self.events(doc)
        found = []
        for event, hooks in events.items():
            for hook in hooks if isinstance(hooks, list) else []:
                if isinstance(hook, dict) and script_of(hook.get("command")):
                    # 不含最外层：Cursor 要求 hooks 一直是对象，变空了也要留着。
                    found.append(Entry(event, hook, hook, [(events, event), (hooks, hook)]))
        self.reject_unknown_mentions(events, found)
        return found

    def install(self, doc):
        self.events(doc)
        added = "version" not in doc
        if added:
            rest = dict(doc)
            doc.clear()
            doc.update({"version": 1, **rest})
        changes, notes = super().install(doc)
        return (["补上 version: 1"] if added else []) + changes, notes

    def check_event(self, event, hooks):
        if not isinstance(hooks, list) or not all(isinstance(hook, dict) for hook in hooks):
            raise ValueError(f"{self.section}.{event} 不是由对象组成的列表")

    def new_group(self, matcher, hook):
        return hook if matcher is None else {**hook, "matcher": matcher}

    def is_alone(self, entry):
        return True


class PluginFile(Agent):
    """整个文件都由安装器发布的插件，config 是插件文件的路径。"""

    follow_link = False  # 链接可能指向某个仓库里的源文件，不能顺着它改

    def __init__(self, *, source, **common):
        super().__init__(**common)
        self.source = source

    def scripts(self, raw):
        return [] if raw is None else [guard_path(WRAPPER)]

    def plan(self, action, raw):
        path = self.config()
        state = file_state(self.source, raw)
        if action == "install":
            if state == "current":
                return Plan(raw)
            change = f"{'新建' if state == 'missing' else '更新'}插件 {path}"
            if state == "modified":
                change += "，现有内容被改过，先备份"
            return Plan(source_data(self.source), [change], backup=state == "modified")
        if state == "missing":
            return Plan(None)
        if state == "modified":
            return Plan(raw, notes=[f"{path} 被改过，没有删除，仍会运行"])
        return Plan(None, [f"删除插件 {path}"], backup=False)


def home_dir(variable, default):
    return os.path.abspath(os.path.expanduser(os.environ.get(variable) or default))


def claude_dir():
    return home_dir("CLAUDE_CONFIG_DIR", "~/.claude")


def codex_dir():
    return home_dir("CODEX_HOME", "~/.codex")


def codebuddy_dir():
    return home_dir("CODEBUDDY_CONFIG_DIR", "~/.codebuddy")


def opencode_dir():
    base = os.environ.get("XDG_CONFIG_HOME") or "~/.config"
    return home_dir("OPENCODE_CONFIG_DIR", os.path.join(base, "opencode"))


def qoder_cn_dir():
    return home_dir("QODERCN_CONFIG_DIR", "~/.qoder-cn")


def home_path(path):
    return os.path.join(os.path.expanduser("~"), path)


def gemini_path(name):
    return os.path.join(os.path.expanduser("~"), ".gemini", name)


AGENTS = {
    "claude": GroupedHooks(
        title="Claude Code",
        argument="",
        config=lambda: os.path.join(claude_dir(), "settings.json"),
        markers=lambda: [claude_dir()],
        section="hooks",
        wanted=[
            ("PreToolUse", "Read|Edit|Write|MultiEdit|NotebookEdit|Grep|Bash|Monitor|mcp__.*", {}),
            ("UserPromptSubmit", None, {}),
        ],
        hint="新开一个会话，用 /hooks 核对条目。",
    ),
    "codex": GroupedHooks(
        title="Codex",
        argument="codex",
        config=lambda: os.path.join(codex_dir(), "hooks.json"),
        markers=lambda: [codex_dir()],
        section="hooks",
        wanted=[("PreToolUse", None, {"timeout": 10, "statusMessage": "Checking env file access"})],
        hint="在 Codex 里运行 /hooks，确认信任有变化的条目。没有确认的钩子不会运行。",
    ),
    "antigravity": GroupedHooks(
        title="Antigravity",
        argument="antigravity",
        config=lambda: gemini_path("config/hooks.json"),
        # ~/.gemini 本身可能只属于 Gemini CLI，不能作为依据。
        markers=lambda: [gemini_path(name) for name in ("config", "antigravity", "antigravity-cli")],
        section="ldt-secret-guard",
        wanted=[("PreToolUse", "*", {"timeout": 10})],
        hint="新开会话后生效。",
        named=True,
    ),
    # 下面几个的配置目录常由别的工具预先建好，放 Skill 或钩子用，目录存在不等于装了 Agent。
    # 所以只认 Agent 自己运行时写的文件，或 PATH 里的命令。
    "codebuddy": GroupedHooks(
        title="CodeBuddy",
        argument="codebuddy",
        config=lambda: os.path.join(codebuddy_dir(), "settings.json"),
        markers=lambda: [os.path.join(codebuddy_dir(), name) for name in ("user-state.json", "history.jsonl")],
        program="codebuddy",
        section="hooks",
        # 不设 timeout：CodeBuddy 会把超时当成拦截，用它自己较长的默认值。
        wanted=[("PreToolUse", None, {}), ("UserPromptSubmit", None, {})],
        hint="新开会话后生效。",
    ),
    "opencode": PluginFile(
        title="OpenCode",
        argument="opencode",
        config=lambda: os.path.join(opencode_dir(), "plugins", "ldt-secret-guard.js"),
        markers=lambda: [os.path.join(
            home_dir("XDG_DATA_HOME", "~/.local/share"), "opencode", "opencode.db")],
        program="opencode",
        source=OPENCODE_PLUGIN,
        hint="重启 OpenCode 后生效。",
    ),
    "cursor": FlatHooks(
        title="Cursor",
        argument="cursor",
        config=lambda: home_path(".cursor/hooks.json"),
        markers=lambda: [home_path(f".cursor/{name}") for name in ("argv.json", "ide_state.json", "cli-config.json")],
        program="cursor",
        section="hooks",
        # 不设 failClosed，守卫出错时照常放行。
        wanted=[("preToolUse", None, {"timeout": 10}), ("beforeSubmitPrompt", None, {"timeout": 10})],
        hint="重启 Cursor，在设置的 Hooks 页核对条目。",
    ),
    "qoder-cn": GroupedHooks(
        title="Qoder CN",
        argument="qoder-cn",
        config=lambda: os.path.join(qoder_cn_dir(), "settings.json"),
        markers=lambda: [os.path.join(qoder_cn_dir(), "installation_id")],
        program="qoderclicn",
        section="hooks",
        wanted=[("PreToolUse", None, {}), ("UserPromptSubmit", None, {})],
        hint="新开会话后生效，可在设置的钩子页核对条目。",
    ),
}


# ---------------------------------------------------------------- 读写文件


def read_optional(path):
    try:
        with open(path, "rb") as stream:
            return stream.read()
    except FileNotFoundError:
        return None


def parse_json(raw):
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("有重复的键，无法确定以哪个为准")
        return result

    def reject(name):
        raise ValueError(f"含有 JSON 不允许的数值 {name}")

    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=reject)
    except UnicodeDecodeError:
        raise ValueError("不是 UTF-8 文本") from None
    except json.JSONDecodeError as error:
        raise ValueError(f"不是合法 JSON（第 {error.lineno} 行第 {error.colno} 列）") from None


LAYOUTS = [
    {"indent": indent, "ensure_ascii": ascii_only}
    for indent in (2, 4, "\t", 1, 3, 8, None) for ascii_only in (False, True)
] + [{"separators": (",", ":"), "ensure_ascii": ascii_only} for ascii_only in (False, True)]


def dump_json(doc, layout, tail="\n"):
    return (json.dumps(doc, allow_nan=False, **layout) + tail).encode("utf-8")


def find_layout(raw):
    """返回能逐字节还原 raw 的 (排版参数, 结尾空白)，没有则返回 None。"""
    doc = parse_json(raw)
    tail = re.search(r"\s*\Z", raw.decode("utf-8")).group()
    for layout in LAYOUTS:
        try:
            if dump_json(doc, layout, tail) == raw:
                return layout, tail
        except UnicodeEncodeError:
            continue  # 不成对的代理字符只能用 \u 转义写出
    return None


def write_temp(directory, data, mode):
    descriptor, temp = tempfile.mkstemp(dir=directory, prefix=".ldt-secret-guard-")
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temp, mode)
    except BaseException:
        os.unlink(temp)
        raise
    return temp


def make_backup(path, data, mode):
    base = path + time.strftime(".bak-%Y%m%d-%H%M%S")
    backup = base
    number = 0
    while True:
        try:
            descriptor = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
            break
        except FileExistsError:
            number += 1
            backup = f"{base}-{number}"
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(data)
    return backup


def replace_file(path, before, after, new_mode, backup, follow_link):
    """用 after 原子替换 path，返回备份路径。before 是先前读到的内容，两者为 None 都表示文件不存在。

    follow_link：path 是软链接时改它指向的文件，保留链接。否则把链接换成普通文件，不动指向的文件。
    """
    real = os.path.realpath(path) if follow_link else path
    if before is None:
        mode = new_mode
        os.makedirs(os.path.dirname(real), exist_ok=True)
    else:
        mode = stat.S_IMODE(os.stat(real).st_mode)
    saved = make_backup(path, before, mode) if backup and before is not None else None
    temp = None
    try:
        if after is not None:
            temp = write_temp(os.path.dirname(real), after, mode)
        # 紧挨着替换再核对一次，尽量缩短别的程序写入后被覆盖的时间窗。
        if read_optional(path) != before:
            raise ValueError("文件在读取之后被别的程序改过，没有写入，请重试")
        if after is None:
            os.unlink(real)
        else:
            os.replace(temp, real)
    except BaseException:
        for leftover in (temp, saved):
            if leftover:
                os.unlink(leftover)
        raise
    return saved


# ---------------------------------------------------------------- 守卫文件


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_manifest():
    """清单记录装过的各版本文件的哈希、写过哪些配置。

    有它才能分清「旧版本」和「被用户改过」，也能找到用别的 CLAUDE_CONFIG_DIR、CODEX_HOME 装的配置。
    """
    try:
        manifest = json.loads(read_optional(guard_path(MANIFEST)) or b"{}")
        files, configs = manifest.get("files", {}), manifest.get("configs", [])
        if isinstance(files, dict) and isinstance(configs, list) and all(
            isinstance(hashes, list) for hashes in files.values()
        ):
            return {"files": files, "configs": [path for path in configs if isinstance(path, str)]}
    except (ValueError, AttributeError):
        pass  # 清单损坏时按没有清单处理，结果只会更保守：认不出的文件不删
    return {"files": {}, "configs": []}


def source_data(name):
    with open(os.path.join(SOURCE_DIR, name), "rb") as stream:
        return stream.read()


def file_state(source, data):
    """已安装的内容 data 相对发布文件 source 的状态：missing、current、outdated 或 modified。"""
    if data is None:
        return "missing"
    if data == source_data(source):
        return "current"
    return "outdated" if digest(data) in read_manifest()["files"].get(source, []) else "modified"


def guard_files():
    return {name: file_state(name, read_optional(guard_path(name))) for name in GUARD_FILES}


def place_guard(configs, dry_run):
    """放好守卫文件并更新清单，返回改动说明。"""
    changes = []
    for name, state in guard_files().items():
        if state == "current":
            continue
        path = guard_path(name)
        change = f"{'新建' if state == 'missing' else '更新'} {path}"
        if state == "modified":
            change += "，现有内容被改过，先备份"
        if not dry_run:
            # 链接可能指向某个仓库里的源文件，不能顺着它改。
            saved = replace_file(path, read_optional(path), source_data(name), GUARD_FILES[name],
                                 backup=state == "modified", follow_link=False)
            os.chmod(path, GUARD_FILES[name])
            if saved:
                change += f"到 {saved}"
        changes.append(change)
    if not dry_run:
        path = guard_path(MANIFEST)
        before = read_optional(path)
        manifest = read_manifest()
        files = {
            name: sorted({*manifest["files"].get(name, []), digest(source_data(name))})
            for name in (*GUARD_FILES, OPENCODE_PLUGIN)
        }
        after = dump_json({"files": files, "configs": sorted({*manifest["configs"], *configs})}, LAYOUTS[0])
        if after != before:
            replace_file(path, before, after, 0o644, backup=False, follow_link=False)
    return changes


def still_referenced(pending):
    """返回仍然指向已安装守卫的配置文件。pending 是预览时假定已写入的内容。

    按文本查找而不解析，这样写坏的配置也不会被当成「没有引用」。
    """
    needle = f"{HOME_RELATIVE_DIR}/{WRAPPER}".encode()
    result = []
    for path in sorted({agent.config() for agent in AGENTS.values()} | set(read_manifest()["configs"])):
        try:
            raw = pending[path] if path in pending else read_optional(path)
        except OSError:
            result.append(path)  # 读不了就当作还在用
            continue
        if raw and needle in raw.replace(b"\\/", b"/"):
            result.append(path)
    return result


def remove_guard(pending, dry_run):
    """没有配置再引用时删除自己装的守卫文件，返回 (改动说明, 提示)。"""
    states = guard_files()
    if set(states.values()) == {"missing"} and not os.path.exists(guard_path(MANIFEST)):
        return [], []
    references = still_referenced(pending)
    if references:
        return [], ["守卫文件保留，仍被引用：" + "、".join(references)]
    changes, notes = [], []
    for name, state in states.items():
        if state == "modified":
            notes.append(f"{guard_path(name)} 被改过，没有删除")
        elif state != "missing":
            if not dry_run:
                os.unlink(guard_path(name))
            changes.append(f"删除 {guard_path(name)}")
    if not dry_run:
        if os.path.lexists(guard_path(MANIFEST)):
            os.unlink(guard_path(MANIFEST))
        try:
            os.rmdir(guard_path())
        except OSError:
            pass  # 目录里还有备份或用户自己的文件
    return changes, notes


# ---------------------------------------------------------------- 子命令

STATES = {
    "not_detected": "本机没有这个 Agent",
    "not_installed": "未安装",
    "current": "已安装，最新",
    "outdated": "已安装，守卫文件过期",
    "modified": "已安装，守卫文件被改过",
    "script_missing": "配置里有条目，但守卫文件缺失",
    "other_location": "条目指向别的位置",
    "entry_differs": "条目缺了一部分，或与当前版本的写法不同",
    "error": "无法读取",
}
FAILURES = (OSError, ValueError, RecursionError)


def entry_state(agent):
    """返回 (状态, 提示)。"""
    raw = read_optional(agent.config())
    scripts = sorted({expand(script) for script in agent.scripts(raw)})
    if not scripts:
        return ("not_installed" if agent.detected() else "not_detected"), []
    notes = [f"指向 {path}" for path in scripts if path != guard_path(WRAPPER)]
    missing = [
        path for script in scripts
        for path in (script, os.path.join(os.path.dirname(script), "ldt-secret-guard.py"))
        if not os.path.isfile(path)
    ]
    if missing:
        return "script_missing", notes + [f"缺少 {path}" for path in missing]
    if notes:
        return "other_location", notes
    plan = agent.plan("install", raw)
    if plan.changes or plan.notes:
        return "entry_differs", plan.changes + plan.notes
    states = guard_files().values()
    return next((state for state in ("modified", "outdated") if state in states), "current"), []


def new_result(name):
    return {"agent": name, "title": AGENTS[name].title, "config": AGENTS[name].config()}


def show_status(names):
    results = []
    for name in names:
        result = new_result(name)
        try:
            result["state"], result["notes"] = entry_state(AGENTS[name])
        except FAILURES as error:
            result.update(state="error", notes=[], error=str(error))
        results.append(result)
    return {"action": "status", "guard": {"dir": guard_path().rstrip("/"), "files": guard_files()},
            "agents": results}


def prepare(name, action):
    """算出一个 Agent 的改动，不写任何东西。返回 (结果, 原内容, Plan)，失败时后两项为 None。"""
    agent = AGENTS[name]
    result = new_result(name)
    result.update(changes=[], notes=[], backup=None, error=None)
    try:
        if action == "install" and not agent.detected():
            raise ValueError(agent.missing_message())
        raw = read_optional(agent.config())
        old_scripts = sorted({expand(script) for script in agent.scripts(raw)} - {guard_path(WRAPPER)})
        plan = agent.plan(action, raw)
        if plan.changes:
            plan.notes.extend(f"旧位置的守卫没有删除：{path}" for path in old_scripts if os.path.exists(path))
        result.update(changes=plan.changes, notes=plan.notes)
        return result, raw, plan
    except FAILURES as error:
        result["error"] = str(error)
        return result, None, None


def apply(action, names, dry_run):
    plans = [prepare(name, action) for name in names]
    guard = {"dir": guard_path().rstrip("/"), "changes": [], "notes": [], "error": None}
    report = {"action": action, "dry_run": dry_run, "guard": guard, "agents": [plan[0] for plan in plans]}
    ready = [plan for plan in plans if plan[0]["error"] is None]

    # 安装时先放守卫文件，卸载时最后才删，任何时刻配置都不会指向不存在的脚本。
    if action == "install" and ready:
        try:
            guard["changes"] = place_guard([result["config"] for result, _, _ in ready], dry_run)
        except FAILURES as error:
            guard["error"] = str(error)
            for result, _, _ in ready:
                result.update(changes=[], error="守卫文件没有放好，配置没有改")
            return report

    pending = {}
    for result, before, plan in ready:
        if not plan.changes:
            continue
        agent = AGENTS[result["agent"]]
        if dry_run:
            pending[result["config"]] = plan.after
        else:
            try:
                result["backup"] = replace_file(result["config"], before, plan.after, 0o600,
                                                backup=plan.backup, follow_link=agent.follow_link)
            except FAILURES as error:
                result.update(changes=[], error=str(error))
                continue
        result["notes"].append(agent.hint)

    if action == "uninstall":
        try:
            guard["changes"], guard["notes"] = remove_guard(pending, dry_run)
        except FAILURES as error:
            guard["error"] = str(error)
    return report


def print_status(report):
    files = "，".join(f"{name} {state}" for name, state in report["guard"]["files"].items())
    print(f"守卫文件：{report['guard']['dir']}（{files}）")
    for result in report["agents"]:
        print(f"{result['agent']}：{STATES[result['state']]}  {result['config']}")
        for line in [result["error"]] if "error" in result else result["notes"]:
            print(f"  {line}")


def print_changes(report):
    if report["dry_run"]:
        print("预览，没有写入任何文件。")
    guard = report["guard"]
    for line in guard["changes"] + guard["notes"]:
        print(f"守卫文件：{line}")
    if guard["error"]:
        print(f"守卫文件：失败，{guard['error']}")
    for result in report["agents"]:
        if result["error"]:
            print(f"{result['agent']}：失败，{result['error']}  {result['config']}")
            continue
        print(f"{result['agent']}：{'有改动' if result['changes'] else '无需改动'}  {result['config']}")
        for line in result["changes"] + result["notes"]:
            print(f"  {line}")
        if result["backup"]:
            print(f"  备份：{result['backup']}")


def parse_arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="action", required=True)
    for action, text in (("status", "查看各 Agent 的安装情况"), ("install", "安装或更新"),
                         ("uninstall", "移除自己的条目")):
        command = commands.add_parser(action, help=text, description=text, allow_abbrev=False)
        target = command.add_mutually_exclusive_group(required=action != "status")
        target.add_argument("--agent", action="append", choices=tuple(AGENTS), help="指定 Agent，可重复")
        target.add_argument("--all", action="store_true", help="本机检测到的全部已支持 Agent")
        if action != "status":
            command.add_argument("--dry-run", action="store_true", help="只显示将做的改动")
        command.add_argument("--json", action="store_true", help="输出 JSON")
    options = parser.parse_args(argv)
    if options.agent:
        options.names = list(dict.fromkeys(options.agent))
    else:
        options.names = [name for name in AGENTS if AGENTS[name].detected() or not options.all]
        if not options.names:
            parser.error("本机没有检测到已支持的 Agent")
    return options


def main(argv=None):
    options = parse_arguments(argv)
    try:
        if options.action == "status":
            report = show_status(options.names)
        else:
            report = apply(options.action, options.names, options.dry_run)
    except OSError as error:
        print(f"安装器读写文件失败：{error}", file=sys.stderr)
        return 1
    if options.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    elif options.action == "status":
        print_status(report)
    else:
        print_changes(report)
    failed = report["guard"].get("error") or any(result.get("error") for result in report["agents"])
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
