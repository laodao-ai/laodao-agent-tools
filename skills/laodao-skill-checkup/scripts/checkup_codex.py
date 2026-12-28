"""读 Codex 的会话记录。每份是一个 rollout-*.jsonl，旧的压缩成 .jsonl.zst。

一行是 {timestamp, type, payload}。跑了什么命令有两种写法：
新版本（约 0.147 起）每条命令有一行 CommandExecution，写明命令、目录、退出码和输出。
旧版本没有，只能从工具调用的参数里取，其中 exec 的参数是一段 JavaScript。
"""
import json
import os
import re
import shlex
from datetime import timedelta
from urllib.parse import unquote, urlparse

import checkup_files as files
import checkup_records as records
import checkup_shell as shell

KEY = "codex"
NAME = "Codex"
DEFAULT_DIR = "~/.codex"
TIME_MARK = b'"timestamp"'
RULE = ("Codex：用户用 $名字 点名是确定的，记录里有载入的全文。模型自己决定用的时候没有专门的工具，"
        "只能从它读了 SKILL.md、执行了自带脚本推断。")
USE_MARKS = (b'"CommandExecution"', b'"FileChange"', b'"custom_tool_call"', b'"function_call"', b"<skill>", b'"UserMessage"')
# 不含 Skill 名也要带上的行：开头的会话信息，和子代理接到任务的那一行。
CONTEXT_MARKS = (b'"type":"session_meta"', b"Message Type: NEW_TASK")
SPEECH_MARKS = (b'"type":"session_meta"', b'"UserMessage"')
# 宿主告诉模型有哪些 Skill 可用的那几行。
LIST_MARKS = (b"### Available skills",)
READ_WHOLE_FILE = False
SESSION_VARIABLE = "CODEX_THREAD_ID"

BY_NAME = "用户点名"
# 从这一版起，会话开头的 Skill 列表缺省只有名字和位置，没有描述。
NAMES_ONLY_SINCE = (0, 176, 0)
VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)(-.+)?")
NAMES_ONLY, WITH_DESCRIPTIONS, UNKNOWN_LIST = "只给名字", "名字和描述都给", "不知道版本"
# 这几个工具只是在等，时间算到所等的事上。
WAITING_TOOLS = {"wait": "commands", "write_stdin": "commands", "wait_agent": "agents"}
TOOL_KINDS = {"spawn_agent": records.AGENT, "request_user_input": records.ASK}
SESSION_RE = re.compile(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.jsonl(?:\.zst)?$")
SKILL_RE = re.compile(r"\A\s*<skill>\s*<name>([^<]*)</name>\s*<path>([^<]*)</path>\n?(.*?)(?:\n?</skill>\s*)?\Z", re.S)
REQUEST_RE = re.compile(r"^## My request(?: for Codex)?:\s*$", re.M)
# 会话开头的 Skill 清单，和里面的每一条。名字里可能有冒号，后面不一定有描述。
LIST_RE = re.compile(r"^### Available skills[ \t]*\n(.*?)(?=^###|\Z)", re.M | re.S)
LISTED_RE = re.compile(r"^- (\S+?):?\s(?=.*\(file: )", re.M)
OUTPUT_HEADER_RE = re.compile(r"\A(?:.*\n){0,6}?Output:\n")
EXITED_RE = re.compile(r"^(?:Process exited with code|Exit code:) (\d+)", re.M)


# ── 记录在哪 ───────────────────────────────────────────

def find_files(directory, cannot_read):
    found, unreadable = [], []
    for top in ("sessions", "archived_sessions"):
        for folder, folders, names in os.walk(os.path.join(directory, top), onerror=_ignore_missing(cannot_read)):
            folders.sort()
            found += [os.path.join(folder, name) for name in sorted(names) if name.endswith((".jsonl", ".jsonl.zst"))]
    if files.zst_reader() is None:
        packed = [path for path in found if path.endswith(files.ZST)]
        if packed:
            found = [path for path in found if not path.endswith(files.ZST)]
            unreadable.append("%d 份是 .zst 压缩的，读不了。装 zstd 命令，或用 Python 3.14 以上运行，才能读" % len(packed))
    return found, unreadable


def _ignore_missing(cannot_read):
    def report(exc):
        if not isinstance(exc, FileNotFoundError):
            cannot_read(exc)
    return report


def recognizes(row):
    return row.get("type") == "session_meta" or isinstance(row.get("payload"), dict)


def session_of(path):
    match = SESSION_RE.search(path)
    return match.group(1) if match else os.path.basename(path)


def has_no_speech(path):
    return False


def keep_speech(line):
    return b"item_completed" in line[:400] or b'"session_meta"' in line[:200]


def skill_lists(rows):
    """宿主每次给出可用清单时，清单里有哪些 Skill：[(行号, {名字})]。每次都是整份。
    只看宿主写的几处。工具的输出、别人的话里也可能有同样的标题。"""
    found = []
    for number, text in rows:
        try:
            row = json.loads(text)
        except ValueError:
            continue
        payload = row.get("payload") if isinstance(row, dict) else None
        if not isinstance(payload, dict):
            continue
        holders = {"response_item": [payload], "compacted": payload.get("replacement_history")}.get(row.get("type")) or []
        holders = [item for item in holders if isinstance(item, dict) and item.get("role") == "developer"]
        if row.get("type") == "world_state":
            holders = [payload]
        lists = [match.group(1) for holder in holders for words in _strings(holder) for match in LIST_RE.finditer(words)]
        if lists:
            found.append((number, set(LISTED_RE.findall(lists[-1]))))
    return found


def _strings(value):
    """嵌套的字典和列表里的每一段文字。"""
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        for item in value.values() if isinstance(value, dict) else value:
            yield from _strings(item)


def version_of(rows):
    """这场会话开始时的 Codex 版本号。记录里没有时是 None。"""
    for _, text in rows:
        try:
            row = json.loads(text)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("type") == "session_meta":
            # 分叉出来的会话会抄上级的会话信息，第一条才是自己的。
            payload = row.get("payload")
            version = payload.get("cli_version") if isinstance(payload, dict) else None
            return version if isinstance(version, str) and version else None
    return None


def skill_list_of(version):
    """这一版的 Codex 缺省给模型看 Skill 的什么。"""
    match = VERSION_RE.fullmatch(version or "")
    if not match:
        return UNKNOWN_LIST
    numbers = tuple(int(part) for part in match.groups()[:3])
    # 自己编译的版本号是 0.0.0；0.176.0 的预览版改没改过来不清楚。
    if numbers == (0, 0, 0) or (numbers == NAMES_ONLY_SINCE and match.group(4)):
        return UNKNOWN_LIST
    return NAMES_ONLY if numbers >= NAMES_ONLY_SINCE else WITH_DESCRIPTIONS


def _who_speaks(meta):
    """这份记录里说话的是谁：user、program、parent。"""
    source = meta.get("source")
    if isinstance(source, dict) and "subagent" in source or meta.get("thread_source") == "subagent":
        return "parent"
    if source == "exec" or meta.get("originator") in ("codex_exec", "Claude Code"):
        return "program"
    return "user"


# ── 用户说的话 ──────────────────────────────────────────

def speech(rows):
    """用户亲口说的话：[(去重用的键, Utterance)]。程序启动的和子代理的不算。"""
    found, meta, turns = [], None, set()
    for number, text in rows:
        try:
            row = json.loads(text)
        except ValueError:
            continue
        payload = row.get("payload") if isinstance(row, dict) else None
        if not isinstance(payload, dict):
            continue
        if row.get("type") == "session_meta":
            # 分叉出来的会话会把上级的会话信息也抄进来，第一条才是自己的。
            meta = meta or payload
            if _who_speaks(meta) != "user":
                return []
        elif payload.get("type") == "item_completed":
            item = payload.get("item") or {}
            words = _spoken_text(item) if item.get("type") == "UserMessage" else ""
            if words:
                turn = payload.get("turn_id")
                found.append((item.get("id"), records.Utterance(number, _item_start(row), words, turn not in turns, False)))
                turns.add(turn)
    return found


def _spoken_text(item):
    """用户那句话。桌面版会在前面垫上引用的对话和文件，只留请求本身。"""
    parts = [str(part.get("text") or "") for part in item.get("content") or [] if part.get("type") == "text"]
    text = "\n".join(parts)
    if text.lstrip().startswith("<send_user_message_question_reply>"):
        # 回答模型的提问，里面抄了问题原文，只取回答。
        return "\n".join(json.loads('"%s"' % answer) for answer in re.findall(r'"answer":"((?:[^"\\]|\\.)*)"', text))
    request = list(REQUEST_RE.finditer(text))
    if request and text.lstrip().startswith("## "):
        text = text[request[-1].end():]
    return text.strip()


def _item_start(row):
    payload = row.get("payload") or {}
    started = _milliseconds(payload.get("started_at_ms"))
    return started or records.parse_time(row.get("timestamp"))


def _milliseconds(value):
    try:
        return records.from_epoch(value / 1000.0) if value else None
    except (TypeError, ValueError, OverflowError, OSError):
        return None


# ── 整份记录 ───────────────────────────────────────────

def read(path, rows=None):
    return _Reader(path).read(files.text_lines(path) if rows is None else rows)


class _Reader:
    def __init__(self, path):
        self.record = records.Record(path, NAME)
        self.record.session = session_of(path)
        self.record.steps_by_time = True
        self.meta = None
        self.cwd = None
        self.turns = set()
        self.old_calls = []        # 旧写法的命令，确定没有 CommandExecution 才用
        self.old_results = {}
        self.has_commands = False
        self.has_records = False   # 有没有 token_usage_record
        self.last_total = None
        self.counts = []           # 旧版本的用量行
        self.questions = {}        # 弹出的提问：{哪次调用: {问题的标识: 问题}}
        self.own_start = 0         # 子代理自己的内容从哪行开始

    def read(self, rows):
        for number, text in rows:
            if not text.strip():
                continue
            try:
                row = json.loads(text)
            except ValueError:
                row = None
            if not isinstance(row, dict) or not isinstance(row.get("payload"), dict):
                self.record.bad_lines.append(number)
                continue
            self.row(row.get("type"), row["payload"], row, number)
        return self.finish()

    def row(self, kind, payload, row, number):
        at = records.parse_time(row.get("timestamp"))
        if kind == "session_meta":
            self.session(payload)
        elif kind == "turn_context":
            self.cwd = payload.get("cwd") or self.cwd
            if payload.get("model"):
                self.record.models.add(payload["model"])
        elif kind == "token_usage_record":
            self.has_records = True
            self.usage(payload.get("response_id") or number, number, payload.get("usage"))
        elif kind == "event_msg" and payload.get("type") == "item_completed":
            self.item(payload.get("item") or {}, payload, row, number)
        elif kind == "event_msg" and payload.get("type") == "token_count":
            info = payload.get("info") or {}
            total = json.dumps(info.get("total_token_usage"), sort_keys=True)
            # 额度变化时会把同一份用量再写一遍，总数没变就不算新的。
            if info.get("last_token_usage") and total != self.last_total:
                self.last_total = total
                self.counts.append((number, info["last_token_usage"]))
        elif kind == "response_item":
            self.response(payload, at, number)

    def session(self, meta):
        if self.meta is not None:
            return
        self.meta = meta
        self.cwd = meta.get("cwd")
        self.record.session = meta.get("id") or self.record.session
        speaker = _who_speaks(meta)
        self.record.is_subagent = speaker == "parent"
        self.record.by_program = speaker == "program"
        source = meta.get("source")
        spawned = source.get("subagent") if isinstance(source, dict) else None
        thread = spawned.get("thread_spawn") if isinstance(spawned, dict) else None
        self.record.parent = meta.get("parent_thread_id") or (thread or {}).get("parent_thread_id")

    def usage(self, key, number, usage):
        if not isinstance(usage, dict):
            return
        total, cached = usage.get("input_tokens") or 0, usage.get("cached_input_tokens") or 0
        written = usage.get("cache_write_input_tokens")
        # Codex 的 input_tokens 含命中缓存的部分。
        self.record.add_usage(key, number, usage.get("output_tokens") or 0, max(0, total - cached - (written or 0)),
                              cached, written)

    # 新写法：一行一件做完的事

    def item(self, item, payload, row, number):
        kind = item.get("type")
        ended = _milliseconds(payload.get("completed_at_ms")) or records.parse_time(row.get("timestamp"))
        started = _item_start(row) if payload.get("started_at_ms") else ended
        key = item.get("id") or number
        if kind == "UserMessage":
            self.user_message(item, payload, started, number)
        elif kind == "CommandExecution" and item.get("source") != "user_shell":
            self.has_commands = True
            seconds = item.get("duration") or {}
            if not payload.get("started_at_ms") and ended and isinstance(seconds, dict):
                started = ended - timedelta(seconds=seconds.get("secs") or 0, microseconds=(seconds.get("nanos") or 0) // 1000)
            self.record.add_call(key, records.ToolCall(
                records.SHELL, "exec_command", number, started, command=_command_text(item.get("command")),
                cwd=_local_path(item.get("cwd"))))
            code = item.get("exit_code")
            self.record.add_result(key, ended, number, str(item.get("aggregated_output") or ""),
                                   None if code is None else code != 0, code)
        elif kind == "FileChange":
            changes = item.get("changes") if isinstance(item.get("changes"), dict) else {}
            self.record.add_call(key, records.ToolCall(
                records.WRITE, "apply_patch", number, started, paths=changes,
                texts=[_changed_text(change) for change in changes.values()]))
            self.record.add_result(key, ended, number, str(item.get("stdout") or ""), item.get("status") == "failed")
        elif kind == "ImageView":
            self.record.add_call(key, records.ToolCall(records.READ, "view_image", number, started,
                                                       paths=[_local_path(item.get("path")) or ""]))
            self.record.add_result(key, ended, number, has_image=True)
        elif kind in ("McpToolCall", "Extension", "WebSearch"):
            name = "%s.%s" % (item.get("server"), item.get("tool")) if kind == "McpToolCall" else item.get("kind") or "web_search"
            detail = json.dumps(item.get("arguments") or item.get("query") or "", ensure_ascii=False)
            self.record.add_call(key, records.ToolCall(records.OTHER, name, number, started, detail=detail))
            self.record.add_result(key, ended, number, failed=item.get("status") == "failed")

    def user_message(self, item, payload, at, number):
        text = _spoken_text(item)
        named = [part.get("name") for part in item.get("content") or [] if part.get("type") == "skill"]
        turn = payload.get("turn_id")
        starts = turn not in self.turns
        self.turns.add(turn)
        speaker = "用户"
        if self.record.is_subagent:
            speaker = "任务说明"
        elif self.record.by_program:
            speaker = "程序传入"
        shown = {"用户": "用户说" if starts else "用户插话"}.get(speaker, speaker)
        self.record.add_words(number, at, shown, text, "user")
        self.record.utterances.append(records.Utterance(number, at, text, starts, speaker != "用户", speaker=speaker))
        self.record.skill_loads += [records.SkillLoad(BY_NAME, name, number, at) for name in named if name]

    # 模型的消息和旧写法的工具调用

    def response(self, payload, at, number):
        kind = payload.get("type")
        if kind == "reasoning":
            summary = "\n".join(str(part.get("text") or "") for part in payload.get("summary") or [] if isinstance(part, dict))
            self.record.add_words(number, at, "模型的思考", summary, "thinking")
        elif kind == "message":
            text = "\n".join(str(part.get("text") or "") for part in payload.get("content") or [] if isinstance(part, dict))
            if payload.get("role") == "assistant":
                self.record.add_words(number, at, "模型说", text, "reply")
            elif payload.get("role") == "user":
                self.injected_skill(text, at, number)
        elif kind == "agent_message":
            self.agent_message(payload, at, number)
        elif kind in ("function_call", "custom_tool_call"):
            self.tool_call(payload, at, number)
        elif kind in ("function_call_output", "custom_tool_call_output"):
            self.old_results[payload.get("call_id")] = (at, number, _output_text(payload.get("output")))

    def injected_skill(self, text, at, number):
        """用户点名后，宿主把 SKILL.md 全文放进对话。和前面点名的那句话对上。"""
        match = SKILL_RE.match(text)
        if not match:
            return
        name, path, content = match.group(1).strip(), match.group(2).strip(), match.group(3)
        base = os.path.dirname(path)
        load = next((item for item in reversed(self.record.skill_loads) if item.name == name and item.text is None), None)
        if load is None:
            load = records.SkillLoad(BY_NAME, name, number, at)
            self.record.skill_loads.append(load)
        load.base, load.text, load.with_frontmatter = base, content, content.lstrip().startswith("---")

    def agent_message(self, payload, at, number):
        """上级派来的任务。正文是加密的，只看得到任务名。"""
        text = "\n".join(str(part.get("text") or "") for part in payload.get("content") or [] if isinstance(part, dict))
        if "Message Type: NEW_TASK" not in text or not self.record.is_subagent or self.own_start:
            return
        own = (self.meta or {}).get("agent_path")
        if own and payload.get("recipient") not in (None, own):
            return
        # 分叉出来的子代理会先抄一遍上级的对话，接到任务之后才是自己的。
        self.own_start = number
        shown = "任务名 %s。任务说明是加密的，记录里看不到" % (payload.get("recipient") or "不明")
        self.task = (number, at, shown)

    def tool_call(self, payload, at, number):
        name = payload.get("name") or ""
        key = payload.get("call_id") or number
        given = payload.get("input") if payload.get("type") == "custom_tool_call" else payload.get("arguments")
        given = given if isinstance(given, str) else json.dumps(given, ensure_ascii=False)
        if name == "exec":
            self.old_calls.append((key, number, at, commands_in_javascript(given), given))
        elif name in ("exec_command", "shell", "shell_command"):
            arguments = _json_object(given)
            command = arguments.get("cmd") or arguments.get("command")
            self.old_calls.append((key, number, at, [(_command_text(command), arguments.get("workdir"))] if command else [], given))
        elif name != "apply_patch":     # 改文件另有 FileChange 一行
            kind = TOOL_KINDS.get(name, records.OTHER)
            if kind == records.ASK:
                asked = _json_object(given).get("questions")
                self.questions[key] = {item.get("id"): str(item.get("question") or "")
                                       for item in (asked if isinstance(asked, list) else []) if isinstance(item, dict)}
            self.record.add_call(key, records.ToolCall(kind, name, number, at, detail=_readable(given),
                                                       activity=WAITING_TOOLS.get(name)))

    def finish(self):
        record = self.record
        if not self.has_commands:
            self.add_old_commands()
        for key in list(record.calls):
            if key in self.old_results and not record.calls[key].has_result:
                at, number, output = self.old_results[key]
                record.add_result(key, at, number, output)
                if key in self.questions:
                    self.add_answers(self.questions[key], at, number, output)
        if not self.has_records:
            for number, usage in self.counts:
                self.usage(number, number, usage)
        if self.own_start:
            self.drop_copied()
        self.note_missing()
        return record.finish()

    def add_answers(self, questions, at, number, output):
        """用户在提问里选的，每个问题列成一步。没问成的只列原文，不说成用户的回答。"""
        given = _json_object(output).get("answers")
        found = False
        for key, answer in (given if isinstance(given, dict) else {}).items():
            chosen = answer.get("answers") if isinstance(answer, dict) else None
            words = "；".join(str(item) for item in (chosen if isinstance(chosen, list) else []) if str(item).strip())
            if words:
                found = True
                self.record.add_words(number, at, records.ANSWERED, "问：%s 答：%s" % (records.excerpt(questions.get(key) or key), words))
        if not found:
            self.record.add_words(number, at, "提问的结果", output)

    def add_old_commands(self):
        for key, number, at, commands, given in self.old_calls:
            if not commands:
                if "exec_command" in given:
                    self.record.add_call(key, records.ToolCall(records.OTHER, "exec", number, at, detail=given, unreadable=given))
                continue
            for index, (command, folder) in enumerate(commands):
                own = key if index == 0 else "%s#%d" % (key, index)
                self.record.add_call(own, records.ToolCall(records.SHELL, "exec_command", number, at, message=key,
                                                           command=command, cwd=folder or self.cwd))
                if key in self.old_results:
                    ended, line, output = self.old_results[key]
                    exited = EXITED_RE.search(output[:400])
                    code = int(exited.group(1)) if exited and len(commands) == 1 else None
                    # 几条命令共用一份输出，分不清是谁打印的。
                    self.record.add_result(own, ended, line, OUTPUT_HEADER_RE.sub("", output, count=1),
                                           None if code is None else code != 0, code)

    def drop_copied(self):
        """去掉从上级抄来的内容，只留子代理自己的。"""
        record, first = self.record, self.own_start
        record.calls = {key: call for key, call in record.calls.items() if call.line >= first}
        record.events = [event for event in record.events if event.line >= first]
        record.steps = [step for step in record.steps if step.line >= first]
        record.utterances = [item for item in record.utterances if item.line >= first]
        record.skill_loads = [load for load in record.skill_loads if load.line >= first]
        record.usage = {key: usage for key, usage in record.usage.items() if record.message_lines[key] >= first}
        number, at, shown = self.task
        record.add_words(number, at, "任务说明", shown, "user")
        record.utterances.append(records.Utterance(number, at, shown, True, True, speaker="任务说明"))

    def note_missing(self):
        missing = self.record.missing
        missing.append("模型思考的内容（加密，只有少数带摘要）")
        if self.record.is_subagent:
            missing.append("派给子代理的任务说明（加密）")
        if not self.has_commands and self.old_calls:
            missing.append("每条命令单独的输出和退出码（旧版本，几条命令共用一份输出）")


def commands_in_javascript(source):
    """旧版本的 exec 参数是一段 JavaScript，从里面找出 exec_command 跑的命令：[(命令, 目录)]。
    命令写成变量的看不出来，有一处看不出就全部不要，免得漏报。"""
    found = []
    for match in re.finditer(r"\bexec_command\s*\(\s*\{", source):
        body = _braces_from(source, match.end() - 1)
        command = _javascript_string(body, "cmd")
        if command is None:
            return []
        found.append((command, _javascript_string(body, "workdir")))
    return found


def _braces_from(source, start):
    depth, quote, index = 0, None, start
    while index < len(source):
        char = source[index]
        if quote:
            if char == "\\":
                index += 1
            elif char == quote:
                quote = None
        elif char in "\"'`":
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                break
        index += 1
    return source[start:index + 1]


def _javascript_string(body, key):
    match = re.search(r"""(?:[{,]\s*)["']?%s["']?\s*:\s*("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|`(?:[^`\\]|\\.)*`)""" % key, body, re.S)
    if not match:
        return None
    raw = match.group(1)
    if raw[0] == '"':
        try:
            return json.loads(raw, strict=False)
        except ValueError:
            pass
    text = re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t", "r": "\r"}.get(m.group(1), m.group(1)), raw[1:-1], flags=re.S)
    return re.sub(r"\$\{[^}]*\}", shell.UNKNOWN, text) if raw[0] == "`" else text


def _command_text(command):
    """['/bin/zsh', '-lc', '命令'] 取里面的命令。"""
    if isinstance(command, str):
        return command
    if not isinstance(command, list):
        return ""
    parts = [str(part) for part in command]
    if len(parts) == 3 and os.path.basename(parts[0]) in ("zsh", "bash", "sh") and re.match(r"^-l?i?c$", parts[1]):
        return parts[2]
    return " ".join(shlex.quote(part) for part in parts)


def _local_path(value):
    if not isinstance(value, str):
        return None
    return unquote(urlparse(value).path) if value.startswith("file://") else value


def _changed_text(change):
    if not isinstance(change, dict):
        return ""
    if change.get("content"):
        return str(change["content"])
    lines = str(change.get("unified_diff") or "").split("\n")
    return "\n".join(line[1:] for line in lines if line.startswith("+"))


def _output_text(output):
    if isinstance(output, list):
        return "\n".join(str(part.get("text") or "") for part in output if isinstance(part, dict))
    return str(output or "")


def _json_object(text):
    try:
        value = json.loads(text)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _readable(text):
    """发给别的代理的话是加密的一长串，不原样列出来。"""
    return re.sub(r"gAAAA[\w=-]{40,}", "（加密）", text)
