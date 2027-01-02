#!/usr/bin/env bash
# 把 tools/、orca-tools/ 和 workflow/skills/ 下的 Skill 装给 Claude Code 和 Codex。用法见下面的 usage。
# 全局安装：macOS、Linux 建软链接，指回本仓库。Windows 复制。
# 项目安装：都复制，因为软链接提交以后，别人克隆下来是断的。
# 复制的目录里放一个标记文件，记着版本和内容摘要。下次靠它认出是本工具装的，看出用户改过没有。
set -eu
set -o pipefail
# CDPATH 会让 cd 换到别处并打印路径。GIT_DIR 会让 git 读写别的仓库。
unset CDPATH GIT_DIR GIT_WORK_TREE

usage() {
  cat <<'USAGE'
用法：setup.sh [--project <目录>] [--all] [--force] [<Skill 名>...]

  不带参数          装 ldt-init 和 ldt-upgrade 到 ~/.claude/skills 和 ~/.agents/skills，
                    并刷新那里已经由本工具装着的
  <Skill 名>...     只装这几个、它们依赖的，和 ldt-init、ldt-upgrade。去掉本工具装的其他几个
  --all             装全部
  --project <目录>  复制到 <目录>/.claude/skills 和 <目录>/.agents/skills，可以提交给同事用。
                    不写 Skill 名时更新项目里已经装的，没装过就装全部。
                    写了就装这几个和它们依赖的，不动其他的。
                    ldt-init 和 ldt-upgrade 只在全局用，不装进项目
  --force           覆盖或去掉用户改过的副本。不覆盖别处装的同名 Skill，也不降级
  --list            只列出能装进项目的 Skill，不安装。每行是名字、源目录、用到的 Skill，用制表符隔开
  -h, --help        显示这份说明

可以重复跑。不是本工具装的同名 Skill、用户改过的副本、比本仓库新的副本都不覆盖。
退出码：0 完成 | 1 有 Skill 没装上或没去掉，列在输出里 | 64 参数不对，什么也没改
USAGE
}

stop() { echo "错误：$1" >&2; exit 64; }

REPO="$(cd "$(dirname "$0")" && pwd -P)"
# 沿用改名前的文件名。换了就认不出以前装的副本。
MARK=".laodao-agent-tools"
GLOBAL_ONLY="ldt-init ldt-upgrade"
PLACES=".claude/skills .agents/skills"

WINDOWS=0
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) WINDOWS=1 ;; esac

# ── 有哪些 Skill，各要带什么 ──
# macOS 自带的 bash 3.2 没有关联数组，开了 set -u 时空数组也会报错。名单都用空格分隔的字符串。

has() {  # $1 名字  $2 名单
  local each
  for each in $2; do if [ "$each" = "$1" ]; then return 0; fi; done
  return 1
}

source_of() {  # 打印 Skill 的源目录，没有就返回 1
  local folder
  for folder in "$REPO/tools/$1" "$REPO/orca-tools/$1" "$REPO/workflow/skills/$1"; do
    if [ -f "$folder/SKILL.md" ]; then echo "$folder"; return 0; fi
  done
  return 1
}

# 与 Bot 打包共用 Skill 的运行清单。未迁移的 Skill 仍用下面的列表。
runtime_dependencies() {
  python3 -I -B - "$1" "$2" <<'PY'
import json
import re
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    manifest = json.load(handle)
names = manifest.get("requires", [])
if sys.argv[2] == "lib":
    names = sorted({p.split("/")[1] for p in manifest["files"] if p.startswith("lib/")})
if not isinstance(names, list) or not all(re.fullmatch("[a-z0-9]+(-[a-z0-9]+)*", n) for n in names):
    sys.exit("runtime.json 中的依赖名无效")
print(" ".join(names))
PY
}

# 一个 Skill 干活时要调用的其他 Skill。工作流各阶段之间只是先后关系，不写在这里。
skills_used_by() {
  local folder
  folder="$(source_of "$1")"
  if [ -f "$folder/runtime.json" ]; then runtime_dependencies "$folder/runtime.json" skills; return; fi
  case "$1" in
    ldt-top-design) echo "ldt-agent-run ldt-review-page" ;;
    ldt-requirements|ldt-roadmap) echo "ldt-review-page" ;;
  esac
}

# 复制以后够不着仓库根目录，要带上用到的公共库。
# 工作流的 Skill 都要 usage：记用量的命令写在 templates/README.md 里。
libraries_used_by() {
  local folder
  folder="$(source_of "$1")"
  if [ -f "$folder/runtime.json" ]; then runtime_dependencies "$folder/runtime.json" lib; return; fi
  case "$1" in
    ldt-lint|ldt-skill-checkup) echo "lint" ;;
    ldt-agent-run) echo "usage" ;;
    *) case "$(source_of "$1")" in "$REPO"/workflow/*) echo "usage mdtables" ;; esac ;;
  esac
}

ALL=""; FOR_PROJECT=""
for skill in "$REPO"/tools/*/ "$REPO"/orca-tools/*/ "$REPO"/workflow/skills/*/; do
  [ -f "${skill}SKILL.md" ] || continue
  name="$(basename "$skill")"
  ALL="$ALL $name"
  has "$name" "$GLOBAL_ONLY" || FOR_PROJECT="$FOR_PROJECT $name"
done

# ── 参数。全部查完才动文件 ──

project=""; all=0; force=0; list=0; named=""
while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    --all) all=1 ;;
    --force) force=1 ;;
    --list) list=1 ;;
    --project)
      if [ $# -lt 2 ] || [ -z "$2" ]; then stop "--project 后面要写项目目录"; fi
      project="$2"; shift ;;
    -*) stop "不认识的参数 ${1}。用法见 setup.sh --help" ;;
    *)
      has "$1" "$ALL" || stop "没有叫「${1}」的 Skill。有这些：$ALL"
      has "$1" "$named" || named="$named $1" ;;
  esac
  shift
done
# 源文件不在旁边时，往下走会把以前装的都当成不要的去掉。
[ -n "$ALL" ] || stop "$REPO 里没有 Skill。要在完整的 laodao-agent-toolkit 仓库里运行"
# 不用 git 标签：插件缓存和下载的压缩包里没有。
VERSION="$(sed -n 's/^[[:space:]]*"version"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$REPO/.claude-plugin/plugin.json" 2>/dev/null)" || true
[ -n "$VERSION" ] || stop "从 $REPO/.claude-plugin/plugin.json 读不到版本号。要在完整的 laodao-agent-toolkit 仓库里运行"
if [ "$list" -eq 1 ]; then
  for name in $FOR_PROJECT; do
    folder="$(source_of "$name")"
    deps="$(skills_used_by "$name")" || stop "$name 的依赖清单不可读"
    printf '%s\t%s\t%s\n' "$name" "${folder#"$REPO"/}" "$deps"
  done
  exit 0
fi
if [ "$all" -eq 1 ] && [ -n "$named" ]; then stop "--all 和 Skill 名只能写一种"; fi
if [ -n "$project" ]; then
  [ -d "$project" ] || stop "没有这个目录：$project"
  project="$(cd -- "$project" && pwd -P)"
  case "$project/" in "$REPO"/*) stop "--project 要写你的项目，不能是工具包仓库自己：$project" ;; esac
  if [ "$project" = "$(cd "$HOME" && pwd -P)" ]; then stop "这是全局安装的位置。去掉 --project 再跑"; fi
  for name in $GLOBAL_ONLY; do
    if has "$name" "$named"; then stop "$name 只在全局用，不装进项目"; fi
  done
fi

# ── 标记文件：version=<版本> 和 digest=<内容摘要> 两行 ──
# v0.6.1 复制的是空文件，当成没改过。

mark_value() {  # $1 目录  $2 version 或 digest
  # 项目在 Windows 上检出后，行尾可能变成 CRLF。
  sed -n "s/^$2=//p" "$1/$MARK" | tr -d '\r'
}

# 目录的绝对路径。Windows 版的 git 和 Python 读不懂 /c/ 开头的，Git Bash 的 pwd 有 -W，别处没有。
native_path() { (cd "$1" && { pwd -W 2>/dev/null || pwd -P; }); }

# 目录里全部文件的路径和内容的摘要。ldt-init 的 init.py 里有同样的算法，要一起改。
# 固定 autocrlf：项目在别人那里检出成 CRLF 时，摘要不变。
# 在 / 里运行，不受项目的 .gitattributes 影响。--stdin-paths 在仓库里按仓库根目录找相对路径，所以给绝对路径。
digest_of() {
  local files root file
  root="$(native_path "$1")" || return 1
  files="$(cd "$1" && find . -name __pycache__ -prune -o \( -type f -o -type l \) ! -name "$MARK" ! -name .DS_Store -print | LC_ALL=C sort)"
  {
    printf '%s\n' "$files"
    printf '%s\n' "$files" | while IFS= read -r file; do printf '%s/%s\n' "$root" "${file#./}"; done |
      git -C / -c core.autocrlf=input -c core.safecrlf=false hash-object --stdin-paths 2>/dev/null
  } | git -C / hash-object --stdin
}

is_changed() {  # 用户改过这份副本
  local now
  [ -s "$1/$MARK" ] || return 1
  now="$(digest_of "$1")" || return 0
  [ "$now" != "$(mark_value "$1" digest)" ]
}

is_newer() {  # 版本 $1 比 $2 新。按数字逐段比，不看 - 后面的
  local a="${1%%-*}" b="${2%%-*}" x y
  while [ -n "$a$b" ]; do
    x="${a%%.*}"; y="${b%%.*}"
    case "$a" in *.*) a="${a#*.}" ;; *) a="" ;; esac
    case "$b" in *.*) b="${b#*.}" ;; *) b="" ;; esac
    case "$x" in ''|*[!0-9]*) x=0 ;; esac
    case "$y" in ''|*[!0-9]*) y=0 ;; esac
    if [ "$x" -gt "$y" ]; then return 0; fi
    if [ "$x" -lt "$y" ]; then return 1; fi
  done
  return 1
}

# ── 选哪些 ──

# 把本工具已经装在这里的加进 targets。两个目录里有一个装过就算，另一个缺的补上。
add_installed() {
  local place entry name
  for place in $PLACES; do
    for entry in "$base/$place"/*; do
      if [ -L "$entry" ]; then
        # 项目里的软链接不是本脚本建的。
        if [ -n "$project" ] || ! is_our_link "$entry"; then continue; fi
      elif [ ! -f "$entry/$MARK" ]; then
        continue
      fi
      had_any=1
      name="$(basename "$entry")"
      if [ "$name" = laodao-skill-checkup ]; then name=ldt-skill-checkup; fi
      if has "$name" "$available" && ! has "$name" "$targets"; then targets="$targets $name"; fi
    done
  done
}

# 给 targets 补上它们用到的 Skill。
add_used_skills() {
  local name used deps pending="$targets"
  while [ -n "$pending" ]; do
    read -r name pending <<< "$pending"
    [ -n "$name" ] || break
    deps="$(skills_used_by "$name")" || stop "$name 的依赖清单不可读"
    for used in $deps; do
      has "$used" "$ALL" || stop "$name 依赖的 $used 不存在"
      has "$used" "$targets" && continue
      targets="$targets $used"
      pending="${pending:+$pending }$used"
      echo "  $name 要用 ${used}，一起装上"
    done
  done
}

# ── 安装 ──

skipped=0
skip() {
  echo "  没装 ${1}：$2"
  skipped=1
  if [ "$1" = "$dest/ldt-skill-checkup" ]; then keep_old=1; fi
}
not_removed() { echo "  没去掉 ${1}：$2"; skipped=1; }

# 链接指向本仓库里的 Skill。skills/ 是 v0.6.1 和更早的布局。
in_this_repo() {
  case "$1" in "$REPO"/skills/*|"$REPO"/tools/*|"$REPO"/orca-tools/*|"$REPO"/workflow/skills/*) return 0 ;; esac
  return 1
}

# 链接指向某一份 laodao-agent-toolkit 仓库里的 Skill。仓库换过位置、链接已经断掉的也算。
is_our_link() {
  local to root upgrade; to="$(readlink "$1")"
  if in_this_repo "$to"; then return 0; fi
  case "$to" in
    */laodao-agent-toolkit/skills/*|*/laodao-agent-toolkit/tools/*|*/laodao-agent-toolkit/orca-tools/*|*/laodao-agent-toolkit/workflow/skills/*) return 0 ;;
    */laodao-agent-tools/skills/*|*/laodao-agent-tools/tools/*|*/laodao-agent-tools/orca-tools/*|*/laodao-agent-tools/workflow/skills/*) return 0 ;;
  esac
  root="$(dirname "$(dirname "$to")")"
  case "$to" in */workflow/skills/*) root="$(dirname "$root")" ;; esac
  for upgrade in tools/ldt-upgrade skills/ldt-upgrade skills/laodao-agent-tools-upgrade; do
    if [ -f "$root/$upgrade/SKILL.md" ]; then return 0; fi
  done
  return 1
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
  local work library version digest libraries
  if [ -L "$2" ] || { [ -e "$2" ] && [ ! -f "$2/$MARK" ]; }; then
    skip "$2" "已经有同名的，不是本仓库装的。是以前拷贝的就先挪走，再跑一次"; return
  fi
  if [ -e "$2" ]; then
    version="$(mark_value "$2" version)"
    if is_newer "$version" "$VERSION"; then
      skip "$2" "已装的是 ${version}，比本仓库的 $VERSION 新。先升级全局安装，再跑一次"; return
    fi
  fi
  libraries="$(libraries_used_by "$(basename "$1")")" || stop "$1 的公共库清单不可读"
  work="$(mktemp -d "$(dirname "$2")/.laodao-agent-toolkit.XXXXXX")"
  cp -R "$1" "$work/new"
  for library in $libraries; do
    mkdir -p "$work/new/lib"
    cp -R "$REPO/lib/$library" "$work/new/lib/"
  done
  case "$1" in "$REPO"/workflow/*) cp -R "$REPO/workflow/templates" "$work/new/" ;; esac
  # 公开仓里没有 maintenance/。从开发仓的目录结构运行时也不带。
  rm -rf "$work/new/lib/lint/maintenance"
  find "$work/new" -name __pycache__ -prune -exec rm -rf {} +
  digest="$(digest_of "$work/new")"
  printf 'version=%s\ndigest=%s\n' "$VERSION" "$digest" > "$work/new/$MARK"
  if [ -e "$2" ] && [ "$(digest_of "$2" || true)" = "$digest" ]; then
    # 内容一样就不换目录，只在版本变了时改标记。
    cmp -s "$work/new/$MARK" "$2/$MARK" || cp "$work/new/$MARK" "$2/$MARK"
    installed_any=1
    echo "  ${2}（没有变化）"
  elif [ -e "$2" ] && [ "$force" -eq 0 ] && is_changed "$2"; then
    skip "$2" "装好以后被改过。要放弃那些改动就加 --force"
  elif [ -e "$2" ] && ! mv "$2" "$work/old" 2>/dev/null; then
    skip "$2" "目录被占用。关掉停在里面的终端和编辑器，再跑一次"
  elif ! mv "$work/new" "$2" 2>/dev/null; then
    if [ -e "$work/old" ] && ! mv "$work/old" "$2"; then
      skip "$2" "换不进去，旧的那份在 $work/old"; return
    fi
    skip "$2" "换不进去，旧的那份没动"
  else
    installed_any=1
    echo "  $2"
  fi
  rm -rf "$work"
}

# 旧版升级器先快进再安装。新名被占用时，旧链接的目标已消失，只能从快进前的提交取回。
extract_previous_checkup() {
  local before
  [ -e "$REPO/.git" ] || return 1
  before="$(git -C "$REPO" rev-parse --verify -q 'ORIG_HEAD^{commit}')" || return 1
  git -C "$REPO" merge-base --is-ancestor "$before" HEAD || return 1
  mkdir "$1" || return 1
  git -C "$REPO" archive "$before:skills/laodao-skill-checkup" | tar -xf - -C "$1" || return 1
  [ -f "$1/SKILL.md" ] && [ -z "$(find "$1" -type l -print -quit)" ] || return 1
  if [ -f "$1/references/lint.json" ]; then
    mkdir -p "$1/lib/lint" || return 1
    git -C "$REPO" archive "$before:lib/lint" | tar -xf - -C "$1/lib/lint" || return 1
  fi
  : > "$1/$MARK"
}

keep_previous_checkup() {
  local work
  if [ ! -L "$1" ]; then
    if [ -f "$1/$MARK" ]; then echo "  保留了旧版 $1"; fi
    return
  fi
  [ ! -e "$1" ] && [ "$(readlink "$1")" = "$REPO/skills/laodao-skill-checkup" ] || return 0
  work="$(mktemp -d "$(dirname "$1")/.laodao-agent-toolkit.XXXXXX")"
  if extract_previous_checkup "$work/new" && mv "$1" "$work/link" && mv "$work/new" "$1"; then
    echo "  已恢复旧版 ${1}，解决新名冲突后再跑 setup.sh"
  else
    if [ -L "$work/link" ] && ! mv "$work/link" "$1"; then
      echo "  无法恢复旧入口，原链接在 $work/link"
      return
    fi
    echo "  无法恢复旧版 ${1}，请先解决新名冲突再跑 setup.sh"
  fi
  rm -rf "$work"
}

# 去掉装过、这次不要的：工具包里已经没有的，和这次没选的。
# 项目里的软链接不是本脚本建的，不动。
remove_unwanted() {
  local entry name
  for entry in "$1"/*; do
    name="$(basename "$entry")"
    if has "$name" "$targets"; then continue; fi
    if [ "$keep_old" -eq 1 ] && [ "$name" = laodao-skill-checkup ]; then
      keep_previous_checkup "$entry"
      continue
    fi
    if [ -L "$entry" ]; then
      [ -z "$project" ] || continue
      if in_this_repo "$(readlink "$entry")" || { [ ! -e "$entry" ] && is_our_link "$entry"; }; then
        rm "$entry"; echo "  去掉了 $entry"
      fi
    elif [ -f "$entry/$MARK" ]; then
      # 新版本里才有的 Skill，旧仓库不认识，不能当成不要的。
      if is_newer "$(mark_value "$entry" version)" "$VERSION"; then
        not_removed "$entry" "它比本仓库的 $VERSION 新。先升级全局安装，再跑一次"
      elif [ "$force" -eq 0 ] && is_changed "$entry"; then
        not_removed "$entry" "装好以后被改过。要放弃那些改动就加 --force"
      else
        rm -rf "$entry"; echo "  去掉了 $entry"
      fi
    fi
  done
}

# 项目里的目录可能是软链接。指到项目外的，写进去会改掉别处的文件。
leaves_project() {  # $1 PLACES 里的一个
  local each real
  for each in "$project/$(dirname "$1")" "$project/$1"; do
    [ -L "$each" ] || continue
    real="$(cd "$each" 2>/dev/null && pwd -P)" || return 0
    case "$real/" in "$project"/*) ;; *) return 0 ;; esac
  done
  return 1
}

# 记下装过的项目，ldt-upgrade 靠它找出哪些项目还是旧版。
remember_project() {
  local file="$HOME/.ldt/projects" path
  path="$(native_path "$project")"
  if [ -f "$file" ] && grep -qxF -- "$path" "$file"; then return; fi
  if ! {
    mkdir -p "$HOME/.ldt" && {
      # 用户手改过的文件，末尾可能没有换行。
      if [ -s "$file" ] && [ -n "$(tail -c 1 "$file")" ]; then echo; fi
      printf '%s\n' "$path"
    } >> "$file"
  } 2>/dev/null; then
    echo "  提醒：写不了 ${file}，以后升级时不会提到这个项目"
  fi
}

# ── 定下装哪些、装到哪里 ──

base="${project:-$HOME}"
echo "laodao-agent-toolkit $VERSION 装到 ${base}："
if [ -n "$project" ]; then
  available="$FOR_PROJECT"
  places=""
  for place in $PLACES; do
    if leaves_project "$place"; then
      dest="$project/$place"; skip "$dest" "它是软链接，指到了项目外"
    else
      places="$places $place"
    fi
  done
  PLACES="$places"
else
  available="$ALL"
fi
targets="$named"; remove=1; had_any=0; installed_any=0
if [ "$all" -eq 1 ]; then
  targets="$available"
elif [ -z "$named" ]; then
  add_installed
  if [ -n "$project" ] && [ "$had_any" -eq 0 ]; then targets="$available"; fi
elif [ -n "$project" ]; then
  remove=0
fi
if [ -z "$project" ]; then
  for name in $GLOBAL_ONLY; do
    if has "$name" "$ALL" && ! has "$name" "$targets"; then targets="$targets $name"; fi
  done
fi
add_used_skills

for place in $PLACES; do
  dest="$base/$place"
  keep_old=0
  mkdir -p "$dest"
  for name in $targets; do
    if [ -n "$project" ] || [ "$WINDOWS" -eq 1 ]; then copy_skill "$(source_of "$name")" "$dest/$name"; else link_skill "$(source_of "$name")" "$dest/$name"; fi
  done
  if [ "$remove" -eq 1 ]; then remove_unwanted "$dest"; fi
done
if [ -n "$project" ] && [ "$installed_any" -eq 1 ]; then remember_project; fi
# Python 项目的 .gitignore 里常有 lib/，会漏掉复制进去的公共库，别人克隆后脚本跑不了。
if [ -n "$project" ]; then
  ignored="$(for name in $targets; do
    for entry in ".claude/skills/$name" ".claude/skills/$name/lib" ".agents/skills/$name" ".agents/skills/$name/lib"; do
      if [ -e "$project/$entry" ]; then echo "$entry"; fi
    done
  done | git -C "$project" check-ignore --stdin 2>/dev/null)" || true
  if [ -n "$ignored" ]; then
    echo "  提醒：下面这些被项目的 .gitignore 排除了。要随项目提交，就改 .gitignore 或用 git add -f"
    echo "$ignored" | sed 's/^/    /'
  fi
fi
exit "$skipped"
