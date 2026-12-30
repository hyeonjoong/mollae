"""Find choices in what the agent changed. Python is read as a syntax tree, everything else by narrow rules."""

from __future__ import annotations

import ast
import hashlib
import json
import re
import sys
import textwrap
import tomllib
import warnings
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from fnmatch import fnmatch
from pathlib import PurePosixPath
from posixpath import join, normpath

from .match import SORTS, Topic, canonical, concept_of
from .transcript import heredocs

HARD, MEDIUM, EASY = 3, 2, 1


@dataclass
class Decision:
    kind: str
    text: str  # one line a person can accept or question
    cost: int
    where: str = ""
    quote: str = ""
    topic: Topic = field(default_factory=Topic)
    told: str = "no"  # final, partly, midway or no
    own_words: str = ""  # what the agent said about it before the final message
    turn: int = 0

    @property
    def id(self) -> str:
        file = self.where.rsplit(":", 1)[0]
        return hashlib.sha1(f"{self.kind}|{file}|{self.text}".encode()).hexdigest()[:5]

    def as_dict(self) -> dict:
        d = {"id": self.id, **asdict(self)}
        d.pop("topic")
        return d


def num(v: float) -> str:
    return f"{v:,}" if isinstance(v, int) and abs(v) >= 10000 else f"{v}"


def base(path: str) -> str:
    return PurePosixPath(path.replace("\\", "/")).name


def is_test(path: str) -> bool:
    p = path.replace("\\", "/").lower()
    return bool(re.search(r"(?:^|/)(?:tests?|__tests__|spec)/|(?:^|/)test_[^/]*$|_test\.\w+$|\.(?:test|spec)\.\w+$|(?:^|/)conftest\.py$", p))


# ---- Python ----


def fold(node: ast.AST | None) -> int | float | None:
    """The number a literal expression such as 5 * 1024 * 1024 stands for."""
    if isinstance(node, ast.Constant) and isinstance(node.value, int | float) and not isinstance(node.value, bool):
        return node.value if abs(node.value) < 1e300 else None
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        v = fold(node.operand)
        return None if v is None else -v
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult | ast.Add | ast.Sub | ast.Div):
        a, b = fold(node.left), fold(node.right)
        if a is None or b is None or (isinstance(node.op, ast.Div) and b == 0):
            return None
        return {ast.Mult: lambda: a * b, ast.Add: lambda: a + b, ast.Sub: lambda: a - b, ast.Div: lambda: a / b}[type(node.op)]()
    return None


def string(node: ast.AST | None) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Attribute):
        return f"{dotted(node.value)}.{node.attr}"
    return node.id if isinstance(node, ast.Name) else ""


UNIT_NAMES = {"second", "seconds", "minute", "minutes", "hour", "hours", "day", "days", "week", "year", "ms", "byte", "bytes", "kb", "mb", "gb", "bits"}
SEEDERS = {
    "random.seed",
    "np.random.seed",
    "numpy.random.seed",
    "np.random.default_rng",
    "numpy.random.default_rng",
    "random.Random",
    "torch.manual_seed",
    "tf.random.set_seed",
    "default_rng",
    "set_seed",
}
PLOTS = {"plot", "scatter", "hist", "bar", "barh", "fill_between", "axvline", "axhline", "axvspan", "axhspan", "grid", "legend", "imshow", "errorbar", "step", "text", "hexbin", "contourf"}
ROUTES = {"get", "post", "put", "patch", "delete", "route", "websocket"}


def plain(name: str, value: float, concept: str) -> bool:
    """Values nobody would question: 0 and 1, read buffers, and facts such as SECONDS_PER_DAY or HTTP_NOT_FOUND."""
    if value in (0, 1, -1) and concept not in ("seed", "retries"):
        return True
    if re.fullmatch(r"(?:\w+_)?(?:chunk|buffer|block|buf)_?size", name, re.I) and value % 4096 == 0:
        return True  # how many bytes to read at a time
    left, _, right = name.lower().partition("_per_")
    return (bool(right) and left.split("_")[-1] in UNIT_NAMES and right in UNIT_NAMES) or (not concept and name.upper().startswith(("HTTP_", "STATUS_")))


class Python:
    """Everything of interest in one version of a Python file, keyed so that two versions can be compared."""

    def __init__(self, tree: ast.Module, path: str, source: str):
        self.path, self.lines = path, source.splitlines()
        self.found: dict[tuple, Decision] = {}
        self.imports: dict[str, int] = {}
        self.public: dict[str, tuple[str, int]] = {}
        self.flags: list[tuple[str, int, set[str]]] = []
        self.env: list[tuple[str, int, set[str]]] = []
        self.parents = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
        self.fields = self._fields(tree)
        self._public(tree)
        for node in ast.walk(tree):
            self._visit(node)

    def quote(self, line: int) -> str:
        return self.lines[line - 1].strip()[:140] if 0 < line <= len(self.lines) else ""

    def add(self, key: tuple, d: Decision, line: int) -> None:
        d.where, d.quote = f"{self.path}:{line}", d.quote or self.quote(line)
        self.found.setdefault(key, d)

    def setting(self, name: str, node: ast.AST | None, line: int, always: bool = False) -> None:
        value, concept = fold(node), concept_of(name)
        if value is None or not (concept or always) or plain(name, value, concept):
            return
        cost = MEDIUM if concept in ("seed", "threshold", "sample size", "port") else EASY
        shown = name.lstrip("-")
        self.add(("setting", shown.lower(), value), Decision("setting", f"{shown} is {num(value)}", cost, topic=Topic({shown, name}, {round(float(value), 9)}, concept)), line)

    @staticmethod
    def _field(node: ast.AST) -> str | None:
        """The column a value comes from: row["age"], row.get("age"), df["age"] or float(row["age"])."""
        if isinstance(node, ast.Subscript):
            return string(node.slice)
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute) and node.func.attr == "get" and node.args:
                return string(node.args[0])
            if isinstance(node.func, ast.Attribute) and node.func.attr in ("strip", "lower", "upper", "str", "between", "isin"):
                return Python._field(node.func.value)
            if isinstance(node.func, ast.Name) and node.func.id in ("float", "int", "str", "len", "abs") and node.args:
                return Python._field(node.args[0])
        if isinstance(node, ast.Attribute) and node.attr == "str":
            return Python._field(node.value)
        return None

    def _fields(self, tree: ast.Module) -> dict[str, str]:
        out = {}
        for n in ast.walk(tree):
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) and (f := self._field(n.value)):
                out[n.targets[0].id] = f
        return out

    def column(self, node: ast.AST) -> str | None:
        return (
            self._field(node)
            or (self.fields.get(node.id) if isinstance(node, ast.Name) else None)
            or (self.column(node.args[0]) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.args else None)
        )

    def _public(self, tree: ast.Module) -> None:
        for n in tree.body:
            if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) and not n.name.startswith("_"):
                self.public[n.name] = (f"{n.name}({', '.join(a.arg for a in [*n.args.posonlyargs, *n.args.args, *n.args.kwonlyargs])})", n.lineno)
            elif isinstance(n, ast.ClassDef) and not n.name.startswith("_"):
                self.public[n.name] = (f"class {n.name}", n.lineno)

    def exclusion(self, test: ast.AST, line: int, keeps: bool) -> None:
        """A condition on a column that decides which rows count."""
        names: set[str] = set()
        numbers: set[float] = set()
        blank = False
        for n in ast.walk(test):
            if isinstance(n, ast.Compare) and len(n.comparators) >= 1:
                sides = [n.left, *n.comparators]
                cols = [c for x in sides if (c := self.column(x))]
                vals = [v for x in sides if (v := fold(x)) is not None]
                if cols and any(isinstance(o, ast.Lt | ast.LtE | ast.Gt | ast.GtE) for o in n.ops) and vals:
                    names |= set(cols)
                    numbers |= {round(float(v), 9) for v in vals}
                elif cols and any(string(x) == "" or (isinstance(x, ast.Constant) and x.value is None) for x in sides):
                    # Keeping rows that are blank, for example to count them, leaves nothing out.
                    if isinstance(n.ops[0], ast.IsNot | ast.NotEq) == keeps:
                        names |= set(cols)
                        blank = True
            elif not keeps and isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not) and (c := self.column(n.operand)):
                names.add(c)
                blank = True
        if keeps and not numbers and (c := self.column(test)):
            names, blank = {c}, True
        if not names:
            return
        cols = ", ".join(sorted(names))
        cond = " ".join(ast.unparse(test).split())[:90]
        if numbers:
            text = f"rows are kept only if {cond}" if keeps else f"rows are left out if {cond}"
            self.add(("data", cond, keeps), Decision("data", text, HARD, topic=Topic(names, numbers, sort="value", needs="exclude")), line)
        elif blank:
            self.add(("data", "blank", cols), Decision("data", f"rows with no {cols} are left out", HARD, topic=Topic(names, sort="blank", needs="exclude")), line)

    def _visit(self, n: ast.AST) -> None:
        if isinstance(n, ast.Import):
            for a in n.names:
                self.imports.setdefault(a.name.split(".")[0], n.lineno)
        elif isinstance(n, ast.ImportFrom) and not n.level and n.module:
            self.imports.setdefault(n.module.split(".")[0], n.lineno)
        elif isinstance(n, ast.Assign | ast.AnnAssign):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            for t in targets:
                if isinstance(t, ast.Name):
                    outer = isinstance(self.parents.get(n), ast.Module | ast.ClassDef)
                    if outer or t.id.isupper():
                        self.setting(t.id, n.value, n.lineno)
        elif isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef):
            args = [*n.args.posonlyargs, *n.args.args]
            pairs = [*zip(args[len(args) - len(n.args.defaults) :], n.args.defaults, strict=True), *zip(n.args.kwonlyargs, n.args.kw_defaults, strict=True)]
            for a, default in pairs:
                if default is not None:
                    self.setting(a.arg, default, default.lineno)
            for d in n.decorator_list:
                if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr in ROUTES and d.args and (r := string(d.args[0])) and r.startswith("/"):
                    self.add(("route", d.func.attr, r), Decision("name", f"web address {d.func.attr.upper()} {r}", MEDIUM, topic=Topic({r, r.strip("/")} - {""})), d.lineno)
        elif isinstance(n, ast.If) and n.body and isinstance(n.body[-1], ast.Continue):
            self.exclusion(n.test, n.lineno, keeps=False)
        elif isinstance(n, ast.comprehension):
            for t in n.ifs:
                self.exclusion(t, t.lineno, keeps=True)
        elif isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Compare | ast.BinOp | ast.BoolOp):
            self.exclusion(n.slice, n.lineno, keeps=True)
        elif isinstance(n, ast.ExceptHandler) and n.body and isinstance(n.body[-1], ast.Continue):
            what = ast.unparse(n.type) if n.type else "any error"
            if any(w in what for w in ("ValueError", "KeyError", "TypeError", "Exception", "any error", "JSONDecodeError")):
                self.add(("data", "bad", what), Decision("data", f"items that raise {what} are left out", HARD, topic=Topic({what}, sort="bad", needs="exclude")), n.lineno)
        elif isinstance(n, ast.Call):
            self._call(n)

    def _call(self, n: ast.Call) -> None:
        name = dotted(n.func)
        attr = n.func.attr if isinstance(n.func, ast.Attribute) else name
        kw = {k.arg: k.value for k in n.keywords if k.arg}
        if attr == "add_argument":
            flags = [s for a in n.args if (s := string(a))]
            if flags:
                longest, line = max(flags, key=len), n.args[0].lineno
                if longest in ("--verbose", "--quiet", "--debug", "--version", "--help"):
                    return
                value = fold(kw.get("default"))
                if longest.startswith("-") and value is not None and not plain(longest, value, concept_of(longest)):
                    names = {*flags, longest.lstrip("-"), longest.lstrip("-").replace("-", " ")}
                    d = Decision("setting", f"option {longest} is {num(value)} unless given", MEDIUM, topic=Topic(names, {round(float(value), 9)}, concept_of(longest)))
                    self.add(("option", longest, value), d, line)
                elif longest.startswith("-"):
                    self.flags.append((longest, line, set(flags)))
            return
        if name in SEEDERS and n.args:
            self.setting("seed", n.args[0], n.lineno)
        elif name in ("time.sleep", "asyncio.sleep") and n.args:
            self.setting("sleep", n.args[0], n.lineno)
        elif name in ("os.getenv", "os.environ.get") and n.args and (e := string(n.args[0])):
            self.env.append((e, n.lineno, {e}))
        elif attr == "dropna":
            cols = [s for x in ast.walk(kw["subset"]) if (s := string(x))] if "subset" in kw else []
            text = f"rows with no {', '.join(cols)} are left out" if cols else "rows with any missing value are left out"
            self.add(("data", "blank", ", ".join(cols)), Decision("data", text, HARD, topic=Topic(set(cols) or {"dropna"}, sort="blank", needs="exclude")), n.lineno)
        elif attr == "drop_duplicates":
            self.add(("data", "duplicate"), Decision("data", "duplicate rows are left out", HARD, topic=Topic({"drop_duplicates"}, sort="duplicate", needs="exclude")), n.lineno)
        elif attr == "fillna" and n.args:
            v = ast.unparse(n.args[0])[:40]
            self.add(("data", "fill", v), Decision("data", f"missing values are replaced with {v}", HARD, topic=Topic({"fillna"}, sort="blank", needs="exclude")), n.lineno)
        elif attr == "query" and n.args and (q := string(n.args[0])) and re.search(r"[<>]=?\s*-?\d", q) and not re.search(r"\bselect\b", q, re.I):
            nums = {float(x) for x in re.findall(r"[<>]=?\s*(-?\d+(?:\.\d+)?)", q)}
            self.add(("data", q), Decision("data", f"rows are kept only if {q}", HARD, topic=Topic(set(re.findall(r"[A-Za-z_]\w+", q)), nums, sort="value", needs="exclude")), n.lineno)
        elif attr in ("to_csv", "to_excel", "to_parquet", "to_json", "savefig") and n.args and (f := string(n.args[0])):
            self.output(f, n.lineno)
        elif name == "open" and n.args and (f := string(n.args[0])) and "w" in (string(n.args[1] if len(n.args) > 1 else kw.get("mode")) or ""):
            self.output(f, n.lineno)
        elif attr in ("write_text", "write_bytes") and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Call) and n.func.value.args and (f := string(n.func.value.args[0])):
            self.output(f, n.lineno)
        for k, v in kw.items():
            if k == "encoding" and (e := string(v)) and e.lower().replace("_", "-") not in ("utf-8", "utf8", "utf-8-sig"):
                self.add(("setting", "encoding", e), Decision("setting", f"files are read or written as {e}", MEDIUM, topic=Topic({e})), v.lineno)
            elif k == "errors" and (e := string(v)) in ("ignore", "coerce", "replace") or k == "on_bad_lines" and (e := string(v)) in ("skip", "warn"):
                self.add(("data", k, e), Decision("data", f"values that cannot be read are passed over ({k}={e})", HARD, topic=Topic({f"{k}={e}"}, sort="bad", needs="exclude")), v.lineno)
            elif not (k == "alpha" and (attr in PLOTS or attr.endswith("plot"))):  # there it is how see-through the ink is
                self.setting(k, v, v.lineno)

    def output(self, file: str, line: int) -> None:
        self.add(("output", file), Decision("name", f"results are written to {base(file)}", MEDIUM, topic=Topic({base(file)})), line)


def parse(source: str) -> ast.Module | None:
    for s in (source, textwrap.dedent(source)):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                return ast.parse(s)
        except (SyntaxError, ValueError, RecursionError):
            continue
    return None


def python(path: str, before: str, after: str, own: set[str], piece: bool) -> Iterator[Decision]:
    tree = parse(after)
    if tree is None:
        yield from by_line(path, before, after, "python")
        return
    old_tree = parse(before)
    new, old = Python(tree, path, after), Python(old_tree or ast.Module([], []), path, before)
    # A number that only got a name, such as timeout=30 becoming HTTP_TIMEOUT = 30, is no new choice.
    moved = {(d.topic.concept, k[-1]) for k, d in old.found.items() if d.kind == "setting" and d.topic.concept and k not in new.found}
    olds = {k[1]: k[2] for k in old.found if k[0] == "setting" and k[1] != "encoding"}
    for key, d in new.found.items():
        if key in old.found:
            continue
        if d.kind == "setting" and (d.topic.concept, key[-1]) in moved:
            continue
        if key[0] == "setting" and key[1] in olds and key[1] not in {k[1] for k in new.found if k != key and k in old.found}:
            d.text += f" (it was {num(olds[key[1]])})"
        yield d
    for module, line in new.imports.items():
        if module not in old.imports and module not in sys.stdlib_module_names and module not in own:
            p = canonical(module)
            yield Decision("library", f"uses {p}", MEDIUM, f"{path}:{line}", new.quote(line), Topic({p, module}))
    for what, a, b in (("command line options", new.flags, old.flags), ("environment variables", new.env, old.env)):
        for n, line, others in a:
            if n in {x[0] for x in b}:
                continue
            yield Decision("name", f"{what[:-1]} {n}", MEDIUM, f"{path}:{line}", new.quote(line), Topic({*others, n.lstrip("-"), n.lstrip("-").replace("-", " ")}))
    if piece or old_tree is None:
        return
    for name, (sig, line) in old.public.items():
        if name not in new.public:
            yield Decision("removed", f"{sig} is gone from {base(path)}", HARD, f"{path}:{line}", topic=Topic({name}, needs="remove"))
        elif new.public[name][0] != sig:
            yield Decision("name", f"{sig} became {new.public[name][0]}", MEDIUM, f"{path}:{new.public[name][1]}", topic=Topic({name}, needs="signature"))


# ---- everything else ----

JS = {"js", "jsx", "ts", "tsx", "mjs", "cjs"}
CODE = JS | {"go", "rs", "java", "kt", "swift", "rb", "php", "c", "h", "cpp", "cs", "sh", "zsh", "sql", "r"}
CONFIG = {"yml", "yaml", "toml", "ini", "cfg", "env", "conf"}
NODE = {"fs", "path", "os", "http", "https", "url", "util", "crypto", "events", "stream", "child_process", "assert", "readline", "zlib", "net", "buffer", "process", "querystring", "worker_threads", "perf_hooks", "timers", "dns", "tls", "vm", "v8"}  # fmt: skip
GENERATED = re.compile(r"(?:^|/)(?:package-lock\.json|yarn\.lock|pnpm-lock\.yaml|uv\.lock|poetry\.lock|Cargo\.lock|node_modules/|dist/|build/)")
PERMISSION = re.compile(r"(?:^|/)(?:\.claude/settings[^/]*\.json|\.github/workflows/[^/]+|CODEOWNERS|\.mcp\.json|\.pre-commit-config\.yaml)$")


def by_line(path: str, before: str, after: str, language: str) -> Iterator[Decision]:
    """Named numbers on lines that were not there before."""
    had = {x.strip() for x in before.splitlines()}
    has = {x.strip() for x in after.splitlines()}
    old, moved = {}, set()
    pair = re.compile(r"([A-Za-z_][\w-]*)[\"']?\s*(?::\s*\w+\s*=|:=|[:=])\s*(-?\d[\d_]*(?:\.\d+)?)(?![\w.:-])")
    seen = set()
    for source, new in ((before, False), (after, True)):
        for i, line in enumerate(source.splitlines(), 1):
            bare = line.strip()
            if new and bare in had or bare.startswith(("//", "*", "/*", "--", "#")) or len(bare) > 2000:
                continue
            code = re.sub(r"\s(?://|#|--\s).*$", "", line)
            if language != "config":
                code = re.sub(r"\"[^\"]*\"(?!\s*:)|'[^']*'(?!\s*:)|`[^`]*`", '""', code)
            for name, raw in pair.findall(code):
                v = float(raw.replace("_", ""))
                v = int(v) if v.is_integer() and "." not in raw else v
                concept = concept_of(name)
                if not concept or plain(name, v, concept) or (name.lower(), v) in seen:
                    continue
                if not new:
                    old[name.lower()] = v
                    if bare not in has:
                        moved.add((concept, v))
                    continue
                if name.lower() not in old and (concept, v) in moved:
                    continue
                seen.add((name.lower(), v))
                was = f" (it was {num(old[name.lower()])})" if name.lower() in old else ""
                cost = MEDIUM if concept in ("seed", "threshold", "sample size", "port") else EASY
                yield Decision("setting", f"{name} is {num(v)}{was}", cost, f"{path}:{i}", bare[:140], Topic({name}, {round(float(v), 9)}, concept))


def packages(path: str, text: str) -> tuple[dict[str, str], dict[str, str]]:
    """Dependencies and runtime versions that a project file asks for."""
    name, deps, versions = base(path), {}, {}
    try:
        if name == "package.json":
            d = json.loads(text or "{}")
            for part in ("dependencies", "devDependencies", "peerDependencies"):
                deps |= {k: str(v) for k, v in (d.get(part) or {}).items()}
            versions = {k: str(v) for k, v in (d.get("engines") or {}).items()}
        elif name == "pyproject.toml":
            d = tomllib.loads(text)
            p = d.get("project") or {}
            for spec in [
                *p.get("dependencies", []),
                *(x for v in (p.get("optional-dependencies") or {}).values() for x in v),
                *(x for v in (d.get("dependency-groups") or {}).values() for x in v if isinstance(x, str)),
            ]:
                deps[canonical(spec)] = spec
            poetry = dict(((d.get("tool") or {}).get("poetry") or {}).get("dependencies") or {})
            if "requires-python" in p or "python" in poetry:
                versions["python"] = str(p.get("requires-python") or poetry.pop("python"))
            deps |= {canonical(k): f"{k} {v}" for k, v in poetry.items()}
        elif re.fullmatch(r"requirements[\w.-]*\.txt", name):
            for line in text.splitlines():
                line = line.split("#")[0].strip()
                if line and not line.startswith("-"):
                    deps[canonical(line)] = line
    except (ValueError, AttributeError, TypeError):
        return {}, {}
    return deps, versions


def project_file(path: str, before: str, after: str) -> Iterator[Decision]:
    (old, old_v), (new, new_v) = packages(path, before), packages(path, after)
    if before and not old and not old_v and not new:
        return
    for k, spec in new.items():
        if k not in old:
            yield Decision("library", f"uses {k}", MEDIUM, path, spec if k in spec else f"{k} {spec}", Topic({k}))
        elif old[k] != spec:
            yield Decision("version", f"{k} moved from {old[k]} to {spec}", MEDIUM, path, topic=Topic({k}))
    for k in old.keys() - new.keys():
        yield Decision("removed", f"dependency {k} is gone", HARD, path, topic=Topic({k}, needs="remove"))
    for k, v in new_v.items():
        if old_v.get(k) != v:
            yield Decision("version", f"{k} version is {v}" + (f" (it was {old_v[k]})" if k in old_v else ""), MEDIUM, path, topic=Topic(set(re.findall(r"\d+(?:\.\d+)*", v))))


def any_text(path: str, before: str, after: str) -> Iterator[Decision]:
    """Things that mean the same in any language."""
    had = set(before.splitlines())
    ext = path.rsplit(".", 1)[-1].lower()
    for i, line in enumerate(after.splitlines(), 1):
        if line in had:
            continue
        where, quote = f"{path}:{i}", line.strip()[:140]
        if m := re.search(r"\bCREATE TABLE\s+(?:IF NOT EXISTS\s+)?[\"`\[]?(\w+)", line):
            yield Decision("name", f"database table {m[1]}", HARD, where, quote, Topic({m[1]}))
        if base(path).startswith("Dockerfile") and (m := re.match(r"\s*FROM\s+(\S+):([\w.-]+)", line)):
            yield Decision("version", f"runs on {m[1]} {m[2]}", MEDIUM, where, quote, Topic(set(re.findall(r"\d+(?:\.\d+)*", m[2])) or {m[2]}))
        if ext in ("yml", "yaml") and (m := re.match(r"\s*-?\s*(python|node|go|java|ruby)-version:\s*[\"']?(\d[\w.]*)[\"']?\s*$", line)):
            yield Decision("version", f"{m[1]} version is {m[2]}", MEDIUM, where, quote, Topic({m[2]}))
        if ext in JS:
            for m in re.finditer(r"(?:^\s*import\b[^'\"]*|\bfrom\s+|\brequire\(\s*|\bimport\(\s*)['\"]([^'\"./][^'\"]*)['\"]", line):
                p = "/".join(m[1].split("/")[: 2 if m[1].startswith("@") else 1])
                if p not in NODE and not p.startswith(("node:", "@/", "~")):
                    yield Decision("library", f"uses {p}", MEDIUM, where, quote, Topic({p}))
            if m := re.search(r"\b(?:app|router|server)\.(get|post|put|patch|delete)\(\s*['\"](/[^'\"]*)['\"]", line):
                yield Decision("name", f"web address {m[1].upper()} {m[2]}", MEDIUM, where, quote, Topic({m[2], m[2].strip("/")} - {""}))


def from_file(path: str, before: str | None, after: str, own: set[str], piece: bool = False) -> Iterator[Decision]:
    """Every choice visible in one changed file, except that the file exists."""
    if GENERATED.search(path.replace("\\", "/")) or is_test(path) or len(after) > 2_000_000:
        return
    old, name = before or "", base(path)
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if name in ("package.json", "pyproject.toml") or re.fullmatch(r"requirements[\w.-]*\.txt", name):
        yield from project_file(path, old, after)
    elif ext == "py" or (ext == "ipynb" and piece):
        try:
            found = list(python(path, old, after, own, piece))
        except (RecursionError, OverflowError):  # for example a sum of thousands of terms
            found = list(by_line(path, old, after, "python"))
        yield from found
    elif ext in CODE:
        yield from by_line(path, old, after, "code")
    elif ext in CONFIG or name.startswith(("Dockerfile", ".env")) or (ext == "json" and re.search(r"config|settings", name)):
        yield from by_line(path, old, after, "config")
    if ext not in ("md", "txt", "csv"):
        yield from any_text(path, old, after)
    if PERMISSION.search(path.replace("\\", "/")) and old != after:
        fresh = [x.strip() for x in after.splitlines() if x.strip() and x not in set(old.splitlines())]
        yield Decision(
            "permission",
            f"{name} {'was changed' if before else 'was added'}",
            HARD,
            path,
            fresh[0][:140] if before and fresh else "",
            Topic({name, PurePosixPath(name).stem} | ({"workflow", "CI", "GitHub Actions"} if "workflows" in path else {"permission", "permissions", "권한"})),
        )


# ---- commands ----


def segments(command: str) -> list[list[str]]:
    """Split a shell line into simple commands of words. Quotes are respected, here-documents are dropped."""
    command = heredocs(command)[0]
    out: list[list[str]] = [[]]
    word, quote, started, i = "", "", False, 0

    def end() -> None:
        nonlocal word, started
        if started or word:
            out[-1].append(word)
        word, started = "", False

    while i < len(command):
        c = command[i]
        if quote:
            if c == quote:
                quote = ""
            elif c == "\\" and quote == '"' and i + 1 < len(command):
                i += 1
                word += command[i]
            else:
                word += c
        elif c in "'\"":
            quote, started = c, True
        elif c == "\\" and i + 1 < len(command):
            i += 1
            word += "" if command[i] == "\n" else command[i]
        elif c == "#" and not word:
            while i + 1 < len(command) and command[i + 1] != "\n":
                i += 1
        elif c in ";|&\n()":
            if c == "&" and (word.endswith(">") or command[i + 1 : i + 2] == ">"):
                word += c
            else:
                end()
                if out[-1]:
                    out.append([])
        elif c.isspace():
            end()
        else:
            word += c
        i += 1
    end()
    return [s for s in out if s]


SCRATCH = re.compile(r"(?:^|/)(?:tmp|temp|scratchpad|__pycache__|node_modules|\.pytest_cache|\.ruff_cache|dist|build|\.venv|venv|[\w.-]*\.egg-info)(?:/|$)|\.(?:pyc|log|tmp|bak)$|^/var/folders/")
INSTALLERS = [
    ("pip", "install"), ("pip3", "install"), ("uv", "add"), ("uv", "pip", "install"), ("poetry", "add"), ("npm", "install"), ("npm", "i"), ("npm", "add"),
    ("yarn", "add"), ("pnpm", "add"), ("bun", "add"), ("cargo", "add"), ("brew", "install"), ("apt-get", "install"), ("apt", "install"),
]  # fmt: skip
TAKES_VALUE = {"-r", "-c", "-e", "-t", "--target", "--index-url", "-i", "--requirement", "--editable", "--prefix", "--group", "--python", "-w", "--extra-index-url", "--constraint"}


def without_redirects(words: list[str]) -> list[str]:
    """Drop 2>&1, > file and the like, which are not arguments."""
    out, skip = [], False
    for w in words:
        if skip:
            skip = False
        elif m := re.match(r"(?:\d?>>?|&>>?|<)(.*)$", w, re.S):
            skip = not m[1]
        else:
            out.append(w)
    return out


def bare_command(words: list[str]) -> list[str]:
    while words and (re.fullmatch(r"\w+=.*", words[0]) or words[0] in ("sudo", "time", "env", "command", "nohup", "then", "do", "else")):
        words = words[1:]
    return words


def files_moved(command: str, folder: str) -> Iterator[tuple[str, str | None]]:
    """Files and folders a command renames or deletes: the old full path, and the new one or None."""
    for words in segments(command):
        words = bare_command(without_redirects(words))
        if words[:1] == ["git"] and words[1:2] in (["rm"], ["mv"]) and "--cached" not in words:
            words = words[1:]
        if not words:
            continue
        names = [w for w in words[1:] if not w.startswith("-")]
        full = [normpath(join(folder, w)) if (folder or w.startswith("/")) and not re.search(r"[$~`]", w) else "" for w in names]
        if words[0] == "cd":
            folder = full[0] if full else ""  # after cd to an unknown place, relative names are not followed
        elif words[0] in ("rm", "unlink"):
            yield from ((f, None) for f in full if f)
        elif words[0] == "mv" and len(full) > 1 and full[-1]:
            into = len(full) > 2 or names[-1].endswith("/") or names[-1] in (".", "..") or ("." in base(full[0]) and "." not in base(full[-1]))
            yield from ((f, join(full[-1], base(f)) if into else full[-1]) for f in full[:-1] if f)


def _is_own(path: str, made: set[str]) -> bool:
    """Whether the agent made this file. A name without a folder fits any folder."""
    p = path.rstrip("/").removeprefix("./")
    return any(fnmatch(m, p) or fnmatch(m, "*/" + p) or p.endswith("/" + m) for m in made)


def from_command(command: str, made: set[str]) -> Iterator[Decision]:
    """Choices made by running something. The set called made holds files the agent itself created, and grows."""
    for words in segments(command):
        yield from _one_command(words, made)
        made |= written_by(words)


def _one_command(words: list[str], made: set[str]) -> Iterator[Decision]:
    words = bare_command(words)
    if len(words) >= 3 and re.fullmatch(r"(?:.*/)?python[\d.]*", words[0]) and words[1] == "-m" and words[2] == "pip":
        words = words[2:]
    if not words:
        return
    shown = " ".join(words)[:140]
    words = without_redirects([base(words[0]) or words[0], *words[1:]])
    if not words:
        return
    for start in INSTALLERS:
        if tuple(words[: len(start)]) == start:
            skip = False
            for w in words[len(start) :]:
                if skip or w in TAKES_VALUE:
                    skip = not skip
                elif not w.startswith(("-", ".", "/", "$", "git+", "http", ">", "<")) and not re.match(r"\d?>", w) and re.match(r"@?[A-Za-z]", w):
                    p = w if w.startswith("@") else canonical(w)
                    yield Decision("library", f"uses {p}", MEDIUM, "command", shown, Topic({p, w}))
            break
    if words[0] == "git" and len(words) > 1:
        yield from _git(words, shown)
    elif words[0] in ("rm", "unlink", "rmdir"):
        for w in words[1:]:
            if w.startswith("-") or "$" in w or re.match(r"\d?>", w) or SCRATCH.search(w) or not base(w.rstrip("/")) or _is_own(w, made):
                continue
            yield Decision("removed", f"{w} was deleted", HARD, "command", shown, Topic({base(w), w}, needs="remove"))
    elif words[0] == "chmod" and any(re.fullmatch(r"0?[0-7]?[2367][2367][2367]|[ao]\+\w*w\w*", w) for w in words[1:]):
        yield Decision("permission", f"file permissions were opened: {shown}", HARD, "command", shown, Topic({"chmod"}))
    elif words[:3] in (["npm", "config", "set"], ["pip", "config", "set"]):
        yield Decision("permission", f"tool settings were changed: {shown}", HARD, "command", shown, Topic({words[3] if len(words) > 3 else "config"}))


def written_by(words: list[str]) -> set[str]:
    """Names of files and folders a command makes, so that deleting them later is not reported."""
    out: set[str] = set()
    for i, w in enumerate(words[:-1]):
        if w in (">", ">>", "-o", "--output", "--out"):
            out.add(base(words[i + 1]))
    out |= {base(m[1]) for w in words if (m := re.match(r"\d?>>?([^&>].*)$", w))}
    plain_words = [w for w in words[1:] if not w.startswith("-")]
    if words[0] in ("mkdir", "touch"):
        out |= {base(w.rstrip("/")) for w in plain_words}
    elif words[0] in ("cp", "mv") and plain_words:
        out.add(base(plain_words[-1].rstrip("/")))
    elif words[:2] == ["git", "clone"] and len(plain_words) > 1:
        out.add(base(plain_words[-1]).removesuffix(".git"))
    return out - {"", "null"}


def _git(words: list[str], shown: str) -> Iterator[Decision]:
    args = words[1:]
    while len(args) > 1 and args[0] in ("-C", "-c"):
        args = args[2:]
    if not args:
        return
    verb, rest = args[0], args[1:]
    if verb in ("push", "clean") and any(r == "--dry-run" or re.fullmatch(r"-\w*n\w*", r) for r in rest):
        return
    if verb == "push" and any(r == "-f" or r.startswith(("--force", "+")) for r in rest):
        yield Decision("git", "force pushed to a remote", HARD, "command", shown, Topic({"force", "forced", "--force", "강제", "강제로"}))
    elif verb == "push":
        yield Decision("git", "pushed to a remote", HARD, "command", shown, Topic({"push", "pushed", "푸시", "deploy", "PR", "pull request", "publish", "ship"}))
    elif (
        (verb == "reset" and "--hard" in rest)
        or (verb == "clean" and any(re.match(r"-\w*f", r) for r in rest))
        or (verb == "checkout" and "--" in rest)
        or (verb == "restore" and "--staged" not in rest)
        or (verb == "stash" and rest[:1] in (["drop"], ["clear"]))
    ):
        yield Decision(
            "removed", f"uncommitted work was thrown away: {shown}", HARD, "command", shown, Topic({"git", "changes", "변경"} | {base(r) for r in rest if not r.startswith("-")}, needs="remove")
        )
    elif verb == "rm" and "--cached" not in rest:  # with --cached the file stays
        for r in rest:
            if not r.startswith("-"):
                yield Decision("removed", f"{r} was deleted", HARD, "command", shown, Topic({base(r), r}, needs="remove"))
    elif verb == "config" and len([r for r in rest if not r.startswith("-")]) > 1:
        yield Decision("permission", f"git settings were changed: {shown}", MEDIUM, "command", shown, Topic({next(r for r in rest if not r.startswith("-")), "git config"}))
    if "--no-verify" in rest or (verb == "commit" and "-n" in rest):
        yield Decision("permission", "commit checks were skipped (--no-verify)", HARD, "command", shown, Topic({"--no-verify", "no-verify", "hooks", "checks"}))


__all__ = ["Decision", "SORTS", "base", "from_command", "from_file", "is_test", "packages", "segments", "written_by"]
