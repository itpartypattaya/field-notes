#!/bin/sh
# Подключает скилл field-notes к Claude Code и Codex CLI ссылкой на этот репозиторий.
# Одна копия, два агента.  Использование: sh install.sh [--force]
# --force заменяет существующую ссылку; настоящую папку установщик не удаляет никогда.
set -eu

src=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
force=${1:-}
case "$(uname -s)" in
  MINGW*|MSYS*|CYGWIN*) windows=1 ;;
  *) windows= ;;
esac
# в Windows агенты и Python живут в USERPROFILE; HOME в Git Bash может вести в другое место
if [ -n "$windows" ] && [ -n "${USERPROFILE:-}" ]; then
  home=$(cygpath -u "$USERPROFILE")
else
  home=${HOME:-}
fi
[ -n "$home" ] || { echo "не найден домашний каталог" >&2; exit 1; }

make_link() {
  if [ -n "$windows" ]; then
    # ln -s в Git Bash по умолчанию молча копирует папку, поэтому junction, как в install.ps1
    MSYS2_ARG_CONV_EXCL='*' cmd /c mklink /J "$(cygpath -w "$dst")" "$(cygpath -w "$src")" </dev/null >/dev/null
  else
    ln -s "$src" "$dst"
  fi
}

rc=0
for agent in .claude .codex; do
  [ -d "$home/$agent" ] || { echo "- $agent не установлен, пропускаю"; continue; }
  dst="$home/$agent/skills/field-notes"
  mkdir -p "$home/$agent/skills"
  if [ "$dst" -ef "$src" ]; then
    echo "= $agent: уже на месте ($dst)"
    continue
  fi
  if [ -L "$dst" ]; then
    if [ "$force" != "--force" ]; then
      echo "! $dst — ссылка в другое место; заменить её: sh install.sh --force" >&2
      rc=1
      continue
    fi
    rm "$dst"
  elif [ -e "$dst" ]; then
    echo "! $dst — настоящая папка, а не ссылка: не трогаю, в ней могут быть твои правки." >&2
    echo "  Переименуй или удали её сам и запусти установщик ещё раз." >&2
    rc=1
    continue
  fi
  if make_link && [ "$dst" -ef "$src" ]; then   # не только код возврата: ссылка должна появиться
    echo "+ $agent -> $dst"
  else
    echo "! $agent: ссылка не создана" >&2
    [ -z "$windows" ] || echo "  Попробуй: powershell -ExecutionPolicy Bypass -File install.ps1" >&2
    rc=1
  fi
done

sh "$src/scripts/fn.sh" init || { echo "! хранилище заметок не создано" >&2; rc=1; }
exit $rc
