"""支持哪些 Agent 的记录。加一种 Agent：写一个读记录的模块，加进 READERS。

读记录的模块要有：
  KEY、NAME                 参数里用的名字、给人看的名字
  DEFAULT_DIR、find_files    记录缺省在哪，怎么列出每一份，哪些读不了
  recognizes(row)           给一行解析好的 JSON，认不认得是自家的
  read(path, rows=None)     读成 checkup_records.Record
  speech(rows)              取出用户亲口说的话
  RULE                      凭什么认定一个 Skill 被用上，写进输出
  USE_MARKS、CONTEXT_MARKS、SPEECH_MARKS、keep_speech、has_no_speech、READ_WHOLE_FILE、TIME_MARK
                            在大量记录里粗筛时用
  session_of、SESSION_VARIABLE  会话的标识，和标出当前会话的环境变量
"""
import json
import os

import checkup_antigravity as antigravity
import checkup_claude as claude
import checkup_codex as codex
import checkup_files as files

READERS = (claude, codex, antigravity)
# 本机见过、有会话记录、但还没有模块读的 Agent：名字、目录、记录的后缀。
UNSUPPORTED = (
    ("Qoder CN", "~/.qoder-cn/projects", (".jsonl",)),
    ("Grok Build（原 Cursor）", "~/.cursor/projects", (".jsonl",)),
    ("WorkBuddy", "~/.workbuddy/projects", (".jsonl",)),
    ("CodeBuddy", "~/.codebuddy/projects", (".jsonl",)),
    ("DeepSeek Harness", "~/.dsh/sessions", (".jsonl", ".jsonl.zstd")),
)


def by_key(key):
    return next(reader for reader in READERS if reader.KEY == key)


def by_name(name):
    return next(reader for reader in READERS if reader.NAME == name)


def reader_of(path):
    """看第一行认出是哪家的记录。认不出时返回 None。"""
    text = files.first_line(path)
    try:
        row = json.loads(text)
    except ValueError:
        # 第一行坏了的，按缺省的一家读，坏行会报出来。
        return claude if text.strip() else None
    if not isinstance(row, dict):
        return None
    return next((reader for reader in READERS if reader.recognizes(row)), None)


def unsupported_here(home="~"):
    """本机有记录但读不了的 Agent：[(名字, 目录, 份数)]。"""
    found = []
    for name, folder, suffixes in UNSUPPORTED:
        path = os.path.expanduser(folder.replace("~", home, 1))
        count = sum(file.endswith(suffixes) for _, _, names in os.walk(path) for file in names)
        if count:
            found.append((name, folder, count))
    return found
