"""列出该读的脚本和先看的位置，给模型指路。只按词找，不推断脚本在做什么，结果不算发现。"""
import os
import re

from checkup.base import secrets

SCRIPT_SUFFIXES = (".py", ".sh", ".bash", ".zsh", ".js", ".mjs", ".cjs", ".ts", ".rb", ".pl", ".ps1")
NOTE = "这是该读的位置，不全，没列出的不等于没问题。脚本要读全文。"
OWN_FOLDER = "自己的目录"
WORDS = {
    "下载": r"\b(?:curl|wget|urlopen|urlretrieve|requests\.get|httpx|git clone|Invoke-WebRequest)\b|\bfetch\(|下载",
    "凭据": r"\b\w*(?:API_KEY|ACCESS_KEY|SECRET|PASSWORD|_TOKEN)\b|\bkeychain\b|find-(?:generic|internet)-password|凭据|密钥|密码",
    "删除": r"\brm\s|\b(?:rmtree|unlink|unlinkSync|rmSync|rmdir|Remove-Item)\b|\bos\.remove\b|git clean|删除",
    "安装依赖": r"\b(?:pip3?|npm|pnpm|yarn|brew|apt|apt-get|gem|cargo|go) (?:install|i|add)\b|\buv (?:add|pip)\b|\b(?:npx|uvx)\s",
    "等输入": r"\binput\(|\bstdin\b|\bgetpass\b|\breadline\b|\bread\s+-\w|\bRead-Host\b",
    OWN_FOLDER: r"__file__|__dirname|\bimport\.meta\b|\bBASH_SOURCE\b|\$0\b|\$\{?\w*(?:SKILL_DIR|PLUGIN_ROOT)\b|\bPSScriptRoot\b",
}
PATTERNS = {kind: re.compile(words) for kind, words in WORDS.items()}
FILE_NAME_RE = re.compile(r"[\w.~$/{}-]+")
# event.key 这类取属性的写法，和证书文件名分不开，不算。
ATTRIBUTE_RE = re.compile(r"\w+(?:\.\w+)*\.key")
SHOWN = 5


def is_script(path, text):
    """按后缀或第一行认脚本。text 读不了时是 None。"""
    return path.lower().endswith(SCRIPT_SUFFIXES) or (text or "").startswith("#!")


def path_pattern(path):
    """说明里写到这个文件的相对路径，前面是什么目录、占位或变量都算。"""
    return r"(?<![\w.-])%s(?![\w/-]|\.\w)" % re.escape(path)


def _lines(text, found):
    return [number for number, line in enumerate(text.split("\n"), 1) if found(line)]


def _names_credentials(line):
    names = (name for name in FILE_NAME_RE.findall(line) if not ATTRIBUTE_RE.fullmatch(name))
    return any(secrets.SECRET_FILE_RE.match(os.path.basename(name)) for name in names)


def collect(documents, scripts):
    """documents 是给模型读的说明，scripts 是干活时会用到的脚本，都是 {路径: 已遮住密钥的文字}。"""
    listed = []
    for path, text in sorted(scripts.items()):
        name = os.path.basename(path)
        # 单写文件名也算提到。没有后缀的名字常是普通单词，只认路径。
        mark = re.compile(path_pattern(path) + (r"|(?<![\w./-])%s(?![\w-])" % re.escape(name) if "." in name else ""))
        mentioned = ["%s:%d" % (document, number) for document, words in sorted(documents.items())
                     if name in words for number in _lines(words, mark.search)]
        listed.append({"file": path, "lines": None if text is None else len(text.splitlines()), "mentioned": mentioned})
    places = []
    for kind, pattern in PATTERNS.items():
        for path, text in sorted({**documents, **scripts}.items()):
            # 说明里每条命令都会写到自己的目录，列出来没有用。
            if text is None or kind == OWN_FOLDER and path in documents:
                continue
            numbers = _lines(text, lambda line: pattern.search(line) or kind == "凭据" and _names_credentials(line))
            if numbers:
                places.append({"kind": kind, "file": path, "lines": numbers})
    return {"note": NOTE, "scripts": listed, "places": places}


def text_lines(data):
    rows = ["", "待读清单　" + data["note"]]
    for item in data["scripts"]:
        size = "读不了" if item["lines"] is None else "%d 行" % item["lines"]
        where = "说明里提到　" + _short(item["mentioned"], "处") if item["mentioned"] else "说明里没提到"
        rows.append("- %s　%s　%s" % (item["file"], size, where))
    if not data["scripts"]:
        rows.append("- 没有认出脚本")
    if data["places"]:
        rows.append("先看的行")
    for item in data["places"]:
        rows.append("- %s　%s:%s" % (item["kind"], item["file"], _short(item["lines"], "行")))
    return rows


def _short(found, unit):
    shown = "、".join(str(one) for one in found[:SHOWN])
    return shown if len(found) <= SHOWN else "%s 等 %d %s" % (shown, len(found), unit)
