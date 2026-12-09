#!/bin/sh
# uninstall.sh — remove an R3 app that was installed with install.sh.
#
# Run it from the unpacked release folder:
#   ./uninstall.sh                 remove it from your account (~/.local)
#   sudo ./uninstall.sh --system   remove a system-wide install (/usr/local)
# or from where the app is installed, if the download folder is gone:
#   ~/.local/lib/<app>/uninstall.sh
#   sudo /usr/local/lib/<app>/uninstall.sh
#
#   --purge   also delete your settings, cache and data for this app
#             (R3 Browser: bookmarks, history and add-ons; R3 Mail: accounts
#             and saved passwords)
#
# Apps installed with pacman or apt are removed with that package manager.
set -eu
HERE="$(cd "$(dirname "$0")" && pwd -P)"

SYSTEM=0
PURGE=0
for arg in "$@"; do
  case "$arg" in
    --system) SYSTEM=1 ;;
    --purge) PURGE=1 ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

json_get() { sed -n "s/.*\"$1\": *\"\\([^\"]*\\)\".*/\\1/p" "$2" | head -n1; }

if [ -f "$HERE/src/app.json" ]; then
  # unpacked release folder
  META="$HERE/src/app.json"
  if [ -z "${PREFIX:-}" ]; then
    if [ "$SYSTEM" = 1 ]; then PREFIX=/usr/local; else PREFIX="$HOME/.local"; fi
  fi
elif [ -f "$HERE/app.json" ]; then
  # installed copy: $PREFIX/lib/<id>/uninstall.sh
  META="$HERE/app.json"
  PREFIX="$(dirname "$(dirname "$HERE")")"
else
  echo "uninstall.sh: cannot find app.json next to this script" >&2
  exit 1
fi
ID="$(json_get id "$META")"
NAME="$(json_get name "$META")"
[ -n "$ID" ] || { echo "uninstall.sh: no app id in $META" >&2; exit 1; }

LIB="$PREFIX/lib/$ID"
BIN="$PREFIX/bin/$ID"
APPS="$PREFIX/share/applications"
ICONS="$PREFIX/share/icons/hicolor/scalable/apps"

# Leave package-manager installs to the package manager
if command -v pacman >/dev/null 2>&1 && pacman -Qqo "$LIB" >/dev/null 2>&1; then
  echo "$NAME was installed with pacman. Remove it with:  sudo pacman -R $(pacman -Qqo "$LIB" | head -n1)"
  exit 1
fi
if command -v dpkg-query >/dev/null 2>&1 && dpkg-query -S "$LIB" >/dev/null 2>&1; then
  echo "$NAME was installed with apt. Remove it with:  sudo apt remove $(dpkg-query -S "$LIB" | head -n1 | cut -d: -f1)"
  exit 1
fi

if [ ! -e "$LIB" ] && [ ! -e "$BIN" ] && [ ! -e "$APPS/$ID.desktop" ]; then
  echo "$NAME is not installed in $PREFIX"
  [ "$SYSTEM" = 1 ] || [ "$PREFIX" != "$HOME/.local" ] || echo "(for a system-wide install use: sudo $0 --system)"
else
  rm -rf "$LIB"
  rm -f "$BIN" "$APPS/$ID.desktop" "$ICONS/$ID.svg"
  command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q "$APPS" 2>/dev/null || true
  command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q -t "$PREFIX/share/icons/hicolor" 2>/dev/null || true
  echo "$NAME removed from $PREFIX"
fi

if [ "$PURGE" = 1 ]; then
  for d in "${XDG_CONFIG_HOME:-$HOME/.config}/$ID" "${XDG_CACHE_HOME:-$HOME/.cache}/$ID" \
           "${XDG_DATA_HOME:-$HOME/.local/share}/$ID"; do
    if [ -e "$d" ]; then rm -rf "$d"; echo "deleted $d"; fi
  done
  if [ "$ID" = r3-mail ] && command -v secret-tool >/dev/null 2>&1; then
    secret-tool clear xdg:schema org.r3os.Mail.Account 2>/dev/null && echo "deleted saved mail passwords" || true
  fi
else
  echo "Your settings and data were kept; add --purge to delete them too."
fi
