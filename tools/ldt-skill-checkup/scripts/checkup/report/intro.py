"""开场动画：把报告里已经有的字和数交给 intro.js，由它在页面上面演一遍。

这里只出数据，不出画面的结构。浏览器禁用脚本时页面上什么也不多，报告照常显示。
"""
import checkup.base.common as common
import checkup.report.page as page_tools
import checkup.report.source as source
import checkup.report.to_markdown as to_markdown

TITLE = "ldt-skill-checkup 评估"

# 正文比脚本先画出来，会闪一下白页。先盖上深色，等 intro.js 接手。
# 不放动画的几种情况在这里判断，intro.js 看有没有盖上。intro.js 没跑起来时，页面读完就揭开。
COVER = """<script>
(function () {
  var root = document.documentElement;
  if (location.hash.length > 1 || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  root.classList.add('lsc-intro-cover');
  document.addEventListener('DOMContentLoaded', function () {
    if (!window.lscIntro) root.classList.remove('lsc-intro-cover');
  });
})();
</script>"""


def data(report):
    """画面上的每个字和数。和首屏用同样的办法数，不另外算。"""
    rules = list(report.catalog.rules.values())
    return {
        "title": TITLE, "name": report.name, "date": report.head["评估日期"].rstrip("。"),
        "version": report.head["版本"].rstrip("。").replace("`", ""), "grade": report.head["档次"],
        "gradeKind": source.GRADE_KINDS[report.head["档次"]].css,
        "kinds": [{"name": name, "css": kind.css, "count": len(report.items_of_kind(kind))} for name, kind in source.KINDS.items()],
        "points": to_markdown.point_numbers(report),
        "rules": {"total": len(rules), "by": [
            {"name": name, "count": sum(rule["checked_by"] == name for rule in rules)} for name in common.CHECKED_BY]},
        "blocks": [{"stage": block["stage"], "name": block["name"], "points": [
            {"name": point["name"], "css": report.state(point["name"]).css, "state": report.state(point["name"]).name,
             "counts": [[kind.name, count] for kind, count in report.counts(point["name"])]}
            for point in block["points"]]} for block in report.catalog.blocks]}


def parts(report):
    """(放进 <head> 的, 放在 <body> 最后的)。"""
    return ("<style>\n%s\n</style>\n%s" % (page_tools.asset("intro.css"), COVER),
            "%s\n<script>\n%s\n</script>" % (page_tools.data_script("lsc-intro-data", data(report)), page_tools.asset("intro.js")))
