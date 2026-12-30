from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__, hook, store
from .analyse import Report, analyse
from .report import as_dict, as_records, as_text, change_request, open_ones
from .transcript import ReadError, latest, read


def _load(a: argparse.Namespace) -> tuple[Report, Path]:
    file = Path(a.session).expanduser() if a.session else latest(Path.cwd())
    session = read(file)
    # Answers live in the project the session was about, or here when that folder is gone or from another machine.
    root = Path(session.cwd) if session.cwd and Path(session.cwd).is_dir() else Path.cwd()
    git = (Path(a.repo) if a.repo else root, a.base) if a.base else None
    # The list leaves out what became a rule. A record must keep it, and mark must be able to change it.
    ruled = {k for k, v in store.load(root).items() if v["answer"] == "rule"} if a.what in ("export", "mark") else set()
    return analyse(session, last_turn=a.last, git=git, ruled=ruled), root


def _ask(question: str) -> str:
    try:
        return input(question).strip()
    except EOFError:  # Ctrl-D means no more to say
        return ""


def _review(report: Report, root: Path) -> int:
    answers = store.load(root)
    rows = [d for d in open_ones(report, answers) if d.id not in answers]
    if not rows:
        print("Nothing is waiting for an answer.")
        return 0
    to_change = []
    print(f"{len(rows)} to look at. f = fine, c = change, r = make it a rule, Enter = later, q = stop")
    for i, d in enumerate(rows, 1):
        print(f"\n{i}/{len(rows)}  {d.text}")
        if d.kind != "said":
            print(f"      {d.where}" + (f"  | {d.quote}" if d.quote else ""))
        while True:
            try:
                key = input("f/c/r/Enter/q> ").strip().lower()
            except EOFError:
                key = "q"
            if key in ("", "f", "c", "r", "q"):
                break
            print("Please type f, c, r, q or Enter.")
        if key == "q":
            break
        if key == "f":
            store.save(root, d, "fine")
        elif key == "c":
            note = _ask("what should it be? (Enter to leave open)> ")
            store.save(root, d, "change", note)
            to_change.append((d, note))
        elif key == "r":
            store.save(root, d, "rule", _ask(f"rule text (Enter for: {d.text})> "))
    if to_change:
        print("\nPaste this to the agent:\n\n" + change_request(to_change))
    if (root / ".mollae" / "rules.md").exists():
        print("\nRules are in .mollae/rules.md. For the agent to follow them, add a line to CLAUDE.md: @.mollae/rules.md")
    return 0


def _mark(report: Report, root: Path, a: argparse.Namespace) -> int:
    d = next((d for d in report.decisions if d.id == a.id), None)
    if d is None:
        raise ReadError(f"there is no decision {a.id} in this session. See the ids with: mollae list --all")
    store.save(root, d, a.answer, a.note)
    print(f"{d.id} {a.answer}: {d.text}")
    if a.answer == "change":
        print("\n" + change_request([(d, a.note)]))
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mollae", description="List the decisions a coding agent made without asking you.")
    p.add_argument("--version", action="version", version=f"mollae {__version__}")
    sub = p.add_subparsers(dest="what", required=True)

    def with_session(name: str, text: str, positional: bool = True) -> argparse.ArgumentParser:
        s = sub.add_parser(name, help=text, description=text)
        help_text = "a Claude Code session file (.jsonl). Default: the newest one for this folder"
        if positional:
            s.add_argument("session", nargs="?", help=help_text)
        else:
            s.add_argument("--session", help=help_text)
        s.add_argument("--last", action="store_true", help="look only at the work since your last message")
        s.add_argument("--base", metavar="REV", help="also look at files that differ from this git commit")
        s.add_argument("--repo", metavar="FOLDER", help="the git folder for --base. Default: the folder of the session")
        return s

    s = with_session("list", "show the decisions")
    s.add_argument("--all", action="store_true", help="also show the ones you were told about or have answered")
    s.add_argument("--json", action="store_true", help="print everything as JSON")
    with_session("review", "go through them one by one")
    s = with_session("mark", "answer one decision without the questions", positional=False)
    s.add_argument("id")
    s.add_argument("answer", choices=store.ANSWERS)
    s.add_argument("--note", default="", help="what it should be, or the text of the rule")
    s = with_session("export", "write Markdown decision records")
    s.add_argument("-o", "--output", help="file to write. Default: the screen")
    s = sub.add_parser("connect", help="add the Stop hook to .claude/settings.json in this folder", description="Add the Stop hook to a settings file. The old file is kept next to it.")
    s.add_argument("--settings", default=".claude/settings.json", help="settings file to change")
    sub.add_parser("hook", help="used by Claude Code, not by people")
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    a = parser().parse_args(argv)
    try:
        if a.what == "hook":
            return hook.run()
        if a.what == "connect":
            done = hook.connect(Path(a.settings))
            print(f"{'Added the Stop hook to' if done else 'The Stop hook is already in'} {a.settings}")
            return 0
        report, root = _load(a)
        if a.what == "review":
            return _review(report, root)
        if a.what == "mark":
            return _mark(report, root, a)
        answers = store.load(root)
        if a.what == "export":
            text = as_records(report, answers)
            if not a.output:
                print(text, end="")
                return 0
            out = Path(a.output)
            if out.exists() and not out.read_text(encoding="utf-8", errors="replace").startswith("# Decisions made by the agent"):
                raise ReadError(f"{out} exists and was not written by mollae, so it was left alone")
            out.write_text(text, encoding="utf-8")
            print(f"Wrote {len(report.decisions)} decisions to {out}")
            return 0
        print(json.dumps(as_dict(report, answers), ensure_ascii=False, indent=1) if a.json else as_text(report, answers, a.all))
        return 0
    except (ReadError, OSError) as e:
        print(f"mollae: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
