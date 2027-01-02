"""支持哪些 Agent 的记录。加一种 Agent：写一个读记录的模块，加进 READERS，再在 runs.py 的
DIRECTORY_OPTIONS 里写上指定记录目录的参数名。

读记录的模块要有：
  KEY、NAME                 参数里用的名字、给人看的名字
  DEFAULT_DIR、find_files    记录缺省在哪，怎么列出每一份，哪些读不了
  recognizes(row)           给一行解析好的 JSON，认不认得是自家的
  is_old_format(path)       是不是已经不支持的旧格式
  read(path, rows=None)     读成 records.Record
  speech(rows)              取出用户亲口说的话
  USE_MARKS、CONTEXT_MARKS、SPEECH_MARKS、keep_speech、has_no_speech、READ_WHOLE_FILE、TIME_MARK
                            在大量记录里粗筛时用
  RESULT_MARKS              按行筛选时，按调用 ID 补读工具返回
  LIST_MARKS、skill_lists(rows)
                            记录里列出可用 Skill 的那几行怎么认，每次列了哪些。记录里不写的，LIST_MARKS 留空
  session_of、SESSION_VARIABLE  会话的标识，和标出当前会话的环境变量
"""
import json
import os

import checkup.records.antigravity as antigravity
import checkup.records.claude as claude
import checkup.records.codex as codex
import checkup.base.files as files

# 开头几行可能看不出是哪家，例如 Claude Code 的 file-history-snapshot。
LINES_TO_RECOGNIZE = 20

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


def reader_of(path):
    """看开头几行认出是哪家的记录。认不出时返回 None。"""
    for text in files.first_lines(path, LINES_TO_RECOGNIZE):
        try:
            row = json.loads(text)
        except ValueError:
            # 坏了的，按缺省的一家读，坏行会报出来。
            if text.strip():
                return claude
            continue
        reader = next((reader for reader in READERS if isinstance(row, dict) and reader.recognizes(row)), None)
        if reader:
            return reader
    return None


def is_event_stream(path):
    """是不是 Claude Code 的 stream-json 输出，评测的 tracePath 就是这种。样子和会话记录很像，第一行是 init。"""
    try:
        row = json.loads("".join(files.first_lines(path, 1)))
    except ValueError:
        return False
    return isinstance(row, dict) and row.get("type") == "system" and row.get("subtype") == "init"


def unsupported_here(home="~"):
    """本机有记录但读不了的 Agent：[(名字, 目录, 份数)]。"""
    found = []
    for name, folder, suffixes in UNSUPPORTED:
        path = os.path.expanduser(folder.replace("~", home, 1))
        count = sum(file.endswith(suffixes) for _, _, names in os.walk(path) for file in names)
        if count:
            found.append((name, folder, count))
    return found
