"""每家一个文件，文件名就是 --agent 里用的名字。加一家的做法见 references/add-agent.md。"""

import importlib
import json
from pathlib import Path


class Failure(Exception):
    """这一家没有给出可用的答案。文字会原样告诉用户。"""


def json_lines(text):
    for line in text.splitlines():
        if line.startswith("{"):
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def tokens(total_input, cached_input, output, thinking):
    """各家的算法不同，由各自的文件换算成：输入含缓存，输出含思考。"""
    return {"input": total_input, "cached_input": cached_input, "output": output, "thinking": thinking}


def load_all():
    names = sorted(path.stem for path in Path(__file__).parent.glob("*.py") if path.stem != "__init__")
    return {name: importlib.import_module(f"{__name__}.{name}") for name in names}
