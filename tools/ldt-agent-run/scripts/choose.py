"""定这次用哪几家、哪个模型、什么强度。

先找到要用哪几家，写法是 名字[:档位或模型[:强度]]，不写档位就是 main。找的顺序：
  命令行 --agent → 项目里这个 Skill → 全局里这个 Skill → Skill 的建议 --suggest
  → 项目的 default → 全局的 default → 三家
再把档位换成模型：项目的 models → 全局的 models → adapters/ 里自带的。
"""

import json
from pathlib import Path

from adapters import Failure

TIERS = ("strong", "main", "light")
BUILT_IN = ["claude", "codex", "agy"]
CONFIG = Path(".ldt/agents.json")


def check_shape(data, agents):
    """返回配置里第一处写错的地方，没有返回空字符串。写错了不能当没写，否则会悄悄用别的模型。"""
    def entries(value, where):
        if not isinstance(value, list) or not value or not all(isinstance(item, str) for item in value):
            return f"{where} 要是一串名字，如 [\"codex\", \"agy:strong\"]"
        unknown = [item for item in value if item.split(":")[0] not in agents]
        return f"{where} 里不认识 {unknown[0]}" if unknown else ""

    if not isinstance(data, dict) or set(data) - {"models", "default", "skills"}:
        return "最外层只能有 models、default、skills"
    if "default" in data and entries(data["default"], "default"):
        return entries(data["default"], "default")
    models, skills = data.get("models", {}), data.get("skills", {})
    if not isinstance(models, dict) or set(models) - set(TIERS):
        return f"models 下面只能有 {'、'.join(TIERS)}"
    for tier, names in models.items():
        if not isinstance(names, dict) or set(names) - set(agents) or not all(isinstance(v, str) and v for v in names.values()):
            return f"models.{tier} 要写成 {{\"名字\": \"模型:强度\"}}，名字只能是 {'、'.join(agents)}"
    if not isinstance(skills, dict) or not all(isinstance(steps, dict) for steps in skills.values()):
        return "skills 下面每个 Skill 要写成 {\"步骤或 default\": [名字]}"
    for skill, steps in skills.items():
        for step, value in steps.items():
            if entries(value, f"skills.{skill}.{step}"):
                return entries(value, f"skills.{skill}.{step}")
    return ""


def load(path, agents):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise Failure(f"模型配置读不了：{path}（{error}）") from None
    problem = check_shape(data, agents)
    if problem:
        raise Failure(f"模型配置写错了：{path}，{problem}")
    return data


def find_config(start):
    """往上找项目的 .ldt/agents.json。家目录下的那份是全局的，不算。"""
    home = Path.home().resolve()
    for folder in [start, *start.parents]:
        if folder != home and (folder / ".ldt").is_dir():
            return folder / CONFIG
    return None


def choose(agents, asked, suggested, skill, step, start):
    """返回 [(名字, 模型, 强度, 依据)]。"""
    global_path = Path.home() / CONFIG
    project_path = find_config(Path(start).resolve())
    layers = [("全局配置", load(global_path, agents))]
    if project_path:
        layers.insert(0, ("项目配置", load(project_path, agents)))

    def pick():
        if asked:
            return asked, "命令行"
        for name, data in layers:
            steps = data.get("skills", {}).get(skill, {})
            for key in (step, "default"):
                if key in steps:
                    return steps[key], f"{name} skills.{skill}.{key}"
        if suggested:
            return suggested, "Skill 的建议"
        for name, data in layers:
            if "default" in data:
                return data["default"], f"{name} default"
        return BUILT_IN, "自带的缺省"

    def expand(entry, why):
        name, _, rest = entry.partition(":")
        if name not in agents:
            raise Failure(f"不认识 {name}，可用的有 {'、'.join(agents)}")
        what, _, effort = rest.partition(":")
        if what and what not in TIERS:
            # 只写了模型没写强度时，用这一家主力的强度。
            return name, what, effort or agents[name].MODELS["main"].rpartition(":")[2], why
        tier = what or "main"
        for source, data in [*layers, ("自带的", {"models": {t: {name: v} for t, v in agents[name].MODELS.items()}})]:
            value = data.get("models", {}).get(tier, {}).get(name)
            if value:
                model, _, default_effort = value.partition(":")
                return (name, model, effort or default_effort or agents[name].MODELS[tier].rpartition(":")[2],
                        f"{why}，{tier} 档取自{source}")
        raise Failure(f"{name} 没有 {tier} 档")

    entries, why = pick()
    return [expand(entry, why) for entry in entries]
