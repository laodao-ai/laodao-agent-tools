"""把作者的任务判断和显式提供的脚本结果放进同一份评估，供校验和两种排版使用。"""
from pathlib import Path
import re

from checkup.base import assessment, common, usage
from checkup.report import page, score, semantic_review, source, tally

# 从窄到宽。附了两份记录结果时，报告的范围按宽的写。
RECORD_SCOPES = ("未查", "指定", "检索")
RECORD_SCOPE = {"none": "未查", "specified": "指定", "search": "检索", "missed": "检索"}
# 这条规则报的是目录和二进制文件，意见引用不了它们的原文，写了同规则的意见就算交代。
NOT_QUOTABLE = {"artifact-in-skill-dir"}
# 一条规则没交代的位置，最多列这么多处。
PLACES_SHOWN = 20


def require(ok, message):
    if not ok:
        raise source.SourceError(message)


def raise_all(problems):
    """对不上的一次报完。"""
    if problems:
        raise source.SourceError(problems[0] if len(problems) == 1 else "\n".join(
            ["源文件和附上的材料有 %d 处对不上：" % len(problems)] + ["- " + text for text in problems]))


def collect(problems, work, *args):
    """做一步核对，出错就记下来，接着核对别的。"""
    try:
        return work(*args)
    except source.SourceError as error:
        problems.append(str(error))
        return None


def sample(report):
    head = report.head
    kind = head.get("样本类型")
    required = ("统计任务", "统计时段", "纳入条件")
    if not kind or not kind.endswith("统计"):
        require(not any(key in head for key in required), "只有统计样本才能填写统计任务、统计时段和纳入条件")
        if not kind:
            return None
    synthetic = kind.startswith("合成")
    require(head[source.RECORDS].startswith(source.HAVE) and report.runs, "样本需要对应的使用明细")
    if synthetic:
        require(not any(item.happened for item in report.items), "合成样本不能标为实际出现过")
    result = dict(kind=kind, synthetic=synthetic, denominator=None, real_world_frequency=None)
    if not kind.endswith("统计"):
        return result
    require(all(head.get(key) not in (None, "", "未知", "看不出", "不明", "没有") for key in required),
            "统计样本须写清统计任务、统计时段和纳入条件")
    require(head.get("记录范围") in ("指定", "检索"), "统计样本须有明确来源的运行记录")
    require(len({run.title for run in report.runs}) == len(report.runs), "统计样本的每次使用需要唯一标题")
    outcomes = []
    for run in report.runs:
        require(run.fields.get("所属任务"), f"{run.title} 缺少所属任务")
        if run.fields["所属任务"] != head["统计任务"] or run.fields[source.IS_THIS_VERSION] != source.YES:
            continue
        outcomes.append(run.fields.get("核验结果", "未知"))
    failed = outcomes.count("失败")
    known = failed + outcomes.count("通过")
    require(known > 1, "只有个案或结果未知，请保留个案，不计算比例")
    result.update(task=head["统计任务"], period=head["统计时段"], criteria=head["纳入条件"],
                  included=len(outcomes), excluded=len(report.runs) - len(outcomes),
                  unknown=len(outcomes) - known, denominator=known, failed=failed,
                  passed=known - failed, sample_failure_rate=failed / known)
    return result


def reference_counts(names, run):
    """只比对记录里已出现的相对路径。未观察到读取，可能是宿主省略了动作。
    unknown 是结果未知，或读到了、看不出读了多少。"""
    reads = {entry["path"]: entry["how"] for entry in run["files_read"]}
    counts = dict(whole=0, partial=0, unseen=0, unknown=0)
    for name in dict.fromkeys(source.split_names(names)):
        actions = reads.get(name, [])
        extents = {a["extent"] for a in actions if a["succeeded"] is True}
        if "整份" in extents:
            counts["whole"] += 1
        elif extents - {"看不出"}:
            counts["partial"] += 1
        elif actions:
            counts["unknown"] += 1
        else:
            counts["unseen"] += 1
    return counts


def match_records(report, samples):
    """按本次分析结果逐条核对版本。只数本版记录总数会把旧版和本版的结论对调。"""
    seen, matched, problems = set(), [], []

    def match(row):
        fields = row.fields
        ref = fields.get("记录序号")
        if ref is None and len(samples) == 1:
            ref = "1"
        require(ref and ref.isascii() and ref.isdecimal() and len(ref) <= len(str(len(samples)))
                and 1 <= int(ref) <= len(samples), f"{row.title} 请填写 runs.py 中的记录序号，从 1 开始")
        index = int(ref) - 1
        require(index not in seen, f"{row.title} 重复引用同一段运行记录")
        seen.add(index)
        run = samples[index]
        require(run["load_status"] == "loaded", f"{row.title} 没有确认载入，不能作为一次使用")
        collect(problems, require, fields["Agent"] == run["agent"], f"{row.title} 的 Agent 与记录不符")
        version = fields[source.IS_THIS_VERSION]
        collect(problems, require, version == source.NOT_KNOWN or version == run["this_version"], f"{row.title} 的版本与记录不符")
        outcome = fields.get("核验结果", "未知")
        feedback = fields.get("反馈性质", "未知")
        if feedback != "未知":
            require(run["next_said"], f"{row.title} 未见后续请求，反馈性质请写未知")
        if outcome != "未知" or feedback != "未知":
            require(fields.get("核验依据") not in (None, "", "没有", "未知", "看不出"),
                    f"{row.title} 须说明如何核对产物和副作用，只有退出码或完成声明时写未知")
        matched.append(dict(location=f"#/runs/{index}", version=version, outcome=outcome, feedback=feedback,
                            references=reference_counts(fields.get("应读资料", ""), run)))

    for row in report.runs:
        collect(problems, match, row)
    raise_all(problems)
    return matched


def is_missed(data):
    """runs.py 有两种结果：按次分析的，和 --missed 查漏的。查漏的只列请求，没有使用次数。"""
    return data["tool"] == "runs.py" and data["scope"].get("records") == "missed"


def check_records(report, inputs, scope):
    """源稿里的使用次数和版本，要有分析记录的那份作依据。查漏的那份次数都是 0，补不上。"""
    known = [item["scope"] for item in inputs if item["tool"] == "runs.py" and item["scope"].get("records")]
    if not known:
        return
    label = max((RECORD_SCOPE[one["records"]] for one in known), key=RECORD_SCOPES.index)
    require(scope["records"] in (None, label), f"记录范围与脚本结果不符，应为{label}")
    scope["records"] = label
    uses = sum(one["uses"] for one in known)
    require(sum(one.get("loaded_segments", one["uses"]) for one in known) >= len(report.runs), "源稿列出的使用次数超过脚本实际读取的数量")
    require(sum(one["current_uses"] for one in known) >= len(report.runs_by_version(source.YES)),
            "源稿中本版记录数超过脚本核实的数量")
    if source.RECORDS in report.materials:
        require(uses > 0, "未取得使用记录，不能据此判为已查")
    if uses:
        require(report.head[source.RECORDS].startswith(source.HAVE), "已读取使用记录，不能声明没有记录")


def inputs_for(report, paths, scope):
    """只投影脚本的范围、状态和证据索引，不把原始记录或外部输入中的文本写入分享版。"""
    inputs, problems = [], []
    root = Path(report.files.root)

    def read(number, path):
        try:
            data = assessment.read_result(path)
        except (ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError) as error:
            raise source.SourceError(f"第 {number} 份证据无效，{error}") from error
        tool = data["tool"]
        require(not any((old["tool"], is_missed(old)) == (tool, is_missed(data)) for old in inputs),
                f"重复的 {tool} 结果，同一种只能附一份，请把材料一次交给该脚本")
        name, version = data["target"]["name"], data["target"]["version"]
        collect(problems, require, name is None or name == report.name, f"{tool} 查的是 {name}，源文件的标题要写这个目录名")
        require(not name or name in (root.name, root.resolve().name), f"{tool} 的目标与 --skill 目录不同")
        if tool == "evals.py" and report.eval_version == source.OLD_EVAL:
            require(not version or version != report.head["版本"], "旧版评测的版本标识与本版相同")
        else:
            require(version is None or version == report.head["版本"], f"{tool} 版本与报告不符")
        if tool == "evals.py" and source.RESULTS in report.materials:
            require("eval_sha256" in data["scope"], "评测证据缺少判据核对，请用当前 evals.py 重新读取原成绩")
            require(name and version and data["scope"].get("comparable") and data["status"] == "completed",
                    "本版评测缺少目标、版本或有效对照。单组、两组都零分、未评分或无效的结果，请在「评测结果」写「没有」并说明原因")
            for finding in data["findings"]:
                require(report.items_of_rule(finding["rule"]) or "有题考过" in report.unchecked,
                        "本版评测有未解释的同分，请记录对应意见或说明「有题考过」无法判定")
        if tool == "runs.py":
            mode = data["scope"].get("records")
            samples = data.pop("record_samples", None)
            require(mode is None or mode in RECORD_SCOPE, "未知的记录范围")
            if scope["previous_report"] == "独立复查":
                require(mode in ("none", "specified"), "独立复查不能使用检索结果或来源未知的记录")
            if is_missed(data):
                if any(item.happened for item in report.items_of_rule(source.MISSED_RULE)):
                    require(data["scope"]["record_counts"]["listed_without_load"],
                            "未找到可用清单中有它且没有载入尝试的请求，不能据此认定漏用")
            else:
                if samples is not None:
                    scope["record_review"] = match_records(report, samples)
                if source.OWN_USES in report.materials:
                    require(name and version and mode, "不能用目标或版本未知的记录证明本版表现")
        # 未绑定版本的结果只说明读取了哪些材料，不能证明本版通过。
        if not name or not version or version != report.head["版本"]:
            if not data["findings"]:
                data["conclusion"] = "insufficient"
        data["scope"]["version_match"] = version == report.head["版本"] if name and version else None
        if tool == "check.py":
            report.files_checked = data.pop("files_checked", None)
        if "semantic_plan" in data:
            semantic_review.attach(report, data)
        inputs.append(data)

    for number, path in enumerate(paths, 1):
        collect(problems, read, number, path)
    raise_all(problems)
    check_records(report, inputs, scope)
    if any("记录序号" in row.fields or "应读资料" in row.fields for row in report.runs):
        require("record_review" in scope, "记录序号和应读资料须对应本次 runs.py 的 --evidence")
    # 旧稿可以独立使用。一旦选择合并脚本证据，本版实测主张必须能回到附入的材料。
    if paths:
        sources = {item["tool"] for item in inputs if not is_missed(item)}
        if source.RESULTS in report.materials:
            require("evals.py" in sources, "声明本版评测时请同时附入 evals.py 的结果")
        if source.OWN_USES in report.materials:
            require("runs.py" in sources, "声明本版使用时请同时附入 runs.py 的结果")
    return inputs


def is_material(report, data):
    """能不能用来判断这一版。没有有效对照的评测只能写逐项判断，不进 report.materials，分数和效果结论都不看它。"""
    if data["tool"] != "evals.py" or source.RESULTS in report.materials:
        return True
    return (report.eval_version == source.NONE and data["scope"]["version_match"] is True
            and data["status"] == "completed" and data["scope"].get("graded_cases", 0) > 0)


def names_rule(text, key):
    # 按 ASCII 分词，编号两边紧挨着汉字也认得出。
    return re.search(r"(?<![\w.-])%s(?![\w-])" % re.escape(key), text, re.ASCII) is not None


def note_covers(text, place, files):
    """写了编号的一条说明，交代没交代这一处。只算写到的位置。
    files 是这条规则报到的全部文件。一个都没写到的算全部：写别的文件多半是在说明理由。"""
    file, line = place
    if file is None:
        return True
    written = []
    for path in files:
        pattern = r"(?<![\w./-])(?:\./)?%s/?(?::(\d+)(?:-(\d+))?)?(?![\w/-]|\.\w)" % re.escape(path.rstrip("/"))
        for start, end in re.findall(pattern, text, re.ASCII):
            written.append((path, int(start or 0), int(end or start or 0)))
    if not written:
        return True
    return any(path == file and (line is None or not start or start <= line <= end) for path, start, end in written)


def is_settled(report, finding, place, files, known):
    """这一处发现有没有交代：意见引用到了它，或写进了「脚本报了、不用改的」。known 是全部检查编号。"""
    key, (file, line) = finding["rule"], place
    rule = report.catalog.rules.get(key)
    # 公共检查的编号写不进「依据」，看意见的文字里有没有。
    items = report.items_of_rule(key) if rule else [
        item for item in report.items if any(names_rule(text, key) for text in item.fields.values())]
    if items and (file is None or key in NOT_QUOTABLE):
        return True
    if any(one.path == file and (line is None or one.covers(line)) for item in items for one in item.cites):
        return True
    for names, said in report.harmless:
        if names_rule(said, key) or names_rule(said, finding["retest"]):
            if note_covers(said, place, files):
                return True
        # 只写要点、没写任何编号的，算交代这个要点的全部发现。
        elif rule and rule["point"] in names and not any(names_rule(said, one) for one in known):
            return True
    return False


def unsettled_findings(report, findings, places):
    """没交代的发现：{规则编号: [(文件, 行)]}。places 是每条发现的位置，先后和 findings 一样。"""
    rows = list(zip(findings, places))
    known = {rule["id"] for rule in tally.catalog("lint.json")} | set(report.catalog.rules) | {finding["rule"] for finding, _ in rows}
    left = {}
    for finding, place in rows:
        key = finding["rule"]
        files = {file for other, (file, _) in rows if other["rule"] == key and file}
        if not is_settled(report, finding, place, files, known):
            left.setdefault(key, []).append(place)
    return left


def unsettled_text(report, key, places):
    """一条规则一行。报了很多处时只列前面的。"""
    rule = report.catalog.rules.get(key)
    hint = f"要点「{rule['point']}」" if rule else f"在意见里写明编号并引用原文，或写进「{source.HARMLESS}」"
    shown = list(dict.fromkeys(common.place(file, line) for file, line in places if file))
    text = f"{key}（{hint}）" + (" " + "、".join(shown[:PLACES_SHOWN]) if shown else "")
    return text + (f" 等 {len(shown)} 处" if len(shown) > PLACES_SHOWN else "")


def item_result(item, task):
    fields = item.fields
    return dict(number=item.number, names=item.names, task=fields.get("对应任务", task), rules=item.rules,
                title=item.title, severity=item.kind.name, condition=fields.get("触发条件"), actual=fields.get("错误行为"),
                evidence=fields["证据"], observed=item.happened, action=fields["建议"], retest=fields.get("复验方法"),
                locations=[dict(file=c.path, start=c.start, end=c.end, evidence=c.evidence) for c in item.cites])


def build(report, paths=(), independent=False):
    head = report.head
    previous = head.get("旧报告")
    if independent:
        require(previous != "已对照", "独立复查不能引用旧报告")
        previous = "独立复查"
    mode = head.get("记录范围")
    require(previous != "独立复查" or mode != "检索", "独立复查不能检索历史")
    require(not (mode == "未查" and report.runs), "记录范围为未查，但列出了使用记录")
    scope = dict(records=mode, previous_report=previous, evaluation_version=report.eval_version)
    inputs = inputs_for(report, paths, scope)
    if report.files_checked and report.files_checked["has_scripts"] is False:
        report.not_applicable.update((key, "没有自带脚本。") for key, rule in report.catalog.rules.items() if rule.get("only_scripts"))
    # 旧版发现留在 inputs，不能参与本版要点、分数、总体结论或建议的校验。
    current_inputs = [item for item in inputs if is_material(report, item)]
    judgments = semantic_review.reconcile(report, current_inputs)
    counts = sample(report)
    current = report.runs_by_version(source.YES)
    outcomes = [r.fields.get("核验结果") for r in current]
    failed = "失败" in outcomes
    unknown = bool(outcomes) and ("未知" in outcomes or
                                  (("样本类型" in head or "record_review" in scope) and None in outcomes))
    # 脚本有发现、作者还未解释时，保留证据，不能从没有意见推断已通过。
    report.unsettled = []
    for data in inputs:
        places = data.pop("finding_places", [])
        left = unsettled_findings(report, data["findings"], places) if data in current_inputs else {}
        for key, missing in left.items():
            report.unsettled.append(unsettled_text(report, key, missing))
            # 公共检查的编号没有对应的要点。
            if key in report.catalog.rules:
                name = report.catalog.rules[key]["point"]
                report.unchecked.setdefault(name, f"{data['tool']} 有待复核的发现（{key}），尚未核实影响。")
                report.written_unchecked.add(name)
    if (failed or unknown) and source.OWN_USES in report.materials:
        report.unchecked.setdefault("结果不用返工", "本版有未通过或未核实的样本，需要核对产物和返工原因。")
        report.written_unchecked.add("结果不用返工")
    # 源文件里写的没查，到这里才知道其中哪些其实不适用。
    for name in list(report.unchecked):
        if report.why_not_applicable(name):
            del report.unchecked[name]
    task = head["做什么"]
    findings = [item_result(item, task) for item in report.items]
    checks = list(judgments)
    for block in report.catalog.blocks:
        for point in block["points"]:
            name = point["name"]
            state = report.state(name)
            if state is page.UNCHECKED:
                status, outcome = "not_selected", "insufficient"
            elif state is page.NOT_APPLICABLE:
                status, outcome = "not_applicable", "insufficient"
            elif state is page.VERIFY:
                status, outcome = "incomplete", "insufficient"
            else:
                status, outcome = "completed", "clear" if state is page.GOOD else "finding"
            checks.append(dict(id=point["id"], name=name, status=status, conclusion=outcome,
                               reason=report.unchecked.get(name) or report.why_not_applicable(name) or None,
                               locations=[f"#/assessment/findings/{i}" for i, item in enumerate(report.items)
                                          if name in item.points]))
    for i, data in enumerate(inputs):
        if data not in current_inputs:
            continue
        checks.append(dict(id=data["tool"], status=data["status"], conclusion=data["conclusion"],
                           locations=[f"#/assessment/inputs/{i}"]))
    decision = head.get("试用建议")
    if decision == "可直接使用":
        require(not failed and not unknown, "本版记录有失败或未知结果，不能判可直接使用")
        require(not any(x["status"] == "incomplete" for x in current_inputs), "脚本没查完，不能判可直接使用")
        require(not report.unsettled, f"这些发现没写成意见，也没写进「{source.HARMLESS}」，不能判可直接使用：" + "；".join(report.unsettled))
    if failed or unknown:
        checks.append(dict(id="outcome", status="incomplete" if unknown else "completed",
                           conclusion="finding" if failed else "insufficient",
                           locations=[run.title for run in current if run.fields.get("核验结果") != "通过"]))
    result = assessment.assessment("report.py", report.name, head["版本"], task, scope, checks, findings,
                                   inputs=inputs, sample=counts)
    if judgments and not any(row["status"] == "completed" for row in judgments) and result["conclusion"] == "clear":
        result["conclusion"] = "insufficient"
    scored = score.score(report)
    result.update(decision=decision, grade=head["档次"], score=scored.value, summary=head["总评"],
                  rules=dict(total=len(report.catalog.rules), applicable=scored.applicable, concluded=scored.concluded),
                  inspections=tally.count(report, current_inputs, judgments) if inputs else None)
    return result


def judgment_details(result):
    return semantic_review.details(result["checks"]) if result else []


def summary(result):
    if result is None:
        return []
    scope = result["scope"]
    lines = []
    if result["decision"]:
        lines.append("试用建议　" + result["decision"])
    lines.append("记录范围　%s　旧报告　%s　评测版本　%s" % (
        scope["records"] or "未说明", scope["previous_report"] or "未说明", scope["evaluation_version"]))
    for number, data in enumerate(result["inputs"], 1):
        version = {True: "本版", False: "其他版本", None: "版本未绑定"}[data["scope"]["version_match"]]
        lines.append("材料 %d　%s　%s，%s，%s" % (number, data["tool"], version,
                                           assessment.PROGRESS[data["status"]], assessment.OUTCOMES[data["conclusion"]]))
        if "record_counts" in data["scope"]:
            lines.append(usage.summary(data["scope"]["record_counts"], data["scope"]["records"]))
        if "eval_bank" in data["scope"]:
            lines.append("题库审查　识别 {cases} 道题，{observations} 处线索，{unknown} 处待核实。未运行评测。".format(
                **data["scope"]["eval_bank"]))
        if "eval_counts" in data["scope"]:
            lines.append("评测审查　可比较 {comparable} 题，双零 {zero} 题，"
                         "评分器失效 {failed} 题。分数波动 {varying} 题，裁判分歧 {votes} 处。".format(
                             comparable=data["scope"]["comparable"], **data["scope"]["eval_counts"]))
    for i, sample in enumerate(scope.get("record_review", []), 1):
        if any(sample["references"].values()):
            lines.append(f"使用明细第 {i} 条　应读资料中，" +
                         "整份读取 {whole} 份，局部读取或搜索 {partial} 份，未见读取 {unseen} 份，"
                         "结果或范围未知 {unknown} 份。未见读取不能直接判为漏读。".format(**sample["references"]))
    lines.extend(semantic_review.summary(result["checks"]))
    counts = result["sample"]
    if counts:
        if counts["denominator"] is None:
            lines.append(counts["kind"] + "　只说明给定个案，不估算频率。")
        else:
            lines.append("{kind}　{task}（{period}）。纳入条件为{criteria}。".format(**counts))
            pct = counts["failed"] / counts["denominator"]
            lines.append(("纳入 {included} 次，排除 {excluded} 次。已知 {denominator} 次，失败 {failed} 次"
                          "（{pct:.1%}），未知 {unknown} 次。").format(**counts, pct=pct).replace(".0%", "%"))
        if counts["synthetic"]:
            lines.append("以上为合成样本，不代表真实使用情况。")
    return lines
