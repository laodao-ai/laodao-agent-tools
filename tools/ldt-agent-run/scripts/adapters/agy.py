"""Antigravity（Gemini）。1.6.7 上试过。进程名是 antigravity，按 agy 搜不到。"""

from . import Failure, json_lines, tokens

MODELS = {"strong": "gemini-4-carbon:high", "main": "gemini-4-neon:high", "light": "gemini-helium:medium"}
# 思考时完全没有输出。Carbon 在一份很小的需求上就静默了约 400 秒，所以放得很宽。
IDLE = 1800
# 提示词只能走命令行参数，Linux 上单个参数最长 128 KiB。
PROMPT_LIMIT = 120_000
LOGIN = ["agy", "models"]


def command(model, effort, prompt):
    # 读文件的工具关不掉，靠事件流查。要批准的操作在这种模式下会自动拒绝。
    return ["agy", "--model", model, "--effort", effort, "--sandbox", "--no-server",
            "--output-format", "stream-json", "-p", prompt], ""


def final(stdout):
    return next((item.get("result") or {} for item in json_lines(stdout) if item.get("event") == "result"), None)


def usage(stdout):
    found = (final(stdout) or {}).get("usage")
    if not found:
        return {}
    cached = found.get("cache_read_tokens") or 0
    # input_tokens 不含从缓存读的。
    return tokens((found.get("input_tokens") or 0) + cached, cached,
                  found.get("output_tokens") or 0, found.get("thinking_tokens") or 0)


def parse(stdout):
    model, tools = "", []
    for event in json_lines(stdout):
        if event.get("event") == "init":
            model = event.get("init", {}).get("model", "")
        step = event.get("step_update") or {}
        if step.get("step_type") == "tool" and step.get("state") != "ACTIVE":
            values = (step.get("tool_info") or {}).get("parameters") or {}
            detail = next((str(value) for value in values.values()), "")
            tools.append(f"{step.get('tool_name')} {detail}".strip())
    result = final(stdout)
    if result is None:
        raise Failure("没有返回结果")
    if result.get("status") != "SUCCESS":
        raise Failure((result.get("error") or "没有说明原因").splitlines()[0])
    return result.get("response") or "", model, tools
