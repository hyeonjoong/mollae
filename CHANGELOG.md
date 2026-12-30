# Changelog

## 0.1.2 (2026-12-30)

- The Stop hook ended with an error message when its input was empty, broken or not UTF-8, or when the session file did not exist. It now lets the agent stop and says nothing.

## 0.1.1 (2026-12-30)

Wrong results that were fixed:

- `rm data/config.json` was not reported when the agent had made another file called `config.json` in a different folder.
- `rm old.py 2> /dev/null` reported /dev/null as deleted, `pip install rich > log.txt` reported log.txt as a library, and `git rm --cached`, which keeps the file, was reported as a deletion.
- A renamed file brought its old constants, defaults and libraries back as new choices, and a file made and deleted again kept its choices in the list. mollae now follows `mv`, `git mv`, `rm` and `git rm`. For a file written anew under another name it needs to have seen the old text in the session.
- A choice told as `.05`, `-20` or `1e-6` counted as not told, and `8080,8081` was read as one number.
- Remarks about the order of work ("I'll go with the parser first") were listed as decisions.
- A single script with a name such as `latest_prices.py` was listed as an extra test file.
- `mollae export` lost the decisions that had become rules, and `mollae mark` could not change them any more.

Also fixed: a command with thousands of unclosed here-documents took many seconds to read, and Ctrl-D while typing a note in `mollae review` ended in a traceback and lost the answer.

## 0.1.0 (2026-12-30)

First release: a list of decisions from a Claude Code session, compared with what the person said and what the final message told, ranked by cost of reversal. Review with fine, change or rule, Markdown decision records, JSON, comparison with a git commit, and a Stop hook that asks for disclosure once.
