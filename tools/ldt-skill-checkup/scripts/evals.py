#!/usr/bin/env python3
"""evals.py — 读 claude plugin eval 跑完的结果，说清这份结果说明了什么。

用法：
  evals.py <结果目录或 aggregate-result.json> [<…> ...] [--context <跨端条件.json>] [--format json|text]

结果目录里要有 aggregate-result.json。给上一层目录时，读它下面每个子目录里的那一份。
每道题报：有它、没它各多少分，触发了几次，用时、花费、轮数各差多少，差别来自哪几个评分器。
还报哪些题的分数不能用：两组都零分、两组都满分、几次结果不一致、评分器报错、没跑完的。
裁判几票不一致的评分逐个列出来，要自己对着原回复看判得对不对。
只读这些文件，不跑评测，不联网，不写文件，不花用量。

退出码：0 读完了 | 2 没读完（文件读不了、评测没跑完、有的运行没评分），或参数错误（原因写在 stderr）
"""
import argparse
from collections import Counter
import json
import math
import os
import sys

# 本脚本会导入 checkup/ 里的模块。先关掉字节码缓存，才不会在 Skill 目录里生成文件。
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from checkup.base import assessment, common, evaluation, secrets  # noqa: E402
import checkup.records.find as find  # noqa: E402
import checkup.records.records as records  # noqa: E402

RESULT_FILE = "aggregate-result.json"
KNOWN_VERSION = 1
WITH, WITHOUT = "with", "without"
# 评分器自己出错时，说明以这几个字开头。
THREW = "grader threw"
MEASURES = (("seconds", "durationSeconds"), ("cost_usd", "costUsd"), ("turns", "turns"))
PARTIAL_REASONS = {"cost_ceiling": "费用到了上限", "interrupted": "被中断", "auth_failed": "登录凭证被拒"}
CLOSE = 0.005


def find_results(path):
    """返回这个参数指的结果文件。目录里没有时，看下一层。"""
    if os.path.isfile(path):
        return [path]
    here = os.path.join(path, RESULT_FILE)
    if os.path.isfile(here):
        return [here]
    return [os.path.join(path, name, RESULT_FILE) for name in sorted(os.listdir(path))
            if os.path.isfile(os.path.join(path, name, RESULT_FILE))]


def mean(values):
    values = [v for v in values if type(v) in (int, float) and math.isfinite(v)]
    return sum(values) / len(values) if values else None


# ── 一道题 ────────────────────────────────────────────

def invalid_grade(run):
    """记录中可能保留了执行器填的零分。计分器全部抛错时，它不能进入比较。"""
    if run.get("aborted") or run.get("skippedPaidGraders"):
        return "未完成评分"
    counted = [g for g in run.get("graders") or [] if g.get("scored", True)]
    if not counted:
        return "没有评分结果"
    if all(str(g.get("explanation") or "").startswith(THREW) for g in counted):
        return THREW
    if any(type(g.get("passed")) is not bool and not str(g.get("explanation") or "").startswith(THREW)
           for g in counted):
        return "计分项缺少通过或失败的结果"
    value = run.get("score")
    if type(value) not in (int, float) or not 0 <= value <= 1:
        return "没有有效分数"
    return None


class Arm:
    """一道题的一组运行：装了 Skill 的，或没装的。没评分的不算进平均。"""

    def __init__(self, runs):
        self.runs = runs
        self.graded = [run for run in runs if not invalid_grade(run)]
        self.scores = [run["score"] for run in self.graded]
        self.score = mean(self.scores)

    def measures(self):
        return {name: mean(run.get(key) for run in self.graded) for name, key in MEASURES}

    def all_are(self, value):
        return bool(self.scores) and all(abs(score - value) < CLOSE for score in self.scores)

    def spread(self):
        return max(self.scores) - min(self.scores) if self.scores else 0.0

    def counted(self):
        """计入分数的每一次评分。"""
        return [grader for run in self.graded for grader in run["graders"] if grader.get("scored", True)]

    def threw(self):
        """哪个评分器自己出错，各几次。"""
        return Counter(grader.get("name") for grader in self.counted()
                       if str(grader.get("explanation") or "").startswith(THREW))

    def passed(self, name):
        """某个评分器过了几次、一共几次。"""
        found = [grader for grader in self.counted() if grader.get("name") == name
                 and not str(grader.get("explanation") or "").startswith(THREW)]
        return sum(bool(grader.get("passed")) for grader in found), len(found)

    def as_dict(self):
        return dict(self.measures(), runs=len(self.runs), graded=len(self.graded), scores=self.scores, score=self.score,
                    perfect=sum(score > 1 - CLOSE for score in self.scores))


def skill_graders(case):
    """查有没有调用 Skill 的评分器：[(名字, 是不是要求不调用)]。"""
    found = []
    for grader in case.get("graders") or []:
        config = grader.get("config") or {}
        if grader.get("type") == "tool_used" and config.get("tool") == "Skill":
            found.append((grader.get("name"), config.get("max") == 0))
    return found


def run_conditions(have, lack):
    """缺省沿用同一道题的公共设置。逐次记录明确不同的条件不能当作只有安装状态变化。"""
    runs = have.graded + (lack.graded if lack else [])
    changed, common_values = [], {}
    for field in ("model", "environment", "allowedTools", "promptMarkdown", "inputId", "graderVersion"):
        values = [r.get(field) for r in runs]
        if field == "allowedTools":
            values = [sorted(v) if isinstance(v, list) else v for v in values]
        if any(v != values[0] for v in values):
            changed.append(field)
        elif values and values[0] is not None:
            common_values[field] = evaluation.digest(values[0])
    sets = [sorted((g["name"], g.get("weight", 1)) for g in run["graders"] if g.get("scored", True))
            for run in runs]
    if any(s != sets[0] for s in sets):
        changed.append("graders")
    elif sets:
        common_values["scored"] = evaluation.digest(sets[0])
    return changed, common_values


def read_case(report, case, path):
    arms = case.get("arms") or {}
    have = Arm(arms.get(WITH) or [])
    lack = Arm(arms[WITHOUT]) if arms.get(WITHOUT) else None
    checks = skill_graders(case)
    trigger = next((name for name, never in checks if not never), None)
    # 只查触发的题，没装的那组必然过不了，分差没有意义。
    counted = {grader.get("name") for grader in have.counted()}
    only_trigger = bool(counted) and counted <= {name for name, _ in checks}
    prompt = case.get("promptMarkdown")
    definitions = sorted(case.get("graders") or [], key=lambda row: row["name"])
    changed, common_values = run_conditions(have, lack)
    described = {
        "prompt_id": evaluation.digest(prompt) if prompt else None,
        "grader_id": evaluation.digest(definitions) if definitions else None,
        "changed": changed, "run_conditions": common_values,
        "name": case.get("name"), "place": case.get("dir") or case.get("name"), "should_not_use": any(never for _, never in checks),
        "with": have.as_dict(), "without": lack.as_dict() if lack else None,
        "delta": have.score - lack.score if lack and None not in (have.score, lack.score) else None,
        "triggered": trigger_counts(have, trigger) if trigger else None,
        "only_checks_trigger": only_trigger,
        "graders": compare_graders(have, lack) if lack else [],
        "split_votes": split_votes(have, WITH) + (split_votes(lack, WITHOUT) if lack else []),
        "reading": [], "usable": False,
    }
    report_unfinished(report, described, [have] + ([lack] if lack else []), path)
    read_scores(report, described, have, lack, path)
    described["score_changes"] = [key for key, arm in ((WITH, have), (WITHOUT, lack))
                                  if arm and arm.spread() > CLOSE]
    described["more"] = {}
    for key, _ in MEASURES:
        a = described["with"][key]
        b = described["without"][key] if lack else None
        described["more"][key] = a - b if described["usable"] and None not in (a, b) else None
    return described


def trigger_counts(arm, name):
    fired = [run for run in arm.graded if any(g.get("name") == name and g.get("passed") for g in run["graders"])]
    perfect = [run for run in fired if isinstance(run.get("score"), (int, float)) and run["score"] > 1 - CLOSE]
    return {"times": len(fired), "runs": len(arm.graded), "then_perfect": len(perfect)}


def compare_graders(have, lack):
    """计分的评分器里，两组过的比例不一样的，差得多的在前。"""
    rows = []
    for name in dict.fromkeys(grader.get("name") for grader in have.counted()):
        (passed, runs), (other, other_runs) = have.passed(name), lack.passed(name)
        if runs and other_runs and passed * other_runs != other * runs:
            rows.append({"name": name, "with": [passed, runs], "without": [other, other_runs]})
    return sorted(rows, key=lambda row: -abs(row["with"][0] / row["with"][1] - row["without"][0] / row["without"][1]))


def split_votes(arm, name):
    """裁判几票不一致的评分。多半要人看一眼：判错在没它的那组，会把它的用处算大。"""
    found = []
    for number, run in enumerate(arm.runs, 1):
        for grader in run.get("graders") or []:
            votes = grader.get("judgeVotes") or []
            if run in arm.graded and len(set(votes)) > 1:
                found.append({"name": grader.get("name"), "arm": name, "run": number, "yes": sum(map(bool, votes)),
                              "votes": len(votes), "passed": bool(grader.get("passed"))})
    return found


def report_unfinished(report, described, arms, path):
    for arm in arms:
        dropped = [run for run in arm.runs if invalid_grade(run)]
        if dropped:
            reasons = [run.get("error") or (run["aborted"].get("reason") if isinstance(run.get("aborted"), dict) else None)
                       or ("费用到了上限，裁判没有打分" if run.get("skippedPaidGraders") else invalid_grade(run)) for run in dropped]
            shown = "；".join(records.excerpt(reason, length=120) for reason in dict.fromkeys(map(str, reasons)))
            report.add_unverified("评测结果", "题 %s 有 %d 次没有正常评分，没算进平均：%s" % (described["name"], len(dropped), shown),
                                  file=path, blocks_pass=True)
        ended = [run.get("error") for run in arm.graded if run.get("error")]
        if ended:
            shown = "；".join(records.excerpt(error, length=120) for error in dict.fromkeys(map(str, ended)))
            report.add_unverified("评测结果", "题 %s 有 %d 次没正常结束，按当时做出来的打了分：%s" % (described["name"], len(ended), shown), file=path)


def read_scores(report, described, have, lack, path):
    """把分数变成人话，写进 reading。能拿来比有它没它的，usable 是真。"""
    say = described["reading"].append

    if any(arm and not arm.graded and any(invalid_grade(r) == THREW for r in arm.runs) for arm in (have, lack)):
        described["comparison"] = "grader_error"
        say("有一组没有有效分数（%s）。先查评分器、产物和执行记录，不能当作任务零分" % THREW)
        return
    if have.score is None:
        described["comparison"] = "ungraded"
        say("装了它的那组一次有效的评分都没有")
        return
    broken = ["%s的那组，评分器 %s" % (label, "、".join("%s 报错 %d 次" % item for item in arm.threw().items()))
              for label, arm in (("有它", have), ("没它", lack)) if arm and arm.threw()]
    if described["changed"]:
        described.update(comparison="incompatible", delta=None)
        say("比较条件不一致，分开核对各次成绩：" + "、".join(described["changed"]))
    elif lack is None or lack.score is None:
        described["comparison"] = "ungraded" if lack else "grader_error" if broken else "single_arm"
        say("没有对照的分数，看不出有没有它差多少")
    elif have.all_are(0) and lack.all_are(0):
        described["comparison"] = "both_zero"
        threw = sum((have.threw() + lack.threw()).values())
        if threw:
            counted = len(have.counted()) + len(lack.counted())
            message = "有它、没它每次都是零分，%d 次评分里有 %d 次是评分器自己出错。先查环境和现场" % (counted, threw)
        else:
            message = "有它、没它每次都是零分。先查环境和评分器，再看题是不是太难"
        say("；".join([message] + broken))
        return
    elif described["only_checks_trigger"]:
        described.update(comparison="trigger_only", delta=None)
        say("只查了用没用它，没查做得对不对，分差没有意义")
    elif described["should_not_use"]:
        described.update(comparison="negative", delta=None)
        say("这道题考的是不该用它，核对是否误触发和任务是否完成，不计质量提升")
    elif broken:
        described.update(comparison="grader_error", delta=None)
    else:
        described["usable"] = True
        read_difference(report, described, have, lack, path)
    if broken:
        say("；".join(broken) + "。报错按没过计分，分数不能拿来比，先查现场")
    if have.spread() > CLOSE:
        say("装了它的 %d 次，分数不一致：%s" % (len(have.scores), "、".join("%.2f" % score for score in have.scores)))
    if lack is not None and lack.spread() > CLOSE:
        say("没装它的 %d 次，分数不一致：%s" % (len(lack.scores), "、".join("%.2f" % score for score in lack.scores)))


def read_difference(report, described, have, lack, path):
    delta, say, name = described["delta"], described["reading"].append, described["name"]
    if have.all_are(1) and lack.all_are(1):
        described["comparison"] = "both_perfect"
        message = "有它、没它都是满分，分不出好坏。可保留作回归检查，再比较用时和成本"
    elif abs(delta) < CLOSE:
        described["comparison"] = "tie"
        message = "有它、没它都是 %.2f 分，分不出好坏。还需核对具体产物、用时和成本" % have.score
    else:
        described["comparison"] = "different"
        message = None
    if message:
        say(message)
        report.add_finding("eval-no-difference", name, "题 %s：%s" % (name, message), file=described["place"], result=path)
    elif delta > 0:
        say("有它高 %.2f 分" % delta)
    else:
        fired = described["triggered"] and described["triggered"]["times"]
        say("有它反而低 %.2f 分。%s" % (-delta, "它被用上了，先对着原回复核对两组的评分。判错得多，就换 --judge-model sonnet 重跑，把评分标准写清楚"
                                  if fired else "先看它有没有被用上"))


# ── 一份结果 ───────────────────────────────────────────

def validate_case(case):
    if not isinstance(case.get("name"), str) or not case["name"].strip():
        raise ValueError("题名缺失")
    arms = case["arms"]
    if not isinstance(arms, dict) or not isinstance(arms.get(WITH), list):
        raise ValueError("缺少运行组")
    for row in case.get("graders") or []:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str) or not isinstance(row.get("config") or {}, dict):
            raise ValueError("评分器格式不符")
    for runs in arms.values():
        if not isinstance(runs, list):
            raise ValueError("运行组格式不符")
        for run in runs:
            if not isinstance(run, dict) or not isinstance(run.get("graders", []), list):
                raise ValueError("运行结果格式不符")
            tools = run.get("allowedTools")
            if tools is not None and (not isinstance(tools, list) or not all(isinstance(t, str) for t in tools)):
                raise ValueError("允许的工具应为列表")
            for grader in run.get("graders", []):
                if not isinstance(grader, dict) or not isinstance(grader.get("name"), str):
                    raise ValueError("评分结果格式不符")
                if type(grader.get("weight", 1)) not in (int, float) or type(grader.get("scored", True)) is not bool:
                    raise ValueError("计分条件格式不符")
                votes = grader.get("judgeVotes") or []
                if not isinstance(votes, list) or any(type(v) is not bool for v in votes):
                    raise ValueError("裁判票数格式不符")


def read_result(report, path):
    try:
        if secrets.is_secret_file(path):
            raise ValueError("受限文件")
        with open(path, encoding="utf-8-sig") as handle:
            data = json.load(handle, object_pairs_hook=assessment.unique)
        cases = data["cases"]
        if not isinstance(cases, list) or not all(isinstance(case, dict) for case in cases) or not isinstance(data.get("suite") or {}, dict):
            raise KeyError("cases")
        for case in cases:
            validate_case(case)
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
        reason = exc.strerror if isinstance(exc, OSError) else "不是 claude plugin eval 的结果"
        report.add_unverified("评测结果", "读不了：%s" % reason, file=path, blocks_pass=True)
        return None
    if type(data.get("schemaVersion")) is not int or data["schemaVersion"] != KNOWN_VERSION:
        report.add_unverified("评测结果", "结果格式版本未知，未参与比较", file=path, blocks_pass=True)
        return None
    if not cases:
        report.add_unverified("评测结果", "未提供题目，没有可比较的成绩", file=path, blocks_pass=True)
    if data.get("partial"):
        reason = PARTIAL_REASONS.get(data.get("partialReason"), "原因没写")
        report.add_unverified("评测结果", "这一轮没跑完：%s" % reason, file=path, blocks_pass=True)
    described = [read_case(report, case, path) for case in cases]
    suite = data.get("suite") or {}
    report.add_completed("评测结果", "%s，%d 道题" % (path, len(described)))
    return {
        "file": path, "started": data.get("startedAt"), "claude_version": data.get("claudeVersion"),
        "model": suite.get("modelOverride"), "seconds": data.get("durationSeconds"), "cost_usd": data.get("costUsd"),
        "partial": bool(data.get("partial")), "cases": described, "overall": overall(described),
    }


def overall(cases):
    """能比的那几道题合起来：分数、用时、花费、轮数各差多少。每道题算一份，不管跑了几次。"""
    usable = [case for case in cases if case["usable"]]
    # 时间差及其百分比必须来自同一批两侧都有时间的题，成本和轮数也各自配对。
    paired = {key: [c for c in usable if c["more"][key] is not None] for key, _ in MEASURES}
    differences = {key: mean(c["more"][key] for c in rows) for key, rows in paired.items()}
    base = {key: mean(c["without"][key] for c in rows) for key, rows in paired.items()}
    return {
        "usable": len(usable), "better": sum(case["delta"] >= CLOSE for case in usable),
        "worse": sum(case["delta"] <= -CLOSE for case in usable),
        "same": sum(abs(case["delta"]) < CLOSE for case in usable),
        "delta": mean(case["delta"] for case in usable), "more": differences, "without": base,
        "pairs": {key: len(rows) for key, rows in paired.items()},
        "fewest_runs": min((min(case["with"]["graded"], case["without"]["graded"]) for case in usable), default=0),
    }


def analyze(paths, contexts=None, version=None, excluded=()):
    report = common.Report("evals.py")
    for path in excluded:
        report.add_unverified("评测结果", "受限文件或结果指向指定目录外，未读取", file=path, blocks_pass=True)
    results = [result for result in (read_result(report, path) for path in paths) if result]
    report.add_not_checked("分数低的原因", "只列数。要对着结果里的评分说明和产物看")
    report.add_not_checked("平时会不会自己用上", "评测里没有别的 Skill 争，又是会话的第一句话，触发次数偏乐观。平时的情况看运行记录")
    return report.as_dict(results=results, eval_review=evaluation.review(results, contexts or {}, version))


# ── 给人看 ────────────────────────────────────────────

def number(value, form="%.2f"):
    return form % value if type(value) in (int, float) else "—"


def pair(case, name, form):
    without = case["without"][name] if case["without"] else None
    return "%s / %s" % (number(case["with"][name], form), number(without, form))


def more(value, base, unit, form):
    if value is None:
        return "看不出"
    share = "（%+.0f%%）" % (100 * value / base) if base else ""
    return "%s %s%s%s" % ("多" if value >= 0 else "少", form % abs(value), unit, share)


def overall_text(result):
    total = result["overall"]
    if not total["usable"]:
        return ["", "合起来看：没有一道题能拿来比有它没它。这份结果不能说明它花得值不值。"]
    lines = ["", "合起来看，能比的 %d 道题：有它更好 %d 道，分不出 %d 道，更差 %d 道。" % (
        total["usable"], total["better"], total["same"], total["worse"])]
    lines.append("- 平均每道题，有它比没它：分数 %+.2f；用时%s；花费%s；轮数%s" % (
        total["delta"], more(total["more"]["seconds"], total["without"]["seconds"], " 秒", "%.1f"),
        more(total["more"]["cost_usd"], total["without"]["cost_usd"], " 美元", "%.3f"),
        more(total["more"]["turns"], total["without"]["turns"], " 轮", "%.1f")))
    if any(n != total["usable"] for n in total["pairs"].values()):
        lines.append("- 两组都有数据的题数：用时 {seconds}，花费 {cost_usd}，轮数 {turns}。".format(**total["pairs"]))
    if total["fewest_runs"] < 10:
        lines.append("- 每组最少只有 %d 次，差得不大的不能下结论。" % total["fewest_runs"])
    return lines


def result_text(result):
    lines = ["", "══ %s" % result["file"],
             "Claude Code %s；模型 %s；整轮 %s 秒，%s 美元%s" % (
                 result["claude_version"] or "版本不明", result["model"] or "没有指定", number(result["seconds"], "%.0f"),
                 number(result["cost_usd"]), "；没跑完" if result["partial"] else ""), ""]
    rows = [["题", "次数 有/没", "分数 有/没", "差", "触发", "用时（秒） 有/没", "花费（美元） 有/没", "轮数 有/没"]]
    for case in result["cases"]:
        fired = case["triggered"]
        rows.append([case["name"], pair(case, "graded", "%d"), pair(case, "score", "%.2f"), number(case["delta"], "%+.2f"),
                     "%d/%d" % (fired["times"], fired["runs"]) if fired else "没查", pair(case, "seconds", "%.1f"),
                     pair(case, "cost_usd", "%.3f"), pair(case, "turns", "%.1f")])
    lines += find.table(rows) + ["", "每道题说明了什么"]
    for case in result["cases"]:
        lines.append("- %s：%s" % (case["name"], "；".join(case["reading"])))
        fired = case["triggered"]
        if fired and fired["times"] < fired["runs"]:
            lines.append("  %d 次里用上了 %d 次，用上以后满分的 %d 次" % (fired["runs"], fired["times"], fired["then_perfect"]))
        if case["graders"] and case["usable"]:
            lines.append("  差别来自：" + "；".join("%s 有它过 %d/%d，没它过 %d/%d" % tuple(
                [row["name"]] + row["with"] + row["without"]) for row in case["graders"]))
        if case["split_votes"]:
            lines.append("  裁判几票不一致的 %d 处，对着原回复看判得对不对：%s" % (len(case["split_votes"]), "，".join(
                "%s %s第 %d 次（%d 票里 %d 票过，判%s）" % (item["name"], "有它" if item["arm"] == WITH else "没它", item["run"],
                                                 item["votes"], item["yes"], "过" if item["passed"] else "没过") for item in case["split_votes"])))
    return lines + overall_text(result)


def main():
    parser = argparse.ArgumentParser(
        description="读 claude plugin eval 跑完的结果，说清这份结果说明了什么。不跑评测。",
        epilog="退出码：0 读完了；2 没读完或参数错误。例：evals.py my-skill-results/ --format text")
    parser.add_argument("results", nargs="+", metavar="结果", help="结果目录，或里面的 aggregate-result.json，可以给几份")
    parser.add_argument("--skill-name", metavar="名称", help="已核实的被测 Skill 名称")
    parser.add_argument("--target-version", metavar="版本", help="已核实的被测版本，不能根据当前目录推定")
    parser.add_argument("--context", metavar="条件.json", help="对照指定结果的宿主、输入、模型、工具权限和环境")
    parser.add_argument("--format", choices=("json", "text"), default="json", help="输出格式，缺省 json")
    args = parser.parse_args()
    paths, excluded, seen = [], [], set()
    for path in args.results:
        if not os.path.exists(path):
            parser.error("没有这个文件或目录：%s" % path)
        found = find_results(path)
        if not found:
            parser.error("%s 和它的下一层目录里都没有 %s" % (path, RESULT_FILE))
        for item in found:
            full = os.path.abspath(item)
            if secrets.is_secret_file(full) or (os.path.isdir(path) and not records.within_directory(path, full)):
                excluded.append(full)
                continue
            key = find.identity(full)
            if key not in seen:
                paths.append(full)
                seen.add(key)
    try:
        contexts = evaluation.conditions(args.context, paths)
    except (ValueError, OSError, RecursionError) as exc:
        parser.error(str(exc))
    try:
        result = analyze(paths, contexts, args.target_version, excluded)
    except ValueError as exc:
        parser.error(str(exc))
    if args.skill_name or args.target_version:
        result["skill"] = {"name": args.skill_name, "version": args.target_version}
    result["status"] = "没读完" if result["exit_code"] == common.EXIT_INCOMPLETE else "读完了"
    lines = ["评测结果 %d 份：%s" % (len(paths), result["status"])]
    for item in result["results"]:
        lines += result_text(item)
    for pair_data in result["eval_review"]["hosts"]:
        first, second = pair_data["hosts"]
        description = "、".join(pair_data["locations"])
        if pair_data["comparable"]:
            detail = "装有 Skill 时前者减后者的分差 %+.2f，仍需核对实际交付" % pair_data["delta"]
        else:
            detail = "不作归因。不同项 %s，缺少 %s" % ("、".join(pair_data["changed"]) or "无", "、".join(pair_data["missing"]) or "无")
        lines.append(f"跨宿主　{first} / {second}　{description}　{detail}")
    common.print_result(result, args.format, lines + common.findings_text(result) + common.scope_text(result))
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(common.run(main))
