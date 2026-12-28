"""找直接写在文件里的密钥，并把它遮住。只认开头固定的几种，和写明了名字的 AWS 访问密钥。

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
    ("Hugging Face 的令牌", re.compile(r"\bhf_[A-Za-z0-9]{30,}")),
    ("GitLab 的令牌", re.compile(r"\bglpat-[\w-]{20,}")),
    ("npm 的令牌", re.compile(r"\bnpm_[A-Za-z0-9]{36}\b")),
    # 这一种没有固定的开头，要靠前面的名字认。有分组的只遮分组里的。
    ("AWS 的访问密钥", re.compile(r"aws_?secret_?access_?key[\"']?\s*[:=]\s*[\"']?([A-Za-z0-9/+]{40})(?![A-Za-z0-9/+=])", re.I)),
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
            group = match.re.groups
            value = match.group(group)
            if looks_made_up(value):
                return match.group(0)
            start = match.start(group) + len(value) - len(value.lstrip())
            found.append((match.string.count("\n", 0, start) + 1, label))
            return match.string[match.start():match.start(group)] + re.sub(r"\S", MASK, value)
        text = pattern.sub(cover, text)
    return text, sorted(found)
