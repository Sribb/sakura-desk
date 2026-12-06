#!/usr/bin/env python3
"""Claude Code PermissionRequest hook: show the prompt as a sakura card in the top-right corner.

Buttons answer Claude right from the card: Allow, Always allow (Claude's own suggested rule), Deny with
an optional note, plan approval, and every AskUserQuestion (all options, multi-select, several questions,
a typed "other" answer). "Open chat" jumps to the Claude's tab in the sakura desk
and leaves the normal prompt there. No click within the card's time (10 s, paused while hovered)
also leaves the normal prompt, so nothing is ever approved without a click.

Off switch: `touch ~/.config/sakura/ask-off` (or SAKURA_ASK=off). Card time: SAKURA_ASK_SECONDS.
Stdlib only. Registered in ~/.claude/settings.json under hooks.PermissionRequest.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CARD = HERE.parent / "bin" / "sakura-ask"
DESK = HERE.parent / "desk.sh"
OFF = Path.home() / ".config" / "sakura" / "ask-off"
# Short when he is already looking at this Claude's tab; when he is away (YouTube etc.) the card waits
# for a click, just under Claude Code's 600 s hook limit so the hook always answers in time.
NEAR_SECONDS = os.environ.get("SAKURA_ASK_SECONDS", "10")
AWAY_SECONDS = os.environ.get("SAKURA_ASK_AWAY_SECONDS", "570")
OPEN = "Open chat"


def emit(decision: dict) -> None:
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": decision}}))


def short(s: str, n: int = 900) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1] + "…"


def tmux_bin() -> str:
    return shutil.which("tmux") or "/opt/homebrew/bin/tmux"


def tmux(*args: str) -> str:
    """Run against the tmux server this Claude lives in (from $TMUX), or the sakura tab server."""
    sock = os.environ.get("TMUX", "").split(",")[0]
    base = [tmux_bin(), "-S", sock] if sock else [tmux_bin(), "-L", "sakura-shell"]
    try:
        return subprocess.run(base + list(args), capture_output=True, text=True, timeout=3).stdout.strip()
    except Exception:
        return ""


def tab_name(cwd: str) -> str:
    pane = os.environ.get("TMUX_PANE")
    name = tmux("display", "-p", "-t", pane, "#W") if pane else ""
    return name or Path(cwd or ".").name or "Claude"


def front_app() -> str:
    try:
        asn = subprocess.run(["lsappinfo", "front"], capture_output=True, text=True, timeout=2).stdout.strip()
        out = subprocess.run(["lsappinfo", "info", "-only", "name", asn], capture_output=True, text=True, timeout=2).stdout
        return out.split("=", 1)[-1].strip().strip('"')
    except Exception:
        return ""


def watching_this_tab() -> bool:
    """Terminal is in front and the newest desk window is showing this Claude's tab."""
    if front_app() not in ("Terminal", "iTerm2", "Ghostty", "WezTerm", "kitty", "Alacritty"):
        return False
    pane = os.environ.get("TMUX_PANE")
    if not pane:
        return True
    win = tmux("display", "-p", "-t", pane, "#{window_id}")
    clients = sorted(tmux("list-clients", "-F", "#{client_activity} #{client_name}").splitlines(), reverse=True)
    if not clients or not win:
        return False
    active = tmux("display", "-p", "-c", clients[0].split(" ", 1)[1], "#{window_id}")
    return active == win


def describe(tool: str, inp: dict) -> tuple[str, str]:
    if tool == "Bash":
        return "Wants to run a command", short(inp.get("command", ""))
    if tool in ("Edit", "MultiEdit", "Write", "NotebookEdit"):
        verb = "write" if tool == "Write" else "edit"
        return f"Wants to {verb} a file", short(inp.get("file_path") or inp.get("notebook_path", ""))
    if tool in ("WebFetch", "WebSearch"):
        return "Wants to look something up", short(inp.get("url") or inp.get("query", ""))
    if tool.startswith("mcp__"):
        parts = tool.split("__")
        server = parts[1] if len(parts) > 1 else "tool"
        return f"Wants to use {server}: {parts[-1]}", short(json.dumps(inp)[:300])
    return f"Wants to use {tool}", short(json.dumps(inp)[:300])


def card(spec: dict) -> dict:
    """Show a card from a spec (see SakuraAsk.swift) and return what was picked ({} if nothing)."""
    if not CARD.exists():
        return {}
    spec = {"timeout": float(NEAR_SECONDS if watching_this_tab() else AWAY_SECONDS), **spec}
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
            json.dump(spec, fh)
            path = fh.name
        r = subprocess.run([str(CARD), "--spec", path], capture_output=True, text=True, timeout=600)
        os.unlink(path)
        return json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {}
    except Exception:
        return {}


def btn(id_: str, label: str, primary: bool = False, text: bool = False) -> dict:
    return {"id": id_, "label": label, "primary": primary, "text": text}


def open_chat() -> None:
    """Show this Claude's tab in the most recently used desk window, and bring Terminal forward."""
    pane = os.environ.get("TMUX_PANE")
    if pane:
        win = tmux("display", "-p", "-t", pane, "#{window_id}")
        clients = tmux("list-clients", "-F", "#{client_activity} #{client_name} #{session_name}").splitlines()
        if clients and win:
            _, client, session = sorted(clients, reverse=True)[0].split(" ", 2)
            tmux("select-window", "-t", f"{session}:{win}")
            tmux("select-pane", "-t", pane)
            tmux("switch-client", "-c", client, "-t", f"{session}:{win}")
        elif win and DESK.exists():
            # The box is hidden: open it on the newest desk window; the tab is already current in the group.
            outer = [tmux_bin(), "-L", "sakura"]
            try:
                out = subprocess.run(outer + ["list-clients", "-F", "#{client_activity} #{client_name}"], capture_output=True, text=True, timeout=3).stdout
                rows = sorted(out.splitlines(), reverse=True)
                if rows:
                    tmux("select-window", "-t", win)
                    subprocess.Popen(["sh", str(DESK), "popup", rows[0].split(" ", 1)[1]], start_new_session=True)
            except Exception:
                pass
    subprocess.run(["open", "-a", "Terminal"], capture_output=True)


def ask_user_question(inp: dict, title: str) -> None:
    """Every question, every option, multi-select and a typed "other" answer, right on the card."""
    qs = [q for q in (inp.get("questions") or []) if isinstance(q, dict) and q.get("question")]
    if not qs:
        return
    pick = card({
        "title": title, "subtitle": "Has a question for you" if len(qs) == 1 else f"Has {len(qs)} questions for you",
        "questions": [{"question": q["question"], "header": q.get("header", ""), "multi": bool(q.get("multiSelect")),
                       "options": [{"label": o.get("label", ""), "description": o.get("description", "")}
                                   for o in q.get("options") or []]} for q in qs],
        "other": True, "buttons": [btn("open", OPEN)],
    })
    if pick.get("action") == "answers" and pick.get("answers"):
        emit({"behavior": "allow", "updatedInput": {**inp, "answers": pick["answers"]}})
    elif pick.get("action") == "open":
        open_chat()


def plan(inp: dict, title: str) -> None:
    """A plan to approve: read it on the card, approve it, or send it back with a note."""
    pick = card({
        "title": title, "subtitle": "Has a plan ready for you", "body": str(inp.get("plan", "")), "mono": False,
        "input": "Or tell Claude what to change, then Keep planning",
        "buttons": [btn("allow", "Approve", primary=True), btn("deny", "Keep planning", text=True), btn("open", OPEN)],
    })
    act = pick.get("action")
    if act == "allow":
        emit({"behavior": "allow"})
    elif act == "deny":
        emit({"behavior": "deny", "message": pick.get("text") or "Not yet. Keep planning."})
    elif act == "open":
        open_chat()


def main() -> None:
    if os.environ.get("SAKURA_ASK") == "off" or OFF.exists() or sys.platform != "darwin":
        return
    try:
        data = json.load(sys.stdin)
    except Exception:
        return
    tool = data.get("tool_name", "")
    inp = data.get("tool_input") or {}
    title = f"Claude · {tab_name(data.get('cwd', ''))}"

    if tool == "AskUserQuestion":
        return ask_user_question(inp, title)
    if tool == "ExitPlanMode":
        return plan(inp, title)

    subtitle, body = describe(tool, inp)
    always = [x for x in (data.get("permission_suggestions") or []) if isinstance(x, dict)]
    buttons = [btn("allow", "Allow", primary=True)]
    if always:
        buttons.append(btn("always", "Always allow"))
    buttons += [btn("deny", "Deny", text=True), btn("open", OPEN)]
    pick = card({"title": title, "subtitle": subtitle, "body": body,
                 "input": "Optional: tell Claude what to do instead, then Deny", "buttons": buttons})
    act = pick.get("action")
    if act == "allow":
        emit({"behavior": "allow"})
    elif act == "always":
        emit({"behavior": "allow", "updatedPermissions": always})
    elif act == "deny":
        emit({"behavior": "deny", "message": pick.get("text") or "Denied from the sakura card."})
    elif act == "open":
        open_chat()
    # "timeout", "closed" or nothing: stay silent, the normal prompt shows in the terminal.


if __name__ == "__main__":
    main()
