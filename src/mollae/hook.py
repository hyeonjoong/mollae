"""A Stop hook for Claude Code. It asks the agent once to tell the person what it left out."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

from .analyse import analyse
from .store import load
from .transcript import HOOK_TEXT, ReadError, read

MOST = 8


def handle(d: dict) -> dict:
    # stop_hook_active means the agent is already going on because of a Stop hook. Asking again could loop.
    if d.get("hook_event_name") != "Stop" or d.get("stop_hook_active") or not d.get("transcript_path"):
        return {}
    path = Path(d["transcript_path"]).expanduser()
    if not path.is_file():  # nothing to compare with
        return {}
    session = read(path, last_message=d.get("last_assistant_message"))
    if session.turns[-1].asked:  # asked before in this turn, and background work woke the agent since
        return {}
    session.cwd = session.cwd or str(d.get("cwd") or "")
    root = Path(session.cwd or ".")
    answers = load(root)
    left = [x for x in analyse(session, last_turn=True).untold if x.id not in answers]
    if not left:
        return {}
    rows = [f"- {x.text}" + (f" ({x.where})" if x.kind != "said" and x.where else "") for x in left[:MOST]]
    if len(left) > MOST:
        rows.append(f"- and {len(left) - MOST} smaller ones")
    text = (
        f"{HOOK_TEXT} the person's request and your final message. These choices look like yours and the message does not state them:\n"
        + "\n".join(rows)
        + "\nDo not change any files. Reply with a short list of the ones the person would want to know, giving each choice, its value and your reason in one line. "
        "Leave out any that the person did ask for or that are not real choices."
    )
    return {"hookSpecificOutput": {"hookEventName": "Stop", "additionalContext": text}}


def run() -> int:
    try:
        d = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    except (ValueError, RecursionError):  # empty, broken or not UTF-8: nothing that the person could act on
        return 0
    try:
        out = handle(d if isinstance(d, dict) else {})
    except Exception as e:  # the session must be able to end whatever happens here
        print(f"mollae hook failed: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    if out:
        sys.stdout.buffer.write((json.dumps(out, ensure_ascii=False) + "\n").encode("utf-8"))
    return 0


def command() -> str:
    found = shutil.which("mollae")
    return f'"{found}" hook' if found else f'"{sys.executable}" -P -m mollae hook'  # -P: a json.py in the project must not be imported


def connect(file: Path, cmd: str | None = None) -> bool:
    """Add the hook to a settings file and keep a copy of the old one. False when it was already there."""
    try:
        old = file.read_text(encoding="utf-8") if file.exists() else ""
        data = json.loads(old) if old.strip() else {}
        stops = data.setdefault("hooks", {}).setdefault("Stop", [])
        if not isinstance(stops, list):
            raise ValueError("hooks.Stop is not a list")
    except (OSError, ValueError, AttributeError) as e:
        raise ReadError(f"{file} was not changed because it cannot be read: {e}") from e
    if "mollae" in json.dumps(stops):
        return False
    stops.append({"hooks": [{"type": "command", "command": cmd or command(), "timeout": 30}]})
    file.parent.mkdir(parents=True, exist_ok=True)
    if old:
        file.with_name(file.name + ".before-mollae").write_text(old, encoding="utf-8")
    file.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return True
