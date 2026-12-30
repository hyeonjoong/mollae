"""What the person answered, kept in .mollae/ in the project folder."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .extract import Decision
from .transcript import ReadError

ANSWERS = ("fine", "change", "rule")


def _file(root: Path) -> Path:
    return root / ".mollae" / "review.json"


def load(root: Path) -> dict[str, dict]:
    f = _file(root)
    if not f.exists():
        return {}
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        if not isinstance(d, dict) or not all(isinstance(v, dict) and v.get("answer") in ANSWERS for v in d.values()):
            raise ValueError("unexpected form")
        return d
    except (OSError, ValueError) as e:
        raise ReadError(f"{f} cannot be read: {e}. Fix it or delete it to start over.") from e


@contextmanager
def _alone(folder: Path) -> Iterator[None]:
    """Let one process write at a time, so that two reviews at once lose no answer."""
    folder.mkdir(parents=True, exist_ok=True)
    lock, start = folder / "lock", time.monotonic()
    while True:
        try:
            os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except (FileExistsError, PermissionError) as e:  # Windows says PermissionError while the file is being removed
            if time.monotonic() - start > 10:
                raise ReadError(f"another mollae is writing in {folder}. If none is running, delete {lock}") from e
            time.sleep(0.02)
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


def save(root: Path, d: Decision, answer: str, note: str = "") -> None:
    """Remember one answer. A rule is also written to .mollae/rules.md, which later runs treat as said by the person."""
    if answer not in ANSWERS:
        raise ReadError(f"the answer must be one of {', '.join(ANSWERS)}, not {answer}")
    with _alone(_file(root).parent):
        data = load(root)
        data[d.id] = {"answer": answer, "note": note, "text": d.text, "where": d.where}
        f = _file(root)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        tmp.replace(f)
        if answer == "rule":
            rules = f.with_name("rules.md")
            old = rules.read_text(encoding="utf-8") if rules.exists() else "# Rules made from decisions\n\n"
            line = f"- {' '.join((note or d.text).split())}\n"
            if line not in old:
                rules.write_text(old + line, encoding="utf-8")
