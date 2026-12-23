#!/bin/sh
# field-notes helper. POSIX sh: Git Bash, WSL, Linux, macOS.
#
#   sh fn.sh root                       корень хранилища
#   sh fn.sh init                       создать пустое хранилище (INDEX.md + notes/)
#   sh fn.sh new <slug> [--title "…"]   заметка по шаблону с сегодняшней датой
#   sh fn.sh grep [--] <текст>          сырой поиск строки по индексу и заметкам
#   sh fn.sh search <слова…>            поиск с ранжированием (title > tags > area/summary > тело)
#   sh fn.sh list                       последние заметки по дате правки
#   sh fn.sh index | lint               пересобрать INDEX.md | проверить хранилище
#   sh fn.sh touch <id> [--status …]    отметить обновление заметки
#   sh fn.sh issue-draft <id>           черновик issue для автора инструмента (с маской)
#   sh fn.sh migrate --from <dir> [--apply]
#
# Всё, кроме grep, делает scripts/fieldnotes.py (Python >= 3.9). Без Python работают root, init,
# new, grep и list в упрощённом виде.
# Корень: $FIELD_NOTES_DIR -> ~/.claude/field-notes -> ~/.codex/field-notes -> ~/.claude/field-notes
set -eu

SELF_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PY_SCRIPT="$SELF_DIR/fieldnotes.py"
TEMPLATE="$SELF_DIR/../assets/note-template.md"

# Python: $FIELD_NOTES_PYTHON -> py -3 (Windows) -> python3 -> python. Каждый кандидат запускается
# пробно: python3 из WindowsApps — заглушка магазина, которая есть в PATH, но не работает.
# $FIELD_NOTES_PYTHON — путь (в нём бывают пробелы) или команда с аргументами вида «py -3.12».
PY_CHECK='import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)'
PY=""
PY_IS_PATH=""
find_python() {
  if [ -n "${FIELD_NOTES_PYTHON:-}" ] && "$FIELD_NOTES_PYTHON" -c "$PY_CHECK" >/dev/null 2>&1; then
    PY=$FIELD_NOTES_PYTHON
    PY_IS_PATH=1
    return 0
  fi
  for cand in "${FIELD_NOTES_PYTHON:-}" "py -3" python3 python; do
    [ -n "$cand" ] || continue
    # shellcheck disable=SC2086  # "py -3" — две части намеренно
    if $cand -c "$PY_CHECK" >/dev/null 2>&1; then
      PY=$cand
      return 0
    fi
  done
  return 1
}

# Тот же домашний каталог, что у fieldnotes.py: Python в Windows берёт USERPROFILE, а HOME в Git Bash
# может вести в другое место — тогда grep и root смотрели бы не в то хранилище, куда пишет new.
fn_home() {
  if [ -n "${USERPROFILE:-}" ]; then
    case "$(uname -s)" in
      MINGW*|MSYS*|CYGWIN*) cygpath -u "$USERPROFILE"; return ;;
    esac
  fi
  if [ -z "${HOME:-}" ]; then
    echo "fn.sh: не найден домашний каталог (HOME/USERPROFILE)" >&2
    exit 1
  fi
  printf '%s\n' "$HOME"
}

# Общие флаги разбираем и в sh: --root, --read-only, --json (Python разбирает их сам).
# У grep всё остальное — искомая строка, даже с дефиса (`--dry-run`); после `--` строкой будет и
# имя собственного флага: `grep -- --json`.
ROOT_OPT=""
READ_ONLY=""
AS_JSON=""
POS1=""
parse_flags() {
  while [ $# -gt 0 ]; do
    case "$1" in
      --root) ROOT_OPT=${2:-}; [ $# -gt 1 ] && shift ;;
      --root=*) ROOT_OPT=${1#--root=} ;;
      --read-only) READ_ONLY=1 ;;
      --json) AS_JSON=1 ;;
      --) shift; [ -n "$POS1" ] || POS1=${1:-}; return ;;
      -*) [ "$cmd" != grep ] || [ -n "$POS1" ] || POS1=$1 ;;
      *) [ -n "$POS1" ] || POS1=$1 ;;
    esac
    shift
  done
}

fn_root() {
  explicit=${ROOT_OPT:-${FIELD_NOTES_DIR:-}}
  case "$explicit" in
    "") ;;
    "~/"*) printf '%s/%s\n' "$(fn_home)" "${explicit#??}"; return ;;   # как expanduser в fieldnotes.py
    *) printf '%s\n' "$explicit"; return ;;
  esac
  home=$(fn_home)
  if [ -d "$home/.claude/field-notes" ]; then
    printf '%s\n' "$home/.claude/field-notes"
  elif [ -d "$home/.codex/field-notes" ]; then
    printf '%s\n' "$home/.codex/field-notes"
  else
    printf '%s\n' "$home/.claude/field-notes"
  fi
}

json_escape() {  # минимальное экранирование строки для JSON: \ и "
  printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g'
}

fn_grep() {
  if [ -z "$POS1" ]; then
    echo "usage: fn.sh grep <точная строка>" >&2
    exit 2
  fi
  root=$(fn_root)
  set --
  for path in "$root/INDEX.md" "$root/notes"; do
    [ ! -e "$path" ] || set -- "$@" "$path"
  done
  [ $# -gt 0 ] || { echo "хранилища нет: $root (fn.sh init)" >&2; exit 4; }
  # строка ищется буквально: спецсимволы BRE экранируются («[x]» — это «[x]», а не класс символов).
  # Не `grep -iF`: GNU grep 3.0 из Git for Windows на нём падает (Aborted, код 134) на кириллице.
  pat=$(printf '%s' "$POS1" | sed 's/[][\\.*^$]/\\&/g')
  set +e
  grep -rinH -- "$pat" "$@"
  rc=$?
  set -e
  case $rc in
    0) ;;
    1) echo "совпадений нет: $POS1" >&2; exit 1 ;;
    *) echo "fn.sh grep: ошибка поиска (код $rc)" >&2; exit 2 ;;
  esac
}

# --- упрощённые команды на случай, когда Python нет ---

fallback_init() {
  if [ -n "$READ_ONLY" ]; then echo "--read-only: отказываюсь создавать хранилище" >&2; exit 1; fi
  root=$(fn_root)
  mkdir -p "$root/notes"
  if [ ! -f "$root/INDEX.md" ]; then
    ( set -C; printf '# Field Notes\n\nИндекс собирает `fieldnotes.py index` (нужен Python).\n' > "$root/INDEX.md" ) 2>/dev/null || true
    # не создали: либо успел параллельный вызов (файл есть), либо запись не удалась
    [ -f "$root/INDEX.md" ] || { echo "fn.sh: не удалось создать $root/INDEX.md" >&2; exit 1; }
  fi
  printf '%s\n' "$root"
}

fallback_new() {
  if [ -n "$READ_ONLY" ]; then echo "--read-only: отказываюсь создавать заметку" >&2; exit 1; fi
  slug=$POS1
  case "$slug" in
    ""|-*|*[!a-z0-9-]*) echo "usage: fn.sh new <slug>: латиница в нижнем регистре, цифры и '-'" >&2; exit 2 ;;
  esac
  root=$(fallback_init) || exit 1
  date=$(date +%F)
  path="$root/notes/$date-$slug.md"
  if ls "$root/notes/"*"-$slug.md" >/dev/null 2>&1; then
    echo "заметка с таким slug уже есть — это обновление, а не новая заметка" >&2
    exit 3
  fi
  # set -C (noclobber): '>' не перезапишет файл, если параллельный вызов успел создать его первым
  if ! ( set -C
         sed -e "s/{{id}}/$date-$slug/" -e "s/{{date}}/$date/" \
             -e 's/{{title_yaml}}/"<Заголовок-утверждение>"/' -e 's/{{title}}/<Заголовок-утверждение>/' \
             -e 's/{{area_yaml}}/"<инструмент \/ область>"/' "$TEMPLATE" > "$path" ) 2>/dev/null; then
    echo "заметка только что появилась: $path — не перезаписываю" >&2
    exit 3
  fi
  printf '%s\n' "$path"
  echo "Python не найден: индекс не пересобран — добавь строку в INDEX.md руками" >&2
}

cmd=${1:-}
[ $# -gt 0 ] && shift || true
parse_flags "$@"

case "$cmd" in
  grep) fn_grep; exit ;;
  root)   # в sh: путь в том же виде, что у вызывающего шелла
    if [ -n "$AS_JSON" ]; then
      r=$(fn_root)
      if [ -d "$r/notes" ]; then e=true; else e=false; fi
      printf '{"root": "%s", "exists": %s}\n' "$(json_escape "$r")" "$e"
    else
      fn_root
    fi
    exit ;;
  ""|-h|--help|help) awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"; exit 0 ;;
esac

if [ -z "${FIELD_NOTES_NO_PYTHON:-}" ] && find_python; then   # FIELD_NOTES_NO_PYTHON — для тестов
  [ -z "$PY_IS_PATH" ] || exec "$PY" "$PY_SCRIPT" "$cmd" "$@"
  # shellcheck disable=SC2086
  exec $PY "$PY_SCRIPT" "$cmd" "$@"
fi

case "$cmd" in
  init) fallback_init ;;
  new)  fallback_new ;;
  list) ls -t "$(fn_root)/notes" ;;
  *)    echo "fn.sh $cmd: нужен Python >= 3.9 (или задай FIELD_NOTES_PYTHON)" >&2; exit 1 ;;
esac
