#!/usr/bin/env python3
"""check.py — 静态检查一个 Skill 目录，只查读文件就能确定的事。

用法：
  check.py <Skill 目录> [--lint-only | --artifact <已生成的文本产物>] [--target portable|claude-code] [--tools auto|required|off]
           [--project <项目例外文件>] [--rule <公共编号> | --disable <公共编号>] [--format json|text]
           [--semantic-plan] [--semantic-rule <编号>] [--peer <另一候选名>] [--refactor]
           [--review-evals]

只读，不写文件，不联网，不执行被查 Skill 里的脚本。名字像密钥、凭据的文件不读内容。

退出码 0 无阻断项，1 有严重问题或公共 Lint 发现，2 没查完或参数错误。
"""
import argparse
import os
import re
import sys

# 本脚本会导入 checkup/ 里的模块。先关掉字节码缓存，才不会在 Skill 目录里生成文件。
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import checkup.base.common as common  # noqa: E402
import checkup.base.markdown as markdown  # noqa: E402
import checkup.lint.entry as entry  # noqa: E402
import checkup.lint.provenance as provenance  # noqa: E402
import checkup.base.python as python_script  # noqa: E402
import checkup.base.secrets as secrets  # noqa: E402
import checkup.base.to_read as to_read  # noqa: E402
import checkup.lint.security as security  # noqa: E402
import checkup.lint.shared as shared  # noqa: E402
import checkup.lint.text as text_check  # noqa: E402

ARTIFACT_FOLDERS = ("__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox", ".venv", "node_modules",
                    ".ipynb_checkpoints")
ARTIFACT_FILES = (".DS_Store", ".coverage", "Thumbs.db")
ARTIFACT_SUFFIXES = (".pyc", ".pyo", ".log", ".tmp", ".swp")
# 会整份进到产物里的文件类型。脚本里提到别的类型，多半是当数据读。
PRODUCT_SUFFIXES = (".js", ".css", ".html", ".htm", ".svg", ".xml", ".tmpl", ".tpl", ".txt", ".md")
EVAL_FOLDER = "evals"
NON_RUNTIME_FOLDERS = (EVAL_FOLDER, "tests", "test")
# 放模板的目录。里面的文件要复制出去才用，链接属于产物。
TEMPLATE_FOLDERS = ("assets", "templates")
TEST_NAME_RE = re.compile(r"test_.*\.py$|.*_test\.py$|.*\.(?:test|spec)\.[cm]?[jt]sx?$")
# 评测区里这些文件才可能是题。notes.md 这类说明不算。
CASE_RE = re.compile(r"(?:^|/)prompt\.md$|\.(?:jsonl?|csv|tsv|ya?ml)$", re.I)
EVAL_AUXILIARY = {"result", "results", "output", "outputs", "fixtures", "samples", "files", "graders", "assets"}
# 命令里脚本路径之前的部分：解释器，后面只有选项。中间还有别的词的，是把脚本当参数传。
PYTHON_CALL_RE = re.compile(r"\bpython[\d.]*((?:\s+(?:-[XW]\s+\S+|-\S+))*)\s+\S*$")
COPY_RE = re.compile(r"(?:^|[;&|]\s*)(?:cp|install|rsync)\s[^\n]*")


class SkillFiles:
    """Skill 目录里的文件。运行产物单独放，不进后面的检查。"""

    def __init__(self, root):
        self.root = root
        self.files = []
        self.artifacts = []
        self.entry_names = []
        self.outside_links = []
        self.special = []
        self.secrets = []
        self.unreadable = []
        self.written_secrets = {}   # {路径: [(行号, 是哪一种密钥)]}，读过内容的文件才有
        self._texts = {}
        self._root = os.path.realpath(root)
        for folder, folders, names in os.walk(root, onerror=lambda exc: self.unreadable.append(self.relative(exc.filename))):
            if folder == root:
                self.entry_names = [name for name in names + folders if name.lower() == "skill.md"]
            folders.sort()
            for name in list(folders):
                path = os.path.join(folder, name)
                if name in ARTIFACT_FOLDERS:
                    if top_folder(self.relative(path)) != EVAL_FOLDER:
                        self.artifacts.append(self.relative(path) + "/")
                    folders.remove(name)
                elif name == ".git":
                    folders.remove(name)
                elif os.path.islink(path):
                    self.outside_links.append(self.relative(path))
            for name in sorted(names):
                path = os.path.join(folder, name)
                if name in ARTIFACT_FILES or name.endswith(ARTIFACT_SUFFIXES):
                    if top_folder(self.relative(path)) != EVAL_FOLDER:
                        self.artifacts.append(self.relative(path))
                elif secrets.is_secret_file(path):
                    self.secrets.append(self.relative(path))
                elif os.path.islink(path) and not self.contains(os.path.realpath(path)):
                    self.outside_links.append(self.relative(path))
                elif not os.path.isfile(path):
                    self.special.append(self.relative(path))
                else:
                    self.files.append(self.relative(path))
        self.files.sort()
        self.artifacts.sort()
        self._readable = set(self.files)

    def relative(self, path):
        return os.path.relpath(path, self.root).replace(os.sep, "/")

    def absolute(self, path):
        return os.path.join(self.root, *path.split("/"))

    def contains(self, path):
        return path == self._root or path.startswith(self._root.rstrip(os.sep) + os.sep)

    def text(self, path):
        """返回文件内容，里面的密钥已经遮住。读不了或不是 UTF-8 时返回 None。"""
        if path not in self._texts:
            if path not in self._readable:
                return None
            try:
                with open(self.absolute(path), encoding="utf-8") as handle:
                    self._texts[path], self.written_secrets[path] = secrets.hide(handle.read())
            except (OSError, UnicodeDecodeError):
                self._texts[path] = None
        return self._texts[path]

    def exact_case(self, path):
        """逐级比对名字的大小写。macOS 缺省不分大小写，只问文件在不在会漏掉。"""
        folder = self.root
        for part in path.split("/"):
            if part in ("", ".", "..") or not self.contains(os.path.realpath(folder)):
                return False
            try:
                if part not in os.listdir(folder):
                    return False
            except (OSError, ValueError):
                return False
            folder = os.path.join(folder, part)
        return True

    def is_test(self, path):
        """测试用的文件，干活时不跑。只是名字像测试、说明里又提到的，不算。"""
        parts = path.split("/")
        if any(part in ("tests", "test") for part in parts[:-1]):
            return True
        if not TEST_NAME_RE.match(parts[-1]):
            return False
        named = re.compile(r"(?<![\w.-])%s(?!\w)" % re.escape(parts[-1]))
        return not any(named.search(self.text(document) or "") for document in instruction_files(self))


def top_folder(path):
    return path.split("/")[0] if "/" in path else ""


def suffix_of(path):
    return os.path.splitext(path)[1].lower()


# ── 包内链接 ───────────────────────────────────────────

def instruction_files(files):
    """给模型读的说明。模板目录下的 Markdown 不算。"""
    return [path for path in files.files
            if suffix_of(path) == ".md" and top_folder(path) not in NON_RUNTIME_FOLDERS + TEMPLATE_FOLDERS]


def check_links(report, files):
    checked = 0
    direct_links = {}
    scanned = 0
    for path in instruction_files(files):
        text = files.text(path)
        if text is None or "\0" in text:
            report.add_unverified("包内链接", "文件读不了，或不是 UTF-8", file=path, blocks_pass=True)
            continue
        scanned += 1
        for line, column, target, anchor in markdown.located_links(text):
            if markdown.is_placeholder(target) or target.startswith(("/", "~")):
                continue
            if path == "SKILL.md" and anchor:
                direct_links.setdefault(os.path.normpath(target).replace(os.sep, "/"), set()).add(anchor)
            checked += 1
            check_link(report, files, path, line, column, target)
        check_paths_in_code(report, files, path, text)
        text_check.check_personal_paths(report, path, text)
    report.add_completed("包内链接", "%d 份说明，%d 个链接，核对命令里的个人目录" % (scanned, checked))
    return direct_links


def candidates(path, target):
    """链接可以相对本文件，也可以相对 Skill 根目录。"""
    found = []
    for base in (os.path.dirname(path), ""):
        joined = os.path.normpath(os.path.join(base, target)).replace(os.sep, "/")
        if joined not in found:
            found.append(joined)
    return found


def check_link(report, files, path, line, column, target):
    """指到包外的不查。"""
    if not target or "\0" in target:
        report.add_finding("link-broken", "空目标" if not target else "NUL", "链接目标为空或含 NUL 字符",
                           file=path, line=line, column=column, empty_target=not target)
        return
    options = candidates(path, target)
    inside = [option for option in options if option != ".." and not option.startswith("../")]
    if not inside or options[0] not in inside:
        return
    for option in inside:
        if not files.contains(os.path.realpath(files.absolute(option))):
            report.add_unverified("包内链接", "目标经软链接指向包外，没有核对", file=path, line=line)
            return
        if option == ".":
            return
        if files.exact_case(option):
            full = files.absolute(option)
            if os.path.isfile(full) and not target.endswith("/"):
                return
            # 目录名也可能有点号，例如版本号。只按能识别的文件后缀判断类型。
            if os.path.isdir(full) and (target.endswith("/") or suffix_of(option) not in provenance.KNOWN_SUFFIXES):
                return
            report.add_finding("link-broken", target, "链接 %s 的目标缺失或文件与目录类型不符" % target,
                               file=path, line=line, column=column)
            return
    if any(os.path.exists(files.absolute(option)) for option in inside):
        report.add_finding("link-broken", target, "链接 %s 的大小写和文件名不一致，在区分大小写的系统上会断" % target,
                           file=path, line=line, column=column)
    elif "/" not in target and "." not in target:
        report.add_unverified("包内链接", "%s 不像文件路径，也没有这个文件" % target, file=path, line=line)
    else:
        report.add_finding("link-broken", target, "链接指向的 %s 不存在" % target, file=path, line=line, column=column)


def check_paths_in_code(report, files, path, text):
    """反引号里的裸路径和命令里的路径，可能是运行时才生成的产物，也可能在用户的项目里，找不到不能算断链。"""
    seen = set()
    for found, where, maybe in ((markdown.bare_paths(text), "反引号里", "是运行时才生成"),
                                (markdown.command_paths(text, os.path.basename(os.path.realpath(files.root))), "命令里", "指用户项目里的文件，或者运行时才生成")):
        for line, target in found:
            if target in seen or any(files.exact_case(option) for option in candidates(path, target.rstrip("/"))):
                continue
            seen.add(target)
            report.add_unverified("包内链接", "%s的 %s 在包里找不到，可能是断链，也可能%s" % (where, target, maybe), file=path, line=line)


# ── 运行产物和字节码缓存 ───────────────────────────────────────

def check_artifacts(report, files):
    for path in files.artifacts:
        report.add_finding("artifact-in-skill-dir", path, "Skill 目录里有运行产物 %s" % path, file=path)
    report.add_completed("运行产物", "%d 个文件，另有 %d 处产物" % (len(files.files), len(files.artifacts)))


def runs_in_place(files, path):
    return top_folder(path) not in (EVAL_FOLDER,) + TEMPLATE_FOLDERS and not files.is_test(path)


def read_python_scripts(report, files):
    """返回 {相对路径: ScriptFacts}。评测和测试用的脚本干活时不跑，模板要复制出去才跑，都不查。"""
    facts = {}
    for path in files.files:
        if suffix_of(path) != ".py" or not runs_in_place(files, path):
            continue
        text = files.text(path)
        try:
            if text is None:
                raise ValueError("读不了，或不是 UTF-8")
            facts[path] = python_script.read_script(files.absolute(path), text, files.root)
        except (SyntaxError, ValueError, RecursionError) as exc:
            report.add_unverified("字节码缓存", "这个 Python 文件解析不了：%s" % exc, file=path, blocks_pass=True)
    return facts


def calls_without_cache(files, path):
    """说明里用 python 跑这个脚本的每一处，有没有关字节码缓存。"""
    script = re.compile(to_read.path_pattern(path))
    found = []
    for document in instruction_files(files):
        # 续行接成一行。占位里可以有空格，先换掉。
        text = re.sub(r"<[^<>\n]*>", "X", (files.text(document) or "").replace("\\\n", " "))
        for line in text.split("\n"):
            for match in script.finditer(line):
                before = line[:match.start()].rpartition("`")[2]
                call = PYTHON_CALL_RE.search(before)
                if call:
                    found.append("PYTHONDONTWRITEBYTECODE" in before or bool(re.search(r"\s-[A-Za-z]*B", call.group(1))))
    return found


def check_bytecode(report, files, facts):
    imported = {target for script in facts.values() for _, _, target, _ in script.local_imports if target}
    for path, script in sorted(facts.items()):
        # 只被别的脚本导入的模块自己不启动，缓存关不关由启动的那个脚本决定。
        # 用了相对导入的文件没法直接启动，也算这一类。
        relative_import = any(name.startswith(".") for _, name, _, _ in script.local_imports)
        only_imported = relative_import or files.absolute(path) in imported and not script.has_main_guard
        exposed = [] if only_imported else script.unprotected_imports()
        calls = calls_without_cache(files, path) if exposed else []
        if not exposed or calls and all(calls):
            continue
        line, name, _, _ = exposed[0]
        late = script.cache_disabled_at is not None
        message = "导入了本地模块 %s，%s" % (
            name, "关字节码缓存那一行在导入之后，来不及" if late else "没有关字节码缓存，运行时会生成 __pycache__")
        if any(calls):
            message += "。说明里只有一部分命令关了缓存"
        report.add_finding("script-writes-bytecode", name, message, file=path, line=line,
                           disposition=common.TO_VERIFY if any(calls) else None)
    report.add_completed("字节码缓存", "%d 个 Python 脚本" % len(facts))
    if any(suffix_of(path) == ".py" and not runs_in_place(files, path) for path in files.files):
        report.add_not_checked("测试、评测和 assets/、templates/ 下的脚本会不会留下字节码缓存", "干活时不会在 Skill 目录里直接跑它们，没查")


# ── 进产物的注释 ───────────────────────────────────────────

def files_going_into_output(files, facts):
    """找出会被整份内联或复制进产物的文件。返回 {相对路径: 依据}。

    依据是推断：脚本里写了这个文件的名字，或把主名和后缀分开写，或说明里有复制它的命令。
    """
    found = {}
    documents = [(path, files.text(path) or "") for path in instruction_files(files)]
    for path in files.files:
        if suffix_of(path) not in PRODUCT_SUFFIXES or top_folder(path) in NON_RUNTIME_FOLDERS + ("scripts", "references"):
            continue
        if "/" not in path:
            continue
        name = os.path.basename(path)
        stem, suffix = os.path.splitext(name)
        for script_path, script in sorted(facts.items()):
            whole = [line for line, text in script.strings if re.search(r"(?:^|/)" + re.escape(name) + "$", text)]
            stems = [line for line, text in script.strings if text == stem]
            suffixes = [line for line, text in script.strings if text == suffix]
            if whole or stems and suffixes:
                found[path] = "%s:%d 用到了它" % (script_path, (whole or stems)[0])
                break
        if path in found:
            continue
        for document, text in documents:
            for number, line in enumerate(text.split("\n"), 1):
                command = COPY_RE.search(line)
                if command and path in command.group(0):
                    found[path] = "%s:%d 有复制它的命令" % (document, number)
    return found


def artifact_lines(paths):
    """只核对用户指定的现有文本，返回非空行，不把交付物内容复制到报告。"""
    lines = set()
    for path in paths:
        if secrets.is_secret_file(path) or not os.path.isfile(path):
            raise ValueError("产物受限或不是普通文件")
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                if "\0" in line:
                    raise ValueError("产物包含二进制内容")
                if line.strip():
                    lines.add(secrets.hide(line)[0].strip())
    return lines


def check_output_comments(report, files, going_out, artifacts):
    """无产物时仅推断。给出产物时只报告仍能逐行定位的注释。"""
    actual = None
    if artifacts:
        try:
            actual = artifact_lines(artifacts)
        except (OSError, ValueError):
            report.add_unverified("进产物的注释", "指定产物受限或不是可读的 UTF-8 文本，保留源码线索", blocks_pass=True)
    found = []
    for path in sorted(going_out):
        text = files.text(path)
        if text is None:
            report.add_unverified("进产物的注释", "文件读不了，或不是 UTF-8", file=path, blocks_pass=True)
            continue
        comments = provenance.comment_lines(suffix_of(path), text)
        if actual is not None:
            lines = text.split("\n")
            comments = [(line, words) for line, words in comments if lines[line - 1].strip() in actual]
        if comments:
            shown = [{"line": line, "text": words if len(words) <= 120 else words[:120] + "…"} for line, words in comments[:4]]
            found.append({"file": path, "comment_lines": len(comments), "first_comments": shown})
    if found:
        count = sum(item["comment_lines"] for item in found)
        scope = "指定产物中仍有相同的注释行" if actual is not None else "写出时没有去掉的话，会跟着进产物"
        report.add_finding(
            "comments-in-output", "注释", "%d 个资源文件里有注释，共 %d 行。%s。%s" % (len(found), count, scope, "；".join(
                "%s 有 %d 行，从第 %d 行起" % (item["file"], item["comment_lines"], item["first_comments"][0]["line"]) for item in found)),
            file=found[0]["file"], line=found[0]["first_comments"][0]["line"], evidence=common.INFERRED, goes_into_output=True,
            comment_lines=count, files=found)
    report.add_completed("进产物的注释", "%d 份候选资源，%s" % (
        len(going_out), "按源码推断" if actual is None else "逐行对照 %d 份指定产物" % len(artifacts)))


# ── 题库 ─────────────────────────────────────────────

def check_evals(report, files):
    candidates = [path for path in files.files if top_folder(path) == EVAL_FOLDER and CASE_RE.search(path)
                  and not EVAL_AUXILIARY.intersection(path.split("/")[1:-1])
                  and os.path.basename(path) not in ("case.yaml", "case.yml", "aggregate-result.json")]
    # 一道题一个目录的，题面只有 prompt.md。旁边的会话记录和样本数据是给这道题用的。
    folders = {os.path.dirname(path) for path in candidates if os.path.basename(path).lower() == "prompt.md"} - {EVAL_FOLDER}
    candidates = [path for path in candidates if os.path.dirname(path) not in folders or os.path.basename(path).lower() == "prompt.md"]
    if not candidates:
        report.add_finding("no-evals", "题库", "evals/ 里没找到可识别的题目，包外题库未查",
                           impact="单看这个目录，无法用现成题目复验改动。")
    report.add_completed("有没有题库", "evals/ 里有 %d 份候选题目文件，未运行或判断质量" % len(candidates))
    return candidates


# ── 入口 ─────────────────────────────────────────────

def runtime_documents(report, files):
    """专项检查只读可用文本。公共检查还需知道哪些适用文件无法读取。"""
    documents = {path: files.text(path) for path in files.files
                 if top_folder(path) not in NON_RUNTIME_FOLDERS and not files.is_test(path)}
    left_out = len(files.files) - len(documents)
    if left_out:
        report.add_not_checked("测试和评测文件里的密钥和看不见的字符",
                               "tests/、evals/ 和测试命名的文件，干活时不用，共 %d 个文件，没查" % left_out)
    skipped = [path for path, text in documents.items() if text is None or "\0" in text]
    if skipped:
        report.add_not_checked("未检查隐藏字符和凭据特征的文件", "读不了或不是 UTF-8 文本：" + "、".join(skipped))
    readable = {path: text for path, text in documents.items() if text is not None and "\0" not in text}
    return readable, ((path, text) for path, text in documents.items() if top_folder(path) not in TEMPLATE_FOLDERS)


def check(directory, lint_only=False, target=None, tools="auto", *, rules=None, disable=None, project=None, artifacts=(),
          semantic_options=None, review_evals=False):
    if lint_only and review_evals:
        raise ValueError("--lint-only 不能同时审查题库")
    report = common.Report("check.py")
    files = SkillFiles(directory)
    name = os.path.basename(os.path.realpath(directory))
    skill = {"name": name, "directory": directory, "files": len(files.files)}
    lint = {"version": 1, "only": lint_only, "target": target}
    for path in files.unreadable:
        report.add_unverified("目录", "子目录读不了", file=path, blocks_pass=True)
    for path in files.special:
        report.add_unverified("目录", "不是可读的普通文件，没有打开", file=path)
    for path in files.outside_links:
        report.add_unverified("目录", "软链接，没有跟进去查", file=path)
    for path in files.secrets:
        report.add_unverified("目录", "名字像存密钥的文件，没有读内容。看它该不该放在这里", file=path)
    if not files.entry_names:
        found = [path for path in files.files if path.endswith("/SKILL.md")]
        # 用软链接装的 Skill，只看链接目标里有没有 SKILL.md，不跟进去查别的。
        found += [path + "/SKILL.md" for path in files.outside_links if os.path.isfile(files.absolute(path + "/SKILL.md"))]
        nested = sorted(path[:-len("/SKILL.md")] for path in found if top_folder(path) not in NON_RUNTIME_FOLDERS + TEMPLATE_FOLDERS)
        if nested:
            skill["candidates"] = nested
            report.add_unverified("目录", "请分别检查候选 Skill 目录：" + "、".join(nested), blocks_pass=True)
            return report.as_dict(skill=skill, lint=lint, files_going_into_output=[])
    entry.check_spec(report, files, name, target)
    direct_links = check_links(report, files)
    check_artifacts(report, files)
    going_out = {}
    documents, texts = runtime_documents(report, files)
    if lint_only:
        report.add_not_checked("字节码缓存和进产物的注释", "--lint-only 不查，也不列待读清单")
    else:
        facts = read_python_scripts(report, files)
        check_bytecode(report, files, facts)
        going_out = files_going_into_output(files, facts)
        check_output_comments(report, files, going_out, artifacts)
    instructions = {path: documents[path] for path in instruction_files(files) if path in documents}
    text_check.check_references(report, instructions, direct_links)
    text_check.check_repeats(report, instructions)
    lint["eval_candidates"] = check_evals(report, files)
    if review_evals:
        from checkup.base import eval_bank

        bank = eval_bank.review(files, name, lint["eval_candidates"])
        for item in bank["unknown"]:
            if item["kind"] != "manual":
                report.add_unverified("评测题库", item["reason"], file=item["file"], line=item["line"], blocks_pass=True)
    security.check_config(report, files.files)
    security.check(report, documents, files)
    lint["common"] = shared.check(report, directory, texts, tools, rules=rules, disable=disable, project=project)
    for finding in report.findings:
        if finding["rule"] not in ("script-writes-bytecode", "comments-in-output"):
            finding.setdefault("lint_id", finding["rule"])
    report.add_not_checked("要读懂才能判断的", "由模型判断，见 SKILL.md 里的问题")
    result = report.as_dict(
        skill=skill, lint=lint,
        files_going_into_output=[{"file": path, "reason": reason, "evidence": common.INFERRED}
                                 for path, reason in sorted(going_out.items())])
    if not lint_only:
        scripts = {path: files.text(path) for path in files.files
                   if runs_in_place(files, path) and to_read.is_script(path, files.text(path))}
        result["to_read"] = to_read.collect(instructions, scripts)
    if review_evals:
        result["eval_review"] = bank
    if semantic_options is not None:
        from checkup.base import semantic

        result["semantic_plan"] = semantic.plan(documents, result, target=target, **semantic_options)
        # 核对报告时只重新打开明确引用的文件，不按外部 JSON 提供的路径遍历。
        result["semantic_files"] = {path: semantic.fingerprint(text) for path, text in documents.items()}
    if result["exit_code"] == 0 and lint["common"]["exit_code"] == 1:
        result["exit_code"] = 1
        result["status"] = "查完，公共 Lint 有发现，需复核"
    return result


def semantic_summary(plan):
    rows = ["", "语义审查候选（尚未判断）"]
    for key, item in plan["checks"].items():
        if item["status"] != "pending":
            continue
        rows.append(f"- {key}　{item['title']}（{item['trigger']}）")
        rows.append(f"  核对　{item['evidence']}。反例或限制　{item['limit']}。")
        if item["signals"]:
            rows.append("  静态证据　" + "、".join(item["signals"]))
    if len(rows) == 2:
        rows.append("- 所选范围内没有适用项，未进行语义判断。")
    return rows


def main():
    parser = argparse.ArgumentParser(description="静态检查一个 Skill 目录，只查读文件就能确定的事。",
                                     epilog="退出码 0 无阻断项，1 有严重问题或公共 Lint 发现，2 没查完或参数错误。")
    parser.add_argument("directory", help="Skill 目录")
    parser.add_argument("--target-version", metavar="版本", help="被查版本标识，合并报告时须与源稿相同")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--lint-only", action="store_true", help="只做文件检查，不查字节码缓存和进产物的注释，不列待读清单")
    mode.add_argument("--artifact", action="append", metavar="文件", help="只对照明确指定的已有文本产物中的注释，可重复")
    parser.add_argument("--tools", choices=("auto", "required", "off"), default="auto",
                        help="外部工具缺省用已初始化版本，required 要求可用，off 只用标准库")
    parser.add_argument("--project", help="显式提供公共规则的项目例外 JSON 文件")
    filters = parser.add_mutually_exclusive_group()
    filters.add_argument("--rule", action="append", help="公共检查只选指定编号，可重复，保留专项检查")
    filters.add_argument("--disable", action="append", help="本次排除指定公共编号，可重复，保留专项检查")
    parser.add_argument("--target", choices=("portable", "claude-code"), help="额外核对跨宿主写法或 Claude Code 兼容性")
    parser.add_argument("--semantic-plan", action="store_true", help="按材料列出语义审查问题，不自动作判断")
    parser.add_argument("--semantic-rule", action="append", default=[], metavar="编号", help="只列指定的语义检查，可重复")
    parser.add_argument("--peer", action="append", default=[], metavar="名称", help="用户已提供的其他候选名称，可重复，不搜索本机")
    parser.add_argument("--refactor", action="store_true", help="用户要求改造时纳入组织方式审查")
    parser.add_argument("--review-evals", action="store_true", help="只读检查包内题面和评分器，不运行评测")
    parser.add_argument("--format", choices=("json", "text"), default="json", help="输出格式，缺省 json")
    args = parser.parse_args()
    options = None
    if args.semantic_plan or args.semantic_rule or args.peer or args.refactor:
        if args.lint_only:
            parser.error("--lint-only 不能同时生成语义审查计划")
        options = dict(selected=args.semantic_rule, peers=args.peer, refactor=args.refactor)
    directory = os.path.abspath(args.directory)
    if not os.path.isdir(directory):
        parser.error("目录不存在：%s" % args.directory)
    try:
        os.listdir(directory)
    except OSError as exc:
        parser.error("目录读不了：%s（%s）" % (args.directory, "没有读权限" if isinstance(exc, PermissionError) else exc.strerror))
    try:
        result = check(directory, args.lint_only, args.target, args.tools,
                       rules=args.rule, disable=args.disable, project=args.project, artifacts=args.artifact,
                       semantic_options=options, review_evals=args.review_evals)
    except ValueError as exc:
        parser.error(str(exc))
    if args.target_version:
        result["skill"]["version"] = args.target_version
    lines = ["%s：%s" % (result["skill"]["name"], result["status"])]
    inlined = result["files_going_into_output"]
    if not args.lint_only and "candidates" not in result["skill"]:
        lines += ["", "会整份进到产物里的文件（推断，%d）" % len(inlined)]
        lines += ["- %s：%s" % (item["file"], item["reason"]) for item in inlined] or ["- 查过，没有"]
        lines += to_read.text_lines(result["to_read"])
    if "candidates" not in result["skill"]:
        lines += shared.summary(result["lint"]["common"]) + ["", "Skill 专项"]
        lines += common.findings_text(result)
    if "semantic_plan" in result:
        lines += semantic_summary(result["semantic_plan"])
    if "eval_review" in result:
        bank = result["eval_review"]
        lines += ["", f"题库审查　识别 {len(bank['cases'])} 道题，未运行评测"]
        for item in bank["observations"]:
            lines.append("- {id}　{file}:{line}　{reason}".format(**item))
        for item in bank["unknown"]:
            if item["kind"] == "manual":
                lines.append("- 待复核　{file}:{line}　{reason}".format(**item))
    common.print_result(result, args.format, lines + common.scope_text(result))
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(common.run(main))
