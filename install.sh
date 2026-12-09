#!/bin/sh
# install.sh — install this R3 app without a package manager.
#
#   ./install.sh                 install for your account (~/.local)
#   sudo ./install.sh --system   install for everyone (/usr/local)
#   ./uninstall.sh               remove it again (add --system if needed)
#
# PREFIX and DESTDIR are honoured (packagers: DESTDIR=pkg PREFIX=/usr).
# The app updates itself from GitHub; see README.md.
set -eu
cd "$(dirname "$0")"

SYSTEM=0
for arg in "$@"; do
  case "$arg" in
    --system) SYSTEM=1 ;;
    --uninstall|--purge) ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

# Kept for compatibility: ./install.sh --uninstall [--system] [--purge]
case " $* " in *" --uninstall "*)
  set -- $(printf '%s\n' "$@" | grep -vx -- --uninstall)
  exec sh ./uninstall.sh "$@" ;;
esac

meta() { python3 -c "import json,sys; print(json.load(open('src/app.json'))[sys.argv[1]])" "$1"; }
ID="$(meta id)"
ENTRY="$(meta entry)"
NAME="$(meta name)"

if [ -z "${PREFIX:-}" ]; then
  if [ "$SYSTEM" = 1 ]; then PREFIX=/usr/local; else PREFIX="$HOME/.local"; fi
fi
DESTDIR="${DESTDIR:-}"
LIB="$DESTDIR$PREFIX/lib/$ID"
BIN="$DESTDIR$PREFIX/bin/$ID"
APPS="$DESTDIR$PREFIX/share/applications"
ICONS="$DESTDIR$PREFIX/share/icons/hicolor/scalable/apps"

refresh_caches() {
  [ -z "$DESTDIR" ] || return 0
  command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q "$PREFIX/share/applications" 2>/dev/null || true
  command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q -t "$PREFIX/share/icons/hicolor" 2>/dev/null || true
}

rm -rf "$LIB"
mkdir -p "$LIB" "$(dirname "$BIN")" "$APPS" "$ICONS"
cp -R src/. "$LIB/"
find "$LIB" -name __pycache__ -type d -prune -exec rm -rf {} +
cp uninstall.sh "$LIB/uninstall.sh"
chmod 755 "$LIB/$ENTRY" "$LIB/r3update.py" "$LIB/uninstall.sh"
ln -sf "$PREFIX/lib/$ID/$ENTRY" "$BIN"

# Desktop entry: use an absolute path unless installed into /usr
if [ "$PREFIX" = /usr ]; then
  cp "data/$ID.desktop" "$APPS/$ID.desktop"
else
  sed "s|^Exec=$ID|Exec=$PREFIX/bin/$ID|" "data/$ID.desktop" >"$APPS/$ID.desktop"
fi
cp "data/$ID.svg" "$ICONS/$ID.svg"
refresh_caches

echo "$NAME $(cat src/VERSION) installed to $PREFIX"
[ -n "$DESTDIR" ] || echo "To remove it later, run: $PREFIX/lib/$ID/uninstall.sh"
if [ -z "$DESTDIR" ]; then
  if deps="$(python3 src/r3update.py deps 2>&1)"; then ok=1; else ok=0; fi
  case "$deps" in Missing*) echo; echo "$deps" ;; esac
  [ "$ok" = 1 ] || echo "WARNING: $NAME will not start until the missing dependencies are installed."
fi
if [ -z "$DESTDIR" ] && [ "$PREFIX" = "$HOME/.local" ]; then
  case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "Note: add ~/.local/bin to PATH to run '$ID' from a terminal." ;; esac
fi
