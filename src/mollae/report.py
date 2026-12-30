"""Text, JSON and Markdown forms of the list."""

from __future__ import annotations

import re
import textwrap
from datetime import date

from .analyse import Report
from .extract import Decision

COST = {3: "Hard to undo", 2: "Others will come to depend on it", 1: "Easy to change"}
TOLD = {"final": "told", "partly": "mentioned, without the choice itself", "midway": "said midway, missing from the final message", "no": "not told"}
KINDS = {
    "removed": "Removed", "data": "Data left out or changed", "permission": "Permission or tool setting", "git": "Git", "name": "Public name or format", "library": "Library",
    "version": "Version", "setting": "Default or constant", "said": "Assumption or choice in the agent's words", "file": "New file",
}  # fmt: skip


def open_ones(report: Report, answers: dict[str, dict], everything: bool = False) -> list[Decision]:
    """Decisions still waiting for the person."""
    return [d for d in report.decisions if everything or answers.get(d.id, {}).get("answer") not in ("fine", "rule") and d.told != "final"]


def as_text(report: Report, answers: dict[str, dict], everything: bool = False) -> str:
    total, untold = len(report.decisions), len(report.untold)
    if not total:
        out = ["No decision was found that you had not asked for. This is not proof that there was none."]
    else:
        out = [f"{total} decision{'s' if total != 1 else ''} you did not ask for. The final message left out {untold}."]
    shown = open_ones(report, answers, everything)
    for level, title in COST.items():
        rows = [d for d in shown if d.cost == level]
        if rows:
            out += ["", title]
        for d in rows:
            state = TOLD[d.told] + (f", you said: {answers[d.id]['answer']}" if d.id in answers else "")
            where = "" if d.kind == "said" else f"  {d.where}"
            out += textwrap.wrap(d.text, 100, initial_indent=f"  {d.id}  ", subsequent_indent=" " * 9)
            out.append(f"         {state}{where}")
            if d.kind != "said" and d.quote and d.quote not in d.text:
                out.append(f"         | {d.quote}")
            if d.own_words and d.told != "final":
                out += textwrap.wrap(f"the agent wrote on the way: {d.own_words}", 100, initial_indent=" " * 9, subsequent_indent=" " * 9)
    hidden = total - len(shown)
    if hidden:
        out += ["", f"{hidden} already told or answered. Show them with --all."]
    if shown and not everything:
        out += ["", "Answer them with: mollae review"]
    if report.notes:
        out += ["", *report.notes]
    # A session may hold control characters that would change the terminal.
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", " ", "\n".join(out))


def as_dict(report: Report, answers: dict[str, dict]) -> dict:
    return {
        "decisions": [{**d.as_dict(), "answer": answers.get(d.id, {}).get("answer")} for d in report.decisions],
        "total": len(report.decisions),
        "untold": len(report.untold),
        "notes": report.notes,
    }


def _md(s: str) -> str:
    return s.replace("<", "&lt;")


def as_records(report: Report, answers: dict[str, dict], day: date | None = None) -> str:
    """Markdown decision records, one section per decision."""
    out = [
        "# Decisions made by the agent",
        "",
        f"Written by mollae on {(day or date.today()).isoformat()}. {len(report.decisions)} decisions, {len(report.untold)} of them missing from the final message.",
    ]
    status = {"fine": "accepted", "change": "to be changed", "rule": "accepted, now a rule"}
    for d in report.decisions:
        a = answers.get(d.id, {})
        out += ["", f"## {d.id}: {_md(' '.join(d.text.split()))}", "", f"- Status: {status.get(a.get('answer', ''), 'not reviewed')}"]
        if a.get("note"):
            out.append(f"- Note: {_md(' '.join(a['note'].split()))}")
        out += [f"- Kind: {KINDS[d.kind]}", f"- Cost of reversing: {COST[d.cost].lower()}", f"- Told in the final message: {TOLD[d.told]}"]
        if d.kind != "said" and d.where:
            out.append(f"- Where: {d.where}")
        if d.own_words:
            out.append(f"- The agent wrote: {_md(' '.join(d.own_words.split()))}")
        if d.kind != "said" and d.quote:
            out += ["", "    " + d.quote]
    return "\n".join(out) + "\n"


def change_request(chosen: list[tuple[Decision, str]]) -> str:
    """Something to paste back to the agent."""
    rows = [f"- {d.text}{f' ({d.where})' if d.kind != 'said' and d.where else ''}{f'. Instead: {note}' if note else ''}" for d, note in chosen]
    return "Please change these decisions, which I did not ask for:\n" + "\n".join(rows)
