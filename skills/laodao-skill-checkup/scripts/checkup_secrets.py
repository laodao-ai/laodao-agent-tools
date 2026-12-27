"""找直接写在文件里的密钥，并把它遮住。只认开头固定的几种。

读文件的地方先遮住，再把文字交给检查和报告，所以输出里不会出现密钥本身。
"""
import re

MASK = "█"
KINDS = (
    ("Anthropic 的密钥", re.compile(r"\bsk-ant-[\w-]{20,}")),
    ("OpenAI 的密钥", re.compile(r"\bsk-(?:proj|svcacct|admin)-[\w-]{20,}|\bsk-[A-Za-z0-9]{20}T3BlbkFJ[A-Za-z0-9]{20}")),
    ("GitHub 的令牌", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}|\bgithub_pat_\w{40,}")),
    ("AWS 的访问密钥编号", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("Google 的 API 密钥", re.compile(r"\bAIza[\w-]{35}(?![\w-])")),
    ("Slack 的令牌", re.compile(r"\bxox[abeprs]-[\w-]{20,}")),
    ("Stripe 的密钥", re.compile(r"\b[rs]k_live_[A-Za-z0-9]{20,}")),
    # 只遮 BEGIN 后面的内容。单独提到这一行、后面没有内容的，不是密钥。
    ("私钥", re.compile(r"(?<=PRIVATE KEY-----)(?:\\[rn]|\s)+[A-Za-z0-9+/=]{40,}(?:(?:\\[rn]|\s)+[A-Za-z0-9+/=]+)*")),
)
# 文档里举例用的假值。
PLACEHOLDER_RE = re.compile(r"example|sample|placeholder|dummy|fake|redacted|your|xxxx|1234567|abcdef", re.I)
# 真密钥是随机的。末尾这么长一段里，不同的字符少于下面这个数，就是随手写的。
TAIL, FEWEST_KINDS_OF_CHARS = 20, 8


def looks_made_up(value):
    return bool(PLACEHOLDER_RE.search(value)) or len(set(value[-TAIL:])) < FEWEST_KINDS_OF_CHARS


def hide(text):
    """返回 (遮住密钥以后的文字, [(行号, 是哪一种)])。字数和行数不变。"""
    found = []
    for label, pattern in KINDS:
        def cover(match, label=label):
            value = match.group(0)
            if looks_made_up(value):
                return value
            start = match.start() + len(value) - len(value.lstrip())
            found.append((match.string.count("\n", 0, start) + 1, label))
            return re.sub(r"\S", MASK, value)
        text = pattern.sub(cover, text)
    return text, sorted(found)
