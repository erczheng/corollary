"""The simplifier's tripwire: a legibility edit never moves a file's behavior surface.

From the repo root::

    uv run python scripts/simplify_guard.py snapshot FILE ...       # before editing
    uv run python scripts/simplify_guard.py check SNAPSHOT [FILE ...]  # after editing

``corollary-simplifier`` may make code easier for a human to read and nothing
else. ``snapshot`` copies the step's files to
``.claude/scratch/simplify/<UTC timestamp>/<same relative path>`` (gitignored)
and prints that directory; it is also the backup a failed check restores
from. ``check`` compares each file's *behavior surface* in the snapshot with
the file on disk, and prints one line per file: ``OK``, ``CHANGED`` with each
difference, or ``CANNOT VERIFY`` with the reason.

**The surface is what a legibility edit never touches and a behavior edit
almost always does.** It is compared as multisets, so a literal that moves
into a named intermediate or a private helper still counts once, while one
that is changed, dropped or duplicated does not.

Python, read with :mod:`ast`:

- string literals, f-string parts included, docstrings and other bare
  string statements excluded (editing those is allowed);
- every other literal: numbers, ``True``/``False``/``None``, bytes, ``...``;
- operators: each comparison (``<``, ``is not``, ``in`` ...), arithmetic and
  bitwise operator (binary and augmented), unary ``-``/``+``/``~``, and each
  ``and``/``or`` joint. ``not`` is left out, so an early return written as
  ``if not (<the original condition>): return`` passes;
- public names -- module and class level, not ``_``-prefixed (dunders are
  public) -- with their full signatures, decorators, bases and annotations;
- raised and caught exception names, imports, and the keyword names passed
  in calls;
- every name a file calls or references -- builtins, imports, attributes
  (``ROUND_HALF_UP`` for ``ROUND_HALF_EVEN`` is a behavior change no literal
  shows), and the file's own constants, functions and locals. The one
  exception is what a rename or an extracted helper looks like: a name
  that **one version binds and the other never mentions** is left out.
  So ``MAX_TRADE`` swapped for ``MAX_DAILY_LOSS``, or ``halt`` for
  ``flatten``, is caught when both names exist in both versions, and so is
  a deleted binding that lets a builtin of the same name show through.
  ``_``-prefixed attribute names are left out, so a private attribute may
  be renamed;
- control flow: each ``if``, ``while``, ``for``, ``with`` item, ``try``,
  ``match`` and case, ``break``, ``continue``, and comprehension ``for``;
- counts of ``await``, ``yield``, ``assert``, ``del``, ``global`` and
  ``nonlocal``. ``return`` is not counted: an early return adds one. (An
  early ``continue`` does add one, so that form is restored: it fails
  closed.)

TypeScript and TSX, read with the ``typescript`` compiler API in
``web/scripts/simplify-surface.mjs``: string, template and JSX text (rendered
text is behavior, ``−`` against ``-`` included), numbers, operator tokens
(``&&``, ``||``, ``??``, comparisons, arithmetic, ``?.``, ``? :``; not ``!``,
not plain ``=``), exported names with their parameter types and defaults,
imports, object-literal keys, JSX attribute names, class members, external
calls and references, and counts of ``await``/``throw``/``typeof``/spread.

**It fails closed.** A changed file of any other type, a file that will not
parse, a file missing from the snapshot, or TypeScript with no working
``node`` and ``typescript`` is ``CANNOT VERIFY``, never ``OK``. A file whose
bytes are unchanged is ``OK`` whatever its type. It cannot see everything:
two branches swapped, or statements reordered, keep the same surface. It is
a necessary condition for a cleanup, not a sufficient one; the gate and the
reviewers after it still judge.

Exit codes: 0 every file OK; 1 at least one CHANGED; 3 at least one CANNOT
VERIFY (which outranks 1); 4 usage error, including a path outside the repo.
"""

from __future__ import annotations

import argparse
import ast
import datetime as dt
import hashlib
import json
import shutil
import subprocess
import sys
import warnings
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

OK = 0
CHANGED = 1
CANNOT_VERIFY = 3
USAGE_ERROR = 4

MANIFEST = ".snapshot.json"
SCRATCH = Path(".claude") / "scratch" / "simplify"
PYTHON_SUFFIXES = {".py"}
TS_SUFFIXES = {".ts", ".tsx"}
TS_HELPER = Path("web") / "scripts" / "simplify-surface.mjs"
#: This checkout, which holds the helper and the ``typescript`` it imports,
#: whichever repo's files are being checked.
HOME = Path(__file__).resolve().parents[1]


class CannotVerify(Exception):
    """The surface could not be read, so the file cannot be called unchanged."""


@dataclass
class Surface:
    """One file's behavior surface: counted keys, plus the names it binds."""

    counts: Counter[str] = field(default_factory=Counter)
    signatures: dict[str, str] = field(default_factory=dict)
    local: set[str] = field(default_factory=set)
    #: Counted keys that name something reached by name, and so drop out
    #: when the name is bound in either version of the file.
    by_name: dict[str, str] = field(default_factory=dict)


# ----------------------------------------------------------------- python


def _is_private(name: str) -> bool:
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def _bare_strings(tree: ast.AST) -> set[int]:
    """ids of string constants that are whole statements: docstrings and the like."""
    found: set[int] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            found.add(id(node.value))
    return found


_OPERATORS: dict[type[ast.AST], str] = {
    ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.MatMult: "@", ast.Div: "/",
    ast.Mod: "%", ast.Pow: "**", ast.LShift: "<<", ast.RShift: ">>",
    ast.BitOr: "|", ast.BitXor: "^", ast.BitAnd: "&", ast.FloorDiv: "//",
    ast.Eq: "==", ast.NotEq: "!=", ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">",
    ast.GtE: ">=", ast.Is: "is", ast.IsNot: "is not", ast.In: "in",
    ast.NotIn: "not in", ast.USub: "unary -", ast.UAdd: "unary +",
    ast.Invert: "~", ast.And: "and", ast.Or: "or",
}  # fmt: skip


#: Statement kinds counted as control flow. ``If`` covers ``elif``, which is
#: a nested ``If``; an early return keeps the count, since it moves a branch
#: rather than adding one.
_CONTROL_FLOW: dict[type[ast.AST], str] = {
    ast.If: "if", ast.While: "while", ast.For: "for", ast.AsyncFor: "async for",
    ast.Try: "try", ast.TryStar: "try*", ast.Break: "break", ast.Continue: "continue",
    ast.Match: "match", ast.match_case: "case", ast.comprehension: "comprehension for",
}  # fmt: skip


def _op(node: ast.AST) -> str:
    return _OPERATORS[type(node)]


def _annotation_nodes(tree: ast.AST) -> set[int]:
    """ids of every node inside an annotation: types, not runtime behavior.

    Public annotations are compared through the signatures instead, so a
    private helper's ``-> Decimal`` is not counted as a new use of ``Decimal``.
    """
    roots: list[ast.AST] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.arg) and node.annotation is not None:
            roots.append(node.annotation)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.returns is not None:
            roots.append(node.returns)
        elif isinstance(node, ast.AnnAssign):
            roots.append(node.annotation)
    return {id(inner) for root in roots for inner in ast.walk(root)}


def _python_locals(tree: ast.AST) -> set[str]:
    """Every name the file binds itself: assignments, parameters, defs, classes."""
    bound: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            bound.add(node.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(node.name)
        elif isinstance(node, ast.arg):
            bound.add(node.arg)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            bound.add(node.name)
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            bound.add(node.name)
    return bound


def _signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    kind = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    decorators = "".join(f"@{ast.unparse(d)} " for d in node.decorator_list)
    returns = f" -> {ast.unparse(node.returns)}" if node.returns else ""
    return f"{decorators}{kind}({ast.unparse(node.args)}){returns}"


def _class_signature(node: ast.ClassDef) -> str:
    decorators = "".join(f"@{ast.unparse(d)} " for d in node.decorator_list)
    bases = [ast.unparse(b) for b in node.bases] + [ast.unparse(k) for k in node.keywords]
    return f"{decorators}class({', '.join(bases)})"


def _public_signatures(body: Iterable[ast.stmt], prefix: str, out: dict[str, str]) -> None:
    for stmt in body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if not _is_private(stmt.name):
                out[prefix + stmt.name] = _signature(stmt)
        elif isinstance(stmt, ast.ClassDef):
            if not _is_private(stmt.name):
                out[prefix + stmt.name] = _class_signature(stmt)
                _public_signatures(stmt.body, f"{prefix}{stmt.name}.", out)
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            if not _is_private(stmt.target.id):
                out[prefix + stmt.target.id] = f"{stmt.target.id}: {ast.unparse(stmt.annotation)}"
        elif isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                for name in ast.walk(target):
                    if isinstance(name, ast.Name) and not _is_private(name.id):
                        out[prefix + name.id] = f"{name.id} (assigned)"
        elif isinstance(stmt, (ast.If, ast.Try, ast.TryStar)):
            # Module-level `if TYPE_CHECKING:` / `try: import` blocks still bind public names.
            # Handlers first, so a name the body also binds keeps the body's signature.
            for handler in getattr(stmt, "handlers", []):
                _public_signatures(handler.body, prefix, out)
            for block in (getattr(stmt, "body", []), getattr(stmt, "orelse", []), getattr(stmt, "finalbody", [])):
                _public_signatures(block, prefix, out)


def _exception_names(node: ast.expr | None) -> list[str]:
    if node is None:
        return []
    if isinstance(node, ast.Tuple):
        return [n for elt in node.elts for n in _exception_names(elt)]
    if isinstance(node, ast.Call):
        return [ast.unparse(node.func)]
    return [ast.unparse(node)]


def python_surface(source: str, filename: str = "<file>") -> Surface:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        try:
            tree = ast.parse(source, filename=filename)
        except SyntaxError as exc:
            raise CannotVerify(f"does not parse: {exc.msg} (line {exc.lineno})") from exc

    surface = Surface(local=_python_locals(tree))
    counts = surface.counts
    bare = _bare_strings(tree) | _annotation_nodes(tree)
    call_targets: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            call_targets.add(id(node.func))

    for node in ast.walk(tree):
        if id(node) in bare:
            continue
        if isinstance(node, ast.Constant):
            if isinstance(node.value, str):
                counts[f"string {node.value!r}"] += 1
            else:
                counts[f"literal {type(node.value).__name__} {node.value!r}"] += 1
        elif isinstance(node, ast.Compare):
            for op in node.ops:
                counts[f"operator {_op(op)!r}"] += 1
        elif isinstance(node, (ast.BinOp, ast.AugAssign)):
            suffix = "=" if isinstance(node, ast.AugAssign) else ""
            counts[f"operator {_op(node.op) + suffix!r}"] += 1
        elif isinstance(node, ast.UnaryOp) and not isinstance(node.op, ast.Not):
            counts[f"operator {_op(node.op)!r}"] += 1
        elif isinstance(node, ast.BoolOp):
            counts[f"operator {_op(node.op)!r}"] += len(node.values) - 1
        elif isinstance(node, ast.Raise):
            for name in _exception_names(node.exc):
                counts[f"raise {name}"] += 1
            if node.exc is None:
                counts["raise (re-raise)"] += 1
        elif isinstance(node, ast.ExceptHandler):
            for name in _exception_names(node.type) or ["(bare except)"]:
                counts[f"except {name}"] += 1
        elif isinstance(node, ast.Import):
            for alias in node.names:
                counts[f"import {alias.name}" + (f" as {alias.asname}" if alias.asname else "")] += 1
        elif isinstance(node, ast.ImportFrom):
            module = "." * node.level + (node.module or "")
            for alias in node.names:
                as_part = f" as {alias.asname}" if alias.asname else ""
                counts[f"import {alias.name} from {module}{as_part}"] += 1
        elif isinstance(node, ast.keyword):
            counts[f"keyword {node.arg}=" if node.arg else "keyword **"] += 1
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            key = f"{'call' if id(node) in call_targets else 'reference'} {node.id}"
            counts[key] += 1
            surface.by_name[key] = node.id
        elif isinstance(node, ast.Attribute) and not _is_private(node.attr):
            kind = "call" if id(node) in call_targets else "attribute"
            counts[f"{kind} .{node.attr}"] += 1
        elif isinstance(node, tuple(_CONTROL_FLOW)):
            counts[f"flow {_CONTROL_FLOW[type(node)]}"] += 1
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            counts["flow with" if isinstance(node, ast.With) else "flow async with"] += len(node.items)
        elif isinstance(node, ast.Await):
            counts["await"] += 1
        elif isinstance(node, ast.Yield):
            counts["yield"] += 1
        elif isinstance(node, ast.YieldFrom):
            counts["yield from"] += 1
        elif isinstance(node, ast.Assert):
            counts["assert"] += 1
        elif isinstance(node, ast.Delete):
            counts["del"] += len(node.targets)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            word = "global" if isinstance(node, ast.Global) else "nonlocal"
            for name in node.names:
                counts[f"{word} {name}"] += 1

    assert isinstance(tree, ast.Module)
    _public_signatures(tree.body, "", surface.signatures)
    return surface


# ----------------------------------------------------------------- typescript


def ts_surfaces(paths: Sequence[Path], node: str | None = None) -> dict[Path, Surface]:
    """Each file's surface from the Node helper, in one process."""
    node = node or shutil.which("node")
    helper = HOME / TS_HELPER
    if node is None:
        raise CannotVerify("no `node` on PATH, so TypeScript cannot be read")
    if not helper.is_file():
        raise CannotVerify(f"{TS_HELPER.as_posix()} is missing")
    try:
        result = subprocess.run(
            [node, str(helper), *(str(p) for p in paths)],
            cwd=HOME / "web",
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        raise CannotVerify(f"could not start node: {exc}") from exc
    try:
        payload = json.loads(result.stdout)
    except ValueError as exc:
        detail = (result.stderr.strip().splitlines() or ["no output"])[-1]
        raise CannotVerify(f"the TypeScript helper failed: {detail}") from exc
    if not isinstance(payload, dict) or payload.get("ok") is not True:
        reason = payload.get("error") if isinstance(payload, dict) else "malformed output"
        raise CannotVerify(f"the TypeScript helper failed: {reason}")

    found: dict[Path, Surface] = {}
    for path in paths:
        entry = payload["files"].get(str(path))
        if not isinstance(entry, dict):
            raise CannotVerify(f"the TypeScript helper returned nothing for {path.name}")
        if entry.get("error"):
            # Reported per file, so one unparsable file fails only itself.
            found[path] = Surface(signatures={"__error__": str(entry["error"])})
            continue
        surface = Surface(
            counts=Counter({str(k): int(v) for k, v in entry["counts"].items()}),
            signatures={str(k): str(v) for k, v in entry["exports"].items()},
            local={str(n) for n in entry["local"]},
            by_name={str(k): str(v) for k, v in entry["byName"].items()},
        )
        found[path] = surface
    return found


# ----------------------------------------------------------------- comparing


def _renamed(this: Surface, other: Surface) -> set[str]:
    """Names ``this`` version binds that ``other`` neither binds nor mentions.

    That is the shape of a rename's old or new name, an extracted helper, or
    a named intermediate, and only those references drop out. A name both
    versions bind is compared like any other, and a name only one binds but
    the other still references (a binding deleted so a builtin shows
    through) is too.
    """
    return {name for name in this.local - other.local if name not in set(other.by_name.values())}


def _without_local(surface: Surface, local: set[str]) -> Counter[str]:
    return Counter(
        {key: n for key, n in surface.counts.items() if key not in surface.by_name or surface.by_name[key] not in local}
    )


def _describe(label: str, removed: Counter[str], added: Counter[str]) -> list[str]:
    if sum(removed.values()) == 1 and sum(added.values()) == 1:
        (old,), (new,) = removed.keys(), added.keys()
        (old_kind, _, was), (new_kind, _, now) = old.partition(" "), new.partition(" ")
        if old_kind == new_kind and was and now:  # "yield" and "yield from" share a first word only
            return [f"{label}: {old_kind} {was} became {now}"]
    lines = [f"{label}: removed {key}" + (f" (x{n})" if n > 1 else "") for key, n in sorted(removed.items())]
    lines += [f"{label}: added {key}" + (f" (x{n})" if n > 1 else "") for key, n in sorted(added.items())]
    return lines


def compare(label: str, before: Surface, after: Surface) -> list[str]:
    """Each difference between two surfaces, one line each; empty when equal."""
    old, new = _without_local(before, _renamed(before, after)), _without_local(after, _renamed(after, before))
    lines = _describe(label, old - new, new - old)
    for name in sorted(set(before.signatures) | set(after.signatures)):
        was, now = before.signatures.get(name), after.signatures.get(name)
        if was == now:
            continue
        if was is None:
            lines.append(f"{label}: added public name {name}: {now}")
        elif now is None:
            lines.append(f"{label}: removed public name {name}: {was}")
        else:
            lines.append(f"{label}: public {name} changed: {was} -> {now}")
    return lines


# ----------------------------------------------------------------- snapshot


def repo_root(start: Path) -> Path:
    result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"], cwd=start, capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise SystemExit(f"simplify_guard: not inside a git repository: {start}")
    return Path(result.stdout.strip()).resolve()


def _relative(root: Path, cwd: Path, raw: str) -> str | None:
    """``raw`` as a repo-relative POSIX path, or None when it is outside the repo."""
    candidate = Path(raw)
    if not candidate.is_absolute():
        candidate = cwd / candidate
    try:
        return candidate.resolve().relative_to(root).as_posix()
    except ValueError:
        return None


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot(
    root: Path, cwd: Path, files: Sequence[str], now: Callable[[], dt.datetime] | None = None
) -> tuple[Path | None, list[str]]:
    """Copy ``files`` under a new snapshot directory; return it, or the refusals."""
    refused: list[str] = []
    rels: list[str] = []
    for raw in files:
        rel = _relative(root, cwd, raw)
        if rel is None or rel in ("", "."):
            refused.append(f"{raw}: outside the repository")
        elif not (root / rel).is_file():
            refused.append(f"{raw}: not a file on disk")
        else:
            rels.append(rel)
    if refused or not rels:
        return None, refused or ["no files given"]

    stamp = (now or (lambda: dt.datetime.now(dt.UTC)))().strftime("%Y%m%dT%H%M%S%fZ")
    base = root / SCRATCH / stamp
    directory, n = base, 0
    while directory.exists():
        n += 1
        directory = base.with_name(f"{stamp}-{n}")
    manifest: dict[str, str] = {}
    for rel in rels:
        target = directory / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / rel, target)
        manifest[rel] = _sha256(target)
    (directory / MANIFEST).write_text(json.dumps({"files": manifest}, indent=2) + "\n", encoding="utf-8")
    return directory, []


# ----------------------------------------------------------------- check


@dataclass
class Verdict:
    path: str
    status: int
    lines: list[str] = field(default_factory=list)


def _surface_pair(
    rel: str, old: Path, new: Path, ts: dict[Path, Surface] | None
) -> tuple[Surface, Surface]:
    suffix = Path(rel).suffix
    if suffix in PYTHON_SUFFIXES:
        return (
            python_surface(old.read_text(encoding="utf-8"), rel),
            python_surface(new.read_text(encoding="utf-8"), rel),
        )
    assert ts is not None
    pair = ts[old], ts[new]
    for surface in pair:
        if "__error__" in surface.signatures:
            raise CannotVerify(f"does not parse: {surface.signatures['__error__']}")
    return pair


def check(root: Path, cwd: Path, snapshot_dir: Path, files: Sequence[str], node: str | None = None) -> list[Verdict]:
    manifest_path = snapshot_dir / MANIFEST
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))["files"]
    except (OSError, ValueError, KeyError, TypeError):
        return [Verdict(str(snapshot_dir), CANNOT_VERIFY, [f"{snapshot_dir}: CANNOT VERIFY: no snapshot manifest"])]

    wanted: list[str] = []
    verdicts: list[Verdict] = []
    for raw in files or list(manifest):
        rel = _relative(root, cwd, raw) if files else raw
        if rel is None:
            verdicts.append(Verdict(raw, CANNOT_VERIFY, [f"{raw}: CANNOT VERIFY: outside the repository"]))
        elif rel not in manifest or not (snapshot_dir / rel).is_file():
            verdicts.append(Verdict(rel, CANNOT_VERIFY, [f"{rel}: CANNOT VERIFY: not in the snapshot"]))
        else:
            wanted.append(rel)

    pending: list[str] = []
    for rel in wanted:
        old, new = snapshot_dir / rel, root / rel
        if not new.is_file():
            verdicts.append(Verdict(rel, CHANGED, [f"{rel}: CHANGED", f"{rel}: the file was deleted"]))
        elif new.read_bytes() == old.read_bytes():
            verdicts.append(Verdict(rel, OK, [f"{rel}: OK (unchanged)"]))
        elif Path(rel).suffix not in PYTHON_SUFFIXES | TS_SUFFIXES:
            verdicts.append(
                Verdict(rel, CANNOT_VERIFY, [f"{rel}: CANNOT VERIFY: the simplifier may not edit a {Path(rel).suffix or 'suffixless'} file"])
            )
        else:
            pending.append(rel)

    ts: dict[Path, Surface] | None = None
    ts_error: str | None = None
    ts_paths = [p for rel in pending if Path(rel).suffix in TS_SUFFIXES for p in (snapshot_dir / rel, root / rel)]
    if ts_paths:
        try:
            ts = ts_surfaces(ts_paths, node)
        except CannotVerify as exc:
            ts_error = str(exc)

    for rel in pending:
        if Path(rel).suffix in TS_SUFFIXES and ts_error is not None:
            verdicts.append(Verdict(rel, CANNOT_VERIFY, [f"{rel}: CANNOT VERIFY: {ts_error}"]))
            continue
        try:
            before, after = _surface_pair(rel, snapshot_dir / rel, root / rel, ts)
        except (CannotVerify, OSError, UnicodeDecodeError) as exc:
            verdicts.append(Verdict(rel, CANNOT_VERIFY, [f"{rel}: CANNOT VERIFY: {exc}"]))
            continue
        diff = compare(rel, before, after)
        if diff:
            verdicts.append(Verdict(rel, CHANGED, [f"{rel}: CHANGED", *diff]))
        else:
            verdicts.append(Verdict(rel, OK, [f"{rel}: OK (edited, surface unchanged)"]))
    return verdicts


def overall(verdicts: Sequence[Verdict]) -> int:
    statuses = {v.status for v in verdicts}
    if CANNOT_VERIFY in statuses:
        return CANNOT_VERIFY
    return CHANGED if CHANGED in statuses else OK


# ----------------------------------------------------------------- main


def main(argv: Sequence[str], cwd: Path | None = None, node: str | None = None) -> int:
    parser = argparse.ArgumentParser(prog="simplify_guard.py", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    snap = sub.add_parser("snapshot", help="copy files before a cleanup; print the snapshot directory")
    snap.add_argument("files", nargs="+")
    chk = sub.add_parser("check", help="compare files with a snapshot's behavior surface")
    chk.add_argument("snapshot")
    chk.add_argument("files", nargs="*")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return OK if exc.code == 0 else USAGE_ERROR

    here = (cwd or Path.cwd()).resolve()
    root = repo_root(here)
    if args.command == "snapshot":
        directory, refused = snapshot(root, here, args.files)
        if directory is None:
            for line in refused:
                print(f"simplify_guard: {line}", file=sys.stderr)
            return USAGE_ERROR
        print(directory)
        return OK

    snapshot_dir = Path(args.snapshot)
    if not snapshot_dir.is_absolute():
        snapshot_dir = here / snapshot_dir
    verdicts = check(root, here, snapshot_dir.resolve(), args.files, node=node)
    for verdict in verdicts:
        for line in verdict.lines:
            print(line)
    code = overall(verdicts)
    word = {OK: "every file OK", CHANGED: "behavior surface CHANGED", CANNOT_VERIFY: "CANNOT VERIFY"}[code]
    print(f"== simplify_guard: {word} -> exit {code} ==")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
