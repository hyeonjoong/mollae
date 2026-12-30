"""Build invented Claude Code session files, so that tests go through the real reader."""

from __future__ import annotations

import json
from pathlib import Path


def W(path: str, content: str, old: str | None = None) -> dict:
    result = {"type": "update" if old is not None else "create", "filePath": path, "content": content, "originalFile": old}
    return {"tool": "Write", "input": {"file_path": path, "content": content}, "result": result}


def E(path: str, whole: str | None, old: str, new: str) -> dict:
    result = {"filePath": path, "oldString": old, "newString": new, "originalFile": whole}
    return {"tool": "Edit", "input": {"file_path": path, "old_string": old, "new_string": new}, "result": result}


def B(command: str, failed: bool = False) -> dict:
    return {"tool": "Bash", "input": {"command": command}, "result": {"stdout": "", "stderr": ""}, "failed": failed}


def S(text: str) -> dict:
    return {"say": text}


def T(text: str) -> dict:
    return {"think": text}


def U(text: str) -> dict:
    return {"user": text}


def ASK(question: str, answer: str) -> dict:
    shown = f'User has answered your questions: "{question}"="{answer}".'
    return {"tool": "AskUserQuestion", "input": {"questions": [{"question": question}]}, "result": {"answers": {question: answer}}, "shown": shown}


def write_session(file: Path, steps: list[dict], cwd: str = "/work/demo") -> Path:
    rows = [{"type": "mode", "mode": "normal"}]
    for i, s in enumerate(steps):
        if "user" in s:
            rows.append({"type": "user", "cwd": cwd, "message": {"role": "user", "content": s["user"]}})
        elif "say" in s:
            rows.append({"type": "assistant", "cwd": cwd, "message": {"role": "assistant", "content": [{"type": "text", "text": s["say"]}]}})
        elif "think" in s:
            rows.append({"type": "assistant", "cwd": cwd, "message": {"role": "assistant", "content": [{"type": "thinking", "thinking": s["think"]}]}})
        else:
            use = {"type": "tool_use", "id": f"t{i}", "name": s["tool"], "input": s["input"]}
            rows.append({"type": "assistant", "cwd": cwd, "message": {"role": "assistant", "content": [use]}})
            back = {"type": "tool_result", "tool_use_id": f"t{i}", "content": s.get("shown", "ok"), "is_error": s.get("failed", False)}
            rows.append({"type": "user", "cwd": cwd, "message": {"role": "user", "content": [back]}, "toolUseResult": s["result"]})
    file.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    return file
