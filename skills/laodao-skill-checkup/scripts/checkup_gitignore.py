"""不调 git，判断一个路径是不是被 .gitignore 忽略。写法复杂的不猜。"""
import fnmatch
import os


def ignored_by(path, is_folder=None):
    """返回起作用的 .gitignore 的路径。没被忽略、不在 git 仓里或判断不了时返回 None。
    path 还不存在时，用 is_folder 说明它会不会是目录。"""
    path = os.path.realpath(path)
    is_folder = os.path.isdir(path) if is_folder is None else is_folder
    repo = _repo_root(path)
    if repo is None or _tracked(repo, path):
        return None
    # 从仓根往下看每一级目录：上级目录被忽略，里面的都被忽略。
    parts = os.path.relpath(path, repo).split(os.sep)
    for depth in range(1, len(parts) + 1):
        current = os.path.join(repo, *parts[:depth])
        source, unsure = _match(repo, current, is_folder or depth < len(parts))
        if unsure:
            return None
        if source:
            return source
    return None


def _repo_root(path):
    folder = os.path.dirname(path)
    while folder != os.path.dirname(folder):
        if os.path.exists(os.path.join(folder, ".git")):
            return folder
        folder = os.path.dirname(folder)
    return None


def _tracked(repo, path):
    """已经提交过的文件不受 .gitignore 影响。索引里按原文存着路径，找得到就当作提交过。读不了索引也当作提交过。"""
    index = os.path.join(repo, ".git", "index")
    if not os.path.isfile(index):
        return True
    try:
        with open(index, "rb") as handle:
            return os.path.relpath(path, repo).replace(os.sep, "/").encode("utf-8") in handle.read()
    except OSError:
        return True


def _match(repo, path, is_folder):
    """返回 (最后一条匹配规则所在的文件, 有没有看不懂的规则)。"""
    source, unsure = None, False
    folder = repo
    folders = [repo]
    for part in os.path.relpath(os.path.dirname(path), repo).split(os.sep):
        if part != ".":
            folder = os.path.join(folder, part)
            folders.append(folder)
    for folder in folders:
        for rule in _rules(os.path.join(folder, ".gitignore")):
            negated = rule.startswith("!")
            pattern = rule[1:] if negated else rule
            folder_only = pattern.endswith("/")
            pattern = pattern.rstrip("/")
            if folder_only and not is_folder:
                continue
            if pattern.startswith("**/") and "/" not in pattern[3:]:
                pattern = pattern[3:]
            if "**" in pattern or "\\" in pattern:
                unsure = True
                continue
            relative = os.path.relpath(path, folder).replace(os.sep, "/")
            if "/" in pattern:
                # 带斜杠的规则从 .gitignore 所在目录算起，星号不跨目录。
                wanted, actual = pattern.lstrip("/").split("/"), relative.split("/")
                hit = len(wanted) == len(actual) and all(map(fnmatch.fnmatchcase, actual, wanted))
            else:
                hit = fnmatch.fnmatchcase(os.path.basename(path), pattern)
            if hit:
                source = None if negated else os.path.join(folder, ".gitignore")
    return source, unsure and source is None


def _rules(path):
    try:
        with open(path, encoding="utf-8") as handle:
            lines = [line.rstrip() for line in handle]
    except (OSError, UnicodeDecodeError):
        return []
    return [line for line in lines if line and not line.startswith("#")]
