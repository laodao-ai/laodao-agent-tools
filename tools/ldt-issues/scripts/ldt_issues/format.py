"""Issues 文件头只接受逐行的「键: JSON 值」，正文原样保留。"""
from datetime import datetime, timezone
import json
import re
from uuid import UUID


REQUIRED = ("id", "created_at", "origin", "kind", "title", "status")
OPTIONAL_TEXT = ("category", "priority", "component", "source", "detected_commit", "legacy_id")
DATES = ("discovered_at", "occurred_at")
LABELS = ("rules", "tasks", "commits")
CLOSURE = ("closed_at", "resolution", "evidence", "reason")
FIELDS = REQUIRED + OPTIONAL_TEXT + DATES + LABELS + ("relations", "history") + CLOSURE
PREFIX = {"bug": "B", "todo": "T"}
RELATIONS = ("related", "blocked-by", "duplicate-of")
UTC = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
HEADER = re.compile(r"\A---\r?\n(.*?)^---(?:\r?\n|\Z)", re.MULTILINE | re.DOTALL)
INVALID_TEXT = re.compile(r"[\x00-\x08\x0a-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff\ufffe\uffff]")


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def valid_uuid(value) -> bool:
    if not isinstance(value, str) or len(value) != 36:
        return False
    try:
        parsed = UUID(value)
    except ValueError:
        return False
    return parsed.version == 4 and str(parsed) == value


def validate_project(value) -> None:
    if not isinstance(value, str) or not re.fullmatch(r"[\w./-]+", value) or any(
            part in ("", ".", "..") for part in value.split("/")):
        raise ValueError("项目标识只允许字母、数字、点、下划线、斜杠和连字符，不能包含空段、. 或 .. 路径段")


def _text(key, value):
    if not isinstance(value, str) or not value.strip() or INVALID_TEXT.search(value):
        raise ValueError(f"{key} 必须是非空单行文本")


def _date(key, value):
    if not isinstance(value, str) or not UTC.fullmatch(value):
        raise ValueError(f"{key} 必须为 UTC 时间 YYYY-MM-DDTHH:MM:SSZ")
    try:
        datetime.fromisoformat(value[:-1])
    except ValueError:
        raise ValueError(f"{key} 日期或时间无效") from None


def filename(data: dict) -> str:
    if not isinstance(data, dict) or not valid_uuid(data.get("id")):
        raise ValueError("id 必须是带连字符的小写 UUID v4")
    _date("created_at", data.get("created_at"))
    kind = data.get("kind")
    if kind not in ("bug", "todo"):
        raise ValueError("kind 只允许 bug 或 todo")
    stamp = data["created_at"].replace("-", "").replace(":", "").replace("T", "-")
    return f"{PREFIX[kind]}-{stamp}-{data['id']}.md"


def accepted_filenames(data: dict) -> tuple[str, str]:
    """旧仓的文件名在类型和日期之间没有连字符。写入时只用新格式。"""
    name = filename(data)
    return name, name.replace("-", "", 1)


def _collections(data):
    for field in LABELS + ("relations", "history"):
        if field in data and not isinstance(data[field], list):
            raise ValueError(f"{field} 必须是数组")
    for key in LABELS:
        values = data.get(key, [])
        for value in values:
            _text(key, value)
        if len(values) != len(set(values)):
            raise ValueError(f"{key} 包含重复项")

    seen = set()
    for link in data.get("relations", []):
        if not isinstance(link, dict) or link.keys() != {"type", "project", "issue"}:
            raise ValueError("relations 每项须包含且仅包含 type、project、issue")
        if link["type"] not in RELATIONS:
            raise ValueError("未知的关联类型")
        validate_project(link["project"])
        if not valid_uuid(link["issue"]) or link["issue"] == data["id"]:
            raise ValueError("关联目标必须是其他问题的完整小写 UUID v4")
        ref = (link["type"], link["project"], link["issue"])
        if ref in seen:
            raise ValueError("relations 包含重复项")
        seen.add(ref)

    for entry in data.get("history", []):
        if not isinstance(entry, dict) or entry.keys() != {"at", "action", "note"}:
            raise ValueError("history 每项须包含且仅包含 at、action、note")
        _date("history.at", entry["at"])
        _text("history.action", entry["action"])
        _text("history.note", entry["note"])


def _closure(data):
    if data["status"] != "closed":
        if any(key in data for key in CLOSURE):
            raise ValueError("未关闭的问题不能包含关闭字段")
        return
    _date("closed_at", data.get("closed_at"))
    if data["closed_at"] < data["created_at"]:
        raise ValueError("关闭时间不能早于登记时间")
    for key in ("resolution", "evidence", "reason"):
        if key in data:
            _text(key, data[key])
    success = "fixed" if data["kind"] == "bug" else "done"
    resolution = data.get("resolution")
    if resolution in (success, "already-resolved"):
        if "evidence" not in data:
            raise ValueError("解决问题须提供 evidence")
    elif resolution in ("rejected", "duplicate", "invalid"):
        if "reason" not in data:
            raise ValueError("关闭问题须提供 reason")
        if resolution == "duplicate" and not any(r["type"] == "duplicate-of" for r in data.get("relations", [])):
            raise ValueError("重复问题须有 duplicate-of 关联")
    else:
        raise ValueError(f"{data['kind']} 的 resolution 缺失或不合法")


def validate(data: dict) -> None:
    if not isinstance(data, dict):
        raise ValueError("文件头必须是键值映射")
    for key in data:
        if key not in FIELDS:
            raise ValueError(f"未知字段 {key!r}")
    for key in REQUIRED:
        if key not in data:
            raise ValueError(f"缺少必填字段 {key}")
    filename(data)
    validate_project(data["origin"])
    if data["status"] not in ("pending", "confirmed", "closed"):
        raise ValueError("status 只允许 pending、confirmed 或 closed")
    for key in ("title",) + OPTIONAL_TEXT:
        if key in data:
            _text(key, data[key])
    if "priority" in data and data["priority"] not in ("P0", "P1", "P2", "P3"):
        raise ValueError("priority 只允许 P0 到 P3")
    for key in DATES:
        if key in data:
            _date(key, data[key])
    _collections(data)
    _closure(data)


def encode(data: dict, body: str) -> str:
    validate(data)
    if not isinstance(body, str):
        raise ValueError("正文必须是文本")
    lines = [key + ": " + json.dumps(data[key], ensure_ascii=False) for key in FIELDS if key in data]
    return "---\n" + "\n".join(lines) + "\n---\n" + body


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("JSON 对象中有重复字段")
    return result


def decode(text: str) -> tuple[dict, str]:
    match = HEADER.match(text) if isinstance(text, str) else None
    if not match:
        raise ValueError("文件头必须从第一行开始，用两行 --- 包围")
    data = {}
    # splitlines 还会接受垂直制表符等分隔符，把一行误读成两个字段。
    header = match[1].replace("\r\n", "\n").removesuffix("\n")
    for number, line in enumerate(header.split("\n"), 2):
        key, sep, value = line.partition(": ")
        if not sep or not key or INVALID_TEXT.search(line):
            raise ValueError(f"第 {number} 行应为「键: JSON 值」")
        if key in data:
            raise ValueError(f"第 {number} 行字段 {key!r} 重复")
        try:
            data[key] = json.loads(value, object_pairs_hook=_unique)
        except (ValueError, RecursionError) as exc:
            raise ValueError(f"第 {number} 行的 JSON 值无效或含重复字段") from exc
    validate(data)
    return data, text[match.end():]
