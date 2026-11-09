#!/bin/sh
# sakura-desk installer. From a clone:   ./install.sh [--yes] [--dev]
# Or in one line (downloads the latest version first):
#   curl -fsSL https://raw.githubusercontent.com/{{OWNER}}/sakura-desk/main/install.sh | sh
#
#   --yes   don't ask (install missing tools with Homebrew, add the Terminal hook)
#   --dev   link the desk to this folder instead of copying it, so your edits are live
#
# What it does: checks for tmux and Python (installs them with Homebrew if you say so), puts the
# desk in ~/.local/share/sakura, links the sakura-desk command into ~/.local/bin, writes your
# settings file, adds a short marked block to ~/.zshrc so new Terminal windows open the desk, and
# builds Sakura.app in ~/Applications. ./uninstall.sh undoes all of it.
set -e
REPO="{{OWNER}}/sakura-desk"
YES="" DEV=""
for a in "$@"; do
  case "$a" in
    --yes|-y) YES=1 ;;
    --dev) DEV=1 ;;
    *) echo "usage: install.sh [--yes] [--dev]" >&2; exit 2 ;;
  esac
done

say() { printf '  %s\n' "$*"; }
ask() {                                         # ask "question" -> 0 for yes
  [ -n "$YES" ] && return 0
  [ -r /dev/tty ] || return 1
  printf '  %s [y/N] ' "$1"; read -r reply </dev/tty || return 1
  case "$reply" in y|Y|yes|YES) return 0 ;; *) return 1 ;; esac
}

# run from a downloaded copy when piped from curl
SRC="$(cd "$(dirname "$0")" 2>/dev/null && pwd)"
if [ ! -f "$SRC/sakura/desk.sh" ]; then
  tmp="$(mktemp -d)"
  echo "downloading sakura-desk..."
  curl -fsSL "https://github.com/$REPO/archive/refs/heads/main.tar.gz" | tar -xz -C "$tmp"
  exec sh "$tmp/sakura-desk-main/install.sh" "$@"
fi

echo "sakura-desk"
[ "$(uname)" = Darwin ] || say "note: made for macOS and its Terminal app; other systems may not work."

# ---- tools ------------------------------------------------------------------------------------
need=""
if command -v tmux >/dev/null 2>&1; then
  v="$(tmux -V | sed 's/[^0-9.]//g')"
  [ "$(printf '%s\n3.3\n' "$v" | sort -t. -k1,1n -k2,2n | head -1)" = "3.3" ] || need="$need tmux"
else
  need="$need tmux"
fi
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null || need="$need python"
if [ -n "$need" ]; then
  say "needs:$need"
  if command -v brew >/dev/null 2>&1 && ask "install them with Homebrew?"; then
    for t in $need; do brew install "$( [ "$t" = python ] && echo python@3 || echo "$t" )"; done
  else
    say "install them first (https://brew.sh, then: brew install tmux python@3), and run this again."
    exit 1
  fi
fi
say "tmux $(tmux -V | sed 's/^tmux //'), $(python3 --version)"

# ---- the desk ---------------------------------------------------------------------------------
DEST="$HOME/.local/share/sakura"
mkdir -p "$HOME/.local/share" "$HOME/.local/bin"
if [ -e "$DEST" ] && [ ! -L "$DEST" ] && [ ! -e "$DEST/.installed-by-sakura-desk" ]; then
  backup="$DEST.backup-$(date +%Y%m%d-%H%M%S)"           # a desk this installer didn't put there
  mv "$DEST" "$backup" && say "kept your old desk at $backup"
fi
rm -rf "$DEST" 2>/dev/null || true
if [ -n "$DEV" ]; then
  ln -s "$SRC/sakura" "$DEST" && say "desk linked to $SRC/sakura (edits are live)"
else
  cp -R "$SRC/sakura" "$DEST" && rm -rf "$DEST/__pycache__" && touch "$DEST/.installed-by-sakura-desk" &&
    say "desk installed in $DEST"
fi
chmod +x "$DEST"/*.sh "$DEST"/*.py 2>/dev/null || true
for pair in "sakura-desk:desk.sh" "sakura:sakura.py" "sakura-intro:intro.py"; do
  ln -sf "$DEST/${pair#*:}" "$HOME/.local/bin/${pair%%:*}"
done
say "commands: sakura-desk, sakura, sakura-intro (in ~/.local/bin)"
python3 "$DEST/config.py" init >/dev/null && say "settings: $(python3 "$DEST/config.py" path)"

# ---- new Terminal windows open the desk -------------------------------------------------------
RC="$HOME/.zshrc"
if grep -q "sakura/desk.sh start" "$RC" 2>/dev/null; then
  say "Terminal hook: already in ~/.zshrc"
elif ask "open the desk in every new Terminal window? (adds a marked block to ~/.zshrc)"; then
  cat >> "$RC" <<'EOF'

# >>> sakura-desk >>>  (remove this block, or run uninstall.sh, to turn it off)
export PATH="$HOME/.local/bin:$PATH"
# the desk opens in Apple Terminal windows only, never inside tmux or Claude Code, and falls through
# to this normal shell if anything is wrong. ctrl-] hides the shell; `sakura-desk off` turns it off.
if [[ -o interactive && -t 0 && -t 1 && "$TERM_PROGRAM" == "Apple_Terminal" && -z "$TMUX" && -z "$CLAUDECODE" && -z "$SAKURA_ID" && -z "$SAKURA_PLAIN" && ! -e ~/.sakura-off ]] && command -v tmux >/dev/null; then
  ~/.local/share/sakura/desk.sh start && exit
fi
# <<< sakura-desk <<<
EOF
  say "Terminal hook: added to ~/.zshrc"
else
  say "Terminal hook: skipped (run 'sakura-desk tabs' or rerun this to add it later)"
fi

# ---- Sakura.app -------------------------------------------------------------------------------
if sh "$SRC/app/build-app.sh" "$HOME/Applications" >/dev/null 2>&1; then
  say "app: ~/Applications/Sakura.app (drag it to your Dock)"
else
  say "app: couldn't build Sakura.app (the desk still works from Terminal)"
fi
sh "$DEST/desk.sh" status | sed 's/^/  /'
echo "done. Open a new Terminal window, or Sakura.app. Settings: sakura-desk settings"
