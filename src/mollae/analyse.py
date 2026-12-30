"""Put it together: what changed, minus what the person said, compared with what they were told."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import Path, PurePosixPath

from .extract import EASY, SCRATCH, Decision, base, files_moved, from_command, from_file, is_test, packages, segments, written_by
from .match import Topic, asked_for, canonical, has_name, hide, spoken_of
from .said import choices, content, cost, repeated
from .transcript import Op, ReadError, Session, Turn

EXTRA = {
    "readme": r"readme|docs?|document\w*|문서|리드미|설명서",
    "test": r"tests?|testing|테스트|검사",
    "requirements": r"requirements|dependenc\w*|의존성",
    "docker": r"docker\w*|container\w*|도커|컨테이너",
    "gitignore": r"gitignore",
    "workflow": r"ci|workflows?|github actions",
}
KIND_ORDER = ["removed", "data", "permission", "git", "name", "library", "version", "setting", "said", "file"]


@dataclass
class Change:
    path: str
    before: str | None
    after: str
    piece: bool = False
    turn: int = 0  # the first turn that touched it


@dataclass
class Report:
    session: Session
    decisions: list[Decision] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def untold(self) -> list[Decision]:
        return [d for d in self.decisions if d.told != "final"]


def shorten(path: str, cwd: str) -> str:
    # macOS shows the same temporary folder with and without /private in front.
    p, c = (re.sub(r"^/private(?=/(?:tmp|var)/)", "", x.replace("\\", "/")) for x in (path, cwd.rstrip("/\\")))
    return p[len(c) + 1 :] if c and p.startswith(c + "/") else p


def _lines(text: str) -> set[str]:
    return {x.strip()[:140] for x in text.splitlines()} - {""}


def _scratch(path: str) -> bool:
    return bool(SCRATCH.search(path))


def _inside(path: str, pattern: str) -> bool:
    """Whether a path is what a command names: the file, a file in the folder, or one that fits the pattern."""
    return path == pattern or path.startswith(pattern + "/") or (path.count("/") == pattern.count("/") and fnmatch(path, pattern))


def changes(turns: list[tuple[int, Turn]], cwd: str, earlier: list[Turn] | None = None) -> tuple[list[Change], set[str], dict[str, int]]:
    """First and last known text of each file. Edits seen only in pieces stay separate.

    Also the lines of deleted files: those of older files, and those of files made in these turns with the turn they came from.
    """
    whole: dict[str, Change] = {}
    pieces: list[Change] = []
    known: dict[str, str] = {}  # text of files that were there before these turns
    deleted: set[str] = set()
    first: dict[str, int] = {}
    for t in earlier or []:
        for op in t.ops:
            if op.path and not op.piece:
                known[shorten(op.path, cwd)] = op.after
    for i, t in turns:
        for op in t.ops:
            if op.kind == "command":
                for old, new in files_moved(op.command, op.cwd or cwd):
                    old, new = shorten(old, cwd), shorten(new, cwd) if new else None
                    for path in [p for p in {*whole, *known, *(c.path for c in pieces)} if _inside(p, old)]:
                        c, text = whole.pop(path, None), known.pop(path, None)
                        if new:
                            to = new + path[len(old) :] if (path + "/").startswith(old + "/") else str(PurePosixPath(new).parent / base(path))  # or old is a pattern
                            if c:
                                whole[to] = Change(to, whole[to].before if to in whole else c.before, c.after, False, c.turn)
                            if text is not None:
                                known[to] = text
                            for p in pieces:
                                p.path = to if p.path == path else p.path
                        else:
                            pieces = [p for p in pieces if p.path != path]
                            # A file made and deleted in these turns leaves nothing. The lines of an older one may have moved elsewhere.
                            deleted |= _lines((c.before if c else text) or "")
                            if c:
                                first = dict.fromkeys(_lines(c.after), c.turn) | first
            if op.kind == "read" and shorten(op.path, cwd) not in whole:
                known[shorten(op.path, cwd)] = op.after
            if op.kind != "file" or not op.path:
                continue
            path = shorten(op.path, cwd)
            if op.piece and path in whole:
                c = whole[path]
                if op.before and op.before in c.after:
                    c.after = c.after.replace(op.before, op.after, 1)
                else:
                    pieces.append(Change(path, op.before, op.after, True, i))
            elif op.piece:
                pieces.append(Change(path, op.before, op.after, True, i))
            elif path in whole:
                whole[path].after = op.after
            else:
                whole[path] = Change(path, op.before, op.after, False, i)
    return [*whole.values(), *pieces], deleted, first


def from_git(repo: Path, rev: str, known: set[str]) -> list[Change]:
    """Files that differ from a commit and that the transcript did not show, for example ones written by a script."""

    def git(*args: str) -> str:
        try:
            r = subprocess.run(["git", "-C", str(repo), "-c", "core.quotepath=off", *args], capture_output=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise ReadError(f"git did not run: {e}") from e
        if r.returncode:
            raise ReadError(f"git {args[0]} failed in {repo}: {r.stderr.decode('utf-8', 'replace').strip()}")
        return r.stdout.decode("utf-8", "replace")

    root = Path(git("rev-parse", "--show-toplevel").strip())
    git("rev-parse", "--verify", "--quiet", rev + "^{commit}")
    out = []
    fields = [x for x in git("diff", "--name-status", "--no-renames", "-z", rev, "--").split("\0") if x]
    rows = list(zip(fields[::2], fields[1::2], strict=False))
    rows += [("A", f) for f in git("ls-files", "--others", "--exclude-standard", "-z", ":/").split("\0") if f]
    for status, f in rows:
        # ls-files answers relative to the folder it runs in, diff relative to the top.
        full = root / f if (root / f).exists() or status[0] == "D" else repo / f
        if f in known or shorten(full.as_posix(), repo.resolve().as_posix()) in known:
            continue
        old = git("show", f"{rev}:{f}") if status[0] != "A" else None
        if status[0] == "D":
            out.append(Change(f, old, "", turn=-1))
            continue
        try:
            if full.stat().st_size > 2_000_000:
                continue
            out.append(Change(f, old, full.read_text(encoding="utf-8")))
        except (OSError, UnicodeDecodeError):
            continue
    return out


def _new_files(files: list[Change], asked: str) -> list[Decision]:
    """New files nobody named. One main file is what was asked for, so it is not a decision by itself."""
    fresh = [c for c in files if c.before is None and not c.piece and c.turn >= 0 and not _scratch(c.path) and not has_name(base(c.path), asked)]
    out, main = [], []
    for c in fresh:
        low = c.path.lower()
        sort = "test" if is_test(c.path) else next((k for k in EXTRA if re.search(rf"(?<![a-z]){k}", low)), "")
        if sort and re.search(rf"(?<![a-z])(?:{EXTRA[sort]})(?![a-z])", asked, re.I):
            continue
        if not sort and base(c.path).rsplit(".", 1)[-1] in ("py", "js", "ts", "html", "sh", "csv", "json", "md", "txt", "sql") and not PurePosixPath(c.path).stem == "__init__":
            main.append(c)
        elif sort:
            out.append(c)
    named = any(c.before is None and has_name(base(c.path), asked) for c in files)
    out += main if named or len(main) > 1 else []
    if len(out) > 4:
        names = ", ".join(sorted(c.path for c in out)[:4])
        return [Decision("file", f"{len(out)} new files, among them {names}", EASY, out[0].path, topic=Topic({base(c.path) for c in out}), turn=out[-1].turn)]
    return [Decision("file", f"new file {c.path}", EASY, c.path, topic=Topic({base(c.path)}), turn=c.turn) for c in out]


def _own_modules(files: list[Change], cwd: str) -> set[str]:
    own = {part for c in files for part in [PurePosixPath(c.path).stem, *PurePosixPath(c.path).parts[:-1]]}
    root = Path(cwd) if cwd else None
    try:
        if root and root.is_dir():
            for d in (root, root / "src"):
                if d.is_dir():
                    own |= {p.stem for p in d.iterdir() if p.suffix == ".py" or p.is_dir()}
    except OSError:
        pass
    return own


def _already_used(cwd: str, files: list[Change]) -> set[str]:
    """Packages the project already asked for, so using them again is no new choice."""
    out: set[str] = set()
    seen = {c.path: c.before or "" for c in files}
    for name in ("pyproject.toml", "requirements.txt", "package.json"):
        text = seen.get(name)
        if text is None and cwd:
            try:
                text = (Path(cwd) / name).read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                text = ""
        out |= {canonical(k) for k in packages(name, text or "")[0]}
    return out


def standing_text(cwd: str) -> str:
    """Written instructions count as things the person said."""
    out = []
    for f in ("CLAUDE.md", "AGENTS.md", "CLAUDE.local.md", ".mollae/rules.md"):
        try:
            out.append((Path(cwd) / f).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            continue
    return "\n".join(out)


def _defined_elsewhere(d: Decision, c: Change, files: list[Change]) -> bool:
    line = re.compile(rf"^(?:async )?(?:def|class) {re.escape(next(iter(d.topic.names), ''))}\b", re.M)
    return any(o is not c and line.search(o.after) and not line.search(o.before or "") for o in files)


def analyse(session: Session, last_turn: bool = False, git: tuple[Path, str] | None = None, standing: str | None = None, ruled: set[str] | None = None) -> Report:
    """The list for a session. Decisions whose id is in ruled stay in it, although the rule made from them now counts as said."""
    ruled = ruled or set()
    report = Report(session)
    cwd = session.cwd
    turns = list(enumerate(session.turns))
    if last_turn:
        turns = turns[-1:]
    if standing is None:
        standing = standing_text(cwd) if cwd else ""
    asked = session.user_text() + "\n" + standing
    files, gone, first = changes(turns, cwd, session.turns[: turns[0][0]] if turns else [])
    if git:
        extra = from_git(git[0], git[1], {c.path for c in files})
        report.notes.append(f"{len(extra)} more changed files came from git, not from the session.")
        files += extra
    files = [c for c in files if not _scratch(c.path)]
    own, used = _own_modules(files, cwd), _already_used(cwd, files)
    found: list[Decision] = []

    def take(d: Decision, turn: int) -> None:
        d.turn = turn
        if d.kind == "library" and next(iter(d.text.split()[1:]), "") in used:
            return
        found.append(d)

    # gone holds lines that left a file. The same line in another file was moved, not decided.
    for c in files:
        gone |= _lines(c.before or "") - _lines(c.after)
    for c in files:
        if c.turn == -1:
            take(Decision("removed", f"{c.path} was deleted", 3, "git", topic=Topic({base(c.path)}, needs="remove")), len(session.turns) - 1)
            continue
        for d in from_file(c.path, c.before, c.after, own, c.piece):
            if d.quote in gone or (d.kind == "removed" and _defined_elsewhere(d, c, files)):
                continue
            take(d, min(c.turn, first.get(d.quote, c.turn)))  # told when it was first made is told
    made: set[str] = set()
    # Earlier turns count here even when only the last turn is looked at.
    for t in session.turns[: turns[0][0]] if turns else []:
        for op in t.ops:
            if op.kind == "file" and op.before is None:
                made.add(shorten(op.path, cwd))
            for words in segments(op.command):
                made |= written_by(words)
    for i, t in turns:
        for op in t.ops:
            if op.kind == "file" and op.before is None:
                made.add(shorten(op.path, cwd))
            elif op.kind == "command":
                for d in from_command(op.command.replace(cwd.rstrip("/") + "/", "") if cwd else op.command, made):
                    take(d, i)
    found += _new_files(files, asked)

    kept: dict[tuple, Decision] = {}
    for d in found:
        if d.id not in ruled and asked_for(d.topic, asked):
            continue
        key = (d.kind, d.text) if d.kind in ("library", "removed", "git") else (d.kind, d.where.rsplit(":", 1)[0], d.text)
        kept.setdefault(key, d)
    decisions = list(kept.values())

    for i, t in turns:
        for text, midway in [*((x, True) for x in [*t.thinking, *t.said]), *((x, False) for x in t.final)]:
            for s in choices(text):
                about = [d for d in decisions if d.kind != "said" and spoken_of(d.topic, s) == "yes"]
                for d in about:
                    d.own_words = d.own_words or s
                short = s if len(s) <= 160 else s[:157] + "..."
                d = Decision("said", short, cost(s), "the agent's own words" + (" (midway)" if midway else ""), s, turn=i)
                if about or (_stated(s, asked) and d.id not in ruled) or any(d.kind == "said" and (d.quote == s or repeated(s, d.quote)) for d in decisions):
                    continue
                decisions.append(d)

    for d in decisions:
        d.told = _told(d, session.turns)
    for d in decisions:  # after the comparison, so that hiding does not change it
        d.text, d.quote, d.own_words = hide(d.text), hide(d.quote), hide(d.own_words)
    decisions.sort(key=lambda d: (-d.cost, d.told == "final", KIND_ORDER.index(d.kind), d.where, d.text))
    report.decisions = decisions
    if session.broken_lines:
        report.notes.append(f"{session.broken_lines} lines of the session file could not be read.")
    return report


def _stated(sentence: str, asked: str) -> bool:
    """The agent repeats what the person said, so it is not the agent's choice."""
    want = content(sentence)
    return bool(want) and any(len(want & content(p)) / len(want) >= 0.6 and len(want & content(p)) >= 2 for p in asked.splitlines())


def _told(d: Decision, turns: list[Turn]) -> str:
    after = turns[d.turn :] if 0 <= d.turn < len(turns) else turns
    finals = "\n".join(x for t in after for x in t.final).replace("**", "")
    mids = "\n".join(x for t in after for x in t.said).replace("**", "")
    if d.kind == "said":
        return "final" if d.quote in finals or repeated(d.quote, finals) else "midway"
    first = spoken_of(d.topic, finals)
    if first == "yes" or (d.own_words and d.own_words in finals):
        return "final"
    if spoken_of(d.topic, mids) == "yes":
        return "midway"
    return "partly" if first else "no"


__all__ = ["Op", "Report", "analyse"]
