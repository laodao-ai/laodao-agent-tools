#!/usr/bin/env python3
"""check-layout.py — 用本机浏览器渲染页面，量间距和左边线，只读。

用法：
  python3 scripts/check-layout.py <page.html> [--json]

在 1440 宽的窗口里量，折叠区先全部展开。算问题：
  间距和样式里的 --gap-* 不一样；页面没有这些变量时，同一种间距有几个值；
  块没和正文的左边线对齐；块的里面又多空了一段；内容没放进规定的几种块。
浏览器用本机的 Chrome、Edge 或 Chromium，可以用环境变量 REVIEW_PAGE_CHROME 指定。

退出码：0 量完没有问题 | 1 量完有问题 | 2 没量成：页面读不了、没有浏览器、浏览器出错 | 64 用法错误
"""
import argparse
import html
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

# 不在 Skill 目录里留 __pycache__。
sys.dont_write_bytecode = True

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

PROG = "check-layout.py"
EXIT_OK, EXIT_PROBLEMS, EXIT_FAIL, EXIT_USAGE = 0, 1, 2, 64
TOLERANCE = 2
TIMEOUT = 40
RESULT_ID = "ldt-layout-result"

# 在页面里跑。只量，不判断；判断在 Python 里做。
MEASURE = r"""
(function () {
  'use strict';
  const KINDS = ['section-head', 'status', 'block', 'more', 'intro', 'body', 'after'];
  const BOXES = ['block', 'intro', 'body', 'after'];
  const gaps = [], edges = [], insides = [], strays = [];

  function kind(el) {
    const named = KINDS.find(function (name) { return el.classList.contains(name); });
    return named || (/^H[1-4]$/.test(el.tagName) ? el.tagName.toLowerCase() : '');
  }
  function shown(el) {
    const style = getComputedStyle(el), box = el.getBoundingClientRect();
    return box.width > 0 && box.height > 0 && !/^(absolute|fixed)$/.test(style.position) && !/^inline/.test(style.display);
  }
  function kids(el) { return Array.from(el.children).filter(shown); }
  function top(el) { return el.getBoundingClientRect().top; }
  function bottom(el) { return el.getBoundingClientRect().bottom; }
  function px(el, name) { return parseFloat(getComputedStyle(el)[name]) || 0; }
  function text(el) { return el.textContent.replace(/\s+/g, ' ').trim().slice(0, 24); }
  // 报问题时说在哪里：这一块自己的标题，没有就往外找。
  function place(el) {
    for (let at = el; at && at.tagName !== 'MAIN'; at = at.parentElement) {
      const heading = at.matches('h1, h2, h3') ? at : at.matches('details')
        ? at.querySelector('summary') : at.querySelector(':scope > :is(h1, h2, h3), :scope > .section-head');
      if (heading) return text(heading);
    }
    return text(el);
  }
  function gap(from, to, size, el) { gaps.push({ from: from, to: to, size: size, place: place(el) }); }

  function run() {
    const main = document.querySelector('main');
    if (!main) return { error: '页面没有 <main>' };
    document.querySelectorAll('details').forEach(function (el) { el.open = true; });
    const root = getComputedStyle(document.documentElement), vars = {};
    ['section', 'line', 'block', 'intro', 'body', 'after', 'item', 'tight'].forEach(function (name) {
      const value = parseFloat(root.getPropertyValue('--gap-' + name));
      if (!isNaN(value)) vars[name] = value;
    });

    const parts = kids(main).filter(function (el) { return el.matches('header, section'); });
    const left = parts.length ? parts[0].getBoundingClientRect().left + px(parts[0], 'paddingLeft') : 0;
    parts.forEach(function (el, i) {
      if (i && el.matches('section')) gap('section', 'section', top(el) - bottom(parts[i - 1]), el);
      const first = kids(el)[0];
      if (el.matches('section') && first) gap('line', kind(first), top(first) - top(el) - px(el, 'borderTopWidth'), el);
    });

    main.querySelectorAll(':scope > header, :scope > section, .block, .more-body').forEach(function (box) {
      kids(box).forEach(function (el, i, all) {
        const own = kind(el);
        if (!own) strays.push({ tag: el.tagName.toLowerCase(), name: el.className, place: place(el) });
        edges.push({ off: el.getBoundingClientRect().left - left, kind: own, place: place(el) });
        if (i) gap(kind(all[i - 1]), own, top(el) - bottom(all[i - 1]), el);
        else if (box.matches('.more-body')) {
          // 从标题的文字量起，不算标题自己的内边距。
          const summary = box.parentElement.querySelector('summary');
          if (summary) gap('summary', own, top(el) - bottom(summary) + px(summary, 'paddingBottom'), el);
        }
      });
    });

    main.querySelectorAll('.block, .intro, .body, .after').forEach(function (box) {
      const all = kids(box);
      if (!all.length) return;
      insides.push({ kind: kind(box), place: place(box),
        size: Math.max(top(all[0]) - top(box), bottom(box) - bottom(all[all.length - 1])) });
      if (box.matches('.block')) return;
      all.forEach(function (el, i) {
        edges.push({ off: el.getBoundingClientRect().left - left, kind: kind(box), place: place(el) });
        if (i) gap(kind(all[i - 1]) === 'h4' ? 'h4' : 'item', 'item', top(el) - bottom(all[i - 1]), el);
      });
    });
    return { vars: vars, width: innerWidth, gaps: gaps, edges: edges, insides: insides, strays: strays };
  }

  addEventListener('load', function () {
    // 等页面自己的脚本把目录排好再量。
    setTimeout(function () {
      let result;
      try { result = run(); } catch (error) { result = { error: String(error) }; }
      const out = document.createElement('script');
      out.type = 'application/json';
      out.id = '%(id)s';
      out.textContent = JSON.stringify(result).replace(/</g, '\\u003c');
      document.body.appendChild(out);
    }, 100);
  });
})();
""".replace("%(id)s", RESULT_ID)

NAMES = {"section": "节", "line": "节的横线", "section-head": "大标题", "h1": "页面标题", "h2": "大标题", "h3": "小标题",
         "h4": "补充说明的小名字", "summary": "折叠区标题", "status": "状态行", "block": "小标题块", "more": "折叠区",
         "intro": "引子", "body": "主体", "after": "补充说明", "item": "同一格里的下一件", "": "别的内容"}


def load_stamp():
    path = Path(__file__).resolve().parent / "stamp-page.py"
    spec = importlib.util.spec_from_file_location("review_page_stamp", str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


stamp = load_stamp()


def expected(before, after, gaps):
    """样式里规定的间距。没有规定的返回 None，只看全页是否一致。"""
    if before == after == "section":
        name = "section"
    elif before == "line":
        name = "line"
    elif after == "item":
        name = "tight" if before == "h4" else "item"
    elif after in ("block", "more"):
        name = "body" if before in ("section-head", "h1", "summary") else "block"
    elif after == "after":
        name = "item" if before == "after" else "after"
    elif after in ("intro", "body"):
        name = after
    else:
        return None
    return gaps.get(name)


def measure(page, text, browser):
    """渲染一份临时副本，返回页面里量到的数据。原页面不动。"""
    work = tempfile.mkdtemp(prefix="ldt-review-page-layout-")
    try:
        # 副本不在原来的目录，相对路径的图片要靠 <base> 找回去。
        base = '<base href="%s/">' % html.escape(page.parent.as_uri(), quote=True)
        text = re.sub(r"<head[^>]*>", lambda m: m.group(0) + base, text, count=1, flags=re.I)
        script = "<script>%s</script>" % MEASURE
        at = text.lower().rfind("</body>")
        copy = Path(work) / "page.html"
        copy.write_text(text[:at] + script + text[at:] if at >= 0 else text + script, encoding="utf-8")
        done = subprocess.run(
            [browser, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
             "--user-data-dir=" + os.path.join(work, "profile"), "--window-size=1440,1000", "--hide-scrollbars",
             "--virtual-time-budget=3000", "--dump-dom", copy.as_uri()],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        raise stamp.Failure(EXIT_FAIL, "浏览器 %d 秒没渲染完，没有量" % TIMEOUT, "重跑一次")
    except OSError as exc:
        raise stamp.Failure(EXIT_FAIL, "浏览器跑不起来：%s（%s）" % (browser, exc), "用 REVIEW_PAGE_CHROME 换一个")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    found = re.search(r'<script[^>]*id="%s"[^>]*>(.*?)</script>' % RESULT_ID,
                      done.stdout.decode("utf-8", "replace"), re.S)
    if not found:
        raise stamp.Failure(EXIT_FAIL, "浏览器没有返回量到的结果（退出码 %d）" % done.returncode, "重跑一次")
    data = json.loads(found.group(1))
    if "error" in data:
        raise stamp.Failure(EXIT_FAIL, "没有量成：%s" % data["error"], "核对页面")
    return data


def places(items):
    """几处问题在哪里，最多列三处。"""
    seen = list(dict.fromkeys(item["place"] for item in items))
    return "、".join("「%s」" % name for name in seen[:3]) + (" 等 %d 处" % len(items) if len(seen) > 3 else "")


def judge(data):
    problems = []

    def add(check, message, items):
        problems.append({"check": check, "message": message, "places": [item["place"] for item in items]})

    groups = {}
    for item in data["gaps"]:
        groups.setdefault((item["from"], item["to"]), []).append(item)
    table = []
    for (before, after), items in groups.items():
        want = expected(before, after, data["vars"])
        fixed = want is not None
        if not fixed:
            want = Counter(round(item["size"]) for item in items).most_common(1)[0][0]
        name = "%s到%s" % (NAMES[before], NAMES[after])
        sizes = [item["size"] for item in items]
        table.append({"gap": name, "want": want, "fixed": fixed, "count": len(items),
                      "min": round(min(sizes), 1), "max": round(max(sizes), 1)})
        bad = [item for item in items if abs(item["size"] - want) > TOLERANCE]
        for size in sorted({round(item["size"]) for item in bad}):
            same = [item for item in bad if round(item["size"]) == size]
            add("gap", "%s空了 %d 像素，%s %g：%s" % (name, size, "应为" if fixed else "别处是", want, places(same)), same)

    for size in sorted({round(item["off"]) for item in data["edges"] if abs(item["off"]) > TOLERANCE}):
        same = [item for item in data["edges"] if abs(item["off"]) > TOLERANCE and round(item["off"]) == size]
        add("edge", "没和左边线对齐，偏%s %d 像素：%s" % ("右" if size > 0 else "左", abs(size), places(same)), same)
    inner = [item for item in data["insides"] if item["size"] > TOLERANCE]
    for item in inner:
        add("inside", "%s里面的上边或下边多空了 %d 像素：%s" % (NAMES[item["kind"]], round(item["size"]), places([item])), [item])
    for item in data["strays"]:
        what = "<%s%s>" % (item["tag"], ' class="%s"' % item["name"] if item["name"] else "")
        add("stray", "%s 没放进 .intro、.body、.after 或 .block：%s" % (what, places([item])), [item])
    return problems, table


class Parser(argparse.ArgumentParser):
    """argparse 默认的用法错误退出码是 2，和「没量成」冲突，改为 64。"""

    def error(self, message):
        raise stamp.Failure(EXIT_USAGE, "参数不对：%s" % message, "按 --help 修正")


def run(argv):
    parser = Parser(prog=PROG, allow_abbrev=False, description="渲染页面，量间距和左边线")
    parser.add_argument("page", help="页面路径")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args(argv)
    page = stamp.real_location(args.page)
    text = stamp.read_page(page)
    browser = stamp.find_browser()
    if browser is None:
        raise stamp.Failure(EXIT_FAIL, "没找到 Chrome、Edge 或 Chromium，间距和左边线没有查",
                            "用 REVIEW_PAGE_CHROME 指定浏览器程序。告诉作者这一项没查")
    data = measure(page, text, browser)
    problems, table = judge(data)
    if args.json:
        print(json.dumps({"page": str(page), "width": data["width"], "problems": problems, "gaps": table},
                         ensure_ascii=False, indent=2))
    else:
        print("页面：%s" % page)
        print("问题 %d 条%s" % (len(problems), "：" if problems else "。"))
        for item in problems:
            print("  %s" % item["message"])
        print("量了 %d 处间距，窗口宽 %d：" % (len(data["gaps"]), data["width"]))
        for row in table:
            print("  %s：%g 到 %g，%d 处" % (row["gap"], row["min"], row["max"], row["count"]))
        print("没查：图和组件里面的间距，窄屏，打印版式。")
    return EXIT_PROBLEMS if problems else EXIT_OK


def main(argv=None):
    try:
        return run(sys.argv[1:] if argv is None else argv)
    except stamp.Failure as failure:
        stamp.emit(failure.problem, failure.fix, prog=PROG)
        return failure.code


if __name__ == "__main__":
    sys.exit(main())
