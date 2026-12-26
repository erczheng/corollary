"""The mechanical half of the rules audit, as a repeatable check.

From the repo root::

    uv run python scripts/rules_lint.py                 # every rule, the whole tree
    uv run python scripts/rules_lint.py FILE ...        # only these paths
    uv run python scripts/rules_lint.py --part backend  # only the Python rules
    uv run python scripts/rules_lint.py --part web      # only the web rules

``scripts/gate.py`` runs ``--part backend`` in its backend part and ``--part
web`` in its web part, over the whole tree, so the result lands in the
tree's receipt with everything else.

**What is here, and what is not.** Each rule is a *shape* in the source that
is wrong wherever it appears, so a machine finds it every time. What stays
with the auditor is the
judgment half: whether a route trusts a client value, whether a rejection
log carries its inputs, whether a reconnect resumes. Checks that already
exist elsewhere are **not** repeated here. The rules auditor's file lists
them:

* rule 1 and rule 3 structure, and the vendor SDK imported nowhere but the
  two vendor files: ``tests/test_hard_rules.py``;
* the halt read from the engine, never the store: ``web/src/lib/haltSource.test.ts``;
* the feed env var names, and no fallback defaults in the provider:
  ``tests/data/providers/test_feed_config.py``;
* the secret env var list: ``tests/test_secret_env.py``.

**Python rules parse with** :mod:`ast`, so prose, comments and docstrings
cannot trip them. A rule that matched text would fail on the very
documentation that records the rule. **Web rules are regular expressions**
over source with comments blanked out (and, for the identifier rules,
string contents too), line numbers kept. TypeScript and TSX are blanked by
the TypeScript parser itself, through ``web/scripts/lint-blank.mjs``: a
hand-written lexer cannot tell a regex from a division or JSX text from
code, and it once let ``localStorage`` through after a ``</td>`` on the
same line. When ``node`` or ``typescript`` cannot run, each such file is a
``LINT-UNREADABLE`` hit, never a silent pass, and so is a Python file that
does not parse. CSS and HTML need no parser and are blanked here.

**The allowlist** names pre-existing hits by path, rule and a snippet of the
offending line, never by line number, which moves under any edit above it.
An entry that matches nothing is itself reported on a whole-tree run: a
stale exemption is how a rule quietly stops meaning what it says.

Exit codes: 0 clean; 1 one or more hits; 4 usage error, including a path
that is not in this repo.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

OK = 0
HITS = 1
USAGE_ERROR = 4

BACKEND = "backend"
WEB = "web"
PARTS = (BACKEND, WEB)

REPO_ROOT = Path(__file__).resolve().parents[1]


# ----------------------------------------------------------------- model


@dataclass(frozen=True)
class Hit:
    path: str
    line: int
    rule: str
    message: str
    ref: str
    text: str = ""

    def render(self) -> str:
        return f"{self.path}:{self.line} {self.rule} {self.message} ({self.ref})"


@dataclass(frozen=True)
class Source:
    """One file, read once. ``rel`` is repo-relative with forward slashes."""

    rel: str
    text: str
    _lines: list[str] = field(default_factory=list, compare=False)

    def line(self, number: int) -> str:
        lines = self._lines or self.text.splitlines()
        return lines[number - 1] if 0 < number <= len(lines) else ""


@dataclass(frozen=True)
class Rule:
    id: str
    part: str
    #: Path prefixes (ending ``/``) or exact files the rule reads.
    scope: tuple[str, ...]
    #: Files or prefixes inside the scope that the rule is about, not against.
    exempt: tuple[str, ...]
    suffixes: tuple[str, ...]
    ref: str
    check: Callable[[Source], Iterator[tuple[int, str]]]
    #: True when a failure means money or credentials are at stake; the
    #: tests mark these ``risk``.
    money: bool = False

    def applies_to(self, rel: str) -> bool:
        if not rel.endswith(self.suffixes):
            return False
        if not any(_under(rel, prefix) for prefix in self.scope):
            return False
        if any(_under(rel, prefix) for prefix in self.exempt):
            return False
        if self.part == WEB and _is_web_test(rel):
            return False
        return True


def _under(rel: str, prefix: str) -> bool:
    return rel.startswith(prefix) if prefix.endswith("/") else rel == prefix


def _is_web_test(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    return ".test." in name or rel.startswith("web/src/test/")


#: ``(path, rule, snippet)``: a hit on ``path`` under ``rule`` whose source
#: line contains ``snippet`` is not reported. Each entry carries its reason.
#: Empty. Adding an entry is the owner's call.
ALLOWLIST: tuple[tuple[str, str, str, str], ...] = ()


# ----------------------------------------------------------------- python helpers


def _qual(node: ast.expr) -> str | None:
    """``a.b.c`` for a Name/Attribute chain, else None."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _qual(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    return None


def _final(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


#: One parse per file, shared by every Python rule: nine rules re-parsing
#: 129 modules took ~14 s, against ~2 s for one parse each.
_TREES: dict[tuple[str, str], ast.Module | None] = {}


def _parse(source: Source) -> ast.Module | None:
    key = (source.rel, source.text)
    if key not in _TREES:
        _TREES.clear()  # only the file being linted is ever wanted again
        try:
            _TREES[key] = ast.parse(source.text, filename=source.rel)
        except SyntaxError:
            _TREES[key] = None
    return _TREES[key]


#: The last tree walked and its nodes, in ``ast.walk`` order. Walking each file
#: once per rule was most of a whole-tree lint's ten seconds.
_WALKED: list[tuple[ast.Module, tuple[ast.AST, ...]]] = []


def _nodes(tree: ast.Module) -> tuple[ast.AST, ...]:
    if not _WALKED or _WALKED[0][0] is not tree:
        _WALKED[:] = [(tree, tuple(ast.walk(tree)))]
    return _WALKED[0][1]


def _prose_ids(tree: ast.Module) -> set[int]:
    """``id()`` of every string that is a bare statement: docstrings and prose."""
    found: set[int] = set()
    for node in _nodes(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            if isinstance(node.value.value, str):
                found.add(id(node.value))
    return found


def _is_literal_100(node: ast.expr | None) -> bool:
    if isinstance(node, ast.Constant) and not isinstance(node.value, bool):
        return node.value in (100, 100.0, "100")
    if isinstance(node, ast.Call) and _final(node.func) == "Decimal" and len(node.args) == 1:
        return _is_literal_100(node.args[0])
    return False


def _python_rule(check: Callable[[ast.Module, Source], Iterator[tuple[int, str]]]) -> Callable[
    [Source], Iterator[tuple[int, str]]
]:
    def run(source: Source) -> Iterator[tuple[int, str]]:
        tree = _parse(source)
        if tree is None:
            return
        yield from check(tree, source)

    return run


# ----------------------------------------------------------------- python rules


@_python_rule
def _dotenv(tree: ast.Module, source: Source) -> Iterator[tuple[int, str]]:
    for node in _nodes(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] == "dotenv":
                    yield node.lineno, "imports dotenv"
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] == "dotenv":
                yield node.lineno, "imports from dotenv"
        elif isinstance(node, ast.Call):
            if _final(node.func) in ("load_dotenv", "dotenv_values", "find_dotenv"):
                yield node.lineno, f"calls {_final(node.func)}()"


@_python_rule
def _log_config(tree: ast.Module, source: Source) -> Iterator[tuple[int, str]]:
    for node in _nodes(tree):
        if isinstance(node, ast.Call) and _final(node.func) in ("basicConfig", "dictConfig", "fileConfig"):
            yield node.lineno, f"calls {_final(node.func)}(): logging is configured at the launcher"


def _datetime_component(qual: str, offset: int) -> str:
    parts = qual.split(".")
    return parts[-offset] if len(parts) >= offset else ""


@_python_rule
def _naive_time(tree: ast.Module, source: Source) -> Iterator[tuple[int, str]]:
    for node in _nodes(tree):
        if not isinstance(node, ast.Call):
            continue
        qual = _qual(node.func) or ""
        name = qual.rsplit(".", 1)[-1]
        owner = _datetime_component(qual, 2)
        has_tz = any(k.arg in ("tz", "tzinfo") for k in node.keywords)
        if name in ("utcnow", "utcfromtimestamp") and owner == "datetime":
            yield node.lineno, f"{qual}() returns a naive datetime"
        elif name == "now" and owner == "datetime" and not node.args and not has_tz:
            yield node.lineno, f"{qual}() with no tz is local wall-clock time"
        elif name == "fromtimestamp" and owner == "datetime" and len(node.args) < 2 and not has_tz:
            yield node.lineno, f"{qual}() with no tz is local wall-clock time"
        elif name == "today" and owner in ("datetime", "date"):
            yield node.lineno, f"{qual}() is the local date, not the market's"


def _is_float_value(node: ast.expr) -> bool:
    if isinstance(node, ast.Constant):
        return isinstance(node.value, float)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        return _is_float_value(node.operand)
    if isinstance(node, ast.Call):
        return _final(node.func) == "float"
    return False


@_python_rule
def _decimal_from_float(tree: ast.Module, source: Source) -> Iterator[tuple[int, str]]:
    for node in _nodes(tree):
        if isinstance(node, ast.Call) and _final(node.func) == "Decimal" and node.args:
            if _is_float_value(node.args[0]):
                yield node.lineno, "Decimal built from a float carries the float's binary error"


def _float_names_outside_callable(annotation: ast.expr) -> Iterator[ast.Name]:
    """``float`` in an annotation, except as a ``Callable[...]`` parameter.

    ``sleep: Callable[[float], Any]`` takes seconds, not money, and is how
    every vendor file injects its clock.
    """
    if isinstance(annotation, ast.Subscript) and _final(annotation.value) == "Callable":
        return
    if isinstance(annotation, ast.Name) and annotation.id == "float":
        yield annotation
        return
    for child in ast.iter_child_nodes(annotation):
        if isinstance(child, ast.expr):
            yield from _float_names_outside_callable(child)


@_python_rule
def _money_float(tree: ast.Module, source: Source) -> Iterator[tuple[int, str]]:
    annotations: list[ast.expr] = []
    for node in _nodes(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "float":
            yield node.lineno, "float() in a money module"
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            every = [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]
            every += [a for a in (node.args.vararg, node.args.kwarg) if a is not None]
            annotations += [a.annotation for a in every if a.annotation is not None]
            if node.returns is not None:
                annotations.append(node.returns)
        elif isinstance(node, ast.AnnAssign):
            annotations.append(node.annotation)
    for annotation in annotations:
        for name in _float_names_outside_callable(annotation):
            yield name.lineno, "float annotation in a money module"


_SQL_INEXACT = frozenset(
    {"Float", "FLOAT", "REAL", "Double", "DOUBLE", "DOUBLE_PRECISION", "Numeric", "NUMERIC", "DECIMAL"}
)


@_python_rule
def _sql_inexact(tree: ast.Module, source: Source) -> Iterator[tuple[int, str]]:
    sqlalchemy_names: set[str] = set()
    for node in _nodes(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] == "sqlalchemy":
                    sqlalchemy_names.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "sqlalchemy":
            for alias in node.names:
                if alias.name in _SQL_INEXACT:
                    yield node.lineno, f"imports sqlalchemy's {alias.name}"
                else:
                    sqlalchemy_names.add(alias.asname or alias.name)
    for node in _nodes(tree):
        if isinstance(node, ast.Attribute) and node.attr in _SQL_INEXACT:
            root = (_qual(node.value) or "").split(".")[0]
            if root in sqlalchemy_names:
                yield node.lineno, f"uses sqlalchemy's {node.attr}"


_FEEDS = frozenset({"iex", "sip", "opra", "indicative", "delayed_sip", "otc", "boats", "overnight"})


def _is_feed_literal(node: ast.expr | None) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.lower() in _FEEDS


def _names_a_feed_var(node: ast.expr) -> bool:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return "FEED" in node.value.upper()
    final = _final(node)
    return final is not None and "FEED" in final.upper()


@_python_rule
def _feed_literal(tree: ast.Module, source: Source) -> Iterator[tuple[int, str]]:
    for node in _nodes(tree):
        if isinstance(node, ast.Call):
            for keyword in node.keywords:
                if keyword.arg is not None and keyword.arg.lower().endswith("feed"):
                    if _is_feed_literal(keyword.value):
                        yield node.lineno, f"{keyword.arg}= is a literal feed name"
            name = _final(node.func)
            if name in ("getenv", "get", "setdefault") and node.args and _names_a_feed_var(node.args[0]):
                defaults = [*node.args[1:2], *(k.value for k in node.keywords if k.arg == "default")]
                if any(_is_feed_literal(d) for d in defaults):
                    yield node.lineno, "a feed env var read with a literal fallback feed"
        elif isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values, strict=True):
                if isinstance(key, ast.Constant) and key.value == "feed" and _is_feed_literal(value):
                    yield node.lineno, '"feed": is a literal feed name'
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            positional = [*node.args.posonlyargs, *node.args.args]
            pairs = list(zip(positional[len(positional) - len(node.args.defaults) :], node.args.defaults, strict=True))
            pairs += [(a, d) for a, d in zip(node.args.kwonlyargs, node.args.kw_defaults, strict=True) if d is not None]
            for arg, default in pairs:
                if arg.arg.lower().endswith("feed") and _is_feed_literal(default):
                    yield node.lineno, f"parameter {arg.arg} defaults to a literal feed name"


_SESSION_STRINGS = frozenset({"09:30", "9:30", "16:00", "13:00", "09:30:00", "16:00:00", "13:00:00"})
_SESSION_TIMES = frozenset({(9, 30), (16, 0), (13, 0)})


def _int_constant(node: ast.expr | None) -> int | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
        return node.value
    return None


@_python_rule
def _session_time(tree: ast.Module, source: Source) -> Iterator[tuple[int, str]]:
    prose = _prose_ids(tree)
    for node in _nodes(tree):
        if isinstance(node, ast.Call) and _final(node.func) == "time" and (node.args or node.keywords):
            given = {k.arg: k.value for k in node.keywords}
            hour = _int_constant(node.args[0] if node.args else given.get("hour"))
            minute_node = node.args[1] if len(node.args) > 1 else given.get("minute")
            minute = 0 if minute_node is None else _int_constant(minute_node)
            if hour is not None and minute is not None and (hour, minute) in _SESSION_TIMES:
                yield node.lineno, f"time({hour}, {minute}) is a hardcoded session boundary"
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in prose:
            if node.value in _SESSION_STRINGS:
                yield node.lineno, f'"{node.value}" is a hardcoded session boundary'


@_python_rule
def _multiplier_100(tree: ast.Module, source: Source) -> Iterator[tuple[int, str]]:
    def named_multiplier(name: str | None) -> bool:
        return name is not None and "multiplier" in name.lower()

    for node in _nodes(tree):
        if isinstance(node, ast.Assign):
            if _is_literal_100(node.value) and any(named_multiplier(_final(t)) for t in node.targets):
                yield node.lineno, "a multiplier fixed at 100"
        elif isinstance(node, ast.AnnAssign):
            if _is_literal_100(node.value) and named_multiplier(_final(node.target)):
                yield node.lineno, "a multiplier fixed at 100"
        elif isinstance(node, ast.Call):
            for keyword in node.keywords:
                if named_multiplier(keyword.arg) and _is_literal_100(keyword.value):
                    yield node.lineno, f"{keyword.arg}=100 fixes the multiplier"
        elif isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values, strict=True):
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    if named_multiplier(key.value) and _is_literal_100(value):
                        yield node.lineno, f'"{key.value}": 100 fixes the multiplier'
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            positional = [*node.args.posonlyargs, *node.args.args]
            pairs = list(zip(positional[len(positional) - len(node.args.defaults) :], node.args.defaults, strict=True))
            pairs += [(a, d) for a, d in zip(node.args.kwonlyargs, node.args.kw_defaults, strict=True) if d is not None]
            for arg, default in pairs:
                if named_multiplier(arg.arg) and _is_literal_100(default):
                    yield node.lineno, f"parameter {arg.arg} defaults to 100"


# ----------------------------------------------------------------- web helpers


_REGEX_PRECEDERS = set("(,=:[!&|?{};+-*%<>~^")
_REGEX_KEYWORDS = ("return", "typeof", "case", "do", "else", "in", "of", "void", "yield", "await")


def blank_ts(text: str, *, strings: bool) -> str:
    """``text`` with comments (and, if ``strings``, string contents) blanked.

    Every blanked character becomes a space and every newline stays, so a
    line number in the result is the line number in the source. Template
    literals are walked with their ``${ }`` nesting, and a ``/`` that cannot
    end an expression starts a regex literal, which is skipped whole so a
    quote inside it cannot open a phantom string.
    """
    out = list(text)
    n = len(text)
    i = 0
    #: For each open template literal, the brace depth at which its ``${``
    #: opened; -1 entries are never pushed.
    templates: list[int] = []
    depth = 0
    last_significant = ""
    last_word = ""

    def blank(start: int, end: int) -> None:
        for k in range(start, end):
            if out[k] != "\n":
                out[k] = " "

    def scan_template(start: int) -> int:
        """From just after a backtick to just after its close or a ``${``."""
        k = start
        while k < n:
            ch = text[k]
            if ch == "\\":
                k += 2
                continue
            if ch == "`":
                if strings:
                    blank(start, k)
                return k + 1
            if ch == "$" and k + 1 < n and text[k + 1] == "{":
                if strings:
                    blank(start, k)
                templates.append(depth)
                return k + 2
            k += 1
        return n

    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            end = text.find("\n", i)
            end = n if end == -1 else end
            blank(i, end)
            i = end
            continue
        if ch == "/" and nxt == "*":
            end = text.find("*/", i + 2)
            end = n if end == -1 else end + 2
            blank(i, end)
            i = end
            continue
        if ch in "'\"":
            k = i + 1
            while k < n and text[k] != ch and text[k] != "\n":
                k += 2 if text[k] == "\\" else 1
            if strings:
                blank(i + 1, min(k, n))
            i = k + 1
            last_significant = ch
            continue
        if ch == "`":
            i = scan_template(i + 1)
            last_significant = "`"
            continue
        if ch == "/" and (last_significant in _REGEX_PRECEDERS or last_significant == "" or last_word in _REGEX_KEYWORDS):
            k = i + 1
            in_class = False
            while k < n and text[k] != "\n":
                c = text[k]
                if c == "\\":
                    k += 2
                    continue
                if c == "[":
                    in_class = True
                elif c == "]":
                    in_class = False
                elif c == "/" and not in_class:
                    break
                k += 1
            if strings:
                blank(i + 1, min(k, n))
            i = k + 1
            last_significant = "/"
            last_word = ""
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            if templates and templates[-1] == depth:
                templates.pop()
                i = scan_template(i + 1)
                last_significant = "`"
                continue
            depth -= 1
        if ch.isalnum() or ch in "_$":
            k = i
            while k < n and (text[k].isalnum() or text[k] in "_$"):
                k += 1
            last_word = text[i:k]
            last_significant = "a"
            i = k
            continue
        if not ch.isspace():
            last_significant = ch
            last_word = ""
        i += 1
    return "".join(out)


def blank_css(text: str) -> str:
    def spaces(match: re.Match[str]) -> str:
        return re.sub(r"[^\n]", " ", match.group(0))

    return re.sub(r"/\*.*?\*/", spaces, text, flags=re.DOTALL)


def blank_html(text: str) -> str:
    def spaces(match: re.Match[str]) -> str:
        return re.sub(r"[^\n]", " ", match.group(0))

    return re.sub(r"<!--.*?-->", spaces, text, flags=re.DOTALL)


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _regex_rule(
    pattern: re.Pattern[str], message: Callable[[re.Match[str]], str | None], prepare: Callable[[Source], str]
) -> Callable[[Source], Iterator[tuple[int, str]]]:
    def run(source: Source) -> Iterator[tuple[int, str]]:
        text = prepare(source)
        for match in pattern.finditer(text):
            said = message(match)
            if said is not None:
                yield _line_of(text, match.start()), said

    return run


TS_HELPER = Path(__file__).resolve().parents[1] / "web" / "scripts" / "lint-blank.mjs"
_TS_SUFFIXES = (".ts", ".tsx")


class LintUnreadable(Exception):
    """A TypeScript file the parser-backed blanker could not read."""


#: ``(rel, sha256 of text) -> {"comments": ..., "code": ...}``, filled in one
#: Node call per lint run by :func:`prepare_ts`.
_TS_BLANKED: dict[tuple[str, str], dict[str, str]] = {}


def _ts_key(rel: str, text: str) -> tuple[str, str]:
    return rel, hashlib.sha256(text.encode("utf-8")).hexdigest()


def prepare_ts(sources: Sequence[tuple[str, str]]) -> dict[str, str]:
    """Blank every ``(rel, text)`` pair in one Node call; ``{rel: error}`` for each that failed."""
    wanted = {rel: text for rel, text in sources if _ts_key(rel, text) not in _TS_BLANKED}
    if not wanted:
        return {}
    node = shutil.which("node")
    if node is None:
        return {rel: "no `node` on PATH" for rel in wanted}
    if not TS_HELPER.is_file():
        return {rel: f"{TS_HELPER.name} is missing" for rel in wanted}
    try:
        done = subprocess.run(
            [node, str(TS_HELPER)],
            cwd=TS_HELPER.parents[1],
            input=json.dumps(wanted),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=120,
        )
        reply = json.loads(done.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        return {rel: f"the TypeScript blanker failed: {exc}" for rel in wanted}
    if not reply.get("ok"):
        return {rel: str(reply.get("error", "the TypeScript blanker failed")) for rel in wanted}
    failed: dict[str, str] = {}
    for rel, text in wanted.items():
        entry = reply.get("files", {}).get(rel)
        if not isinstance(entry, dict) or "code" not in entry or "comments" not in entry:
            failed[rel] = str((entry or {}).get("error", "no result")) if isinstance(entry, dict) else "no result"
            continue
        if entry["code"].count("\n") != text.count("\n"):
            failed[rel] = "the blanked text lost its line structure"
            continue
        _TS_BLANKED[_ts_key(rel, text)] = {"code": entry["code"], "comments": entry["comments"]}
    return failed


def _ts_blanked(source: Source, which: str) -> str:
    key = _ts_key(source.rel, source.text)
    if key not in _TS_BLANKED:
        failed = prepare_ts([(source.rel, source.text)])
        if source.rel in failed:
            raise LintUnreadable(failed[source.rel])
    return _TS_BLANKED[key][which]


def _code_only(source: Source) -> str:
    """Comments and string contents blanked: identifiers only."""
    if source.rel.endswith((".css",)):
        return blank_css(source.text)
    if source.rel.endswith(_TS_SUFFIXES):
        return _ts_blanked(source, "code")
    return blank_ts(source.text, strings=True)


def _with_strings(source: Source) -> str:
    """Comments blanked, strings kept: class names live in strings."""
    if source.rel.endswith(".css"):
        return blank_css(source.text)
    if source.rel.endswith(".html"):
        return blank_html(source.text)
    if source.rel.endswith(_TS_SUFFIXES):
        return _ts_blanked(source, "comments")
    return blank_ts(source.text, strings=False)


# ----------------------------------------------------------------- web rules


_SPACING_NAMED = re.compile(r"--spacing-(3xs|2xs|xs|sm|md|lg|xl|[2-7]xl)\s*:")
_DURATION_KEY = re.compile(r"--duration-[\w-]*\s*:")
_OUTLINE_TEXT = re.compile(r"(?<![\w-])((?:[\w\[\]&-]+:)*)text-(outline(?:-warm|-variant)?|neutral)(?:/\d+)?(?![\w-])")
_MATH_RANDOM = re.compile(r"\bMath\s*\.\s*random\b")
_STORAGE = re.compile(r"\b(localStorage|sessionStorage)\b")
_REMOTE_ASSET = re.compile(
    r"fonts\.googleapis\.com|fonts\.gstatic\.com"
    r"|<link\b[^>]*\bhref\s*=\s*[\"']?(?:https?:)?//"
    r"|<script\b[^>]*\bsrc\s*=\s*[\"']?(?:https?:)?//"
    r"|@import\s+(?:url\()?\s*[\"']?(?:https?:)?//"
    r"|url\(\s*[\"']?(?:https?:)?//",
    re.IGNORECASE,
)


def _outline_message(match: re.Match[str]) -> str | None:
    if "disabled" in match.group(1):
        return None  # WCAG exempts disabled controls, and DESIGN.md says so
    return f"{match.group(0)} is an outline/neutral token used as text: secondary text takes on-surface-variant"


# ----------------------------------------------------------------- registry

_MONEY_MODULES = (
    "corollary/engine/ledger.py",
    "corollary/engine/grouping.py",
    "corollary/engine/ingest.py",
    "corollary/engine/risk/",
    "corollary/engine/execution/",
    "corollary/wire.py",
    "corollary/db/types.py",
    "corollary/db/seed.py",
    "corollary/instruments.py",
)

RULES: tuple[Rule, ...] = (
    Rule(
        "PY-DOTENV", BACKEND, ("corollary/",), (), (".py",),
        "CLAUDE.md Commands: nothing under corollary/ reads .env; rules 2 and 6",
        _dotenv, money=True,
    ),
    Rule(
        "PY-LOG-CONFIG", BACKEND, ("corollary/",), ("corollary/db/migrations/env.py",), (".py",),
        "CLAUDE.md Commands: nothing under corollary/ configures logging; the launcher passes --log-config",
        _log_config,
    ),
    Rule(
        "PY-NAIVE-TIME", BACKEND, ("corollary/",), (), (".py",),
        "CLAUDE.md Conventions: timestamps stored UTC, never assume local",
        _naive_time,
    ),
    Rule(
        "PY-DECIMAL-FROM-FLOAT", BACKEND, ("corollary/",), (), (".py",),
        "CLAUDE.md Conventions: money as Decimal, never float",
        _decimal_from_float, money=True,
    ),
    Rule(
        "PY-MONEY-FLOAT", BACKEND, _MONEY_MODULES, (), (".py",),
        "CLAUDE.md Conventions: money as Decimal, never float",
        _money_float, money=True,
    ),
    Rule(
        "PY-SQL-INEXACT", BACKEND, ("corollary/",), ("corollary/db/types.py",), (".py",),
        "CLAUDE.md Conventions: money columns use corollary.db.types.Money; Numeric coerces to REAL on SQLite",
        _sql_inexact, money=True,
    ),
    Rule(
        "PY-FEED-LITERAL", BACKEND, ("corollary/",), ("corollary/data/providers/alpaca.py",), (".py",),
        "CLAUDE.md market data: feed names are configuration, never literals",
        _feed_literal,
    ),
    Rule(
        "PY-SESSION-TIME", BACKEND, ("corollary/",), ("corollary/calendars.py",), (".py",),
        "CLAUDE.md Conventions: session boundaries come from a market calendar",
        _session_time,
    ),
    Rule(
        "PY-MULTIPLIER-100", BACKEND, ("corollary/",), (), (".py",),
        "CLAUDE.md market data: multipliers are per contract, from the contract's terms",
        _multiplier_100, money=True,
    ),
    Rule(
        "WEB-SPACING-NAME", WEB, ("web/src/",), (), (".css",),
        "CLAUDE.md Tailwind v4 traps: named --spacing-* keys redefine max-w-*",
        _regex_rule(_SPACING_NAMED, lambda m: f"{m.group(0).rstrip(':').strip()} shadows a size utility", _code_only),
    ),
    Rule(
        "WEB-DURATION-KEY", WEB, ("web/src/",), (), (".css",),
        "CLAUDE.md Tailwind v4 traps: duration-* reads --transition-duration-*",
        _regex_rule(_DURATION_KEY, lambda m: f"{m.group(0).rstrip(':').strip()} emits no utility", _code_only),
    ),
    Rule(
        "WEB-OUTLINE-TEXT", WEB, ("web/src/",), (), (".ts", ".tsx", ".css"),
        "CLAUDE.md Frontend: outline tokens and neutral are not text colors",
        _regex_rule(_OUTLINE_TEXT, _outline_message, _with_strings),
    ),
    Rule(
        "WEB-MATH-RANDOM", WEB, ("web/src/",), (), (".ts", ".tsx"),
        "CLAUDE.md Frontend: fixtures are deterministic, a seeded PRNG, never Math.random()",
        _regex_rule(_MATH_RANDOM, lambda m: "Math.random() makes fixtures and screenshots flake", _code_only),
    ),
    Rule(
        "WEB-STORAGE", WEB, ("web/src/",), ("web/src/lib/theme.ts",), (".ts", ".tsx"),
        "CLAUDE.md Frontend + rule 5: theme.ts is the only state that survives a reload",
        _regex_rule(_STORAGE, lambda m: f"{m.group(1)} outside lib/theme.ts persists state across a reload", _code_only),
    ),
    Rule(
        "WEB-REMOTE-ASSET", WEB, ("web/index.html", "web/src/"), (), (".html", ".css"),
        "CLAUDE.md Frontend: fonts self-hosted, the terminal renders with no internet",
        _regex_rule(_REMOTE_ASSET, lambda m: "loads an asset from the network", _with_strings),
    ),
)

RULE_IDS = tuple(rule.id for rule in RULES)


# ----------------------------------------------------------------- running


def tracked_files(root: Path) -> list[str]:
    """Every file under the rules' scopes, repo-relative."""
    found: set[str] = set()
    for rule in RULES:
        for prefix in rule.scope:
            target = root / prefix
            if prefix.endswith("/"):
                if target.is_dir():
                    for path in target.rglob("*"):
                        rel = path.relative_to(root).as_posix()
                        if path.is_file() and "/node_modules/" not in f"/{rel}" and rule.applies_to(rel):
                            found.add(rel)
            elif target.is_file() and rule.applies_to(prefix):
                found.add(prefix)
    return sorted(found)


def lint(
    root: Path,
    files: Iterable[str],
    *,
    parts: Sequence[str] = PARTS,
    whole_tree: bool = False,
    allowlist: Sequence[tuple[str, str, str, str]] = ALLOWLIST,
) -> list[Hit]:
    """Every hit in ``files`` (repo-relative) under the rules of ``parts``."""
    rules = [rule for rule in RULES if rule.part in parts]
    used: set[int] = set()
    hits: list[Hit] = []
    sources: list[tuple[Source, list[Rule]]] = []
    for rel in sorted(set(files)):
        applicable = [rule for rule in rules if rule.applies_to(rel)]
        if not applicable:
            continue
        path = root / rel
        if not path.is_file():
            continue  # a deletion: nothing left to lint
        # utf-8-sig: Python imports a file with a byte-order mark, but ast.parse refuses the mark.
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        sources.append((Source(rel, text, text.splitlines()), applicable))
    unreadable = prepare_ts([(s.rel, s.text) for s, _ in sources if s.rel.endswith(_TS_SUFFIXES)])
    for source, applicable in sources:
        rel = source.rel
        if rel in unreadable:
            hits.append(
                Hit(rel, 0, "LINT-UNREADABLE", f"cannot blank TypeScript: {unreadable[rel]}", "scripts/rules_lint.py")
            )
            continue
        if rel.endswith(".py") and _parse(source) is None:
            hits.append(Hit(rel, 0, "LINT-UNREADABLE", "cannot parse Python", "scripts/rules_lint.py"))
            continue
        for rule in applicable:
            for line, message in rule.check(source):
                shown = source.line(line)
                exempt = _allowlisted(rel, rule.id, shown, allowlist)
                if exempt is not None:
                    used.add(exempt)
                    continue
                hits.append(Hit(rel, line, rule.id, message, rule.ref, shown.strip()))
    if whole_tree:
        # Only an entry whose file is here can be stale here. A file that is
        # gone from the real repo is the tests' finding, not a --root run's.
        for index, (listed, rule_id, snippet, _reason) in enumerate(allowlist):
            rule_part = next((r.part for r in RULES if r.id == rule_id), None)
            if index not in used and rule_part in parts and (root / listed).is_file():
                hits.append(
                    Hit(listed, 0, "ALLOWLIST-STALE", f"no {rule_id} hit contains {snippet!r}", "scripts/rules_lint.py")
                )
    return sorted(set(hits), key=lambda h: (h.path, h.line, h.rule, h.message))


def _allowlisted(rel: str, rule_id: str, line: str, allowlist: Sequence[tuple[str, str, str, str]]) -> int | None:
    for index, (path, listed_rule, snippet, _reason) in enumerate(allowlist):
        if path == rel and listed_rule == rule_id and snippet in line:
            return index
    return None


def _resolve(root: Path, raw_paths: Sequence[str]) -> tuple[list[str], list[str]]:
    """Repo-relative files for ``raw_paths``, and the ones that name nothing."""
    top = root.resolve()
    files: list[str] = []
    unknown: list[str] = []
    for raw in raw_paths:
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = Path.cwd() / candidate
        try:
            rel = candidate.resolve().relative_to(top).as_posix()
        except ValueError:
            unknown.append(raw)
            continue
        if candidate.is_dir():
            files += [p.relative_to(top).as_posix() for p in candidate.resolve().rglob("*") if p.is_file()]
        elif candidate.exists() or _known_to_git(root, rel):
            files.append(rel)
        else:
            unknown.append(raw)
    return files, unknown


def _known_to_git(root: Path, rel: str) -> bool:
    result = subprocess.run(
        ["git", "ls-files", "--error-unmatch", "--", rel], cwd=root, capture_output=True, check=False
    )
    if result.returncode == 0:
        return True
    head = subprocess.run(["git", "cat-file", "-e", f"HEAD:{rel}"], cwd=root, capture_output=True, check=False)
    return head.returncode == 0


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="rules_lint.py", description=__doc__.splitlines()[0])
    parser.add_argument("paths", nargs="*", help="lint only these files or directories")
    parser.add_argument("--part", choices=PARTS, help="only the rules of one gate part")
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="the repo to lint (default: this one)")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return OK if exc.code == 0 else USAGE_ERROR

    root: Path = args.root.resolve()
    parts = (args.part,) if args.part else PARTS
    if args.paths:
        files, unknown = _resolve(root, args.paths)
        if unknown:
            print("rules_lint: not a path in this repo, on disk or in git: " + ", ".join(unknown), file=sys.stderr)
            return USAGE_ERROR
        whole = False
    else:
        files = tracked_files(root)
        whole = True

    hits = lint(root, files, parts=parts, whole_tree=whole)
    for hit in hits:
        print(hit.render())
    scanned = len({f for f in files if any(r.applies_to(f) for r in RULES if r.part in parts)})
    rules = sum(1 for r in RULES if r.part in parts)
    scope = "whole tree" if whole else "the paths given"
    if hits:
        print(f"rules_lint: {len(hits)} hit(s), {rules} rules over {scanned} files ({scope})")
        return HITS
    print(f"rules_lint: clean, {rules} rules over {scanned} files ({scope})")
    return OK


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
