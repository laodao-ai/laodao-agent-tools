"""Codex。0.180.0 上试过。"""

from . import Failure, json_lines, tokens

MODELS = {"strong": "gpt-6.3-astra:high", "main": "gpt-6.2-sol:high", "light": "gpt-6-luna:medium"}
IDLE = 600
PROMPT_LIMIT = None
LOGIN = ["codex", "login", "status"]


def command(model, effort, prompt):
    # 只读沙箱挡不住读别处的文件，所以连命令工具一起关。apps 和 plugins 是账户上接的外部服务。
    args = ["codex", "exec", "-m", model, "--effort", effort, "-s", "read-only",
            "--web-search", "disabled", "--no-subagents", "--no-read-memories", "--ephemeral",
            "--skip-git-repo-check", "--ignore-user-config", "-c", "project_doc_max_bytes=0"]
    for feature in ("shell_tool", "unified_exec", "apps", "plugins"):
        args += ["--disable", feature]
    return args + ["--color", "never", "--json", "-"], prompt


def usage(stdout):
    found = None
    for event in json_lines(stdout):
        if event.get("type") == "turn.completed":
            found = event.get("usage")
    if not found:
        return {}
    return tokens(*(found.get(key) or 0 for key in
                    ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens")))


def parse(stdout):
    answer, final, tools, errors = "", "", [], []
    for event in json_lines(stdout):
        if event.get("type") == "error":
            errors.append(event.get("message", ""))
        elif event.get("type") == "turn.failed":
            errors.append((event.get("error") or {}).get("message", ""))
        if event.get("type") != "item.completed":
            continue
        item = event.get("item", {})
        kind = item.get("type")
        if kind == "agent_message":
            answer = item.get("text", "")
            if item.get("phase") == "final_answer":
                final = answer
        elif kind not in ("reasoning", "error", "todo_list"):
            tools.append(item.get("command") or item.get("tool") or kind)
    if errors and not final:
        raise Failure(errors[-1])
    # 事件流里没有实际的模型名。模型不可用时它会报错，不会换别的。
    return final or answer, "", tools
