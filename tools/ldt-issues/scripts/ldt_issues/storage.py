"""一个工作区一份本地身份和写锁。Git 只跟踪独立的问题文件与固定忽略规则。"""
import hashlib
import os
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import tempfile
import uuid

from . import format

# 找项目根时认它，不认 .ldt。家目录下的 ~/.ldt 放全局配置，不是项目。
BASE = Path(".ldt/issues")


def project_root(start):
    here = Path(start).resolve(strict=True)
    if not here.is_dir():
        raise ValueError("项目根路径必须是目录")
    for candidate in (here, *here.parents):
        if os.path.lexists(candidate / BASE) or os.path.lexists(candidate / ".git"):
            return candidate
    return here


def checked(path, *, directory=False):
    """拒绝越过台账目录读写，也不能把命名管道当作文件打开。"""
    if path.is_symlink():
        raise ValueError(f"不跟随台账中的软链接 {path}")
    if path.exists() and not (path.is_dir() if directory else path.is_file()):
        raise ValueError(f"路径类型不符 {path}")
    return path


def version(raw):
    return hashlib.sha256(raw).hexdigest()


@dataclass
class Record:
    data: dict
    body: str
    path: Path
    revision: str


class Storage:
    def __init__(self, root):
        self.start = Path(root).resolve(strict=True)
        self.root = project_root(self.start)
        self.base = self.root / BASE
        self.local = self.base / ".local"
        self.identity = self.local / "project"

    def _check_base(self):
        checked(self.base.parent, directory=True)
        checked(self.base, directory=True)

    def project(self):
        self._check_base()
        checked(self.local, directory=True)
        if not checked(self.identity).exists():
            return None
        name = self.identity.read_text(encoding="utf-8").rstrip("\n")
        format.validate_project(name)
        return name

    def guard_local(self, *, init=False):
        self._check_base()
        if init:
            self.base.mkdir(parents=True, exist_ok=True)
        if not self.base.exists():
            raise ValueError("尚未初始化，请先运行 init")
        ignore = checked(self.base / ".gitignore")
        if init and not ignore.exists():
            try:
                with ignore.open("x", encoding="utf-8") as handle:
                    handle.write("/.local/\n")
            except FileExistsError:
                pass
        if not ignore.exists() or ignore.read_text(encoding="utf-8").splitlines() != ["/.local/"]:
            raise ValueError(".ldt/issues/.gitignore 应只含一行 /.local/，请检查本地身份是否误入 Git")

    @contextmanager
    def writing(self, *, init=False):
        self.guard_local(init=init)
        if not init and not self.project():
            raise ValueError("本工作区未绑定身份。普通克隆用 init --project，派生项目用 init --fork")
        checked(self.local, directory=True).mkdir(exist_ok=True, mode=0o700)
        # 进程退出时操作系统释放锁。不要删除锁文件，否则等待者可能锁住不同的文件。
        with checked(self.local / "writer.lock").open("a+b") as lock:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX)
            yield self.project()

    def bind(self, project=None, fork=False, from_project=None):
        if self.start != self.root:
            raise ValueError(f"初始化只能在项目根目录执行，请核对 --root {self.root}")
        if from_project is not None and not fork:
            raise ValueError("--from-project 只用于确认派生前的身份，需要 --fork")
        if project is not None:
            format.validate_project(project)
        with self.writing(init=True) as current:
            origins = {item.data["origin"] for item in self.scan().values()}
            if fork:
                if current != from_project:
                    raise ValueError("原身份与 --from-project 不符。请先用 list 核对，再明确指定已有身份")
                name = str(uuid.uuid4()) if project is None else project
                if name == current or name in origins:
                    raise ValueError("派生项目需要独立于现有来源的项目标识")
            else:
                if current is not None and project not in (None, current):
                    raise ValueError("不能直接改绑已有项目。确认派生时使用 init --fork")
                if current is None and origins and project not in origins:
                    raise ValueError("已有台账，请指定原项目的 --project 或使用 --fork 创建独立身份")
                name = project if project is not None else (current or str(uuid.uuid4()))
            if name != current:
                self._install(self.identity, (name + "\n").encode("utf-8"), replace=current is not None)
            return name

    def scan(self):
        self._check_base()
        records = {}
        for state in ("open", "closed"):
            folder = checked(self.base / state, directory=True)
            if not folder.exists():
                continue
            for path in sorted(folder.iterdir()):
                if path.suffix.lower() != ".md":
                    continue
                raw = checked(path).read_bytes()
                try:
                    data, body = format.decode(raw.decode("utf-8"))
                except ValueError as exc:
                    raise ValueError(f"{path.name} 无法读取，{exc}") from exc
                if path.name not in format.accepted_filenames(data):
                    raise ValueError(f"{path.name} 与类型、登记时间或 UUID 不一致")
                if (data["status"] == "closed") != (state == "closed"):
                    raise ValueError(f"{path.name} 的状态与目录不一致")
                if data["id"] in records:
                    raise ValueError(f"重复 UUID {data['id']}，请核对合并冲突或中断的写入")
                records[data["id"]] = Record(data, body, path, version(raw))
        return records

    def _install(self, target, raw, *, replace):
        # 临时文件只放在被忽略的本地目录。同一文件系统上以硬链接独占新文件名。
        with tempfile.NamedTemporaryFile(dir=self.local, delete=False) as tmp:
            temp = Path(tmp.name)
            try:
                tmp.write(raw)
                tmp.flush()
                os.fsync(tmp.fileno())
            except BaseException:
                tmp.close()
                temp.unlink()
                raise
        try:
            if replace:
                os.replace(temp, target)
            else:
                os.link(temp, target)
        finally:
            temp.unlink(missing_ok=True)

    def save(self, data, body, previous=None):
        raw = format.encode(data, body).encode("utf-8")
        state = "closed" if data["status"] == "closed" else "open"
        folder = checked(self.base / state, directory=True)
        folder.mkdir(exist_ok=True)
        path = checked(folder / format.filename(data))
        if previous and version(checked(previous.path).read_bytes()) != previous.revision:
            raise ValueError("问题文件已被其他编辑器修改，请重新读取")
        same_path = previous is not None and previous.path == path
        self._install(path, raw, replace=same_path)
        if previous and not same_path:
            # 先落新文件再移除旧路径。中途进程退出时最多出现两份，scan 会拒绝静默选取。
            try:
                previous.path.unlink()
            except OSError:
                path.unlink()
                raise
        return Record(data, body, path, version(raw))
