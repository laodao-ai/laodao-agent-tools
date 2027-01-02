"""认密钥，并把它遮住。只认开头固定的几种，和写明了名字的 AWS 访问密钥。

读文件的地方用 hide 先遮住，再把文字交给检查和报告，所以输出里不会出现密钥本身。引用会话和出分享版时用 hide_secrets，多遮。
"""
import os
import re

# 名字像凭据的文件，内容一律不读。
SECRET_FILE_RE = re.compile(r"^(?:\.env(?!\.(?:example|sample|template)$)(?:\..+)?|\.netrc|\.npmrc|\.git-credentials|id_(?:rsa|dsa|ecdsa|ed25519)|auth\.json"
                            r"|credentials(?:\.json)?|.*\.(?:pem|key|p12|pfx))$", re.I)


def is_secret_file(path):
    """按入口名和最终文件名过滤，普通别名也不能用来读取凭据。"""
    return any(SECRET_FILE_RE.match(os.path.basename(name)) for name in (path, os.path.realpath(path)))


MASK = "█"
PRIVATE_KEY = "私钥"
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
    (PRIVATE_KEY, re.compile(r"(?<=PRIVATE KEY-----)(?:\\[rn]|\s)+[A-Za-z0-9+/=]{40,}(?:(?:\\[rn]|\s)+[A-Za-z0-9+/=]+)*")),
)
# 只看开头、长短不限的宽规则，会误伤普通名字。引用会话时用，不能用来报问题。
LOOSE_RE = re.compile(r"\b(?:(?:sk|pk|rk|ghp|gho|ghs|github_pat|glpat|xox[abpr])[-_]|AKIA)[-_A-Za-z0-9]{12,}")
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
            # 私钥很长，随机内容里碰巧就会有 your、fake 这样的字母，不能当示例放过。
            if label != PRIVATE_KEY and looks_made_up(value):
                return match.group(0)
            start = match.start(group) + len(value) - len(value.lstrip())
            found.append((match.string.count("\n", 0, start) + 1, label))
            return match.string[match.start():match.start(group)] + re.sub(r"\S", MASK, value)
        text = pattern.sub(cover, text)
    return text, sorted(found)


def hide_any(text, mask):
    """把认得的都换成 mask，像示例的假值也换。会话里的真假没法核实，宁可多遮。"""
    for _, pattern in KINDS:
        text = pattern.sub(lambda match: match.string[match.start():match.start(match.re.groups)] + mask, text)
    return LOOSE_RE.sub(mask, text)


# 引号里的整段。引号前有反斜杠的，是写在 JSON 里的命令。没有收尾的到行末为止。
# 'it'\''s' 是 Shell 里在单引号中写单引号的办法，整个是一段。
QUOTED = (r"""(?:(?P<quote>\\?["'])(?:\\.|[^\\])*?(?P=quote)(?:(?:\\["'])?(?P<more>["'])(?:\\.|[^\\])*?(?P=more))*"""
          r"""|\\?["'][^\n]*)""")
# 「"Password: "」这类冒号后面的引号是收尾，不是值的开头。
NOT_CLOSING = r"""(?:(?<==)|(?!\\?["'](?:[\s;,&|)\]}]|$)))"""
# curl 的「用户:口令」。date -u +%H:%M 不是。
USER_OPTION = r"(?<![\w-])(?:-[a-z]*u\s+|-u|--user(?:\s+|=))(?!\+)"
# 像口令的名字。单独的 pass 要在末尾、前面有连接号才算，免得误认 bypass 和 pass_count。
NAMES = r"(?:token|secret|passw(?:or)?d|passphrase|[_-]pass(?![\w-])|(?:api|access|private|encryption)[_-]?key|credential|密码|口令)"
# 靠前面的字样认的。靠密钥自己的开头认的，在上面的 KINDS。
SECRET_RES = tuple(re.compile(r"(?i)(?P<before>%s)(?P<value>%s)" % pair, re.S) for pair in (
    # 从词头开始认。不定住词头，很长的一串字母会被反复扫。
    (r"""(?<![\w-])[\w-]*""" + NAMES + r"""[\w-]*\\?["']?\s*[=:]\s*""" + NOT_CLOSING, QUOTED + r"""|[^\s"';,]+"""),
    # 全角冒号后面常是一句中文，只盖紧跟着的那段英文、数字和符号。
    (r"""(?<![\w-])[\w-]*""" + NAMES + r"""[\w-]*\s*：\s*[“「]?""", QUOTED + r"""|[!#-&(-+\--:<-~]+"""),
    (r"--?(?:token|password|secret|api-key)\s+", QUOTED + r"""|[^\s"';]+"""),
    (r"\b(?:bearer|basic)\s+", r"[\w.~+/=-]{8,}"),
    (r"://[^\s/:@]+:", r"[^\s/@]+(?=@)"),
    (USER_OPTION + r"""(?P<around>\\?["'])[^"':\n]*:""", r"(?:\\.|[^\\])+?(?=(?P=around))"),
    (USER_OPTION + r"""[^\s"':]*:(?!//)""", QUOTED + r"""|[^\s"';]+"""),
))


def mask_value(match):
    """盖住值，留着它外面的引号。引号里是空的不动。"""
    value = match.group("value")
    quote = re.match(r"""(?:\\?["'])?""", value).group(0)
    if not value.strip(quote):
        return match.group(0)
    closed = quote and value.endswith(quote)
    return match.group("before") + quote + "***" + (quote if closed else "")


def hide_secrets(text):
    """引用命令和对话时，把像密钥的部分盖住。"""
    text = hide_any(text, "***")
    for pattern in SECRET_RES:
        text = pattern.sub(mask_value, text)
    return text
