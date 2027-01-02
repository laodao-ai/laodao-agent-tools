"""读记录文件：逐行读、在大文件里挑行、解压 .zst、几个进程一起找。只读，不写文件。"""
import itertools
import json
import mmap
import os
import re
import shutil
import subprocess
import sys

try:
    from compression import zstd  # Python 3.14 起的标准库
except ImportError:
    zstd = None

ZST = ".zst"
# 总量小于这个数就不开多个进程，开进程本身也要时间。
PARALLEL_BYTES = 300 * 1000 * 1000
MAX_PROCESSES = 10


class Unreadable(OSError):
    """读不了的记录。strerror 写明原因。"""

    def __init__(self, path, reason):
        super().__init__(0, reason)
        self.filename = path


def zst_reader():
    """用什么解压 .zst。都没有时返回 None。"""
    if zstd is not None:
        return "Python 标准库 compression.zstd"
    return "zstd 命令" if shutil.which("zstd") else None


def byte_lines(path):
    """逐行返回 bytes。.zst 边解压边读。"""
    if not path.endswith(ZST):
        with open(path, "rb") as handle:
            yield from handle
        return
    if zstd is not None:
        try:
            with zstd.open(path, "rb") as handle:
                yield from handle
        except (zstd.ZstdError, EOFError) as exc:
            raise Unreadable(path, "解压失败：%s" % exc)
        return
    command = shutil.which("zstd")
    if not command:
        raise Unreadable(path, "是 .zst 压缩的，要 Python 3.14 或 zstd 命令才能读")
    process = subprocess.Popen([command, "-dcq", "--", path], stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    finished = False
    try:
        yield from process.stdout
        finished = True
    finally:
        process.stdout.close()
        # 只读了开头就不读了的，子进程写不出去会报错，不算解压失败。
        if process.wait() and finished:
            raise Unreadable(path, "解压失败")


def text_lines(path):
    """逐行返回 (行号, 文字)。"""
    for number, line in enumerate(byte_lines(path), 1):
        yield number, line.decode("utf-8", "replace")


def first_lines(path, count):
    lines = byte_lines(path)
    try:
        return [line.decode("utf-8", "replace") for line in itertools.islice(lines, count)]
    finally:
        lines.close()


def needles_of(words):
    """记录里的非 ASCII 文字可能是原文，也可能是转义过的，两种都找。"""
    needles = set()
    for word in words:
        needles.add(word.encode("utf-8"))
        needles.add(json.dumps(word)[1:-1].encode("ascii"))
    return sorted(needles)


class Picked:
    """从一份记录里挑出来的行。rows 是 [(行号, 文字)]；mentioned 是有没有一行含要找的词。"""

    def __init__(self):
        self.rows = []
        self.mentioned = False
        self.started = None     # 第一个和最后一个时间，原样的文字
        self.ended = None


def _time_text(line, mark, start):
    match = re.match(re.escape(mark) + br'\s*:\s*"([^"]+)"', line[start:start + 100]) if start >= 0 else None
    return match.group(1).decode("ascii", "replace") if match else None


def pick(path, needles, keep, context=(), time_mark=b'"timestamp"'):
    """挑出含 needles 且 keep(整行) 为真的行，以及含 context 的行。time_mark 是记录里写时间的键。"""
    if path.endswith(ZST):
        return _pick_streaming(path, needles, keep, context, time_mark)
    if not os.path.getsize(path):
        return Picked()
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as data:
        return _pick_mapped(data, needles, keep, context, time_mark)


def _line_starts(data, needles):
    starts = set()
    for needle in needles:
        at = data.find(needle)
        while at >= 0:
            starts.add(data.rfind(b"\n", 0, at) + 1)
            # 一行里提到多少次都只算一次，直接跳到下一行。
            line_end = data.find(b"\n", at)
            at = data.find(needle, line_end) if line_end >= 0 else -1
    return starts


def _pick_mapped(data, needles, keep, context, time_mark):
    picked = Picked()
    mentions = _line_starts(data, needles)
    picked.mentioned = bool(mentions)
    if not mentions:
        return picked
    picked.started = _time_text(data, time_mark, data.find(time_mark))
    picked.ended = _time_text(data, time_mark, data.rfind(time_mark))
    wanted = _line_starts(data, context)
    number, counted = 1, 0
    for start in sorted(mentions | wanted):
        line_end = data.find(b"\n", start)
        line = data[start:line_end if line_end >= 0 else len(data)]
        if start in wanted or keep(line):
            number += data[counted:start].count(b"\n")
            counted = start
            picked.rows.append((number, line.decode("utf-8", "replace")))
    return picked


def _pick_streaming(path, needles, keep, context, time_mark):
    picked = Picked()
    last_timed = b""
    for number, line in enumerate(byte_lines(path), 1):
        if time_mark in line:
            if picked.started is None:
                picked.started = _time_text(line, time_mark, line.find(time_mark))
            last_timed = line
        mentions = any(needle in line for needle in needles)
        picked.mentioned = picked.mentioned or mentions
        if mentions and keep(line) or any(mark in line for mark in context):
            picked.rows.append((number, line.decode("utf-8", "replace")))
    picked.ended = _time_text(last_timed, time_mark, last_timed.rfind(time_mark))
    return picked


def map_files(work, tasks, sizes):
    """对每个任务跑 work，按原来的顺序返回结果。量大时分给几个进程，大文件先跑。"""
    count = min(MAX_PROCESSES, os.cpu_count() or 1)
    if sum(sizes) < PARALLEL_BYTES or count < 2:
        return [work(task) for task in tasks]
    order = sorted(range(len(tasks)), key=lambda index: -sizes[index])
    try:
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(count) as pool:
            futures = {index: pool.submit(work, tasks[index]) for index in order}
            return [futures[index].result() for index in range(len(tasks))]
    except (ImportError, PermissionError, NotImplementedError, RuntimeError) as exc:
        # 有的沙箱不许开进程，退回一个一个跑。
        print("开不了多个进程（%s），改成一份一份找，会慢一些" % exc, file=sys.stderr)
        return [work(task) for task in tasks]
