#!/bin/sh
# sakura desk: the live cherry-blossom scene fills the window and your shell floats on top.
#
#   sakura-desk off | on        turn the desk off / on for new Terminal windows
#   sakura-desk status          on or off, and does it pass its health check?
#   sakura-desk tabs            open your running Claude/shell tabs from any plain terminal
#   sakura-desk intro on | off  play the name intro (intro.py) on every new window, or stop
#   sakura-desk settings        open your settings file (everything is in there)
#   sakura-desk reload          apply changed settings to open windows
#   sakura-desk dormant [now | on | off | MINUTES]
#   sakura-desk play LINK       the player add-on (play.py)
#                               the night screen a window sleeps into when left alone (dormant.py)
#   sakura-desk constellation [set | clear | status]
#                               the secret star shape that wakes the night screen (constellation.py)
#   sakura-desk unlock          wake every sleeping window, from any terminal (always works)
#   sakura-desk garden          how the bonsai is growing with your activity (garden.py)
#   sakura-desk mode [terminal | desk | toggle]
#                               terminal only (the box fills the window) or the desk scene
#
# Safety net (so a broken desk never leaves you without a shell):
#   - start runs a preflight; if tmux, python, the code or the configs are broken it returns
#     non-zero and ~/.zshrc just carries on into a normal shell
#   - if the desk dies within seconds of starting, you also get a normal shell
#   - if the shell box doesn't appear at startup, the window drops to a plain shell
#   - ctrl-q (with the box hidden) always drops to a plain shell, no tmux
#   - closing a window or ctrl-q never stops your tabs; `sakura-desk tabs` reaches them anywhere
#
# Internal: start | scene | show SESSION [boot] | popup CLIENT | hide SESSION CLIENT | shell |
#           refit CLIENT SESSION | fit SESSION | fx SESSION open|close
# Two tmux servers: "sakura" holds the scene, "sakura-shell" holds the shells, so hiding
# the box (ctrl-]) never kills your session. Each window gets its own pair of sessions.
SELF="$(readlink -f "$0" 2>/dev/null || echo "$0")"
DIR="$(cd "$(dirname "$SELF")" && pwd)"
TMUX_BIN="$(command -v tmux 2>/dev/null || echo /opt/homebrew/bin/tmux)"
STATE="$HOME/.cache/sakura"
OFF="$HOME/.sakura-off"
INTRO="$HOME/.sakura-intro"                        # present = play the name intro before each desk
MODE="$HOME/.config/sakura/terminal-mode"          # present = terminal-only mode (the box fills the window)
PLAIN='env SAKURA_PLAIN=1 "${SHELL:-/bin/zsh}" -l'
outer() { "$TMUX_BIN" -L sakura -f "$DIR/outer.tmux.conf" "$@"; }
inner() { "$TMUX_BIN" -L sakura-shell -f "$DIR/inner.tmux.conf" "$@"; }
fx() { mkdir -p "$STATE" 2>/dev/null && printf '%s' "$2" > "$STATE/$1.fx" 2>/dev/null; }

preflight() {
  [ -x "$TMUX_BIN" ] || return 1
  command -v python3 >/dev/null 2>&1 || return 1
  [ "$(python3 "$DIR/sakura.py" --box 100 30 2>/dev/null | wc -w | tr -d ' ')" = 4 ] || return 1
  for conf in outer inner; do                      # configs must load with zero errors (on a scratch
    out=$("$TMUX_BIN" -L "sakura-preflight-$$" -f /dev/null start-server \; \
          source-file "$DIR/$conf.tmux.conf" \; kill-server 2>&1)   # server with no sessions, so no hooks fire)
    [ -z "$out" ] || return 1
  done
  return 0
}

case "$1" in
  start)
    [ -e "$OFF" ] && exit 1
    python3 "$DIR/config.py" tmux >/dev/null 2>&1      # your settings -> the tmux snippets
    preflight || exit 1
    mkdir -p "$STATE" && find "$STATE" \( -name '*.fx' -o -name '*.refit' -o -name '*.switch' -o -name '*.win' \) -mtime +1 -delete 2>/dev/null
    # tidy up views of the tabs left behind by windows that are gone (tabs themselves are untouched;
    # terminal-only views clean themselves up: destroy-unattached)
    for s in $(inner ls -F '#{session_name}' 2>/dev/null); do
      case "$s" in
        sakura-home|sakura-direct-*) ;;
        sakura-*) outer has-session -t "$s" 2>/dev/null || inner kill-session -t "$s" 2>/dev/null ;;
      esac
    done
    # the name intro (opt-in): the window is unusable until you continue; any failure just skips it
    if [ -e "$INTRO" ] || [ "$(python3 "$DIR/config.py" get intro.enabled 2>/dev/null)" = true ]; then
      python3 "$DIR/intro.py" </dev/tty >/dev/tty 2>/dev/null || true
    fi
    t0=$(date +%s) first=1
    # one loop per window: desk mode or terminal-only mode; switching modes (desk.sh mode) leaves a
    # .switch note and ends the current view, and the loop comes back around in the other mode
    while :; do
      if [ -e "$MODE" ]; then
        # terminal only: Terminal talks to your tabs directly. No scene and no popup layer in between,
        # so typing and scrolling are as fast as plain tmux.
        id="sakura-direct-$$"
        unset TMUX TMUX_PANE
        inner has-session -t sakura-home 2>/dev/null ||
          inner new-session -d -s sakura-home -n shell -c "$PWD" 2>/dev/null || true
        win=$(cat "$STATE/$id.win" 2>/dev/null); rm -f "$STATE/$id.win"
        if [ -n "$win" ]; then
          inner new-session -A -s "$id" -t sakura-home \; set destroy-unattached on \; select-window -t "$win"
        else
          inner new-session -A -s "$id" -t sakura-home \; set destroy-unattached on
        fi
        rc=$?
      else
        id="sakura-$$"
        outer new-session -s "$id" -e "SAKURA_ID=$id" -e "SAKURA_CWD=$PWD" -e COLORTERM=truecolor \
          "sh '$DIR/desk.sh' scene"
        rc=$?
        rm -f "$STATE/$id.fx"
      fi
      if [ -e "$STATE/$id.switch" ]; then rm -f "$STATE/$id.switch"; first=; continue; fi
      [ -n "$first" ] && [ $(( $(date +%s) - t0 )) -lt 4 ] && exit 1   # died right away: normal shell instead
      inner has-session -t sakura-home 2>/dev/null || exit 0           # every tab exited: close the window
      exit $rc
    done
    ;;
  scene)
    # restart the scene if it ever crashes, but only while this window's session still exists
    while outer has-session -t "$SAKURA_ID" 2>/dev/null; do python3 "$DIR/sakura.py" --desk; sleep 1; done
    ;;
  show)
    c=""
    for _ in $(seq 30); do
      c=$(outer list-clients -t "$2" -F '#{client_name}' 2>/dev/null | head -1)
      [ -n "$c" ] && break
      sleep 0.1
    done
    [ -n "$c" ] || exit 0
    sh "$DIR/desk.sh" popup "$c" &
    if [ "$3" = boot ]; then                       # the box must appear, or you get a plain shell
      for _ in $(seq 50); do
        [ -n "$(inner list-clients -t "$2" 2>/dev/null)" ] && exit 0
        sleep 0.1
      done
      outer detach-client -t "$c" -E "$PLAIN"
    fi
    exit 0
    ;;
  popup)
    c="$2" quiet="$3"                              # quiet: no fade (re-fitting a box that's already up)
    sid=$(outer display -p -c "$c" '#{session_name}' 2>/dev/null)
    # shellcheck disable=SC2046
    box() { python3 "$DIR/sakura.py" --box $(outer display -p -c "$c" '#{client_width} #{client_height}' 2>/dev/null) 2>/dev/null; }
    # shellcheck disable=SC2046
    set -- $(box)
    [ $# -eq 4 ] || exit 0
    if [ -e "$MODE" ]; then                         # terminal-only mode: the box is the whole window, no fade
      # shellcheck disable=SC2046
      set -- $(outer display -p -c "$c" '#{client_width} #{client_height}' 2>/dev/null)
      [ $# -eq 2 ] || exit 0
      outer display-popup -c "$c" -E -B -x 0 -y "$2" -w "$1" -h "$2" "sh '$DIR/desk.sh' shell"
      exit 0
    fi
    # let the scene play the fade-in first, then measure the window again: a resize during the fade
    # finds no box yet to refit, so the box used to open at the old size (dead rows under the bar)
    # shellcheck disable=SC2046
    [ -n "$sid" ] && [ -z "$quiet" ] && fx "$sid" open && sleep 0.18 && set -- $(box)
    [ $# -eq 4 ] || exit 0
    # borderless, between the posts, from under the beam down over the sill: the scene paints the
    # torii around it, and the shell's last bar row repaints the sill with its 桜 seal, the hide
    # button (tmux drops clicks outside an open popup, so a seal the scene paints can't be clicked)
    outer display-popup -c "$c" -E -B -x "$(($1 + 1))" -y "$(($2 + $4))" -w "$(($3 - 2))" -h "$(($4 - 1))" \
      "sh '$DIR/desk.sh' shell"
    exit 0
    ;;
  hide)
    case "$2" in sakura-direct-*) exit 0 ;; esac  # terminal only: there's no scene to hide into
    fx "$2" close
    sleep 0.06                                     # the scene starts its fade under the box first
    inner detach-client -t "$3"
    exit 0
    ;;
  shell)
    # All tabs live in one long-lived "sakura-home" session that no window owns; each desk window
    # gets its own session *grouped* with it (same tabs, its own current tab). Closing a window
    # or ctrl-q only removes that window's view: the tabs, and the Claudes in them, keep running.
    unset TMUX TMUX_PANE
    inner has-session -t sakura-home 2>/dev/null ||
      inner new-session -d -s sakura-home -n shell -c "${SAKURA_CWD:-$HOME}" 2>/dev/null || true
    win=$(cat "$STATE/$SAKURA_ID.win" 2>/dev/null); rm -f "$STATE/$SAKURA_ID.win"
    if [ -n "$win" ]; then
      "$TMUX_BIN" -L sakura-shell -f "$DIR/inner.tmux.conf" new-session -A -s "$SAKURA_ID" -t sakura-home \; select-window -t "$win"
    else
      "$TMUX_BIN" -L sakura-shell -f "$DIR/inner.tmux.conf" new-session -A -s "$SAKURA_ID" -t sakura-home
    fi
    # The box just closed. Hidden (ctrl-]) -> tabs still exist, do nothing. Every tab exited ->
    # close this window, like `exit` in a normal terminal.
    inner has-session -t sakura-home 2>/dev/null || outer kill-session -t "$SAKURA_ID" 2>/dev/null
    exit 0
    ;;
  tabs)
    # fallback: reach your running tabs from any plain terminal, even if the desk itself is broken
    if inner has-session -t sakura-home 2>/dev/null; then
      unset TMUX TMUX_PANE
      exec "$TMUX_BIN" -L sakura-shell -f "$DIR/inner.tmux.conf" new-session -t sakura-home \; set destroy-unattached on
    fi
    echo "no sakura tabs are running"
    ;;
  refit)
    # Zooming (cmd +/-) resizes the window once per key repeat. Only the last refit of a burst
    # goes ahead, once things settle, so the box isn't torn down and rebuilt over and over.
    mkdir -p "$STATE" 2>/dev/null
    tok="$$.$(date +%s)"
    printf '%s' "$tok" > "$STATE/$3.refit" 2>/dev/null
    sleep 0.15                                     # a fullscreen jump is one event, a Fill sweep ~0.3 s of them
    [ "$(cat "$STATE/$3.refit" 2>/dev/null)" = "$tok" ] || exit 0
    if [ -n "$(inner list-clients -t "$3" 2>/dev/null)" ]; then
      outer display-popup -C -c "$2"
      exec sh "$DIR/desk.sh" popup "$2" quiet
    fi
    ;;
  fit)
    # the scene found this window's box the wrong size for the window (a resize that no refit
    # caught): re-fit it the way a resize would
    c=$(outer list-clients -t "$2" -F '#{client_name}' 2>/dev/null | head -1)
    [ -n "$c" ] && exec sh "$DIR/desk.sh" refit "$c" "$2"
    exit 0
    ;;
  fx)
    fx "$2" "$3"
    ;;
  mode)
    # terminal-only mode: the shell box fills the whole window (the scene idles behind it); desk mode
    # is the torii box over the scene. Applies to every open window right away.
    case "$2" in
      terminal) want=terminal ;;
      desk)     want=desk ;;
      toggle|"") if [ -e "$MODE" ]; then want=desk; else want=terminal; fi ;;
      status)   if [ -e "$MODE" ]; then echo "mode: terminal only"; else echo "mode: desk"; fi; exit 0 ;;
      *) echo "usage: sakura-desk mode [terminal | desk | toggle | status]" >&2; exit 2 ;;
    esac
    mkdir -p "$(dirname "$MODE")"
    if [ "$want" = terminal ]; then touch "$MODE"; else rm -f "$MODE"; fi
    inner set -g @sakura_mode "$want" 2>/dev/null
    mkdir -p "$STATE"
    if [ "$want" = terminal ]; then
      for row in $(outer list-clients -F '#{client_name}:#{session_name}' 2>/dev/null); do
        c=${row%%:*} sid=${row#*:} pid=${sid#sakura-}
        inner display -p -t "$sid:" '#{window_id}' > "$STATE/sakura-direct-$pid.win" 2>/dev/null
        touch "$STATE/$sid.switch"
        outer detach-client -t "$c" 2>/dev/null
      done
    else
      for row in $(inner list-clients -F '#{client_name}:#{session_name}' 2>/dev/null); do
        c=${row%%:*} sid=${row#*:}
        case "$sid" in sakura-direct-*) ;; *) continue ;; esac
        pid=${sid#sakura-direct-}
        inner display -p -t "$sid:" '#{window_id}' > "$STATE/sakura-$pid.win" 2>/dev/null
        touch "$STATE/$sid.switch"
        inner detach-client -t "$c" 2>/dev/null
      done
    fi
    [ -t 1 ] && echo "sakura desk: $want mode"
    exit 0
    ;;
  off)
    touch "$OFF" && echo "sakura desk is OFF: new Terminal windows open as a normal shell. ('sakura-desk on' to undo)"
    ;;
  on)
    rm -f "$OFF" && echo "sakura desk is ON for new Terminal windows."
    ;;
  status)
    if [ -e "$OFF" ]; then echo "sakura desk: off"; else echo "sakura desk: on"; fi
    if preflight; then echo "health check: ok"; else echo "health check: FAILED (new windows fall back to a normal shell)"; fi
    ;;
  intro)
    case "$2" in
      on)  python3 "$DIR/config.py" set intro.enabled true >/dev/null; touch "$INTRO" && echo "the name intro will play on every new Terminal window ('sakura-desk intro off' to stop)" ;;
      off) python3 "$DIR/config.py" set intro.enabled false >/dev/null; rm -f "$INTRO" && echo "the name intro is off (play it anytime with 'sakura-intro')" ;;
      *)   if [ -e "$INTRO" ]; then echo "intro: on"; else echo "intro: off"; fi ;;
    esac
    ;;
  settings)
    # your settings file (one commented file); `sakura-desk reload` applies changes to open windows
    path=$(python3 "$DIR/config.py" init) && { open -t "$path" 2>/dev/null || "${EDITOR:-vi}" "$path"; }
    ;;
  reload)
    python3 "$DIR/config.py" tmux >/dev/null 2>&1
    outer source-file "$DIR/outer.tmux.conf" 2>/dev/null
    inner source-file "$DIR/inner.tmux.conf" 2>/dev/null
    pkill -TERM -f "$DIR/sakura.py --desk" 2>/dev/null       # the scenes restart with the new settings
    echo "settings applied to open desk windows"
    ;;
  play)
    # the player add-on: a tiny floating video player docked over the scene (needs mpv)
    shift
    if [ "$(python3 "$DIR/config.py" get addons.player 2>/dev/null)" != true ]; then
      echo "the player is an add-on: turn it on with 'sakura-desk settings' (addons.player = true)" >&2
      exit 1
    fi
    exec python3 "$DIR/play.py" "$@"
    ;;
  dormant)
    shift
    exec python3 "$DIR/dormant.py" "$@"
    ;;
  constellation)
    shift
    exec python3 "$DIR/constellation.py" "$@"
    ;;
  unlock)
    exec python3 "$DIR/constellation.py" unlock
    ;;
  garden)
    shift
    exec python3 "$DIR/garden.py" "$@"
    ;;
  *)
    echo "usage: sakura-desk off | on | status | tabs | mode [terminal|desk] | intro on|off | settings | reload | dormant [now|on|off|MINUTES] | constellation [set|clear|status] | unlock | garden | play LINK" >&2
    exit 2
    ;;
esac
