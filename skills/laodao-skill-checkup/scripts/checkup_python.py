"""读自带的 Python 脚本：运行时会不会往 Skill 目录里写东西，等不等键盘输入，认哪些参数。只解析语法，不执行。"""
import ast
import os

UNSURE = "<看不出>"
SOURCE_LOADERS = ("spec_from_file_location", "SourceFileLoader")
PATH_METHODS_SAME = ("resolve", "absolute", "expanduser", "as_posix")
WRITE_METHODS = ("write_text", "write_bytes", "mkdir", "touch")
PROMPTS = ("input", "getpass", "getpass.getpass")
# 函数名: 第几个参数是要写的位置
WRITE_FUNCTIONS = {
    "os.mkdir": 0, "os.makedirs": 0, "os.rename": 1, "os.replace": 1,
    "shutil.copy": 1, "shutil.copy2": 1, "shutil.copyfile": 1, "shutil.copytree": 1, "shutil.move": 1,
}


class ScriptFacts:
    def __init__(self):
        self.local_imports = []      # [(行号, 模块名, 模块文件的绝对路径或 None, 是否在顶层)]
        self.cache_disabled_at = None
        self.writes = []             # [(行号, 目标的绝对路径, 写法)]
        self.strings = []            # [(行号, 字符串)]，不含文档字符串
        self.has_main_guard = False
        self.prompts = []            # 等键盘输入的行号
        self.option_calls = []       # 每次 add_argument 的参数名是不是都直接写着
        self.takes_unknown_options = False

    def fixed_options(self):
        """参数都由 argparse 定义，名字都直接写着，别的参数一概不收。"""
        return bool(self.option_calls) and all(self.option_calls) and not self.takes_unknown_options

    def unprotected_imports(self):
        """会生成字节码缓存的本地导入。"""
        if self.cache_disabled_at is None:
            return self.local_imports
        # 顶层的导入在关缓存那一行之前，仍然会生成。函数里的导入等到调用才执行，不受影响。
        return [item for item in self.local_imports if item[3] and item[0] < self.cache_disabled_at]


def read_script(path, text, skill_root):
    """解析不了时抛 SyntaxError 或 ValueError。"""
    tree = ast.parse(text)
    facts = ScriptFacts()
    paths = _PathReader(tree, path)
    inside_functions = {id(child) for node in ast.walk(tree)
                        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))
                        for child in ast.walk(node) if child is not node}
    docstrings = _docstring_nodes(tree)
    folders = [os.path.dirname(path)] + _added_folders(tree, paths)
    for node in ast.walk(tree):
        top_level = id(node) not in inside_functions
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for name, target in _local_modules(node, folders, skill_root):
                facts.local_imports.append((node.lineno, name, target, top_level))
        elif isinstance(node, ast.Assign) and top_level and _disables_cache(node):
            if facts.cache_disabled_at is None or node.lineno < facts.cache_disabled_at:
                facts.cache_disabled_at = node.lineno
        elif isinstance(node, ast.Call):
            _look_at_call(node, facts, paths, skill_root, top_level)
        elif isinstance(node, ast.If) and "__name__" in ast.dump(node.test):
            facts.has_main_guard = True
        elif isinstance(node, ast.Attribute) and node.attr in ("parse_known_args", "parse_known_intermixed_args", "REMAINDER"):
            facts.takes_unknown_options = True
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            facts.strings.append((node.lineno, node.value))
    facts.local_imports.sort(key=lambda item: item[0])
    facts.writes.sort(key=lambda item: item[0])
    facts.strings.sort(key=lambda item: item[0])
    facts.prompts.sort()
    return facts


def docstrings(text):
    """返回 [(起始行号, 源码里的行数)]。"""
    return [(node.lineno, node.end_lineno) for node in _docstring_nodes(ast.parse(text)).values()]


def _docstring_nodes(tree):
    found = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) or not node.body:
            continue
        first = node.body[0]
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
            found[id(first.value)] = first.value
    return found


def _dotted(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        owner = _dotted(node.value)
        return "%s.%s" % (owner, node.attr) if owner else None
    return None


def _disables_cache(node):
    for target in node.targets:
        name = _dotted(target)
        if name == "sys.dont_write_bytecode" and isinstance(node.value, ast.Constant) and node.value.value:
            return True
        if name == "sys.pycache_prefix":
            return True
    return False


def _added_folders(tree, paths):
    """脚本自己加进 sys.path 的目录。"""
    folders = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _dotted(node.func) in ("sys.path.insert", "sys.path.append") and node.args:
            folder = paths.read(node.args[-1])
            if folder and UNSURE not in folder:
                folders.append(folder)
    return folders


def _local_modules(node, folders, skill_root):
    """用 python3 -m scripts.run 这类写法跑时，从 Skill 根目录找起，所以那里也看。"""
    if isinstance(node, ast.Import):
        names = [alias.name for alias in node.names]
    elif node.level:
        base = folders[0]
        for _ in range(node.level - 1):
            base = os.path.dirname(base)
        names = [node.module] if node.module else [alias.name for alias in node.names]
        return [("." * node.level + name, _module_file(base, name)) for name in names]
    else:
        names = [node.module]
    found = []
    for name in names:
        for folder in folders + [skill_root]:
            target = _module_file(folder, name)
            if target:
                found.append((name, target))
                break
    return found


def _module_file(folder, name):
    whole = os.path.join(folder, *name.split(".")) + ".py"
    if os.path.isfile(whole):
        return whole
    first = os.path.join(folder, name.split(".")[0])
    if os.path.isfile(first + ".py"):
        return first + ".py"
    if os.path.isdir(first) and any(f.endswith(".py") for f in os.listdir(first)):
        return os.path.join(first, "__init__.py")
    return None


def _look_at_call(node, facts, paths, skill_root, top_level):
    name = _dotted(node.func) or ""
    short = node.func.attr if isinstance(node.func, ast.Attribute) else name
    if name in PROMPTS:
        facts.prompts.append(node.lineno)
    elif short == "add_argument":
        facts.option_calls.append(all(isinstance(arg, ast.Constant) for arg in node.args))
    if short in SOURCE_LOADERS and len(node.args) > 1:
        target = paths.read(node.args[1])
        if target is None or _inside(target, skill_root):
            known = target if target and UNSURE not in target else None
            facts.local_imports.append((node.lineno, os.path.basename(known) if known else "（按路径加载，看不出文件名）", known, top_level))
        return
    written = None
    if name in ("open", "io.open") and node.args and _opens_for_writing(node, 1):
        written = paths.read(node.args[0])
    elif name in WRITE_FUNCTIONS and len(node.args) > WRITE_FUNCTIONS[name]:
        written = paths.read(node.args[WRITE_FUNCTIONS[name]])
    elif isinstance(node.func, ast.Attribute) and short in WRITE_METHODS:
        written = paths.read(node.func.value)
    elif isinstance(node.func, ast.Attribute) and short == "open" and _opens_for_writing(node, 0):
        written = paths.read(node.func.value)
    if written and _inside(written, skill_root):
        facts.writes.append((node.lineno, written, short))


def _opens_for_writing(node, position):
    mode = node.args[position] if len(node.args) > position else None
    for keyword in node.keywords:
        if keyword.arg == "mode":
            mode = keyword.value
    return (isinstance(mode, ast.Constant) and isinstance(mode.value, str)
            and any(char in mode.value for char in "wax+"))


def _inside(path, root):
    return path == root or path.startswith(root + os.sep)


class _PathReader:
    """算出由 __file__ 推出来的路径。算不出时返回 None；只有末尾算不出时，末尾写 UNSURE。"""

    def __init__(self, tree, path):
        self.path = path
        self.names = {}
        assigned = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        assigned.setdefault(target.id, []).append(node.value)
            elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and isinstance(node.target, ast.Name) and node.value:
                assigned.setdefault(node.target.id, []).append(node.value)
        # 变量之间会互相引用，多算几遍直到不再变化。
        for _ in range(len(assigned) + 1):
            before = dict(self.names)
            for name, values in assigned.items():
                results = {self.read(value) for value in values}
                if len(results) == 1 and None not in results:
                    self.names[name] = results.pop()
            if self.names == before:
                break

    def read(self, node):
        if isinstance(node, ast.Name):
            return self.path if node.id == "__file__" else self.names.get(node.id)
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.Add)):
            base = self.read(node.left)
            if base is None:
                return None
            if isinstance(node.op, ast.Add):
                return base + node.right.value if self._text(node.right) else os.path.join(base, UNSURE)
            return self._join(base, [node.right])
        if isinstance(node, ast.Attribute) and node.attr == "parent":
            base = self.read(node.value)
            return os.path.dirname(base) if base else None
        if isinstance(node, ast.Subscript):
            return self._parents(node)
        if isinstance(node, ast.Call):
            return self._call(node)
        return None

    @staticmethod
    def _text(node):
        return isinstance(node, ast.Constant) and isinstance(node.value, str)

    def _join(self, base, parts):
        for part in parts:
            if not self._text(part):
                return os.path.join(base, UNSURE)
            base = os.path.normpath(os.path.join(base, part.value))
        return base

    def _parents(self, node):
        value = node.value
        index = node.slice
        if not (isinstance(value, ast.Attribute) and value.attr == "parents"):
            return None
        base = self.read(value.value)
        if base is None or not isinstance(index, ast.Constant) or not isinstance(index.value, int):
            return None
        for _ in range(index.value + 1):
            base = os.path.dirname(base)
        return base

    def _call(self, node):
        name = _dotted(node.func) or ""
        if name in ("Path", "pathlib.Path", "str", "os.path.abspath", "os.path.realpath", "os.fspath") and node.args:
            base = self.read(node.args[0])
            return self._join(base, node.args[1:]) if base else None
        if name in ("os.path.dirname",) and node.args:
            base = self.read(node.args[0])
            return os.path.dirname(base) if base else None
        if name == "os.path.join" and node.args:
            base = self.read(node.args[0])
            return self._join(base, node.args[1:]) if base else None
        if isinstance(node.func, ast.Attribute):
            base = self.read(node.func.value)
            if base is None:
                return None
            if node.func.attr in PATH_METHODS_SAME:
                return base
            if node.func.attr == "joinpath":
                return self._join(base, node.args)
            if node.func.attr in ("with_name", "with_suffix"):
                return os.path.join(os.path.dirname(base), UNSURE)
        return None
