#!/bin/sh
# sakura-desk uninstaller: undoes install.sh.   ./uninstall.sh [--yes] [--purge]
#   --purge   also delete your settings, the fisherman's log and the desk's cache
#   --stop    also close open desk windows and their tabs (never done by --yes alone)
set -e
YES="" PURGE="" STOP=""
OUTER="${SAKURA_OUTER:-sakura}" INNER="${SAKURA_INNER:-sakura-shell}"
for a in "$@"; do
  case "$a" in
    --yes|-y) YES=1 ;;
    --purge) PURGE=1 ;;
    --stop) STOP=1 ;;
    *) echo "usage: uninstall.sh [--yes] [--purge] [--stop]" >&2; exit 2 ;;
  esac
done
say() { printf '  %s\n' "$*"; }
ask() {
  [ -n "$YES" ] && return 0
  [ -r /dev/tty ] || return 1
  printf '  %s [y/N] ' "$1"; read -r reply </dev/tty || return 1
  case "$reply" in y|Y|yes|YES) return 0 ;; *) return 1 ;; esac
}
ask_typed() {                                   # like ask, but --yes never answers it
  [ -r /dev/tty ] || return 1
  printf '  %s [y/N] ' "$1"; read -r reply </dev/tty || return 1
  case "$reply" in y|Y|yes|YES) return 0 ;; *) return 1 ;; esac
}

echo "removing sakura-desk"
if tmux -L "$INNER" has-session 2>/dev/null || tmux -L "$OUTER" has-session 2>/dev/null; then
  # stopping running tabs can't be undone, so --yes alone never does it: --stop, or a typed yes
  if [ -n "$STOP" ] || ask_typed "close open desk windows and their tabs now? (anything running in those tabs stops)"; then
    tmux -L "$OUTER" kill-server 2>/dev/null || true
    tmux -L "$INNER" kill-server 2>/dev/null || true
    say "closed the running desk"
  else
    say "left the running desk open; it goes away when you close those windows"
  fi
fi

RC="$HOME/.zshrc"
if grep -q "^# >>> sakura-desk >>>" "$RC" 2>/dev/null; then
  cp "$RC" "$RC.before-sakura-uninstall"
  sed -i '' '/^# >>> sakura-desk >>>/,/^# <<< sakura-desk <<</d' "$RC"
  say "Terminal hook: removed from ~/.zshrc (backup: ~/.zshrc.before-sakura-uninstall)"
elif grep -q "sakura/desk.sh start" "$RC" 2>/dev/null; then
  say "Terminal hook: ~/.zshrc has an unmarked one; delete the lines that run sakura/desk.sh start"
fi

for cmd in sakura-desk sakura sakura-intro; do
  link="$HOME/.local/bin/$cmd"
  case "$(readlink "$link" 2>/dev/null)" in
    "$HOME/.local/share/sakura/"*) rm -f "$link" ;;
  esac
done
rm -rf "$HOME/.local/share/sakura" "$HOME/Applications/Sakura.app"
say "removed the desk, its commands and Sakura.app"

if [ -n "$PURGE" ]; then
  rm -rf "$HOME/.config/sakura" "$HOME/.cache/sakura" "$HOME/.sakura-intro" "$HOME/.sakura-off"
  say "removed your settings, the fisherman's log and the cache"
else
  say "kept your settings in ~/.config/sakura (--purge removes them)"
fi
echo "done."
