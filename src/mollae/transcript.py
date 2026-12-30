"""Read a Claude Code session file into turns: what the person said, what the agent did, what it told them at the end."""

from __future__ import annotations

import json
import re
from bisect import bisect_left
from dataclasses import dataclass, field
from pathlib import Path


class ReadError(Exception):
    pass


@dataclass
class Op:
    """One action that worked. Files carry text before and after; before is None for a new file."""

    kind: str  # "file", "command" or "read"
    path: str = ""
    before: str | None = None
    after: str = ""
    piece: bool = False  # only the edited piece is known, not the whole file
    command: str = ""
    cwd: str = ""  # the folder a command ran in


@dataclass
class Turn:
    user: str = ""
    said: list[str] = field(default_factory=list)  # messages in the middle of the work
    thinking: list[str] = field(default_factory=list)
    final: list[str] = field(default_factory=list)  # messages after the last action
    ops: list[Op] = field(default_factory=list)
    asked: bool = False  # the mollae hook has already asked in this turn


@dataclass
class Session:
    path: Path
    cwd: str = ""
    turns: list[Turn] = field(default_factory=list)
    broken_lines: int = 0

    def user_text(self) -> str:
        return "\n".join(t.user for t in self.turns)


HOOK_TEXT = "mollae compared your work with"
NOT_TYPED = re.compile(r"\s*(?:<(?:task-notification|local-command-stdout|local-command-stderr|bash-stdout)\b|\[Request interrupted|Caveat: The messages below)")
HEREDOC = re.compile(r"(?<!<)<<-?\s*(['\"]?)(\w+)\1")
HEREDOC_FILE = re.compile(r"[^#]*?\bcat\s*>\s*(\"[^\"]+\"|'[^']+'|[^\s<>|;&]+)\s*$")


def _parts(d: dict) -> list[dict]:
    c = (d.get("message") or {}).get("content") if isinstance(d.get("message"), dict) else None
    if isinstance(c, str):
        return [{"type": "text", "text": c}]
    return [x for x in c if isinstance(x, dict)] if isinstance(c, list) else []


def _text(parts: list[dict]) -> str:
    return "\n".join(str(x.get("text", "")) for x in parts if x.get("type") == "text")


def _clean(text: str) -> str:
    """Drop what the program added to a typed message."""
    return re.sub(r"<(system-reminder|ide_\w+)\b[^>]*>.*?</\1>", "", text, flags=re.S).strip()


def _file_op(name: str, given: dict, result: object) -> Op | None:
    r = result if isinstance(result, dict) else {}
    old = r.get("originalFile")
    if name == "Write":
        created = r.get("type") == "create" or (not r and "created" in str(result))
        return Op("file", str(given.get("file_path", "")), None if created else (old or ""), str(given.get("content", "")))
    if name == "NotebookEdit":
        return Op("file", str(given.get("notebook_path", "")), "", str(given.get("new_source", "")), piece=True)
    edits = given.get("edits") if name == "MultiEdit" else [given]
    edits = [e for e in edits or [] if isinstance(e, dict)]
    if not edits:
        return None
    path = str(given.get("file_path", ""))
    if isinstance(old, str):
        new = old
        for e in edits:
            a, b = str(e.get("old_string", "")), str(e.get("new_string", ""))
            new = (new.replace(a, b) if e.get("replace_all") else new.replace(a, b, 1)) if a else b + new
        return Op("file", path, old if old or not r.get("type") == "create" else None, new)
    return Op("file", path, "\n".join(str(e.get("old_string", "")) for e in edits), "\n".join(str(e.get("new_string", "")) for e in edits), piece=True)


def heredocs(command: str) -> tuple[str, list[tuple[str, str]]]:
    """The command without its here-documents, and each document with the text that stood before its <<."""
    lines = command.split("\n")
    ends: dict[str, list[int]] = {}
    for i, line in enumerate(lines):
        ends.setdefault(line.strip(), []).append(i)
    kept, found, i = [], [], 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if m := HEREDOC.search(line):
            closing = ends.get(m[2], [])
            at = bisect_left(closing, i)
            if at < len(closing):
                found.append((line[: m.start()], "".join(x + "\n" for x in lines[i : closing[at]])))
                line, i = line[: m.start()] + line[m.end() :], closing[at] + 1
        kept.append(line)
    return "\n".join(kept), found


def _command_ops(command: str, cwd: str = "") -> list[Op]:
    """A command, plus the files it writes with cat and a here-document."""
    ops = []
    for opening, body in heredocs(command)[1]:
        if (m := HEREDOC_FILE.match(opening)) and "$" not in m[1]:
            ops.append(Op("file", m[1].strip("\"'"), None, body))
    return [*ops, Op("command", command=command, cwd=cwd)]


def read(path: Path, last_message: str | None = None) -> Session:
    s = Session(path)
    turn = Turn()
    waiting: dict[str, tuple[Turn, str, dict, str]] = {}
    tail: list[str] = []  # text since the last action in this turn

    def close() -> None:
        nonlocal tail
        turn.final += tail
        tail = []

    try:
        lines = path.open(encoding="utf-8", errors="replace")
    except OSError as e:
        raise ReadError(f"cannot read {path}: {e.strerror or e}") from e
    records = 0
    with lines:
        for line in lines:
            if not line.strip():
                continue
            try:
                d = json.loads(line)
            except ValueError:
                s.broken_lines += 1
                continue
            if not isinstance(d, dict) or d.get("isSidechain"):
                continue
            if not s.cwd and isinstance(d.get("cwd"), str):
                s.cwd = d["cwd"]
            kind = d.get("type")
            if kind == "attachment":
                a = d.get("attachment")
                if isinstance(a, dict) and a.get("type") == "hook_additional_context" and HOOK_TEXT in str(a.get("content")):
                    turn.asked = True
                    close()  # the message before it was a final one
                if isinstance(a, dict) and a.get("type") == "queued_command" and isinstance(a.get("prompt"), str) and not NOT_TYPED.match(a["prompt"]):
                    turn.user += "\n" + _clean(a["prompt"])
                continue
            if kind not in ("user", "assistant"):
                continue
            records += 1
            parts = _parts(d)
            if kind == "assistant":
                for x in parts:
                    if x.get("type") == "text" and str(x.get("text", "")).strip():
                        tail.append(str(x["text"]))
                    elif x.get("type") == "thinking" and str(x.get("thinking", "")).strip():
                        turn.thinking.append(str(x["thinking"]))
                    elif x.get("type") == "tool_use":
                        turn.said += tail
                        tail = []
                        given = x.get("input")
                        waiting[str(x.get("id"))] = (turn, str(x.get("name", "")), given if isinstance(given, dict) else {}, str(d.get("cwd") or ""))
                continue
            results = [x for x in parts if x.get("type") == "tool_result"]
            for x in results:
                if (w := waiting.pop(str(x.get("tool_use_id")), None)) is None or x.get("is_error"):
                    continue
                where, name, given, folder = w
                c = x.get("content")
                shown = c if isinstance(c, str) else _text([y for y in c if isinstance(y, dict)]) if isinstance(c, list) else ""
                result = d.get("toolUseResult") or shown
                if name in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
                    if op := _file_op(name, given, result):
                        where.ops.append(op)
                elif name == "Bash":
                    where.ops += _command_ops(str(given.get("command", "")), folder)
                elif name == "Read":
                    file = result.get("file") if isinstance(result, dict) else None
                    if isinstance(file, dict) and isinstance(file.get("content"), str):
                        where.ops.append(Op("read", str(given.get("file_path", "")), after=file["content"]))
                elif name == "AskUserQuestion":
                    # The question and the answer together are what the person decided.
                    where.user += "\n" + shown
            if results:
                continue
            text = _text(parts)
            if text.lstrip().startswith("<task-notification"):
                close()  # background work ended after the agent had stopped
            if d.get("isMeta"):
                if text.lstrip().startswith("Stop hook feedback"):
                    close()
                continue
            if d.get("isCompactSummary") or NOT_TYPED.match(text) or not _clean(text):
                continue
            close()
            if turn.user or turn.ops or turn.said or turn.final:
                s.turns.append(turn)
            turn = Turn(user=_clean(text))
    if not records:
        raise ReadError(f"{path} has no messages in it. Is it a Claude Code session file (.jsonl)?")
    if last_message and not any(last_message.strip() == t.strip() for t in tail):
        tail.append(last_message)
    close()
    s.turns.append(turn)
    return s


def folder_for(cwd: Path, home: Path | None = None) -> Path:
    """Where Claude Code keeps the sessions of a project folder."""
    return (home or Path.home()) / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(cwd))


def latest(cwd: Path, home: Path | None = None) -> Path:
    folder = folder_for(cwd, home)
    files = sorted((f for f in folder.glob("*.jsonl") if not f.name.startswith("agent-")), key=lambda f: f.stat().st_mtime) if folder.is_dir() else []
    if not files:
        raise ReadError(f"no Claude Code session was found for {cwd}. Give the session file: mollae list FILE.jsonl")
    return files[-1]
