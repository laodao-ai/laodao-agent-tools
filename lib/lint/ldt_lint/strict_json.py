"""检查 JSON 语法、重复键和默认解码器会放过的 NaN、Infinity。"""
import json
import re


class DuplicateKey(ValueError):
    pass


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise DuplicateKey()
    return result


def reject_constant(value):
    raise ValueError("JSON 不允许 %s" % value)


def duplicate_position(text):
    """标准库的重复键回调没有位置。仅在命中后定位，不向调用者返回键名。"""
    objects = []
    for token in re.finditer(r'"(?:[^"\\]|\\.)*"\s*(:)?|[{}]', text):
        if token[0] == "{":
            objects.append(set())
        elif token[0] == "}":
            objects.pop()
        elif token[1]:
            key = json.loads(token[0][:-1])
            if key in objects[-1]:
                pos = token.start()
                return text.count("\n", 0, pos) + 1, pos - text.rfind("\n", 0, pos)
            objects[-1].add(key)
    return None, None


def callbacks(codes):
    options = {}
    if "duplicate-key" in codes:
        options["object_pairs_hook"] = unique_keys
    if "invalid-number" in codes:
        options["parse_constant"] = reject_constant
    return options


def check(text, *, codes=("syntax", "duplicate-key", "invalid-number")):
    try:
        json.loads(text, **callbacks(codes))
    except DuplicateKey:
        line, col = duplicate_position(text)
        code, message = "duplicate-key", "同一 JSON 对象有重复键"
    except json.JSONDecodeError as exc:
        line, col = exc.lineno, exc.colno
        code, message = "syntax", "JSON 语法错误"
    except ValueError:
        line, col = None, None
        code, message = "invalid-number", "严格 JSON 不接受 NaN、Infinity 或超出解析限制的数字"
    else:
        return []
    return [dict(code=code, message=message, line=line, column=col)]
