"""每个外部检查器使用独立环境。检查时可只读复用同一整锁的旧环境。"""
import hashlib
import os
import platform
import re
import subprocess
import sys
import uuid
from importlib import metadata
from pathlib import Path


LOCK_FILE = Path(__file__).resolve().with_name("requirements.lock")
_READY = ".ready"
# 安装外部检查器和运行 yamllint 都要这个版本以上。
MIN_PYTHON = (3, 10)

# 首项为程序对应的发行包，后面是运行时依赖。版本和全部 wheel 摘要只在总锁中维护。
DEPENDENCIES = {
    "rumdl": ("rumdl",),
    "ruff": ("ruff",),
    "yamllint": ("yamllint", "pathspec", "pyyaml"),
    "shellcheck": ("shellcheck-py",),
}


def _split_lock(raw):
    packages, entries = {}, {}
    for line in raw.decode("utf-8").replace("\\\n", " ").splitlines():
        fields = line.split()
        if not fields or fields[0].startswith("#"):
            continue
        match = re.fullmatch(r"([a-z0-9-]+)==([0-9.]+)", fields[0])
        if not match or match[1] in entries or len(fields) < 2 or not all(
                re.fullmatch(r"--hash=sha256:[a-f0-9]{64}", arg) for arg in fields[1:]):
            raise ValueError("依赖锁需要唯一的包名、固定版本和 SHA-256 摘要")
        packages[match[1]] = match[2]
        entries[match[1]] = " \\\n    ".join([fields[0], *sorted(fields[1:])]) + "\n"
    required = {name for deps in DEPENDENCIES.values() for name in deps}
    if entries.keys() != required:
        raise ValueError(f"依赖锁和检查器的包清单不一致，请核对 {sorted(entries.keys() ^ required)}")
    return packages, entries


class LockError(ValueError):
    """总锁不可用时，所有命令均需报告未完成，不能用退出码 1 表示。"""


# 保留工具名供解析命令行。锁损坏时在入口按请求的输出格式返回错误。
_LOCK_ERROR = None
try:
    _LOCK = LOCK_FILE.read_bytes().replace(b"\r\n", b"\n")
    _PACKAGES, _ENTRIES = _split_lock(_LOCK)
    _DIGEST = hashlib.sha256(_LOCK).hexdigest()
except (OSError, ValueError) as exc:
    _LOCK_ERROR = f"依赖锁 requirements.lock 不可用，{exc}"
    _PACKAGES, _ENTRIES, _DIGEST = {}, {}, None

VERSIONS = {tool: _PACKAGES.get(deps[0], "") for tool, deps in DEPENDENCIES.items()}
# shellcheck-py 用第四段表示打包版本，命令只报告前三段。
VERSIONS["shellcheck"] = VERSIONS["shellcheck"].rsplit(".", 1)[0]


def require_lock():
    if _LOCK_ERROR:
        raise LockError(_LOCK_ERROR)


def requirements(tools):
    """从同一份锁提取所选程序的完整依赖。JSON 不依赖外部包。"""
    require_lock()
    packages = {pkg for tool in tools if tool != "json" for pkg in DEPENDENCIES[tool]}
    return "".join(_ENTRIES[pkg] for pkg in sorted(packages))


def component_digest(tool):
    return hashlib.sha256(requirements([tool]).encode("utf-8")).hexdigest()


def component_locks():
    return {name: dict(sha256=component_digest(name), packages={pkg: _PACKAGES[pkg] for pkg in deps})
            for name, deps in DEPENDENCIES.items()}


def cache_root():
    home = os.environ.get("LDT_LINT_HOME")
    root = Path(home) if home is not None else Path.home() / ".cache" / "ldt-lint"
    if not root.is_absolute():
        raise ValueError("LDT_LINT_HOME 必须是绝对路径")
    return root.resolve()


def env_dir(tool):
    """目录名不带 Python 版本。程序装好后不依赖当初的 Python，换了版本仍可使用。"""
    return cache_root() / f"{sys.platform}-{platform.machine().lower()}-{tool}-{component_digest(tool)[:16]}"


def _older(suffix):
    """查找以前的目录，名字是 <Python 实现>-<版本>-<平台>-<suffix>。只看系统和芯片，忽略两处版本号。"""
    system = {"darwin": "macosx", "win32": "win"}.get(sys.platform, sys.platform)
    chips = (platform.machine().lower(), *(("universal2",) if sys.platform == "darwin" else ()))
    pattern = rf"[a-z]+-[0-9][^-]*-{system}(?:-[0-9.]+)?-(?:{'|'.join(map(re.escape, chips))})-{re.escape(suffix)}"
    found = sorted(path for path in cache_root().glob("*-" + suffix) if re.fullmatch(pattern, path.name))
    # 可能有几份，优先用装完的。没有装完的也返回，由调用方报告损坏。
    return next((path for path in found if os.path.isfile(path / _READY)), found[0] if found else None)


def location(tool):
    require_lock()
    folder = env_dir(tool)
    # 损坏的独立环境必须报告错误，不能被旧环境掩盖。
    if os.path.lexists(folder):
        return folder, "component"
    older = _older(f"{tool}-{component_digest(tool)[:16]}")
    if older:
        return older, "component"
    legacy = _older(_DIGEST[:16])
    return (legacy, "legacy") if legacy else (folder, "component")


def _command(folder, name):
    return folder / "Scripts" / (name + ".exe") if os.name == "nt" else folder / "bin" / name


def _runnable(command):
    return command.is_file() and not command.is_symlink() and os.access(command, os.X_OK)


def _libraries(folder):
    """环境可能由别的 Python 版本建立，所以按实际目录查找，不用当前版本推算。"""
    pattern = "Lib/site-packages" if os.name == "nt" else "lib*/*/site-packages"
    return sorted({str(path.resolve()) for path in folder.glob(pattern)})


def launch(tool, program, code=None):
    """返回启动程序的命令行。code 只用于 yamllint，代替它的命令行入口。

    yamllint 的启动脚本写死了安装时那个 Python 的路径，它被卸载后脚本就起不来，所以改由当前 Python 载入。
    PyYAML 的编译部分只认安装时的版本，换版本后自动改用纯 Python 实现。yamllint 本来就只用后者。
    """
    if tool != "yamllint":
        return [program]
    if sys.version_info < MIN_PYTHON:
        raise RuntimeError("yamllint 需要 Python %d.%d 或更高版本" % MIN_PYTHON)
    setup = f"import sys\nsys.path[:0] = {_libraries(program.parent.parent)!r}\n"
    return [sys.executable, "-I", "-B", "-c", setup + (code or "from yamllint.cli import run\nrun()")]


def _packages_match(folder, tool):
    libraries = _libraries(folder)
    for package in DEPENDENCIES[tool]:
        matches = list(metadata.distributions(name=package, path=libraries))
        if len(matches) != 1:
            return False
        headers = matches[0].metadata
        names = headers.get_all("Name") or []
        if len(names) != 1 or names[0].lower().replace("_", "-") != package:
            return False
        if headers.get_all("Version") != [_PACKAGES[package]]:
            return False
    return True


def executable(tool):
    """缺少工具、锁不匹配或环境不完整时返回 None，不从 PATH 补找。"""
    if tool not in VERSIONS:
        return None
    folder, layout = location(tool)
    command = _command(folder, tool)
    digest = _DIGEST if layout == "legacy" else component_digest(tool)
    marker = folder / _READY
    try:
        if folder.is_symlink() or marker.is_symlink() or not marker.is_file():
            return None
        if marker.read_text(encoding="ascii") != digest or not _runnable(command):
            return None
        if layout == "component":
            lock = folder / "requirements.lock"
            if lock.is_symlink() or not lock.is_file() or hashlib.sha256(lock.read_bytes()).hexdigest() != digest:
                return None
        if not command.resolve().is_relative_to(folder):
            return None
        return command if _packages_match(folder, tool) else None
    except (OSError, UnicodeError):
        return None


def _pip_can_target_venv():
    try:
        match = re.match(r"(\d+)\.(\d+)", metadata.version("pip"))
    except metadata.PackageNotFoundError:
        return False
    return bool(match and (int(match[1]), int(match[2])) >= (22, 3))


def _install(folder, wheels, tool):
    # 支持 --python 的 pip 可直接安装到空 venv，避免为每个工具各装一份 pip。
    use_host = _pip_can_target_venv()
    venv = [sys.executable, "-I", "-B", "-m", "venv"]
    if use_host:
        venv.append("--without-pip")
    subprocess.run([*venv, str(folder)], cwd=folder, check=True)
    python = str(_command(folder, "python"))
    command = [sys.executable if use_host else python, "-I", "-B", "-m", "pip", "--isolated"]
    if use_host:
        command += ["--python", python]
    lock = folder / "requirements.lock"
    lock.write_bytes(requirements([tool]).encode("utf-8"))
    command += ["--disable-pip-version-check", "--no-input", "--no-cache-dir", "install",
                "--require-hashes", "--only-binary=:all:", "--no-compile", "-r", str(lock)]
    if wheels is not None:
        command += ["--no-index", "--find-links", str(wheels)]
    # --isolated 仍可能读取系统级 pip 配置，离线安装也不应访问额外源。
    subprocess.run(command, cwd=folder, stdout=sys.stderr, env=dict(os.environ, PIP_CONFIG_FILE=os.devnull), check=True)


def initialize(wheel_dir=None, *, tool=None):
    """显式安装一个组件，省略 tool 时安装全部。失败只隔离本次新建的目录。"""
    if tool is None:
        return {name: initialize(wheel_dir, tool=name) for name in VERSIONS}
    if tool not in VERSIONS:
        raise ValueError(f"未知外部工具 {tool}")
    if sys.version_info < MIN_PYTHON:
        raise RuntimeError("外部检查器需要 Python %d.%d 或更高版本" % MIN_PYTHON)
    folder, layout = location(tool)
    if layout == "component" and executable(tool):
        return folder
    folder = env_dir(tool)
    if os.path.lexists(folder):
        raise RuntimeError(f"{tool} 环境未就绪或版本不匹配，未覆盖 {folder}。请核对初始化进度或改用新的 LDT_LINT_HOME")
    wheels = Path(wheel_dir).resolve() if wheel_dir is not None else None
    if wheels is not None and not wheels.is_dir():
        raise ValueError(f"离线包目录不存在或不是目录：{wheels}")
    # venv 脚本记录绝对解释器路径，成功后不能再搬动目录。
    folder.mkdir(parents=True, mode=0o700)
    try:
        _install(folder, wheels, tool)
        command = _command(folder, tool)
        if not _packages_match(folder, tool) or not _runnable(command) or not command.resolve().is_relative_to(folder):
            raise RuntimeError(f"{tool} 安装结果不完整或与锁文件不一致")
        from . import engines
        if engines.version(tool, command) != VERSIONS[tool]:
            raise RuntimeError(f"{tool} 程序版本与锁文件不一致")
        (folder / _READY).write_text(component_digest(tool), encoding="ascii")
    except BaseException:
        folder.rename(folder.with_name(folder.name + ".failed-" + uuid.uuid4().hex))
        raise
    return folder
