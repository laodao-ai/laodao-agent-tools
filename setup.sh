#!/usr/bin/env bash
# 把 skills/ 下的每个 Skill 装到 ~/.claude/skills（Claude Code）和 ~/.agents/skills（Codex）。
# macOS、Linux 建软链接，指回本仓库。Windows 复制，里面放一个标记文件。
# 可以重复跑。不是本仓库装的同名 Skill 不覆盖，列在最后，退出码 1。
set -eu

REPO="$(cd "$(dirname "$0")" && pwd -P)"
MARK=".laodao-agent-tools"

WINDOWS=0
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) WINDOWS=1 ;; esac

skipped=0
skip() { echo "  没装 $1：$2"; skipped=1; }

# 链接指向某一份 laodao-agent-tools 仓库里的 skills/，仓库换过位置、已经断掉的也算。
is_our_link() {
  local to; to="$(readlink "$1")"
  case "$to" in "$REPO"/skills/*|*/laodao-agent-tools/skills/*) return 0 ;; esac
  [ -f "$(dirname "$(dirname "$to")")/skills/laodao-agent-tools-upgrade/SKILL.md" ]
}

link_skill() {  # $1 源目录  $2 目标
  if [ -L "$2" ]; then
    is_our_link "$2" || { skip "$2" "已经有一个指向别处的链接"; return; }
  elif [ -e "$2" ]; then
    skip "$2" "已经有同名的目录或文件。是以前拷贝的就先挪走，再跑一次"; return
  fi
  ln -sfn "$1" "$2"
  echo "  $2"
}

# 先复制到旁边，再换进去。目录被占用时换不了，旧的那份还在。
copy_skill() {
  if [ -L "$2" ] || { [ -e "$2" ] && [ ! -f "$2/$MARK" ]; }; then
    skip "$2" "已经有同名的，不是本仓库装的。是以前拷贝的就先挪走，再跑一次"; return
  fi
  local work; work="$(mktemp -d "$(dirname "$2")/.laodao-agent-tools.XXXXXX")"
  cp -R "$1" "$work/new"
  : > "$work/new/$MARK"
  if [ -e "$2" ] && ! mv "$2" "$work/old" 2>/dev/null; then
    skip "$2" "目录被占用。关掉停在里面的终端和编辑器，再跑一次"
  elif ! mv "$work/new" "$2" 2>/dev/null; then
    if [ -e "$work/old" ] && ! mv "$work/old" "$2"; then
      skip "$2" "换不进去，旧的那份在 $work/old"; return
    fi
    skip "$2" "换不进去，旧的那份没动"
  else
    echo "  $2"
  fi
  rm -rf "$work"
}

# 本仓库里已经没有的 Skill，把以前装的去掉。
remove_gone() {
  local entry name
  for entry in "$1"/*; do
    name="$(basename "$entry")"
    [ ! -f "$REPO/skills/$name/SKILL.md" ] || continue
    if [ -L "$entry" ]; then
      case "$(readlink "$entry")" in "$REPO"/skills/*) rm "$entry"; echo "  去掉了 $entry" ;; esac
    elif [ -f "$entry/$MARK" ]; then
      rm -rf "$entry"; echo "  去掉了 $entry"
    fi
  done
}

echo "laodao-agent-tools $(git -C "$REPO" describe --tags --always 2>/dev/null || echo 版本不明) 装到："
for dest in "$HOME/.claude/skills" "$HOME/.agents/skills"; do
  mkdir -p "$dest"
  for skill in "$REPO"/skills/*/; do
    skill="${skill%/}"
    [ -f "$skill/SKILL.md" ] || continue
    if [ "$WINDOWS" -eq 1 ]; then copy_skill "$skill" "$dest/$(basename "$skill")"; else link_skill "$skill" "$dest/$(basename "$skill")"; fi
  done
  remove_gone "$dest"
done
exit "$skipped"
