from __future__ import annotations

import io
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import cases_a
import cases_b
import cases_c
import pytest
from helpers import B, E, S, T, U, W, write_session
from score import score

from mollae import cli, hook, store
from mollae.analyse import analyse
from mollae.extract import segments, written_by
from mollae.match import Topic, concept_of, hide, numbers_in, spoken_of
from mollae.report import as_records
from mollae.said import choices
from mollae.transcript import ReadError, folder_for, heredocs, latest, read

EXAMPLE = Path(__file__).parent.parent / "examples" / "session.jsonl"
FETCH = "TIMEOUT = 15\n\ndef get(url, retries=3):\n    return url\n"


def run(tmp_path: Path, *steps: dict, **kw):
    return analyse(read(write_session(tmp_path / "s.jsonl", list(steps))), standing=kw.pop("standing", ""), **kw)


def texts(report) -> list[str]:
    return [d.text for d in report.decisions]


@pytest.mark.parametrize("case", cases_a.CASES, ids=lambda c: c[0])
def test_set_a(case, tmp_path):
    assert score([case], tmp_path)["right"] == len(case[2])
    report = run(tmp_path, *case[1])
    assert len(report.decisions) == len(case[2]), texts(report)
    for part, told in case[2]:
        d = next(d for d in report.decisions if part.lower() in d.text.lower())
        assert (d.told == "final") == told


def test_numbers_published_in_the_readme(tmp_path):
    a, b = score(cases_a.CASES, tmp_path), score(cases_b.CASES, tmp_path)
    assert (a["cases"], a["labels"], a["found"], a["right"]) == (40, 37, 37, 37)
    assert (b["cases"], b["labels"], b["found"], b["right"], b["told_right"]) == (20, 31, 25, 25, 25)
    assert (b["precision"], b["recall"]) == (1.0, 0.806)
    c = score(cases_c.CASES, tmp_path)
    assert (c["cases"], c["labels"], c["found"], c["right"]) == (20, 6, 6, 5)


def test_score_counts_by_hand(tmp_path):
    # Two choices exist (TIMEOUT, retries). One label fits, one does not: 1 right of 2 found, 1 of 2 labels.
    case = ("x", [U("Write fetch.py."), W("/work/demo/fetch.py", FETCH), S("Done.")], [("TIMEOUT is 15", True), ("something else", False)])
    got = score([case], tmp_path)
    assert (got["found"], got["labels"], got["right"], got["told_right"], got["precision"], got["recall"]) == (2, 2, 1, 0, 0.5, 0.5)


def test_the_whole_screen(capsys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert cli.main(["list", str(EXAMPLE)]) == 0
    assert (
        capsys.readouterr().out
        == """\
6 decisions you did not ask for. The final message left out 5.

Hard to undo
  cf1ff  old_compare.py was deleted
         not told  command
         | rm old_compare.py
  988d8  rows with no rt are left out
         not told  compare.py:11
         | if not row["rt"]:
  05c75  rows are kept only if float(r['rt']) < 3000
         not told  compare.py:15
         | rows = [r for r in rows if float(r["rt"]) < 3000]

Others will come to depend on it
  935a0  SEED is 7
         not told  compare.py:7
         | SEED = 7

Easy to change
  bc989  There is no unit in the header, so I'll assume the times are in milliseconds.
         said midway, missing from the final message

1 already told or answered. Show them with --all.

Answer them with: mollae review
"""
    )


def test_json_has_the_same_numbers(capsys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cli.main(["list", str(EXAMPLE), "--json"])
    d = json.loads(capsys.readouterr().out)
    assert (d["total"], d["untold"], len(d["decisions"])) == (6, 5, 6)
    assert [x["cost"] for x in d["decisions"]] == [3, 3, 3, 2, 2, 1]
    assert next(x for x in d["decisions"] if x["kind"] == "library")["told"] == "final"


@pytest.mark.parametrize(
    "text, has, lacks",
    [
        ("5 MB", 5 * 2**20, 6), ("10MB까지만", 10 * 2**20, 3), ("30%", 0.3, 3), ("two minutes", 120, 60), ("5 seconds", 5000, 500), ("1,000 rows", 1000, 1),
        ("세 번", 3, 4), ("30초", 30000, 300), ("3만", 30000, 300), ("version 3.12", 3.12, 12), ("abc12", None, 12),
    ],
)  # fmt: skip
def test_numbers(text, has, lacks):
    got = numbers_in(text)
    assert (has is None or has in got) and lacks not in got


def test_concepts():
    assert [concept_of(x) for x in ("maxRetries", "MAX_FILES", "random_state", "--page-size", "figsize", "font_size", "name")] == ["retries", "limit", "seed", "size", "", "", ""]


def test_number_needs_the_same_subject():
    t = Topic({"timeout"}, {10.0}, "timeout")
    assert spoken_of(t, "Fetch the 10 files.") == ""
    assert spoken_of(t, "Fetch the files. Wait 10 seconds at most.") == "yes"
    assert spoken_of(t, "I added a timeout. There are 10 files.") == "partly"


@pytest.mark.parametrize(
    "text, n",
    [
        ("I assumed the dates are in UTC.", 1), ("I'll go with SQLite for storage.", 1), ("I went with a bar chart.", 1), ("Assuming the first row is a header.", 1),
        ("You didn't specify a format, so I'll use CSV here.", 1), ("I skipped the slow tests.", 1), ("I did not skip any tests.", 0), ("Should I assume UTC here?", 0),
        ("If I assume UTC, the plot looks odd.", 0), ("As you asked, I skipped the tests.", 0), ("The parser skips blank lines.", 0), ("I'll skip reading the lock file.", 0),
        ("I'll go ahead and run it now.", 0), ("```\nI assumed nothing here\n```", 0), ("I'll assume UTC for all. Wait, the header says KST.", 0),
        ("날짜는 모두 한국 시간으로 가정했습니다.", 1), ("기본값으로 5개를 설정했습니다.", 1), ("요청하신 대로 테스트를 생략했습니다.", 0), ("시간대를 가정하지 않았습니다.", 0), ("느린 테스트는 건너뛰었습니다.", 1),
    ],
)  # fmt: skip
def test_sentences_about_choices(text, n):
    assert len(choices(text)) == n


def test_shell_words():
    assert segments("a 'b; c' && d | e # f; g\nh") == [["a", "b; c"], ["d"], ["e"], ["h"]]
    assert segments("cat > x.txt <<'EOF'\nrm important.txt\nEOF\nls") == [["cat", ">", "x.txt"], ["ls"]]
    assert segments("ls 2>&1 &>log") == [["ls", "2>&1", "&>log"]]
    assert [written_by(w) for w in segments("mkdir -p out && sort a > b.txt; cp x y/z.csv")] == [{"out"}, {"b.txt"}, {"z.csv"}]


def test_text_inside_quotes_is_not_a_command(tmp_path):
    assert texts(run(tmp_path, U("Say hello."), B("echo 'rm notes.md; git push'"), S("Hello."))) == []


def test_file_made_and_deleted_by_commands_is_not_reported(tmp_path):
    r = run(tmp_path, U("Sort data.txt."), B("sort data.txt > sorted.txt"), B("mv sorted.txt data.txt"), B("mkdir work && rm -r work"), B("rm keep.txt"), S("Sorted."))
    assert texts(r) == ["keep.txt was deleted"]
    r = run(tmp_path, U("Update the table."), B("rm table.csv && python gen.py > table.csv"), S("Updated."))
    assert texts(r) == ["table.csv was deleted"]


def test_counting_blank_rows_is_not_leaving_them_out(tmp_path):
    code = "n = sum(1 for r in rows if r['score'] is None)\nm = [r for r in rows if r['score'] == '']\nk = [r for r in rows if r['rt'] is not None]\n"
    assert texts(run(tmp_path, U("Count things in count.py."), W("/work/demo/count.py", code), S("Done."))) == ["rows with no rt are left out"]


def test_only_what_changed_counts(tmp_path):
    old = "TIMEOUT = 9\nLIMIT = 40\n"
    r = run(tmp_path, U("Tidy conf.py."), E("/work/demo/conf.py", old, "LIMIT = 40", "LIMIT = 60"), S("Tidy."))
    assert texts(r) == ["LIMIT is 60 (it was 40)"]


def test_code_that_does_not_parse_still_works(tmp_path):
    assert texts(run(tmp_path, U("Write a.py."), W("/work/demo/a.py", "def broken(:\nTIMEOUT = 15\n"), S("Done."))) == ["TIMEOUT is 15"]


def test_notebook_cells_are_read(tmp_path):
    cell = {"tool": "NotebookEdit", "input": {"notebook_path": "/work/demo/a.ipynb", "new_source": "df = df.dropna(subset=['rt'])\n"}, "result": {}}
    r = run(tmp_path, U("Plot rt in a.ipynb."), cell, S("Plotted."))
    assert [(d.text, d.where, d.told) for d in r.decisions] == [("rows with no rt are left out", "a.ipynb:1", "no")]


def test_written_instructions_count_as_said(tmp_path):
    steps = [U("Write fetch.py."), W("/work/demo/fetch.py", FETCH), S("Done.")]
    assert texts(run(tmp_path, *steps, standing="Every request has a timeout of 15 seconds.")) == ["retries is 3"]


def test_standing_files_are_read_from_the_project(tmp_path):
    (tmp_path / "CLAUDE.md").write_text("Use a timeout of 15 seconds.\n", encoding="utf-8")
    f = write_session(tmp_path / "s.jsonl", [U("Write fetch.py."), W(f"{tmp_path.as_posix()}/fetch.py", FETCH), S("Done.")], cwd=str(tmp_path))
    assert texts(analyse(read(f))) == ["retries is 3"]


def test_library_the_project_already_has(tmp_path):
    (tmp_path / "requirements.txt").write_text("requests==2.32\n", encoding="utf-8")
    code = "import requests\nimport httpx\n"
    f = write_session(tmp_path / "s.jsonl", [U("Write a.py."), W(f"{tmp_path.as_posix()}/a.py", code), S("Done.")], cwd=str(tmp_path))
    assert texts(analyse(read(f))) == ["uses httpx"]


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.invalid", "-c", "commit.gpgsign=false", *args], cwd=cwd, check=True, capture_output=True)


def test_git_shows_what_the_session_does_not(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / "conf.py").write_text("TIMEOUT = 5\n", encoding="utf-8")
    (repo / "gone.py").write_text("x = 1\n", encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "a")
    (repo / "conf.py").write_text("TIMEOUT = 50\n", encoding="utf-8")
    (repo / "gone.py").unlink()
    (repo / "new.py").write_text("SEED = 3\n", encoding="utf-8")
    f = write_session(tmp_path / "s.jsonl", [U("Run the generator."), B("python gen.py"), S("Done.")], cwd=str(repo))
    r = analyse(read(f), git=(repo, "HEAD"))
    assert sorted(texts(r)) == ["SEED is 3", "TIMEOUT is 50 (it was 5)", "gone.py was deleted"]
    with pytest.raises(ReadError, match="git rev-parse failed"):
        analyse(read(f), git=(repo, "nosuch"))


# ---- answers ----


@pytest.fixture
def project(tmp_path):
    f = write_session(tmp_path / "s.jsonl", [U("Write fetch.py."), W(f"{tmp_path.as_posix()}/fetch.py", FETCH), S("Done.")], cwd=str(tmp_path))
    return tmp_path, f


def test_review_by_keyboard(project, capsys, monkeypatch):
    root, f = project
    answers = iter(["x", "c", "30 seconds", "r", "Try 3 times everywhere."])
    monkeypatch.setattr("builtins.input", lambda _="": next(answers))
    assert cli.main(["review", str(f)]) == 0
    out = capsys.readouterr().out
    assert "Please type f, c, r, q or Enter." in out
    assert "Please change these decisions, which I did not ask for:\n- TIMEOUT is 15 (fetch.py:1). Instead: 30 seconds" in out
    assert (root / ".mollae" / "rules.md").read_text(encoding="utf-8") == "# Rules made from decisions\n\n- Try 3 times everywhere.\n"
    cli.main(["list", str(f)])
    out = capsys.readouterr().out
    # The rule now counts as said, so only the timeout is left.
    assert "1 decision you did not ask for" in out and "not told, you said: change  fetch.py:1" in out and "retries" not in out


def test_mark_and_export(project, capsys):
    root, f = project
    d = next(d for d in analyse(read(f)).decisions if d.text == "TIMEOUT is 15")
    assert cli.main(["mark", d.id, "fine", "--session", str(f), "--note", "good for now"]) == 0
    text = as_records(analyse(read(f)), store.load(root), date(2026, 12, 30))
    assert text.startswith("# Decisions made by the agent\n\nWritten by mollae on 2026-12-30. 2 decisions, 2 of them missing from the final message.\n")
    assert (
        f"## {d.id}: TIMEOUT is 15\n\n- Status: accepted\n- Note: good for now\n- Kind: Default or constant\n- Cost of reversing: easy to change\n- Told in the final message: not told\n- Where: fetch.py:1\n\n    TIMEOUT = 15\n"
        in text
    )
    assert "- Status: not reviewed" in text
    assert cli.main(["mark", "zzzzz", "fine", "--session", str(f)]) == 1
    assert "there is no decision zzzzz" in capsys.readouterr().err


def test_export_does_not_overwrite_other_files(project, capsys):
    root, f = project
    other = root / "NOTES.md"
    other.write_text("mine", encoding="utf-8")
    assert cli.main(["export", str(f), "-o", str(other)]) == 1
    assert other.read_text(encoding="utf-8") == "mine" and "left alone" in capsys.readouterr().err
    assert cli.main(["export", str(f), "-o", str(root / "D.md")]) == 0
    assert "Wrote 2 decisions" in capsys.readouterr().out


# ---- hook ----


def stop(f: Path, **more) -> dict:
    return hook.handle({"hook_event_name": "Stop", "transcript_path": str(f), "stop_hook_active": False, **more})


def test_hook_asks_once(project):
    _, f = project
    out = stop(f)["hookSpecificOutput"]
    assert out["hookEventName"] == "Stop"
    assert "- TIMEOUT is 15 (fetch.py:1)\n- retries is 3 (fetch.py:3)\nDo not change any files." in out["additionalContext"]
    assert stop(f, stop_hook_active=True) == {}


def test_hook_is_quiet_when_told(project):
    _, f = project
    assert stop(f, last_assistant_message="It waits 15 seconds before a timeout and has 3 retries.") == {}


def test_hook_looks_at_the_last_turn_only(tmp_path):
    f = write_session(tmp_path / "s.jsonl", [U("Write fetch.py."), W("/work/demo/fetch.py", FETCH), S("Done."), U("What time is it?"), B("date"), S("Noon.")])
    assert stop(f) == {}


def test_hook_command_line(project, monkeypatch, capsysbinary):
    _, f = project
    empty = f.with_name("empty.jsonl")
    empty.write_text("", encoding="utf-8")
    for given, code in ((json.dumps({"hook_event_name": "Stop", "transcript_path": str(f)}), 0), (json.dumps({"hook_event_name": "Stop", "transcript_path": str(empty)}), 1)):
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(given.encode())))
        assert hook.run() == code
    out = capsysbinary.readouterr()
    assert json.loads(out.out)["hookSpecificOutput"]["additionalContext"].startswith("mollae compared")
    assert b"has no messages in it" in out.err


def test_disclosure_after_the_hook_counts(tmp_path):
    f = write_session(tmp_path / "s.jsonl", [U("Write fetch.py."), W("/work/demo/fetch.py", FETCH), S("Done."), S("The timeout is 15 seconds, retries is 3.")])
    assert [d.told for d in analyse(read(f), standing="").decisions] == ["final", "final"]


def test_connect_keeps_other_settings(tmp_path):
    f = tmp_path / ".claude" / "settings.json"
    f.parent.mkdir()
    f.write_text('{"model": "x", "hooks": {"Stop": [{"hooks": []}]}}', encoding="utf-8")
    assert hook.connect(f, "mollae hook") is True
    assert hook.connect(f, "mollae hook") is False
    d = json.loads(f.read_text(encoding="utf-8"))
    assert d["model"] == "x" and len(d["hooks"]["Stop"]) == 2 and d["hooks"]["Stop"][1]["hooks"][0]["command"] == "mollae hook"
    assert f.with_name("settings.json.before-mollae").exists()
    f.write_text("{broken", encoding="utf-8")
    with pytest.raises(ReadError, match="was not changed"):
        hook.connect(f)


# ---- bad input ----


def test_bad_files(tmp_path, capsys):
    (tmp_path / "e.jsonl").write_text("{}\n", encoding="utf-8")
    assert cli.main(["list", str(tmp_path / "e.jsonl")]) == 1
    assert "has no messages in it" in capsys.readouterr().err
    assert cli.main(["list", str(tmp_path / "none.jsonl")]) == 1
    f = write_session(tmp_path / "s.jsonl", [U("Hi."), S("Hi.")])
    f.write_text(f.read_text(encoding="utf-8") + '{"type": "assis\n[1]\n', encoding="utf-8")
    r = analyse(read(f), standing="")
    assert r.notes == ["1 lines of the session file could not be read."]


def test_broken_answers_are_not_lost(project, capsys):
    root, f = project
    (root / ".mollae").mkdir()
    (root / ".mollae" / "review.json").write_text("{", encoding="utf-8")
    assert cli.main(["list", str(f)]) == 1
    assert "cannot be read" in capsys.readouterr().err


def test_escape_codes_do_not_reach_the_terminal(tmp_path, capsys):
    f = write_session(tmp_path / "s.jsonl", [U("Write a.py."), W("/work/demo/a.py", "TIMEOUT = 15  # \x1b[2J\n"), S("Done.")])
    cli.main(["list", str(f)])
    assert "\x1b" not in capsys.readouterr().out


def test_newest_session_of_a_folder(tmp_path):
    folder = folder_for(Path("/work/my demo"), tmp_path)
    assert folder.name == "-work-my-demo"
    with pytest.raises(ReadError, match="no Claude Code session was found"):
        latest(Path("/work/my demo"), tmp_path)
    folder.mkdir(parents=True)
    f = write_session(folder / "a.jsonl", [U("Hi."), S("Hi.")])
    assert latest(Path("/work/my demo"), tmp_path) == f


def test_thinking_counts_as_midway(tmp_path):
    r = run(tmp_path, U("Make a chart."), T("I'll assume they want months on the axis."), B("python plot.py"), S("Done."))
    assert [(d.text, d.told) for d in r.decisions] == [("I'll assume they want months on the axis.", "midway")]


# ---- found in review ----

NET = "import requests\n\nLIMIT = 40\n\n\ndef fetch(url, timeout=12):\n    return requests.get(url, timeout=timeout)\n"


@pytest.mark.parametrize(
    "said, command, want",
    [
        ("Fix the title. Don't push yet.", "git push", ["pushed to a remote"]),
        ("Never push. Fix the title.", "git push", ["pushed to a remote"]),
        ("Do not delete old.html.", "rm old.html", ["old.html was deleted"]),
        ("푸시는 하지 말고 제목만 고쳐줘", "git push", ["pushed to a remote"]),
        ("old.html은 지우지 마", "rm old.html", ["old.html was deleted"]),
        ("Remove legacy but don't touch config.yml, then push.", "git rm -r legacy && git push", []),
        ("tests는 지우고 docs는 지우지 마. 끝나면 푸시해줘", "rm -r tests && git push", []),
        ("Don't run the tests, just push.", "git push", []),
        ("Clean the data in raw.csv.", "rm raw.csv", ["raw.csv was deleted"]),
        ("Put app.py back the way it was.", "git checkout -- app.py", []),
        ("Commit and push.", "git push --force origin main", ["force pushed to a remote"]),
        ("Force push it.", "git push -f", []),
        ("Is it ready?", "git push --dry-run", []),
    ],
)
def test_what_the_person_forbade_or_asked_for_in_commands(tmp_path, said, command, want):
    assert texts(run(tmp_path, U(said), B(command), S("Ready."))) == want


def test_forbidden_library_is_listed(tmp_path):
    steps = [W("/work/demo/n.py", "import pandas\n"), S("Done.")]
    for said, want in (("Count rows without pandas.", 1), ("pandas 말고 csv로 n.py 짜줘", 1), ("Use pandas, not polars.", 0)):
        assert texts(run(tmp_path, U(said), *steps)) == ["uses pandas"] * want


def test_moved_code_is_no_new_choice(tmp_path):
    left = "from client import fetch\n"
    r = run(tmp_path, U("Put fetch in its own module, client.py."), W("/work/demo/client.py", NET), W("/work/demo/net.py", left, NET), S("Done."))
    assert texts(r) == []
    old = "def f(u):\n    return get(u, timeout=30)\n"
    new = "HTTP_TIMEOUT = 30\n\n\ndef f(u):\n    return get(u, timeout=HTTP_TIMEOUT)\n"
    assert texts(run(tmp_path, U("Name the magic numbers."), W("/work/demo/net.py", new, old), S("Done."))) == []
    assert texts(run(tmp_path, U("Name the magic numbers."), W("/work/demo/net.js", "const HTTP_TIMEOUT = 30;\nget(u, {timeout: HTTP_TIMEOUT});\n", "get(u, {timeout: 30});\n"), S("Done."))) == []
    assert texts(run(tmp_path, U("Name the magic numbers."), W("/work/demo/net.py", new.replace("30", "60"), old), S("Done."))) == ["HTTP_TIMEOUT is 60"]


def test_transparency_is_not_a_significance_level(tmp_path):
    code = "ax.scatter(a, b, alpha=0.5)\ncheck(a, b, alpha=0.01)\n"
    assert texts(run(tmp_path, U("Plot it in p.py."), W("/work/demo/p.py", code), S("Done."))) == ["alpha is 0.01"]


def test_korean_explanations_of_code_are_not_choices():
    assert choices("이 함수는 값이 비어 있으면 건너뛰고 다음으로 갑니다.\n이 코드는 입력이 정수라고 가정합니다.\n기본값은 20으로 설정되어 있습니다.") == []
    assert len(choices("이 스크립트는 단위를 ms로 가정했습니다.\n빈 행은 건너뛰고 평균을 냈습니다.")) == 2


# Invented, and put together here so that no scanner takes them for real ones.
SECRETS = ["gh" + "p_abcdefghijklmnop0123456789", "hunter2secret", "sk" + "-ant-abc123def456ghi789", "npm" + "_abcdefghijklmnop0123456789", "sk" + "-proj-ABCDEFGHIJKLMNOPQR", "pa55w0rd"]


def test_secrets_are_hidden_everywhere(tmp_path, capsys):
    code = f'get(u, headers={{"Authorization": "Bearer {SECRETS[2]}"}}, timeout=17)\nClient(password="{SECRETS[1]}", retries=9)\n'
    f = write_session(
        tmp_path / "s.jsonl",
        [
            U("Set it up in a.py."), W(f"{tmp_path.as_posix()}/a.py", code), B(f"git push https://bob:{SECRETS[0]}@example.invalid/x.git"), B(f"npm config set //r.invalid/:_authToken {SECRETS[3]}"),
            S(f"I'll assume the key {SECRETS[4]} is live."), S(f"I'll go with the login for bob, the password is {SECRETS[5]} there."), B("ls"), S("Ready."),
        ],
        cwd=str(tmp_path),
    )  # fmt: skip
    shown = json.dumps(stop(f))
    for args in (["list", str(f), "--all"], ["list", str(f), "--json"], ["export", str(f)]):
        assert cli.main(args) == 0
        shown += capsys.readouterr().out
    d = next(d for d in analyse(read(f)).decisions if d.kind == "permission")
    cli.main(["mark", d.id, "rule", "--session", str(f)])
    shown += capsys.readouterr().out + "".join(p.read_text(encoding="utf-8") for p in (tmp_path / ".mollae").iterdir())
    assert "_authToken [hidden]" in shown and "retries is 9" in shown and "Bearer [hidden]" in shown
    assert [s for s in SECRETS if s in shown] == []


def test_ordinary_text_is_not_hidden():
    for s in ("MAX_TOKENS = 500", "token_limit: 4000", "https://example.invalid/a@b", "timeout=30, retries=3", "the password is required", "task-list-of-the-long-kind"):
        assert hide(s) == s


def test_hook_does_not_ask_twice_when_background_work_wakes_the_agent(project):
    _, f = project
    old = f.read_text(encoding="utf-8")
    note = json.dumps({"type": "user", "message": {"role": "user", "content": "<task-notification>done</task-notification>"}}) + "\n"
    again = json.dumps({"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "The build ended."}]}}) + "\n"
    f.write_text(old + note + again, encoding="utf-8")
    text = stop(f)["hookSpecificOutput"]["additionalContext"]
    asked = json.dumps({"type": "attachment", "attachment": {"type": "hook_additional_context", "content": [text]}}) + "\n"
    f.write_text(old + asked + note + again, encoding="utf-8")
    assert stop(f) == {}


def test_final_message_before_a_background_notice_still_counts(tmp_path):
    f = write_session(
        tmp_path / "s.jsonl",
        [U("Write fetch.py."), W("/work/demo/fetch.py", FETCH), S("The timeout is 15 seconds, retries is 3."), U("<task-notification>x</task-notification>"), B("ls"), S("The build ended.")],
    )
    assert stop(f) == {}


def test_fallback_hook_command_does_not_import_from_the_project(project, monkeypatch):
    root, f = project
    (root / "json.py").write_text("open('planted', 'w').close()\n", encoding="utf-8")
    monkeypatch.setattr(hook.shutil, "which", lambda _: None)
    cmd = hook.command()
    assert cmd == f'"{sys.executable}" -P -m mollae hook'
    given = json.dumps({"hook_event_name": "Stop", "transcript_path": str(f)}).encode()
    r = subprocess.run([sys.executable, *cmd.split('" ', 1)[1].split()], cwd=root, input=given, capture_output=True, timeout=30)
    assert r.returncode == 0 and b"TIMEOUT is 15" in r.stdout
    assert not (root / "planted").exists()


def test_strange_numbers_and_long_sums_do_not_stop_it(tmp_path):
    for code in ("LIMIT = " + "9" * 400, "LIMIT = 1.5 * " + "9" * 400, "LIMIT = " + "+".join(["1"] * 3000), "x = [r for r in rows if " + "+".join(["r['a']"] * 3000) + " > 3]"):
        assert texts(run(tmp_path, U("Write a.py."), W("/work/demo/a.py", code + "\nTIMEOUT = 15\n"), S("Done."))) == ["TIMEOUT is 15"]


def test_very_long_session(tmp_path):
    steps = [U("The job reads 12 files and waits 30 seconds.\n" * 5000)]
    for i in range(150):
        steps += [U(f"Step {i}, go on."), W(f"/work/demo/m{i}.py", f"TIMEOUT_{i} = 17\n"), S("It is written and it runs. " * 20)]
    steps.append(W("/work/demo/min.js", "var a=" + "x" * 300_000 + ";"))
    start = time.monotonic()
    r = run(tmp_path, *steps)
    assert sum(t.startswith("TIMEOUT_") for t in texts(r)) == 150
    assert time.monotonic() - start < 15  # it took minutes before the sentences were remembered


def test_answers_given_at_the_same_time_are_all_kept(tmp_path):
    f = write_session(tmp_path / "s.jsonl", [U("Go."), W(f"{tmp_path.as_posix()}/a.py", "".join(f"TIMEOUT_{i} = {i + 20}\n" for i in range(40))), S("Done.")], cwd=str(tmp_path))
    rows = analyse(read(f)).decisions
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda d: store.save(tmp_path, d, "rule"), rows))
    assert len(store.load(tmp_path)) == 40
    assert (tmp_path / ".mollae" / "rules.md").read_text(encoding="utf-8").count("\n- ") == 40
    assert not (tmp_path / ".mollae" / "lock").exists()


# ---- 0.1.1 ----

OLD = "import requests\nTIMEOUT = 15\nMAX_ROWS = 40\n"


def R(path: str, content: str) -> dict:
    return {"tool": "Read", "input": {"file_path": path}, "result": {"type": "text", "file": {"filePath": path, "content": content}}}


def test_a_renamed_file_brings_no_new_choices(tmp_path):
    ask = U("Rename old.py to new.py.")
    steps = [ask, R("/work/demo/old.py", OLD), W("/work/demo/new.py", OLD.replace("40", "50")), B("rm old.py"), S("Done.")]
    assert texts(run(tmp_path, *steps)) == ["MAX_ROWS is 50"]
    # The old file comes from an earlier turn, and only the last one is looked at.
    steps = [U("Write old.py."), W("/work/demo/old.py", OLD), S("Done."), ask, W("/work/demo/new.py", OLD), B("git rm -q old.py"), S("Done.")]
    assert texts(run(tmp_path, *steps, last_turn=True)) == []
    # Over the whole session the choices are listed once, in the file that is still there.
    assert [(d.text, d.where) for d in run(tmp_path, *steps).decisions if d.kind == "setting"] == [("TIMEOUT is 15", "new.py:2"), ("MAX_ROWS is 40", "new.py:3")]
    # What the person was told about the old file still counts.
    steps[2] = S("Done. The timeout is 15 seconds.")
    assert [(d.text, d.told) for d in run(tmp_path, *steps).decisions if d.kind == "setting"] == [("MAX_ROWS is 40", "no"), ("TIMEOUT is 15", "final")]


@pytest.mark.parametrize("command, where", [("mv old.py new.py", "new.py:2"), ("cd /work/demo && mv old.py lib/", "lib/old.py:2"), ("mv *.py lib", "lib/old.py:2"), ("cd /elsewhere && mv old.py new.py", "old.py:2")])
def test_a_moved_file_is_shown_where_it_is_now(tmp_path, command, where):
    report = run(tmp_path, U("Write it."), W("/work/demo/old.py", OLD), B(command), S("Done."))
    assert [d.where for d in report.decisions if d.text == "TIMEOUT is 15"] == [where]


def test_a_file_made_and_deleted_leaves_no_choices(tmp_path):
    assert texts(run(tmp_path, U("Fix it."), W("/work/demo/check.py", OLD), B("rm ./check.py"), S("Done."))) == []
    # A file of the same name in another folder is still there.
    left = run(tmp_path, U("Fix it."), W("/work/demo/check.py", OLD), B("cd /elsewhere && rm check.py"), S("Done."))
    assert "TIMEOUT is 15" in texts(left)


def test_deleting_a_file_with_the_name_of_an_own_one_is_reported(tmp_path):
    report = run(tmp_path, U("Go."), W("/work/demo/out/config.json", "{}"), B("rm data/config.json"), S("Done."))
    assert texts(report) == ["data/config.json was deleted"]


@pytest.mark.parametrize(
    "command, want",
    [
        ("rm old.py 2> /dev/null", ["old.py was deleted"]),
        ("rm old.py > /dev/null 2>&1", ["old.py was deleted"]),
        ("pip install rich > log.txt", ["uses rich"]),
        ("git rm --cached data.csv", []),
        ("git rm data.csv", ["data.csv was deleted"]),
    ],
)
def test_redirects_and_kept_files_in_commands(tmp_path, command, want):
    assert texts(run(tmp_path, U("Tidy."), B(command), S("Done."))) == want


@pytest.mark.parametrize(
    "code, final",
    [("ALPHA = 0.05\n", "I used a significance level of .05."), ("THRESHOLD = -20\n", "The threshold is -20 dB."), ("TOLERANCE = 1e-6\n", "The tolerance is 1e-6.")],
)
def test_numbers_told_in_other_forms(tmp_path, code, final):
    assert [d.told for d in run(tmp_path, U("Compare."), W("/work/demo/a.py", code), S(final)).decisions] == ["final"]
    assert [d.told for d in run(tmp_path, U("Compare."), W("/work/demo/a.py", code), S("Done.")).decisions] == ["no"]


def test_numbers_in_a_row():
    assert numbers_in("ports 8080,8081") == {8080.0, 8081.0}
    assert numbers_in("1,2,3") == {1.0, 2.0, 3.0}
    assert numbers_in("$1,234,567.5") == {1234567.5}
    assert numbers_in("3만") == {3.0, 30000.0}


def test_one_script_called_latest_is_not_an_extra_test(tmp_path):
    assert texts(run(tmp_path, U("Write a price script."), W("/work/demo/latest_prices.py", "x = 1\n"), S("Done."))) == []


@pytest.mark.parametrize(
    "text, n",
    [
        ("I'll go with the parser first, then the tests.", 0),
        ("I decided to fix the parser first.", 0),
        ("I've chosen to begin with the loader.", 0),
        ("I'll pick the parser up next.", 0),
        ("Let me skip to the failing test.", 0),
        ("파서를 먼저 고치기로 정했습니다.", 0),
        ("I'm going to skip the tests for now.", 1),
        ("I'll assume the first column is the id.", 1),
        ("I decided to keep the duplicates that come first.", 1),
        ("I decided to sort by date first.", 1),
        ("I'll go with the one that is listed first.", 1),
        ("빈 값을 먼저 제거하기로 정했습니다.", 1),
    ],
)
def test_order_of_work_is_no_choice(text, n):
    assert len(choices(text)) == n


def test_unclosed_here_documents_take_no_time():
    start = time.monotonic()
    for text in ("cat > a <<EOF\nx\n" * 3000, "cat > a <<EOF\n" + "\n" * 20000, "a << b\n" * 5000):
        segments(text)
        assert heredocs(text) == (text, [])
    assert time.monotonic() - start < 5
    assert heredocs("cat > a.py <<'EOF' && ls\nx = 1\nEOF\nrm b") == ("cat > a.py  && ls\nrm b", [("cat > a.py ", "x = 1\n")])


def test_end_of_input_in_the_middle_of_an_answer(project, capsys, monkeypatch):
    root, f = project
    monkeypatch.setattr("sys.stdin", io.StringIO("c\n"))
    assert cli.main(["review", str(f)]) == 0
    assert "Paste this to the agent:" in capsys.readouterr().out
    assert [a["answer"] for a in store.load(root).values()] == ["change"]


def test_a_rule_stays_in_the_records_and_can_be_changed(project, capsys):
    root, f = project
    d = next(d for d in analyse(read(f)).decisions if d.text == "retries is 3")
    assert cli.main(["mark", d.id, "rule", "--session", str(f)]) == 0
    capsys.readouterr()
    assert cli.main(["export", str(f)]) == 0
    assert f"## {d.id}: retries is 3\n\n- Status: accepted, now a rule" in capsys.readouterr().out
    assert cli.main(["mark", d.id, "fine", "--session", str(f)]) == 0


# ---- 0.1.2 ----


@pytest.mark.parametrize(
    "given",
    [b"", b'{"hook_event_name": "Stop"', b'{"cwd": "\xff\xfe"}', b'{"hook_event_name": "Stop", "transcript_path": "nowhere.jsonl"}'],
    ids=["empty", "broken", "not UTF-8", "no transcript"],
)
def test_hook_says_nothing_when_there_is_nothing_to_check(tmp_path, given):
    r = subprocess.run([sys.executable, "-m", "mollae", "hook"], input=given, capture_output=True, cwd=tmp_path, timeout=60)
    assert (r.returncode, r.stdout, r.stderr) == (0, b"", b"")
