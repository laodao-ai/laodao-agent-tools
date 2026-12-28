#!/usr/bin/env python3
"""check.py — 静态检查一个 Skill 目录，只查读文件就能确定的事。

用法：
  check.py <Skill 目录> [--format json|text]
  check.py <放了多个 Skill 的目录> [--format json|text]

第二种只查这些 Skill 的描述有没有重叠。每个 Skill 自己的问题要分别查。
给的是仓库根目录时，往下找三层，列出 Skill 在哪，返回 2。
只读，不写文件，不联网，不执行被查 Skill 里的脚本。名字像密钥、凭据的文件不读内容。

退出码：0 查完，没有严重问题 | 1 查完，有严重问题 | 2 没查完，或参数错误（原因写在 stderr）
"""
import argparse
import os
import re
import sys

# 本脚本会导入同目录的模块。先关掉字节码缓存，才不会在 Skill 目录里生成文件。
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import checkup_common as common  # noqa: E402
import checkup_evals as evals_check  # noqa: E402
import checkup_frontmatter as frontmatter  # noqa: E402
import checkup_gitignore as gitignore  # noqa: E402
import checkup_hosts as hosts  # noqa: E402
import checkup_markdown as markdown  # noqa: E402
import checkup_provenance as provenance  # noqa: E402
import checkup_python as python_script  # noqa: E402
import checkup_scripts as scripts_check  # noqa: E402
import checkup_secrets as secrets  # noqa: E402
import checkup_security as security  # noqa: E402
import checkup_text as text_check  # noqa: E402

ARTIFACT_FOLDERS = ("__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox", ".venv", "node_modules",
                    ".ipynb_checkpoints")
ARTIFACT_FILES = (".DS_Store", ".coverage", "Thumbs.db")
ARTIFACT_SUFFIXES = (".pyc", ".pyo", ".log", ".tmp", ".swp")
OTHER_SCRIPT_SUFFIXES = (".sh", ".bash", ".zsh", ".js", ".mjs", ".cjs", ".ts", ".rb", ".pl", ".ps1")
# 会整份进到产物里的文件类型。脚本里提到别的类型，多半是当数据读。
PRODUCT_SUFFIXES = (".js", ".css", ".html", ".htm", ".svg", ".xml", ".tmpl", ".tpl", ".txt", ".md")
EVAL_FOLDER = "evals"
NON_RUNTIME_FOLDERS = (EVAL_FOLDER, "tests", "test")
# 放模板的目录。里面的文件要复制出去才用，链接属于产物。
TEMPLATE_FOLDERS = ("assets", "templates")
TEST_NAME_RE = re.compile(r"test_.*\.py$|.*_test\.py$|.*\.(?:test|spec)\.[cm]?[jt]sx?$")
# 给的目录不是 Skill 时，往下找几层放 Skill 的目录。
LEVELS_BELOW = 3
# 评测区里这些文件才可能是题。notes.md 这类说明不算。
CASE_RE = re.compile(r"(?:^|/)prompt\.md$|\.(?:jsonl?|csv|tsv|ya?ml)$", re.I)
LICENSE_FILE_RE = re.compile(r"^(licen[sc]e|notice|copying|third[-_]?party)", re.I)
COPY_RE = re.compile(r"(?:^|[;&|]\s*)(?:cp|install|rsync)\s[^\n]*")


class SkillFiles:
    """Skill 目录里的文件。运行产物单独放，不进后面的检查。"""

    def __init__(self, root):
        self.root = root
        self.files = []
        self.artifacts = []
        self.outside_links = []     # SKILL.md 不算在内：各家 Agent 都会顺着链接读它，要照常查
        self.secrets = []
        self.unreadable = []
        self.written_secrets = {}   # {路径: [(行号, 是哪一种密钥)]}，读过内容的文件才有
        self._texts = {}
        for folder, folders, names in os.walk(root, onerror=lambda exc: self.unreadable.append(self.relative(exc.filename))):
            for name in list(folders):
                path = os.path.join(folder, name)
                if name in ARTIFACT_FOLDERS:
                    self.artifacts.append(self.relative(path) + "/")
                    folders.remove(name)
                elif name == ".git":
                    folders.remove(name)
                elif os.path.islink(path):
                    self.outside_links.append(self.relative(path))
            for name in names:
                path = os.path.join(folder, name)
                if name in ARTIFACT_FILES or name.endswith(ARTIFACT_SUFFIXES):
                    self.artifacts.append(self.relative(path))
                elif os.path.islink(path) and not self.contains(os.path.realpath(path)) and self.relative(path) != "SKILL.md":
                    self.outside_links.append(self.relative(path))
                elif security.is_secret_file(name):
                    self.secrets.append(self.relative(path))
                else:
                    self.files.append(self.relative(path))
        self.files.sort()
        self.artifacts.sort()

    def relative(self, path):
        return os.path.relpath(path, self.root).replace(os.sep, "/")

    def absolute(self, path):
        return os.path.join(self.root, *path.split("/"))

    def contains(self, path):
        root = os.path.realpath(self.root)
        return path == root or path.startswith(root + os.sep)

    def text(self, path):
        """返回文件内容，里面的密钥已经遮住。读不了或不是 UTF-8 时返回 None。"""
        if path not in self._texts:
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
            try:
                if part not in os.listdir(folder):
                    return False
            except OSError:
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


# ── 开放规范 ───────────────────────────────────────────

SPEC_FIELDS_CHECKED = ("name", "description", "compatibility", "metadata", "allowed-tools")


def check_spec(report, files, folder_name):
    """返回 ({字段名: 字段}, 没读出来的字段)。没有 frontmatter，或整个没读出来时，前一项是 None。"""
    names = os.listdir(files.root)
    if "SKILL.md" not in names:
        similar = [name for name in names if name.lower() == "skill.md"]
        message = "文件名是 %s，要改成 SKILL.md，大小写要一致" % similar[0] if similar else "目录里没有 SKILL.md"
        report.add_finding("skill-md-missing", "SKILL.md", message, file=similar[0] if similar else None)
        report.add_completed("开放规范", "没有 SKILL.md，其余条款不适用")
        return None, frontmatter.Unread()
    text = files.text("SKILL.md")
    if text is None or "\0" in text:
        reason = "SKILL.md 读不了，或不是 UTF-8" if text is None else "SKILL.md 里有 NUL 字符，不是正常的文本，没有往下查"
        report.add_unverified("开放规范", reason, file="SKILL.md", blocks_pass=True)
        return None, frontmatter.Unread(whole=True)
    try:
        lines, body, body_line = frontmatter.split_document(text)
    except frontmatter.Missing as exc:
        report.add_finding("frontmatter-missing", "frontmatter", exc.reason, file="SKILL.md", line=exc.line)
        report.add_completed("开放规范", "没有 frontmatter，字段的条款不适用")
        return None, frontmatter.Unread()
    if not body.strip():
        report.add_finding("body-missing", "正文", "frontmatter 后面没有正文", file="SKILL.md")
    text_check.check_body_length(report, body, body_line)
    try:
        fields, skipped = frontmatter.parse_known(lines)
    except frontmatter.InvalidYaml as exc:
        report.add_finding("frontmatter-invalid", "frontmatter", exc.reason, file="SKILL.md", line=exc.line)
        report.add_unverified("开放规范", "frontmatter 不是合法的 YAML，字段的条款没法查，改好后重跑",
                              file="SKILL.md", line=exc.line, blocks_pass=True)
        return None, frontmatter.Unread(frontmatter.top_level_keys(lines), whole=True)
    except frontmatter.Unsupported as exc:
        report.add_unverified("开放规范", "frontmatter 解析不了：%s。字段的条款没查" % exc.reason,
                              file="SKILL.md", line=exc.line, blocks_pass=True)
        return None, frontmatter.Unread(frontmatter.top_level_keys(lines), whole=True)
    unread = frontmatter.Unread({key: item.line for key, item in skipped.items()})
    # hooks 只看写没写，值读不懂不影响检查。
    skipped = {key: item for key, item in skipped.items() if key != "hooks"}
    for key, item in skipped.items():
        report.add_unverified("开放规范", "字段 %s 的值没读懂（第 %d 行：%s），只跳过了这一个字段" % (key, item.reason_line, item.reason),
                              file="SKILL.md", line=item.line, blocks_pass=True)
    if "name" not in skipped:
        check_name(report, fields.get("name"), folder_name)
    if "description" not in skipped:
        check_description(report, fields.get("description"))
    check_optional_fields(report, fields)
    checked = ["SKILL.md"] + ([] if skipped else ["frontmatter"]) + [name for name in SPEC_FIELDS_CHECKED if name not in skipped]
    report.add_completed("开放规范", "、".join(checked))
    return fields, unread


def has_text(field):
    return field is not None and field.kind not in ("null", "map", "list") and bool(field.value.strip())


def check_name(report, field, folder_name):
    if not has_text(field):
        report.add_finding("name-missing", "name", "没有写 name，或不是文字", file="SKILL.md",
                           line=field.line if field else 1)
        return
    name, line = field.value, field.line
    if len(name) > 64:
        report.add_finding("name-length", "name", "name 有 %d 个字符，上限 64" % len(name), file="SKILL.md", line=line)
    wrong = sorted({char for char in name if not (char == "-" or char.isalnum()) or char.lower() != char})
    unusual = sorted({char for char in name if char not in wrong and not re.match(r"[a-z0-9-]", char)})
    if wrong:
        report.add_finding("name-charset", "name", "name 里有不允许的字符：%s" % " ".join(map(repr, wrong)),
                           file="SKILL.md", line=line)
    if unusual:
        report.add_unverified("开放规范", "name 里有 a-z 以外的字母：%s。规范同时写了 unicode 和 a-z，是否允许有歧义"
                              % " ".join(unusual), file="SKILL.md", line=line)
    if name.startswith("-") or name.endswith("-") or "--" in name:
        report.add_finding("name-hyphen", "name", "name 以连字符开头或结尾，或连用了连字符：%s" % name,
                           file="SKILL.md", line=line)
    if name != folder_name:
        report.add_finding("name-dir-mismatch", "name", "name 是 %s，目录名是 %s" % (name, folder_name),
                           file="SKILL.md", line=line)


def check_description(report, field):
    if not has_text(field):
        report.add_finding("description-missing", "description", "没有写 description，或是空的，或不是文字",
                           file="SKILL.md", line=field.line if field else 1)
    elif len(field.value) > 1024:
        report.add_finding("description-length", "description",
                           "description 有 %d 个字符，上限 1024" % len(field.value), file="SKILL.md", line=field.line)


def check_optional_fields(report, fields):
    compatibility = fields.get("compatibility")
    if compatibility:
        value = compatibility.value if isinstance(compatibility.value, str) else ""
        if not 1 <= len(value.strip()) or len(value) > 500:
            report.add_finding("compatibility-length", "compatibility",
                               "compatibility 有 %d 个字符，要在 1 到 500 之间" % len(value),
                               file="SKILL.md", line=compatibility.line)
    metadata = fields.get("metadata")
    if metadata and metadata.kind != "map":
        report.add_finding("metadata-type", "metadata", "metadata 不是键值映射", file="SKILL.md", line=metadata.line)
    elif metadata:
        for key, field in metadata.value.items():
            if field.kind == "ambiguous":
                report.add_unverified("开放规范", "metadata.%s 没加引号，不同的 YAML 版本解析出的类型不同" % key,
                                      file="SKILL.md", line=field.line)
            elif field.kind != "str":
                report.add_finding("metadata-type", "metadata." + key,
                                   "metadata.%s 的值不是字符串。数字和 true、false 要加引号" % key,
                                   file="SKILL.md", line=field.line)
    tools = fields.get("allowed-tools")
    if tools and (tools.kind != "str" or "," in re.sub(r"\([^)]*\)", "", tools.value)):
        report.add_finding("allowed-tools-type", "allowed-tools", "allowed-tools 不是用空格分隔的字符串",
                           file="SKILL.md", line=tools.line)


# ── 包内链接 ───────────────────────────────────────────

def instruction_files(files):
    """给模型读的说明。模板目录下的 Markdown 不算。"""
    return [path for path in files.files
            if suffix_of(path) == ".md" and top_folder(path) not in NON_RUNTIME_FOLDERS + TEMPLATE_FOLDERS]


def check_links(report, files):
    """返回说明里提到、但不在包里的路径：{路径: [位置]}。"""
    checked = 0
    outside = {}
    documents = instruction_files(files)
    for path in documents:
        text = files.text(path)
        if text is None:
            report.add_unverified("包内链接", "文件读不了，或不是 UTF-8", file=path, blocks_pass=True)
            continue
        for line, target in markdown.links(text):
            if markdown.is_placeholder(target):
                continue
            checked += 1
            if check_link(report, files, path, line, target):
                outside.setdefault(target, []).append(common.place(path, line))
        check_paths_in_code(report, files, path, text)
        for line, target in markdown.mentioned_paths(text):
            if not in_package(files, path, target):
                outside.setdefault(target, []).append(common.place(path, line))
    report.add_completed("包内链接", "%d 份说明，%d 个链接" % (len(documents), checked))
    report.add_completed("包外路径", "%d 份说明，提到 %d 个" % (len(documents), len(outside)))
    return outside


def in_package(files, path, target):
    """在包里找得到，或者是 scripts/ 这类包内目录下的路径。后一种找不到时由 check_paths_in_code 报。"""
    if target.startswith(("/", "~")):
        return False
    if re.match(r"^(\./)?" + markdown.PACKAGE_FOLDERS, target):
        return True
    return any(not option.startswith("..") and files.exact_case(option) for option in candidates(path, target.rstrip("/")))


def candidates(path, target):
    """链接可以相对本文件，也可以相对 Skill 根目录。"""
    found = []
    for base in (os.path.dirname(path), ""):
        joined = os.path.normpath(os.path.join(base, target)).replace(os.sep, "/")
        if joined not in found:
            found.append(joined)
    return found


def check_link(report, files, path, line, target):
    """链接指到包外时返回真。"""
    if target.startswith(("/", "~")):
        return True
    options = candidates(path, target)
    inside = [option for option in options if option != ".." and not option.startswith("../")]
    if any(option == "." or files.exact_case(option) for option in inside):
        return False
    if not inside or options[0] not in inside:
        return True
    if any(os.path.exists(files.absolute(option)) for option in inside):
        report.add_finding("link-broken", target, "链接 %s 的大小写和文件名不一致，在区分大小写的系统上会断" % target,
                           file=path, line=line)
    elif "/" not in target and "." not in target:
        report.add_unverified("包内链接", "%s 不像文件路径，也没有这个文件" % target, file=path, line=line)
    else:
        report.add_finding("link-broken", target, "链接指向的 %s 不存在" % target, file=path, line=line)
    return False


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


# 路径后面跟着「:行号」的是示例输出里的调用栈。
HOME_PATH_RE = re.compile(r"(?<![\w.$}~-])(?:/(?:Users|home)/([^/\\\s`\"'<>${}()*:,;|\[\]…]+)/|[A-Za-z]:\\{1,2}Users\\{1,2}([^\\\s`\"'<>${}%*:,;|]+)\\)"
                          r"(?![^\s`\"']*:\d)")
# 举例用的名字，和各种系统、镜像、托管环境里固定的名字。
NOT_A_PERSON_RE = re.compile(r"shared|public|users?|user-?name|your-?(?:user)?-?name|you|me|name|demo|example|test|foo|bar|x+|john|jane|alice|bob"
                             r"|www|root|app|git|node(?:js)?|ubuntu|debian|runner|vscode|codespace|coder|sandbox|ec2-user|jovyan|linuxbrew"
                             r"|.*(?:某|你的|用户|名字).*|\.+", re.I)


def check_home_paths(report, documents):
    """写死了某个人主目录的路径，合成一条。"""
    places = {}
    for path, text in documents.items():
        for number, line in enumerate(text.split("\n"), 1):
            for match in HOME_PATH_RE.finditer(line):
                if not NOT_A_PERSON_RE.fullmatch(match.group(1) or match.group(2)):
                    places.setdefault(match.group(0), []).append((path, number))
    if places:
        path, line = next(iter(places.values()))[0]
        report.add_finding("personal-path", "主目录", "写死了个人主目录：%s。只给自己用的可以留" % "；".join(
            "%s 在 %s" % (home, common.compact(found)) for home, found in places.items()),
            file=path, line=line, places={home: [common.place(*item) for item in found] for home, found in places.items()})
    report.add_completed("个人主目录", "%d 个文件" % len(documents))


# ── 运行产物和写文件 ───────────────────────────────────────

def check_artifacts(report, files):
    for path in files.artifacts:
        source = gitignore.ignored_by(files.absolute(path.rstrip("/")))
        message = "Skill 目录里有运行产物 %s" % path
        impact = None
        if source:
            message += "。已被 %s 忽略" % os.path.relpath(source, os.path.realpath(files.root)).replace(os.sep, "/")
            impact = "随 git 发布时带不出去。用复制目录、打压缩包这类办法发布时仍会带上。"
        report.add_finding("artifact-in-skill-dir", path, message, file=path, impact=impact, git_ignored=bool(source))
    report.add_completed("运行产物", "%d 个文件，另有 %d 处产物" % (len(files.files), len(files.artifacts)))


def runs_in_place(files, path):
    return top_folder(path) not in (EVAL_FOLDER,) + TEMPLATE_FOLDERS and not files.is_test(path)


def runnable_scripts(files):
    """干活时会直接跑的脚本：[(路径, 后缀, 内容)]。"""
    found = [(path, suffix_of(path), files.text(path)) for path in files.files
             if suffix_of(path) in security.SCRIPT_SUFFIXES and runs_in_place(files, path)]
    return [item for item in found if item[2] is not None]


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
            report.add_unverified("脚本往哪里写", "这个 Python 文件解析不了：%s" % exc, file=path, blocks_pass=True)
    return facts


def check_script_writes(report, files, facts):
    imported = {target for script in facts.values() for _, _, target, _ in script.local_imports if target}
    flags_in_docs = any(re.search(r"PYTHONDONTWRITEBYTECODE|python3?\s+-[A-Za-z]*B\b", files.text(path) or "")
                        for path in instruction_files(files))
    details = []
    for path, script in sorted(facts.items()):
        # 只被别的脚本导入的模块自己不启动，缓存关不关由启动的那个脚本决定。
        # 用了相对导入的文件没法直接启动，也算这一类。
        relative_import = any(name.startswith(".") for _, name, _, _ in script.local_imports)
        only_imported = relative_import or files.absolute(path) in imported and not script.has_main_guard
        exposed = [] if only_imported else script.unprotected_imports()
        if exposed:
            line, name, _, _ = exposed[0]
            late = script.cache_disabled_at is not None
            message = "导入了本地模块 %s，%s" % (
                name, "关字节码缓存那一行在导入之后，来不及" if late else "没有关字节码缓存，运行时会生成 __pycache__")
            if flags_in_docs:
                message += "。说明里提到了关缓存的运行方式，要核对每处命令是否都带了"
            cache = os.path.join(os.path.dirname(files.absolute(path)), "__pycache__")
            ignored = bool(gitignore.ignored_by(cache, is_folder=True))
            impact = "每次运行会在 Skill 目录里留下 __pycache__。它已被 .gitignore 忽略，随 git 发布时带不出去。" if ignored else None
            report.add_finding("script-writes-bytecode", name, message, file=path, line=line, impact=impact,
                               git_ignored=ignored, disposition=common.TO_VERIFY if flags_in_docs else None)
        for line, target, how in script.writes:
            shown = files.relative(target).replace(python_script.UNSURE, "…")
            report.add_finding("script-writes-skill-dir", shown, "脚本用 %s 往 Skill 目录里的 %s 写" % (how, shown),
                               file=path, line=line, evidence=common.INFERRED)
        details.append({"file": path, "imports_local_modules": sorted({name for _, name, _, _ in script.local_imports}),
                        "bytecode_cache_disabled": script.cache_disabled_at is not None,
                        "writes_bytecode": bool(exposed), "writes_skill_dir": bool(script.writes)})
    report.add_completed("脚本往哪里写", "%d 个 Python 脚本，查了字节码缓存和由 __file__ 推出来的写入位置" % len(facts))
    others = [path for path in files.files
              if suffix_of(path) in OTHER_SCRIPT_SUFFIXES and top_folder(path) == "scripts"]
    if others:
        report.add_not_checked("非 Python 脚本往哪里写", "只会读 Python，这些没查：" + "、".join(others))
    if any(suffix_of(path) == ".py" and not runs_in_place(files, path) for path in files.files):
        report.add_not_checked("测试、评测和 assets/、templates/ 下的脚本往哪里写", "干活时不会在 Skill 目录里直接跑它们，没查")
    return details


# ── 出处标记 ───────────────────────────────────────────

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


def check_output_comments(report, files, going_out):
    """会整份进产物的文件，注释可能跟着进去，合成一条。写出时去没去掉、哪些该删，由模型看。"""
    found = []
    for path in sorted(going_out):
        comments = provenance.comment_lines(suffix_of(path), files.text(path) or "")
        if comments:
            shown = [{"line": line, "text": words if len(words) <= 120 else words[:120] + "…"} for line, words in comments[:4]]
            found.append({"file": path, "comment_lines": len(comments), "first_comments": shown})
    if found:
        count = sum(item["comment_lines"] for item in found)
        report.add_finding(
            "comments-in-output", "注释", "%d 个会进产物的文件里有注释，共 %d 行。写出时没有去掉的话，会跟着进产物。%s" % (len(found), count, "；".join(
                "%s 有 %d 行，从第 %d 行起" % (item["file"], item["comment_lines"], item["first_comments"][0]["line"]) for item in found)),
            file=found[0]["file"], line=found[0]["first_comments"][0]["line"], evidence=common.INFERRED, goes_into_output=True,
            comment_lines=count, files=found)
    report.add_completed("进产物的注释", "%d 个会进产物的文件" % len(going_out))


def check_provenance(report, files, going_out):
    scanned = 0
    skipped = []
    for path in files.files:
        name = os.path.basename(path)
        if top_folder(path) == EVAL_FOLDER or LICENSE_FILE_RE.match(name):
            continue
        suffix = suffix_of(path)
        if suffix not in provenance.SUPPORTED:
            skipped.append(path)
            continue
        text = files.text(path)
        try:
            if text is None:
                raise ValueError("读不了，或不是 UTF-8")
            notes = provenance.find(suffix, text)
        except (SyntaxError, ValueError) as exc:
            report.add_unverified("出处标记", "这个文件解析不了：%s" % exc, file=path, blocks_pass=True)
            continue
        scanned += 1
        for line, words in notes:
            licensed = provenance.mentions_license(text, line)
            shown = words if len(words) <= 80 else words[:80] + "…"
            inlined = path in going_out
            impact = None
            if inlined:
                impact = "这个文件会整份进到产物里（推断：%s），这句话会出现在每一份产物中。" % going_out[path]
            message = "写了出处：「%s」" % shown
            if licensed:
                message += "。这一行或文件开头提到许可证，先确认许可证是否要求保留"
            report.add_finding("provenance-note", shown, message, file=path, line=line, impact=impact,
                               disposition=common.TO_VERIFY if licensed else None, goes_into_output=inlined)
    report.add_completed("出处标记", "%d 个文件" % scanned)
    if any(top_folder(path) == EVAL_FOLDER for path in files.files):
        report.add_not_checked("评测区里的出处标记", "evals/ 干活时不读，可以写来历，没查")
    if skipped:
        report.add_not_checked("这些文件里的出处标记", "不认识这种格式的注释，或不是文本：" + "、".join(skipped))


# ── 题库 ─────────────────────────────────────────────

def eval_files(files):
    """评测区里的文件，上次的评测结果不算。"""
    return [path for path in files.files if top_folder(path) == EVAL_FOLDER and not path.startswith(EVAL_FOLDER + "/results/")]


def has_cases(files):
    """有没有题库。report.py 也用它，两边的说法才一致。"""
    return any(CASE_RE.search(path) for path in eval_files(files))


def check_evals(report, files, fields, unread):
    """有没有题，题出得好不好。返回放进输出的内容。"""
    inside = eval_files(files)
    if not has_cases(files):
        report.add_finding("no-evals", "题库", "%s。放在别处的题库这里看不到" % (
            "evals/ 里没有题" if inside else "Skill 目录里没有 evals/"), file=inside[0] if inside else None)
    report.add_completed("有没有题库", "只看 Skill 目录里的 evals/")
    name = fields["name"].value if fields and fields.get("name") and isinstance(fields["name"].value, str) else os.path.basename(files.root)
    manual_only = bool(fields and fields.get("disable-model-invocation")
                       and str(fields["disable-model-invocation"].value).lower() == "true")
    if "disable-model-invocation" in unread.lines and has_cases(files):
        # 只许手动调用的 Skill，题面点名是对的。看不出是不是这一种，就不能说点名点错了。
        manual_only = True
        report.add_unverified("题库", "disable-model-invocation 没读出来，没查题面该不该点它的名字、有没有不该用它的题",
                              file="SKILL.md", line=unread.lines["disable-model-invocation"], blocks_pass=True)
    return evals_check.check(report, files, name, manual_only)


# ── 放了多个 Skill 的目录 ───────────────────────────────────

def skill_folders(directory):
    """目录自己不是 Skill、下一层有 Skill 时，返回那些子目录的名字。"""
    if os.path.lexists(os.path.join(directory, "SKILL.md")):
        return []
    # 用 lexists：指向的文件没了的软链接也算，后面会写明它读不出来。
    return sorted(name for name in os.listdir(directory) if os.path.lexists(os.path.join(directory, name, "SKILL.md")))


def skills_below(directory):
    """给的多半是仓库根目录。往下找放着 Skill 的目录：[{directory, skills}]。"""
    found = []
    for folder, folders, _ in os.walk(directory):
        below = os.path.relpath(folder, directory).replace(os.sep, "/")
        folders[:] = sorted(name for name in folders if name != ".git" and name not in ARTIFACT_FOLDERS)
        names = skill_folders(folder) if below != "." else []
        if names:
            found.append({"directory": below, "skills": names})
        # Skill 目录里面不再找。
        folders[:] = [name for name in folders if name not in names] if below.count("/") + 1 < LEVELS_BELOW or below == "." else []
    return sorted(found, key=lambda item: item["directory"])


def tell_where(directory, found):
    report = common.Report("check.py")
    report.add_unverified("目录", "这里没有 SKILL.md，下一层也没有。往下找到 %d 个，见「下面的 Skill」。改给其中一处再查" % sum(
        len(item["skills"]) for item in found), blocks_pass=True)
    return report.as_dict(directory=directory, found_below=found)


def check_collection(directory, names):
    report = common.Report("check.py")
    descriptions = []
    for name in names:
        place = name + "/SKILL.md"
        try:
            with open(os.path.join(directory, name, "SKILL.md"), encoding="utf-8") as handle:
                fields, _ = frontmatter.parse_known(frontmatter.split_document(handle.read())[0])
        except (OSError, UnicodeDecodeError, frontmatter.FrontmatterError):
            fields = {}
        field = fields.get("description")
        if has_text(field):
            descriptions.append((name, field.value, field.line))
        else:
            report.add_unverified("描述重叠", "描述读不出来，或者没有写，没有比", file=place, blocks_pass=True)
    text_check.check_overlap(report, descriptions)
    report.add_not_checked("每个 Skill 自己的问题", "这里只比了描述。每个 Skill 要单独跑一次 check.py")
    return report.as_dict(collection={"directory": directory, "skills": names})


# ── 入口 ─────────────────────────────────────────────

def runtime_documents(files):
    """干活时用得上、又读得出文字的文件：{路径: 内容}。评测和测试用的不算。"""
    documents = {path: files.text(path) for path in files.files
                 if top_folder(path) not in NON_RUNTIME_FOLDERS and not files.is_test(path)}
    return {path: text for path, text in documents.items() if text is not None and "\0" not in text}


def check(directory):
    report = common.Report("check.py")
    files = SkillFiles(directory)
    for path in files.unreadable:
        report.add_unverified("目录", "子目录读不了", file=path, blocks_pass=True)
    for path in files.outside_links:
        report.add_unverified("目录", "软链接，没有跟进去查", file=path)
    for path in files.secrets:
        report.add_unverified("目录", "名字像存密钥的文件，没有读内容。看它该不该放在这里", file=path)
    fields, unread = check_spec(report, files, os.path.basename(directory))
    outside = check_links(report, files)
    check_artifacts(report, files)
    facts = read_python_scripts(report, files)
    script_details = check_script_writes(report, files, facts)
    going_out = files_going_into_output(files, facts)
    check_output_comments(report, files, going_out)
    check_provenance(report, files, going_out)
    documents = runtime_documents(files)
    instructions = {path: documents[path] for path in instruction_files(files) if path in documents}
    check_home_paths(report, documents)
    scripts_check.check_waits(report, runnable_scripts(files), facts)
    scripts_check.check_options(report, instructions, facts)
    text_check.check_references(report, instructions)
    text_check.check_repeats(report, instructions)
    text_check.check_extra_docs(report, [path for path in files.files if top_folder(path) not in NON_RUNTIME_FOLDERS + TEMPLATE_FOLDERS],
                                instructions)
    evals = check_evals(report, files, fields, unread)
    security.check(report, documents, instructions, files, fields, unread)
    hosts.check(report, documents, instructions, fields, unread, documents.get(hosts.CODEX_CONFIG))
    if any(top_folder(path) in NON_RUNTIME_FOLDERS for path in files.files):
        report.add_not_checked("评测和测试目录里的安全特征", "干活时不读，也常放着反例，没查")
    report.add_not_checked("要读懂才能判断的", "目标还是做法、是不是空话、该不该交给脚本，由模型判断")
    report.add_not_checked("触发是否准确", "要实际运行才知道。跑过 claude plugin eval 的，用 evals.py 读结果")
    report.add_not_checked("在各家 Agent 里实际用起来怎么样", "要看运行记录")
    return report.as_dict(
        skill={"name": os.path.basename(directory), "directory": directory, "files": len(files.files)},
        scripts=script_details,
        evals=evals,
        files_going_into_output=[{"file": path, "reason": reason, "evidence": common.INFERRED}
                                 for path, reason in sorted(going_out.items())],
        outside_paths=[{"path": path, "places": places} for path, places in sorted(outside.items())])


def main():
    parser = argparse.ArgumentParser(description="静态检查一个 Skill 目录，只查读文件就能确定的事。",
                                     epilog="退出码：0 查完，没有严重问题；1 查完，有严重问题；2 没查完或参数错误。")
    parser.add_argument("directory", help="Skill 目录。给放了多个 Skill 的目录时，只查它们的描述有没有重叠")
    parser.add_argument("--format", choices=("json", "text"), default="json", help="输出格式，缺省 json")
    args = parser.parse_args()
    directory = os.path.abspath(args.directory)
    if not os.path.isdir(directory):
        parser.error("目录不存在：%s" % args.directory)
    try:
        os.listdir(directory)
    except OSError as exc:
        parser.error("目录读不了：%s（%s）" % (args.directory, "没有读权限" if isinstance(exc, PermissionError) else exc.strerror))
    names = skill_folders(directory)
    if names:
        result = check_collection(directory, names)
        lines = ["%s 里的 %d 个 Skill：%s" % (os.path.basename(directory), len(names), result["status"])]
        common.print_result(result, args.format, lines + common.findings_text(result) + common.scope_text(result))
        return result["exit_code"]
    below = [] if any(name.lower() == "skill.md" for name in os.listdir(directory)) else skills_below(directory)
    if below:
        result = tell_where(directory, below)
        lines = ["%s：%s" % (os.path.basename(directory), result["status"]), "", "下面的 Skill"]
        lines += ["- %s（%d 个）：%s" % (item["directory"], len(item["skills"]), "、".join(item["skills"])) for item in below]
        common.print_result(result, args.format, lines + common.scope_text(result))
        return result["exit_code"]
    result = check(directory)
    lines = ["%s：%s" % (result["skill"]["name"], result["status"])]
    inlined = result["files_going_into_output"]
    lines += ["", "会整份进到产物里的文件（推断，%d）" % len(inlined)]
    lines += ["- %s：%s" % (item["file"], item["reason"]) for item in inlined] or ["- 查过，没有"]
    outside = result["outside_paths"]
    lines += ["", "提到的包外路径，要人去核对（%d）" % len(outside)]
    if outside:
        lines.append("  可能是用户机器上的文件、运行时才生成的产物，也可能只是例子。")
    lines += ["- %s　%s" % (item["path"], "、".join(item["places"])) for item in outside] or ["- 查过，没有"]
    lines += evals_check.text(result["evals"]) + common.findings_text(result) + common.scope_text(result)
    common.print_result(result, args.format, lines)
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(common.run(main))
