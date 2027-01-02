#!/usr/bin/env bash
# 薄包装：全部逻辑在同目录的 ldt-secret-guard.py，安装器靠本文件名识别自己的条目，不能改名。
# 用法：ldt-secret-guard.sh [宿主]，宿主见 ldt-secret-guard.py 的 HOSTS，不带参数等于 claude。
case "$0" in
  */*) dir=${0%/*} ;;
  *) dir=. ;;
esac
guard="$dir/ldt-secret-guard.py"

# python3 找不到脚本时退出码是 2，Claude Code 和 Codex 会当成「拦截」，所有工具都会不可用。
# 所以先检查，缺文件或缺 python3 时放行并提示。
if [ ! -f "$guard" ] || ! command -v python3 >/dev/null 2>&1; then
  # 变量要加花括号。macOS 的 bash 3.2 会把紧跟的中文标点算进变量名。
  echo "ldt-secret-guard: 缺少 python3 或 ${guard}，本次放行" >&2
  if [ "${1-}" = antigravity ]; then
    echo '{}'  # Antigravity 要求 stdout 总是合法 JSON
  fi
  exit 0
fi

# -I -S：不加载 site 和当前目录的模块，启动更快，也不受项目里同名模块影响。
exec python3 -I -S "$guard" "$@"
