"""读 Claude Code 的会话记录。每份是一个 .jsonl，子代理的记录在会话目录的 subagents/ 下。"""
import json
import os
import re

import checkup.base.files as files
import checkup.records.records as records

KEY = "claude-code"
NAME = "Claude Code"
DEFAULT_DIR = "~/.claude/projects"
TIME_MARK = b'"timestamp"'
# 含 Skill 名的行里，带这些标记的才可能是在用它。
USE_MARKS = (b'"tool_use"', b"Base directory for this skill", b"<command-name>")
CONTEXT_MARKS = ()
RESULT_MARKS = (b'"tool_result"',)
SPEECH_MARKS = (b'"user"', b'"queued_command"')
# 宿主告诉模型有哪些 Skill 可用的那几行。
LIST_MARKS = (b'"skill_listing"',)
READ_WHOLE_FILE = False
SESSION_VARIABLE = "CLAUDE_CODE_SESSION_ID"

BY_TOOL = "Skill 工具"
BY_SLASH = "斜杠命令"
BY_HOST = "宿主载入"

TOOL_KINDS = {
    "Bash": records.SHELL, "Read": records.READ, "NotebookRead": records.READ, "Glob": records.LIST, "LS": records.LIST,
    "Write": records.WRITE, "Edit": records.WRITE, "MultiEdit": records.WRITE, "NotebookEdit": records.WRITE,
    "Skill": records.SKILL, "Agent": records.AGENT, "Task": records.AGENT, "AskUserQuestion": records.ASK,
    "ExitPlanMode": records.ASK,
}
SKILL_BASE_RE = re.compile(r"^Base directory for this skill: (.+)$", re.M)
EXIT_CODE_RE = re.compile(r"^Exit code (\d+)")
COMMAND_NAME_RE = re.compile(r"<command-name>/?([^<]+)</command-name>")
COORDINATOR_PREFIX_RE = re.compile(r"^The coordinator sent a message while you were working:\s*")
COORDINATOR_SUFFIX_RE = re.compile(r"\s*Address this before completing your current task\.\s*$")
INTERRUPTED = "[Request interrupted"
NOT_SPOKEN = ("<local-command", "<task-notification", "<system-reminder", "<bash-", INTERRUPTED)


# ── 记录在哪 ───────────────────────────────────────────

def find_files(directory, cannot_read):
    """返回 (记录的路径, 读不了的说明)。"""
    found = []
    for folder, folders, names in os.walk(directory, onerror=cannot_read):
        folders.sort()
        found += [os.path.join(folder, name) for name in sorted(names) if name.endswith(".jsonl")]
    return found, []


def recognizes(row):
    return row.get("type") in ("user", "assistant", "attachment", "summary", "system") or "sessionId" in row


def session_of(path):
    return os.path.basename(path)[:-len(".jsonl")]


def has_no_speech(path):
    """子代理的记录里没有用户说话。"""
    return os.path.basename(os.path.dirname(path)) == "subagents"


def keep_speech(line):
    return b'"tool_result"' not in line


def is_old_format(path):
    return False


def skill_lists(rows):
    """宿主每次给出可用清单时，清单里有哪些 Skill：[(行号, {名字})]。后来的只写新增的，和前面的合起来。"""
    found, names = [], set()
    for number, text in rows:
        try:
            given = json.loads(text).get("attachment")
        except (ValueError, AttributeError):
            continue
        if isinstance(given, dict) and given.get("type") == "skill_listing" and isinstance(given.get("names"), list):
            names = (set() if given.get("isInitial") else names) | {str(name) for name in given["names"]}
            found.append((number, names))
    return found


# ── 用户说的话 ──────────────────────────────────────────

def speech(rows):
    """从 [(行号, 文字)] 里取出用户亲口说的话：[(去重用的键, Utterance)]。"""
    parsed = []
    for number, text in rows:
        try:
            row = json.loads(text)
        except ValueError:
            continue
        if isinstance(row, dict):
            parsed.append((number, row))
    has_origin = any(_origin_kind(row) is not None for _, row in parsed)
    found = [(row.get("uuid"), _utterance(row, number, has_origin)) for number, row in parsed]
    return [(key, item) for key, item in found if item and not item.is_task]


def _utterance(row, number, has_origin):
    """这一行是用户亲口说的话，或派活方给子代理的话时，返回 Utterance，否则返回 None。

    新版本的记录用 origin.kind 标出是不是人说的。整份记录都没有这个字段的是旧版本，
    只能靠排除：系统插入的、压缩后的摘要、本地命令的回显都不算。"""
    at = records.parse_time(row.get("timestamp"))
    attachment = row.get("attachment")
    if row.get("type") == "attachment" and isinstance(attachment, dict):
        if attachment.get("type") != "queued_command" or _origin_kind(attachment) != "human" or row.get("isSidechain"):
            return None
        return records.Utterance(number, at, plain_text(attachment.get("prompt")), False, False)
    if row.get("type") != "user" or not isinstance(row.get("message"), dict):
        return None
    content = row["message"].get("content")
    if _origin_kind(row) == "coordinator":
        text = COORDINATOR_SUFFIX_RE.sub("", COORDINATOR_PREFIX_RE.sub("", plain_text(content)))
        return records.Utterance(number, at, text, True, True, speaker="派活方") if text.strip() else None
    if row.get("isMeta") or row.get("isCompactSummary"):
        return None
    if isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
        return None
    text = plain_text(content)
    if not text.strip():
        return None
    if row.get("isSidechain"):
        return records.Utterance(number, at, text, True, True, speaker="任务说明")
    if has_origin:
        if _origin_kind(row) != "human":
            return None
    elif text.lstrip().startswith(NOT_SPOKEN):
        return None
    return records.Utterance(number, at, command_as_typed(text), True, False,
                             row.get("promptSource") == "suggestion_accepted")


def _origin_kind(holder):
    origin = holder.get("origin")
    return origin.get("kind") if isinstance(origin, dict) else None


def plain_text(content):
    if isinstance(content, str):
        return content
    parts = content if isinstance(content, list) else []
    return "\n".join(str(b.get("text") or "") for b in parts if isinstance(b, dict) and b.get("type") == "text")


def command_as_typed(text):
    """斜杠命令在记录里是一段标签，还原成用户打的样子。"""
    name = COMMAND_NAME_RE.search(text)
    if not name:
        return text
    arguments = re.search(r"<command-args>(.*?)</command-args>", text, re.S)
    return ("/" + name.group(1).strip().lstrip("/") + " " + (arguments.group(1).strip() if arguments else "")).strip()


# ── 整份记录 ───────────────────────────────────────────

def read(path, rows=None):
    """rows 是 [(行号, 一行文字)]，只给挑出来的行时用。不给就读整个文件。"""
    return _Reader(path).read(files.text_lines(path) if rows is None else rows)


class _Reader:
    def __init__(self, path):
        self.record = records.Record(path, NAME)
        self.record.session = session_of(path)
        if has_no_speech(path):
            self.record.is_subagent = True
            self.record.parent = os.path.basename(os.path.dirname(os.path.dirname(path)))
        self.has_origin = False
        self.utterance_rows = []
        self.injected = []       # 宿主放进对话的 Skill 正文：(目录, 行号, 时间, 正文, 哪次调用)
        self.slashes = []        # 斜杠命令：(名字, 行号, 时间)
        self.questions = {}      # 弹出的提问：{哪次调用: [问题]}
        self.replies = []        # 提问得到的结果：(行号, 时间, 哪次调用, 文字, 按问题分好的回答或 None)

    def read(self, rows):
        seen = set()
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
            if row.get("type") == "attachment":
                self.keep_utterance_row(row, number)
                continue
            if row.get("type") not in ("assistant", "user") or not isinstance(row.get("message"), dict):
                continue
            # 续接的会话会把旧的行再写一遍。
            if row.get("uuid") and row["uuid"] in seen:
                continue
            seen.add(row.get("uuid"))
            self.record.row_ids[number] = row.get("uuid")
            self.record.is_subagent = self.record.is_subagent or bool(row.get("isSidechain"))
            if row["type"] == "assistant":
                self.assistant_row(row, number)
            else:
                self.user_row(row, number)
        self.add_loads()
        self.add_utterances()
        self.add_answers()
        return self.record.finish()

    def keep_utterance_row(self, row, number):
        """先留着，整份读完、知道有没有 origin 字段之后再判断是不是用户说的。"""
        self.has_origin = self.has_origin or _origin_kind(row) is not None
        self.utterance_rows.append((number, row))

    def assistant_row(self, row, number):
        at = records.parse_time(row.get("timestamp"))
        message = row["message"]
        key = message.get("id") or number
        usage = message.get("usage")
        if isinstance(usage, dict):
            self.record.add_usage(key, number, usage.get("output_tokens") or 0, usage.get("input_tokens") or 0,
                                  usage.get("cache_read_input_tokens") or 0, usage.get("cache_creation_input_tokens") or 0)
            if message.get("model") and message["model"] != "<synthetic>":
                self.record.models.add(message["model"])
        for block in _blocks(message.get("content")):
            kind = block.get("type")
            if kind == "tool_use" and block.get("id") not in self.record.calls:
                call = _tool_call(block, row.get("cwd"), number, at, key)
                self.record.add_call(block.get("id"), call)
                if call.kind == records.ASK:
                    self.questions[block.get("id")] = _questions(block.get("input"))
            elif kind in ("thinking", "redacted_thinking"):
                self.record.add_words(number, at, "模型的思考", block.get("thinking"), "thinking")
            elif kind == "text":
                self.record.add_words(number, at, "模型说", block.get("text"), "reply")

    def user_row(self, row, number):
        self.keep_utterance_row(row, number)
        at = records.parse_time(row.get("timestamp"))
        for block in _blocks(row["message"].get("content")):
            if block.get("type") == "tool_result":
                self.tool_result(block, at, number, row.get("toolUseResult"))
                continue
            text = str(block.get("text") or "")
            if row.get("isMeta"):
                for base in SKILL_BASE_RE.findall(text)[:1]:
                    body = SKILL_BASE_RE.sub("", text, count=1)
                    self.injected.append((base.strip(), number, at, body, row.get("sourceToolUseID")))
                self.record.add_event(at, "note", number)
                continue
            self.slashes += [(name.strip(), number, at) for name in COMMAND_NAME_RE.findall(text)[:1]]
            if text.startswith(INTERRUPTED):
                self.record.interrupted.append(number)
            speaker = "任务说明" if row.get("isSidechain") else "用户说"
            if _origin_kind(row) not in (None, "human") or text.lstrip().startswith(NOT_SPOKEN[:2]):
                speaker = "系统消息"
            self.record.add_words(number, at, speaker, text, "user")

    def tool_result(self, block, at, number, structured):
        """structured 是宿主另存的一份分好字段的结果，不是每种工具都有。"""
        content = block.get("content")
        parts = [part for part in (content if isinstance(content, list) else [{"type": "text", "text": content or ""}])
                 if isinstance(part, dict)]
        output = "\n".join(str(part.get("text") or "") for part in parts if part.get("type") == "text")
        failed = bool(block.get("is_error"))
        code = EXIT_CODE_RE.match(output) if failed else None
        call = self.record.calls.get(block.get("tool_use_id"))
        if call and call.kind == records.ASK and not call.has_result:
            answers = structured.get("answers") if isinstance(structured, dict) else None
            self.replies.append((number, at, block.get("tool_use_id"), output, answers if isinstance(answers, dict) else None))
        file_text = None
        if call and call.kind == records.READ:
            file_text = "\n".join(records.LINE_NUMBER_RE.sub("", line) for line in output.split("\n") if records.LINE_NUMBER_RE.match(line))
        self.record.add_result(block.get("tool_use_id"), at, number, output, failed,
                               int(code.group(1)) if code else None,
                               any(part.get("type") == "image" for part in parts), file_text)

    def add_loads(self):
        """把载入的正文和触发它的调用或斜杠命令对上。"""
        record = self.record
        matched_calls, matched_slashes = set(), set()
        for base, line, at, text, source in self.injected:
            name = os.path.basename(os.path.normpath(base))
            if source is None:
                # 有的记录没写是哪次调用载入的，就取前面最近一次还没对上的。
                source = next((key for key, call in reversed(list(record.calls.items()))
                               if call.kind == records.SKILL and key not in matched_calls and call.line < line
                               and not call.failed and _short(call.skill) == name), None)
            call = record.calls.get(source)
            slash = next((item for item in reversed(self.slashes)
                          if item[1] < line and item[1] not in matched_slashes and _short(item[0]) == name), None)
            if call is not None and call.kind == records.SKILL:
                matched_calls.add(source)
                status = "failed" if call.failed else "loaded" if call.has_result or text.strip() else "unknown"
                record.skill_loads.append(records.SkillLoad(BY_TOOL, call.skill or name, call.line, call.at,
                                                             base, text, status=status, call_id=source))
            elif slash is not None:
                matched_slashes.add(slash[1])
                record.skill_loads.append(records.SkillLoad(BY_SLASH, name, slash[1], slash[2], base, text))
            else:
                record.skill_loads.append(records.SkillLoad(BY_HOST, name, line, at, base, text))
        for key, call in record.calls.items():
            if call.kind != records.SKILL or key in matched_calls:
                continue
            status = {True: "loaded", False: "failed", None: "unknown"}[call.succeeded()]
            record.skill_loads.append(records.SkillLoad(BY_TOOL, call.skill, call.line, call.at,
                                                        status=status, call_id=key))
        record.skill_loads += [records.SkillLoad(BY_SLASH, name, line, at, status="unknown")
                               for name, line, at in self.slashes if line not in matched_slashes]

    def add_utterances(self):
        """派活方的话和途中插进来的话，也放进步骤里。"""
        record = self.record
        record.steps.sort(key=lambda step: step.line)
        for number, row in self.utterance_rows:
            item = _utterance(row, number, self.has_origin)
            if item is None:
                continue
            if item.speaker == "派活方":
                # 上一步是模型的回复，说明它已经停下在等；否则这句话是干活途中来的。
                item.starts_turn = record.last_step_is_words(number)
                record.add_words(number, item.at, "派活方", item.text)
            elif not item.starts_turn:
                record.add_words(number, item.at, "用户插话", item.text)
            record.utterances.append(item)

    def add_answers(self):
        """用户在提问里选的，每个问题列成一步。不放进 utterances：它们不是用户开口，不能用来分段。
        要在 add_utterances 之后做，那里靠上一步是不是说话来判断模型停没停下。"""
        for number, at, key, output, answers in self.replies:
            if self.record.calls[key].failed:
                answers = {}
            elif answers is None:
                answers = _answers_in_text(output, self.questions[key])
            answers = {question: answer for question, answer in answers.items() if str(answer or "").strip()}
            for question, answer in answers.items():
                # 问题先截短，免得把回答挤掉。
                self.record.add_words(number, at, records.ANSWERED, "问：%s 答：%s" % (records.excerpt(question), answer))
            if not answers:
                # 拒绝了，或者写法不认识，只列原文，不说成用户的回答。
                self.record.add_words(number, at, "提问的结果", output)


def _questions(given):
    asked = given.get("questions") if isinstance(given, dict) else None
    return [str(item["question"]) for item in asked if isinstance(item, dict) and item.get("question")] if isinstance(asked, list) else []


def _answers_in_text(output, questions):
    """从给模型看的那段文字里取回答：{问题: 选了什么}。写法是 "问题"="回答", "问题"="回答"，后面跟一句说明。
    问题和回答里都可能有引号，所以按问题的原文找位置，不按引号切。"""
    marks = [(output.find('"%s"="' % question), question) for question in questions]
    marks = sorted(mark for mark in marks if mark[0] >= 0)
    answers = {}
    for index, (at, question) in enumerate(marks):
        end = marks[index + 1][0] if index + 1 < len(marks) else len(output)
        answer = output[at + len(question) + len('""="'):end]
        answers[question] = answer[:answer.rfind('"')]
    return answers


def _blocks(content):
    blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content or []
    return [block for block in blocks if isinstance(block, dict)]


def _short(name):
    return str(name or "").strip().lstrip("/").split(":")[-1]


def _tool_call(block, cwd, line, at, message):
    name = block.get("name", "")
    given = block.get("input") if isinstance(block.get("input"), dict) else {}
    kind = TOOL_KINDS.get(name, records.OTHER)
    if name == "Grep":
        kind = records.SEARCH if given.get("output_mode") == "content" else records.LIST
    path = given.get("file_path") or given.get("notebook_path") or given.get("path")
    partial = "，".join("%s %s" % (key, given[key]) for key in ("offset", "limit", "pattern") if given.get(key))
    return records.ToolCall(
        kind, name, line, at, message=message, cwd=cwd,
        command=str(given.get("command", "")) if kind == records.SHELL else None,
        note=str(given.get("description") or ""), paths=[path] if isinstance(path, str) and path else (),
        partial=partial or None, texts=(given.get("new_string"), given.get("content")),
        skill=str(given.get("skill", "")) if kind == records.SKILL else None,
        detail=json.dumps(given, ensure_ascii=False), background=bool(given.get("run_in_background")))
