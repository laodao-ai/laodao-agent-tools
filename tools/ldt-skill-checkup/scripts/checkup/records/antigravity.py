"""读 Antigravity 的会话记录：brain/<会话>/.system_generated/logs/transcript_full.jsonl。

一行是一步，按 step_index 排。模型的一步是 PLANNER_RESPONSE，里面带着要调的工具；
每个工具的结果是后面的一行 GENERIC，按顺序一一对应。
会话的原件在 conversations/ 下，是 SQLite 套 protobuf，没有公开的结构说明，不读。
"""
import json
import os
import re

import checkup.base.files as files
import checkup.records.records as records

KEY = "antigravity"
NAME = "Antigravity"
DEFAULT_DIR = "~/.gemini"
TIME_MARK = b'"created_at"'
USE_MARKS = (b'"tool_calls"', b"<SKILL>")
CONTEXT_MARKS = ()
SPEECH_MARKS = (b'"USER_INPUT"',)
# 工具结果靠先后顺序和调用对上，挑几行出来读不准，要读就读整份。
READ_WHOLE_FILE = True
# 记录里不写有哪些 Skill 可用。
LIST_MARKS = ()
SESSION_VARIABLE = None

BY_SLASH = "斜杠命令"
APPS = ("antigravity-cli", "antigravity")
LOGS = os.path.join(".system_generated", "logs")
TOOL_KINDS = {
    "run_command": records.SHELL, "read_file": records.READ, "write_file": records.WRITE, "edit_file": records.WRITE,
    "invoke_subagent": records.AGENT,
}
REQUEST_RE = re.compile(r"<USER_REQUEST>\n?(.*?)\n?</USER_REQUEST>", re.S)
SKILL_RE = re.compile(r"<SKILL>.*?explicitly invoked the \(([^)]+)\) skill.*?The path to the skill file is:\s*(\S+/SKILL\.md)\s*"
                      r"Here are its contents:\n(.*?)(?:</SKILL>|\Z)", re.S)
MESSAGE_RE = re.compile(r"\[Message\] timestamp=\S+ sender=(\S+) .*?content=(.*?)(?:\n</SYSTEM_MESSAGE>|\Z)", re.S)
CREATED_RE = re.compile(r"^Created At: (\S+)\n", re.M)
COMPLETED_RE = re.compile(r"^Completed At: (\S+)\n?", re.M)
HEADER_RE = re.compile(r"\A(?:(?:Created At|Completed At): \S+\n?)+")
SHOWING_RE = re.compile(r"\AShowing lines (\d+)-(\d+) of (\d+)\n")
COMMAND_HEADER_RE = re.compile(r"\ACommand exited with code \d+\.\s*(?:Command output:\n)?")
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f-]{27}$")


# ── 记录在哪 ───────────────────────────────────────────

def find_files(directory, cannot_read):
    found, unreadable = [], []

    def in_scope(path):
        if records.within_directory(directory, path):
            return True
        unreadable.append("%s 指向查找范围外，未读取" % path)
        return False

    for app in APPS:
        brain = os.path.join(directory, app, "brain")
        sessions = set()
        names = _names(brain, cannot_read) if in_scope(brain) else []
        for session in sorted(names):
            logs = os.path.join(brain, session, LOGS)
            if not in_scope(logs):
                continue
            # full 是全文，另一份把长的内容截短了。
            for name in ("transcript_full.jsonl", "transcript.jsonl"):
                path = os.path.join(logs, name)
                if in_scope(path) and os.path.isfile(path):
                    found.append(path)
                    sessions.add(session)
                    break
        conversations = os.path.join(directory, app, "conversations")
        stored = _names(conversations, cannot_read) if in_scope(conversations) else []
        lost = {os.path.splitext(name)[0] for name in stored if name.endswith((".db", ".pb"))} - sessions
        if lost:
            unreadable.append("%s 下有 %d 份只有 SQLite 或 protobuf 的原件，没有文本记录。要有它的 protobuf 结构说明才能读"
                              % (conversations, len(lost)))
    return found, unreadable


def _names(folder, cannot_read):
    try:
        return os.listdir(folder)
    except FileNotFoundError:
        return []
    except OSError as exc:
        cannot_read(exc)
        return []


def recognizes(row):
    return "step_index" in row and "source" in row


def session_of(path):
    folder = os.path.dirname(os.path.dirname(os.path.dirname(path)))
    return os.path.basename(folder) or os.path.basename(path)


def has_no_speech(path):
    return False


def keep_speech(line):
    return True


def is_old_format(path):
    return False


def skill_lists(rows):
    return []


# ── 用户说的话 ──────────────────────────────────────────

def speech(rows):
    found = []
    for number, text in rows:
        try:
            row = json.loads(text)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("type") == "USER_INPUT":
            words = _request(row)
            if words:
                found.append((None, records.Utterance(number, records.parse_time(row.get("created_at")), words, True, False)))
    return found


def _request(row):
    match = REQUEST_RE.search(str(row.get("content") or ""))
    return match.group(1).strip() if match else ""


# ── 整份记录 ───────────────────────────────────────────

def read(path, rows=None):
    return _Reader(path).read(files.text_lines(path) if rows is None else rows)


class _Reader:
    def __init__(self, path):
        self.record = records.Record(path, NAME)
        self.record.session = session_of(path)
        self.waiting = []       # 还没等到结果的调用，按先后
        self.rows = 0

    def read(self, rows):
        for number, text in rows:
            if not text.strip():
                continue
            try:
                row = json.loads(text)
            except ValueError:
                row = None
            if not isinstance(row, dict):
                self.record.bad_lines.append(number)
                continue
            self.rows += 1
            at = records.parse_time(row.get("created_at"))
            if row.get("type") == "USER_INPUT":
                self.user_input(row, at, number)
            elif row.get("type") == "SYSTEM_MESSAGE":
                self.system_message(row, at, number)
            elif row.get("type") == "GENERIC":
                self.result(row, at, number)
            elif row.get("source") == "MODEL":
                self.model_step(row, at, number)
            self.usage(row, number)
        self.record.missing += ["写入缓存的 token", "命令在哪个目录执行（用相对路径的可能认不出）", "最后一条回复写完的时间",
                                "思考和写命令各花了多久（合在一起，算到发出的第一个工具上）"]
        return self.record.finish()

    def usage(self, row, number):
        if row.get("output_tokens") is None and row.get("input_tokens") is None:
            return
        self.record.add_usage(number, number, row.get("output_tokens") or 0, row.get("input_tokens") or 0,
                              row.get("cache_read_tokens") or 0, None)
        if row.get("model"):
            self.record.models.add(row["model"])

    def user_input(self, row, at, number):
        text = _request(row)
        starts = not self.waiting and self.record.last_step_is_words(number)
        self.waiting = []
        self.record.add_words(number, at, "用户说" if starts else "用户插话", text, "user")
        self.record.utterances.append(records.Utterance(number, at, text, starts, False))
        for name, path, content in SKILL_RE.findall(str(row.get("content") or "")):
            self.record.skill_loads.append(records.SkillLoad(
                BY_SLASH, name, number, at, os.path.dirname(path), content, content.lstrip().startswith("---")))

    def system_message(self, row, at, number):
        """子代理的第一行是上级发来的任务。系统通知和下级的回报只记时间。"""
        match = MESSAGE_RE.search(str(row.get("content") or ""))
        sender, text = match.groups() if match else (None, "")
        if sender and UUID_RE.match(sender) and (self.rows == 1 or sender == self.record.parent):
            first = self.rows == 1
            self.record.is_subagent = True
            self.record.parent = sender
            speaker = "任务说明" if first else "派活方"
            starts = first or self.record.last_step_is_words(number)
            self.record.add_words(number, at, speaker, text, "user")
            self.record.utterances.append(records.Utterance(number, at, text.strip(), starts, True, speaker=speaker))
        else:
            self.record.add_words(number, at, "系统消息", text, "note")

    def model_step(self, row, at, number):
        self.waiting = []
        # 只记了这一步开始的时间。生成花的时间会算到它发出的第一个工具上。
        self.record.add_words(number, at, "模型的思考", row.get("thinking"), "thinking")
        if row.get("content"):
            self.record.add_words(number, at, "模型说", row["content"], "reply")
        for index, given in enumerate(row.get("tool_calls") or []):
            key = "%d#%d" % (number, index)
            self.waiting.append(key)
            self.record.add_call(key, _tool_call(given, number, at))

    def result(self, row, at, number):
        if not self.waiting:
            return
        key = self.waiting.pop(0)
        call = self.record.calls[key]
        content = str(row.get("content") or "").replace("\r\n", "\n")
        created, completed = CREATED_RE.search(content), COMPLETED_RE.search(content)
        started = records.parse_time(created.group(1)) if created else at
        ended = records.parse_time(completed.group(1)) if completed else at
        self.move_start(call, started)
        body = HEADER_RE.sub("", content)
        call.background = row.get("status") == "RUNNING"
        text = None
        showing = SHOWING_RE.match(body)
        if call.kind == records.READ and showing:
            first, last, total = map(int, showing.groups())
            text = body = _without_numbers(body[showing.end():], first)
            call.partial = None if first == 1 and last == total else "第 %d 到 %d 行" % (first, last)
        code, status = row.get("exit_code"), row.get("status")
        if status in ("ERROR", "CANCELED"):
            failed = True
        elif code is not None:
            failed = code != 0
        else:
            # 只有命令有退出码。命令跑完、没写退出码的，DONE 不说明它成了。
            failed = False if status == "DONE" and call.kind != records.SHELL else None
        self.record.add_result(key, ended, number, COMMAND_HEADER_RE.sub("", body), failed, code, file_text=text)

    def move_start(self, call, started):
        """工具真正开始跑的时间写在结果里，拿来替换发出它的那一步的时间。"""
        if started is None:
            return
        call.at = started
        for event in reversed(self.record.events):
            if event.call is call:
                event.at = started
                break
        for step in reversed(self.record.steps):
            if step.call is call:
                step.at = started
                break


def _without_numbers(text, first):
    """有的版本给每行加「行号: 」，有的不加。第一行的号对得上才去掉。"""
    if not text.startswith("%d: " % first):
        return text
    return "\n".join(re.sub(r"^\d+: ?", "", line) for line in text.split("\n"))


def _tool_call(given, line, at):
    name = str(given.get("name") or "")
    arguments = given.get("args") if isinstance(given.get("args"), dict) else {}
    kind = TOOL_KINDS.get(name, records.OTHER)
    path = arguments.get("Path")
    texts = [arguments.get("Content"), arguments.get("Replacement")]
    texts += [edit.get("Replacement") for edit in arguments.get("Edits") or [] if isinstance(edit, dict)]
    if name == "call_mcp_tool":
        name = "%s.%s" % (arguments.get("ServerName"), arguments.get("ToolName"))
    return records.ToolCall(
        kind, name, line, at, message=line, command=str(arguments.get("CommandLine") or "") if kind == records.SHELL else None,
        note=str(arguments.get("toolSummary") or ""), paths=[path] if isinstance(path, str) and path else (), texts=texts,
        partial="一部分" if arguments.get("StartLine") else None, detail=json.dumps(arguments, ensure_ascii=False))
