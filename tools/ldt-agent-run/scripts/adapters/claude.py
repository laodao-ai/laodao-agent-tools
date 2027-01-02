"""Claude Code。2.1.358 上试过。"""

from . import Failure, json_lines, tokens

MODELS = {"strong": "claude-fable-5-2:high", "main": "claude-opus-5-6:high", "light": "claude-haiku-5-5:medium"}
IDLE = 600
PROMPT_LIMIT = None
LOGIN = ["claude", "auth", "status"]


def command(model, effort, prompt):
    # safe-mode 不读 CLAUDE.md、Skill 和插件，tools 为空就没有任何工具。
    # 用 stream-json 是为了运行中有输出，能看出有没有卡住。
    return ["claude", "-p", "--model", model, "--effort", effort, "--safe-mode", "--tools", "",
            "--no-session-persistence", "--output-format", "stream-json", "--verbose",
            "--include-partial-messages"], prompt


def usage(stdout):
    found = next((item.get("usage") for item in json_lines(stdout) if item.get("type") == "result"), None)
    if not found:
        return {}
    cached = found.get("cache_read_input_tokens") or 0
    # input_tokens 不含缓存的读和写。
    total = (found.get("input_tokens") or 0) + cached + (found.get("cache_creation_input_tokens") or 0)
    thinking = (found.get("output_tokens_details") or {}).get("thinking_tokens") or 0
    return tokens(total, cached, found.get("output_tokens") or 0, thinking)


def parse(stdout):
    data = next((item for item in json_lines(stdout) if item.get("type") == "result"), None)
    if data is None:
        raise Failure("没有返回结果")
    if data.get("is_error"):
        raise Failure(str(data.get("result") or data.get("terminal_reason") or "没有说明原因"))
    return data.get("result") or "", "、".join(data.get("modelUsage") or {}), []
