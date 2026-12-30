# mollae

Lists the decisions a coding agent made without asking you, and whether its final message told you.

You ask for a script. The agent also picks a timeout, drops the rows with blank values, adds a library and deletes an old file. The final message says "done". Research on underspecified requests describes the first half of this: agents make unwarranted assumptions instead of asking, and models have trouble telling a complete request from an incomplete one ([Ambig-SWE, arXiv 2502.13069](https://arxiv.org/abs/2502.13069)). mollae deals with the second half, finding out afterwards what was decided for you.

mollae (몰래) is Korean for "without telling anyone". It reads the Claude Code session file on your machine. It uses no model and sends nothing anywhere.

```text
$ mollae list examples/session.jsonl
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
```

That session is invented. The person had asked for a 200 ms lower limit, so the 200 ms constant is not listed. The agent did mention scipy at the end, so it is counted as told.

[한국어 안내](https://github.com/hyeonjoong/mollae/blob/main/README.ko.md) | [Design notes (Korean)](https://github.com/hyeonjoong/mollae/blob/main/docs/planning.ko.md)

## Start

```bash
pip install git+https://github.com/hyeonjoong/mollae
```

In the folder where you used Claude Code:

```bash
mollae list
```

This reads the newest session of that folder. You can also give a session file.

- `mollae review` goes through the list. Mark each decision as fine, change, or make it a rule. At the end it prints a message you can paste to the agent for the ones to change.
- `mollae mark ID fine` does the same for one decision without questions.
- `mollae export -o DECISIONS.md` writes Markdown decision records with your answers.
- `mollae list --json` is for other programs.
- `mollae list --base main` also looks at files that differ from a git commit, for changes made by scripts that the session does not show.

Answers are kept in `.mollae/` in the project folder. Rules go to `.mollae/rules.md`, and mollae treats them, `CLAUDE.md` and `AGENTS.md` as things you said. The agent only sees the rules if you add the line `@.mollae/rules.md` to `CLAUDE.md`.

## Ask the agent to tell you

```bash
mollae connect
```

This adds a Stop hook to `.claude/settings.json` in the current folder and keeps a copy of the old file. When the agent finishes and has left something out, the hook asks it once to list those choices with a reason. It looks only at the work since your last message.

The agent's answer then becomes its last message. With `claude -p`, the printed result is that list and not the original report, so leave the hook out of scripts that read the result.

## How it works

1. It collects what changed: files written and edited, and commands that succeeded. Python is compared as a syntax tree. Other languages and settings files go through narrower rules for named numbers, imports and versions.
2. It looks for deletions, rules that leave data out, permission changes, pushes, public names (options, web addresses, output files, tables), libraries, versions, defaults and constants, extra files, and sentences such as "I'll assume" in the messages and, when the file has it, the thinking. English and Korean.
3. It drops what you stated, unless the sentence forbids it ("don't push yet"). A number counts as stated when the same number appears near the same subject, with units converted. "Download the 10 files" does not cover a timeout of 10.
4. It checks the final message of each turn in the same way: told, mentioned without the value, said midway only, or not told.
5. It sorts by how costly the choice is to reverse. The three levels are fixed per kind, not measured.

## What was tested

Labelled sets, all invented. The author of the tool wrote and labelled A and B, so they say how the rules behave on cases the author thought of. A reviewer (another AI agent) wrote C before seeing the rules for changes or the other sets. No set comes from real sessions, and all are small, so do not expect these rates in yours.

| set | cases | right of those listed | found of those labelled |
|---|---|---|---|
| A, used to write the rules, now | 40 | 37 of 37 | 37 of 37 |
| B, written after the rules, first run | 20 | 24 of 27 | 24 of 31 |
| B, after fixing what it showed | 20 | 25 of 25 | 25 of 31 |
| C, by a reviewer, first run | 20 | 5 of 8 | 5 of 6 |
| C, after fixing what it showed | 20 | 5 of 6 | 5 of 6 |

Only the two first runs were made on cases the rules had not been adjusted to. The other lines were tuned on. Told or not told was right for 23 of the 24 on the first run of B. C is mostly ordinary work where nothing should be listed, and its labels cover only choices the final message left out: 17 of its 20 sessions gave the expected list on the first run. The first runs were made with earlier rules, so the repository cannot repeat them. `python tests/score.py -v` prints the current numbers and every miss.

The reviewer then wrote sessions aimed at weak places. These showed worse mistakes than the sets did: a push or deletion the person had forbidden counted as asked for, a force push looked like a push, and moved code was listed as new choices. They were fixed and are now tests.

Real runs. Claude Haiku got two vague tasks, a group comparison on a small data file and a downloader, each once without and once with the hook.

| task | hook | listed | not in the first final message | after the hook |
|---|---|---|---|---|
| comparison | no | 2 | 1 | |
| downloader | no | 11 | 2 | |
| comparison | yes | 5 | 2 | 0 |
| downloader | yes | 11 | 5 | 0 |

- Haiku told more than expected. Without the hook, it had already told 10 of the 13 listed decisions, and in both runs it added its own section of choices to check.
- In the first comparison it left out the significance level. It also required two tests to agree before calling the groups different, did not say so, and mollae missed that too.
- It disclosed things mollae does not find, such as keeping a duplicated id and excluding two suspicious values held in a named set.
- These four runs also exposed mistakes in mollae, which were fixed before the table was made. With the hook as it was then, one of the three choices it asked about in the comparison had already been told. The hook hands the agent the list of what is missing, so the zeros in the last column are no surprise. Four runs show that the hook works, not how much it helps in general.

## Limits

- An empty list is no proof that nothing was decided. Choices of method, model, algorithm, wording and structure are mostly invisible to it, unless the agent says so in words it knows.
- Common forms of keys, tokens and passwords are shown as `[hidden]`. A secret in another form is shown as it stands in the code, so look before you share a list or commit `.mollae/`.
- It matches words and numbers. It can call something told when the message has the same number near the same subject for another reason, and it can miss a paraphrase.
- A command that ended with an error is not read, even if part of it ran. A deletion in `rm old.py && pytest` is missed when the tests fail.
- Work done by subagents is stored in other files and is not read. Neither are PowerShell commands or notebooks written as whole files.
- Thinking is often empty in session files, so choices made only there are often lost.
- The session file format is internal to Claude Code and may change.

## Similar tools

[Grepathy](https://github.com/evansjp/grepathy) writes decisions, including ones it marks as agent-initiated, into the repository for reviewers and later agents. [trajectory](https://github.com/nishantmodak/trajectory-ai) makes a decision log for a pull request with the Claude API. [Latent Assumption Coder](https://github.com/Gad-MA/Latent-Assumption-Coder) has a model judge an agent's reasoning trace. [Who Decided](https://github.com/Pablo-aps/who-decided) is a skill that looks for open decisions before the work starts. Grepathy also marks what was not in your plan or prompts. mollae adds the comparison with the final message, and works by fixed rules without a model. That makes it quick and repeatable, and blind to much that a model would notice.

## Development

```bash
pip install -e ".[test]"
```

```bash
pytest -n auto
```

No dependencies. MIT license.
