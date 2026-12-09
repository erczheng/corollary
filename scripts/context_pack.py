"""Context packs: the excerpts a step needs, copied verbatim, provably current.

From the repo root::

    uv run python scripts/context_pack.py build NAME REF [REF ...]   # write the pack
    uv run python scripts/context_pack.py check PACK                 # is it still exact?
    uv run python scripts/context_pack.py refresh PACK               # rebuild from its refs

A spec here runs 2,500-4,000 lines, and an implementer that reads one whole
on every dispatch and every fix round pays for that each time. A pack is the
part of the spec, and of the code, that one step needs, in one file the
orchestrator builds once and every round of that step reuses.

**No model writes any part of a pack.** The orchestrator names *references*;
this script copies the lines they point at, byte for byte, each prefixed with
its line number in the source. There is no summary, no paraphrase and no
free-text field, so a pack cannot say anything its sources do not. A
reference that does not resolve to exactly one place fails the build, and
nothing is written. A pack over ``--max-lines`` also fails rather than being
cut short, because a truncated excerpt is an omission that looks complete.

A REF is a repo-relative path, in one of five forms:

- ``path``: the whole file;
- ``path:START-END`` or ``path:N``: those lines, 1-based and inclusive;
- ``path#Heading``: a Markdown section, from its heading through the line
  before the next heading at the same or a higher level. The text matches a
  heading exactly, or else must be the unique prefix of one (``C8.``).
  Headings inside fenced code are not headings;
- ``path::Name``: a Python ``def``, ``class`` or module-level assignment
  (``Class.method`` for a method), with its decorators and the ``#`` comment
  lines directly above it;
- ``path::*``: a Python file's outline -- the signature lines of every
  top-level ``def`` and ``class`` and of each class's methods, and nothing
  else. Still verbatim: whole source lines, only fewer of them.

Refused: paths outside the repo, git-ignored paths (``logs/``,
``.claude/scratch/``), and secret-bearing names (``.env``, ``.env.*`` other
than ``.env.example``, ``*.pem``, ``*.key``). Rule 6: a pack is read by
agents and must never carry a credential.

**A pack is checked before it is trusted.** ``build`` writes
``.claude/scratch/context/NAME.md`` (gitignored) and a manifest beside it
holding the refs and the sha256 of each excerpt and of the pack. ``check``
re-resolves every ref against the files as they are now and compares the
result with the pack byte for byte: ``OK``, ``STALE`` (a source changed, or
a ref no longer resolves -- the pack is out of date), or ``CHANGED`` (the
pack file was edited by hand). ``refresh`` rebuilds from the stored refs.
It selects nothing new, so it is safe for any agent to run.

What a pack cannot prevent is a ref that was never named. Its header says
so, and every reader may still open any file directly.

Exit codes: 0 OK (or built); 1 STALE or CHANGED; 3 CANNOT VERIFY (no
manifest, or one this version cannot read); 4 usage error, including a ref
that does not resolve or a pack over the limit.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

OK = 0
DIFFERS = 1
CANNOT_VERIFY = 3
USAGE_ERROR = 4

VERSION = 1
DEFAULT_MAX_LINES = 1500
PACK_DIR = Path(".claude/scratch/context")
_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$")
_RANGE = re.compile(r"^(?P<path>.+):(?P<start>\d+)(?:-(?P<end>\d+))?$")
_HEADING = re.compile(r"^(?P<hashes>#{1,6})[ \t]+(?P<text>.*?)[ \t]*#*[ \t]*$")
_FENCE = re.compile(r"^[ \t]{0,3}(?P<fence>`{3,}|~{3,})")
_FENCE_CLOSE = re.compile(r"^[ \t]{0,3}(?P<fence>`{3,}|~{3,})[ \t]*$")


class RefError(Exception):
    """A ref that does not resolve to exactly one place."""


class ManifestError(RefError):
    """A manifest that is missing, or that this version cannot read."""


@dataclass(frozen=True)
class Excerpt:
    ref: str
    path: str
    ranges: tuple[tuple[int, int], ...]
    lines: tuple[str, ...]  # the whole source file's lines, for rendering

    def body(self) -> list[str]:
        """The excerpt's lines, each with its source line number."""
        width = len(str(self.ranges[-1][1]))
        out: list[str] = []
        for index, (start, end) in enumerate(self.ranges):
            if index:
                out.append(" " * width + " | ...")
            for number in range(start, end + 1):
                out.append(f"{number:>{width}} | {self.lines[number - 1]}")
        return out

    def describe(self) -> str:
        spans = ", ".join(f"{a}" if a == b else f"{a}-{b}" for a, b in self.ranges)
        return f"`{self.path}` lines {spans}"

    def digest(self) -> str:
        return _sha("\n".join(self.body()))


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ resolving


def repo_root(start: Path) -> Path:
    out = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"], cwd=start, capture_output=True, text=True, check=True
    )
    return Path(out.stdout.strip())


def secret_bearing(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    if name == ".env.example":
        return False
    return name == ".env" or name.startswith(".env.") or name.endswith((".pem", ".key"))


def _ignored(root: Path, path: str) -> bool:
    out = subprocess.run(["git", "check-ignore", "-q", "--", path], cwd=root, capture_output=True)
    return out.returncode == 0


def read_lines(root: Path, path: str) -> tuple[str, ...]:
    """The file's lines, without their line endings. Refuses what a pack may not carry."""
    if not path or path.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", path) or "\\" in path:
        raise RefError(f"{path!r}: give a repo-relative path with forward slashes")
    target = (root / path).resolve()
    if not target.is_relative_to(root.resolve()):
        raise RefError(f"{path!r} is outside the repository")
    if secret_bearing(path):
        raise RefError(f"{path!r} is a secret-bearing path; a pack never carries one (rule 6)")
    if not target.is_file():
        raise RefError(f"{path!r} is not a file")
    if _ignored(root, path):
        raise RefError(f"{path!r} is git-ignored; a pack quotes only project files")
    try:
        text = target.read_bytes().decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RefError(f"{path!r} is not UTF-8 text: {exc}") from exc
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return tuple(line.removesuffix("\r") for line in lines)


def _headings(lines: Sequence[str]) -> list[tuple[int, int, str]]:
    """``(line number, level, text)`` for each ATX heading outside fenced code."""
    found: list[tuple[int, int, str]] = []
    fence: str | None = None
    for number, line in enumerate(lines, start=1):
        if fence is not None:
            closing = _FENCE_CLOSE.match(line)
            if closing and closing.group("fence")[0] == fence[0] and len(closing.group("fence")) >= len(fence):
                fence = None
            continue
        opened = _FENCE.match(line)
        if opened:
            fence = opened.group("fence")
            continue
        match = _HEADING.match(line)
        if match:
            found.append((number, len(match.group("hashes")), match.group("text")))
    return found


def _section(path: str, lines: Sequence[str], wanted: str) -> tuple[int, int]:
    heads = _headings(lines)
    exact = [h for h in heads if h[2] == wanted]
    matches = exact or [h for h in heads if h[2].startswith(wanted)]
    if not wanted.strip() or not matches:
        raise RefError(f"{path}: no heading is or starts with {wanted!r}")
    if len(matches) > 1:
        where = ", ".join(f"line {h[0]} {h[2]!r}" for h in matches[:6])
        raise RefError(f"{path}: {wanted!r} matches {len(matches)} headings ({where}); name it exactly")
    start, level, _ = matches[0]
    end = len(lines)
    for number, other, _ in heads:
        if number > start and other <= level:
            end = number - 1
            break
    while end > start and not lines[end - 1].strip():
        end -= 1
    return start, end


def _parse_python(path: str, lines: Sequence[str]) -> ast.Module:
    if not path.endswith(".py"):
        raise RefError(f"{path}: '::' refs read Python only; use a line range or a heading")
    try:
        return ast.parse("\n".join(lines), filename=path)
    except SyntaxError as exc:
        raise RefError(f"{path}: does not parse: {exc}") from exc


def _start_with_comments(node: ast.AST, lines: Sequence[str]) -> int:
    decorators: list[ast.expr] = getattr(node, "decorator_list", [])
    start = min([getattr(node, "lineno"), *(d.lineno for d in decorators)])
    while start > 1 and lines[start - 2].lstrip().startswith("#"):
        start -= 1
    return start


def _bound_names(node: ast.stmt) -> list[str]:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    targets: list[ast.expr] = []
    if isinstance(node, ast.Assign):
        targets = list(node.targets)
    elif isinstance(node, ast.AnnAssign):
        targets = [node.target]
    return [t.id for t in targets if isinstance(t, ast.Name)]


def _symbol(path: str, lines: Sequence[str], dotted: str) -> tuple[int, int]:
    scope: list[ast.stmt] = list(_parse_python(path, lines).body)
    node: ast.stmt | None = None
    for part in dotted.split("."):
        found = [n for n in scope if part in _bound_names(n)]
        if len(found) != 1:
            what = "no" if not found else f"{len(found)}"
            raise RefError(f"{path}: {what} definitions of {part!r} where {dotted!r} looks for one")
        node = found[0]
        scope = list(node.body) if isinstance(node, ast.ClassDef) else []
    assert node is not None and node.end_lineno is not None
    return _start_with_comments(node, lines), node.end_lineno


def _header_end(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef, lines: Sequence[str]) -> int:
    first = node.body[0]
    shares_line = lines[first.lineno - 1][: first.col_offset].strip() != ""
    return first.lineno if shares_line else first.lineno - 1


def _outline(path: str, lines: Sequence[str]) -> tuple[tuple[int, int], ...]:
    spans: list[tuple[int, int]] = []
    defs = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    for node in _parse_python(path, lines).body:
        if not isinstance(node, defs):
            continue
        start = min([node.lineno, *(d.lineno for d in node.decorator_list)])
        spans.append((start, _header_end(node, lines)))
        if isinstance(node, ast.ClassDef):
            for member in node.body:
                if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    begin = min([member.lineno, *(d.lineno for d in member.decorator_list)])
                    spans.append((begin, _header_end(member, lines)))
    if not spans:
        raise RefError(f"{path}: has no def or class to outline")
    return _merge(spans)


def _merge(spans: Sequence[tuple[int, int]]) -> tuple[tuple[int, int], ...]:
    merged: list[tuple[int, int]] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return tuple(merged)


def resolve(root: Path, ref: str) -> Excerpt:
    """One ref to one excerpt, or :class:`RefError`."""
    if "::" in ref:
        path, _, name = ref.partition("::")
        lines = read_lines(root, path)
        ranges = _outline(path, lines) if name == "*" else (_symbol(path, lines, name),)
    elif "#" in ref:
        path, _, heading = ref.partition("#")
        lines = read_lines(root, path)
        ranges = (_section(path, lines, heading),)
    elif match := _RANGE.match(ref):
        path = match.group("path")
        lines = read_lines(root, path)
        start = int(match.group("start"))
        end = int(match.group("end") or start)
        if not 1 <= start <= end <= len(lines):
            raise RefError(f"{path}: lines {start}-{end} are not within its {len(lines)} lines")
        ranges = ((start, end),)
    else:
        path = ref
        lines = read_lines(root, path)
        if not lines:
            raise RefError(f"{path}: is empty")
        ranges = ((1, len(lines)),)
    return Excerpt(ref, path, ranges, lines)


# ------------------------------------------------------------------ rendering


def render(name: str, excerpts: Sequence[Excerpt]) -> str:
    pack = (PACK_DIR / f"{name}.md").as_posix()
    out = [
        f"# Context pack: {name}",
        "",
        f"Built by `scripts/context_pack.py` from {len(excerpts)} reference(s). Every line below",
        "is copied verbatim from the file named above it and prefixed with its line",
        "number there. Nothing is summarized or paraphrased. Nothing outside these",
        "excerpts is in this pack: for anything else, read the file itself.",
        "",
        f"Before relying on it: `uv run python scripts/context_pack.py check {pack}`",
        "",
    ]
    for excerpt in excerpts:
        out += [f"## {excerpt.ref}", "", excerpt.describe(), "", "```text", *excerpt.body(), "```", ""]
    return "\n".join(out)


def _manifest_path(pack: Path) -> Path:
    return pack.with_suffix(".json")


def build(root: Path, name: str, refs: Sequence[str], max_lines: int) -> tuple[Path, int]:
    excerpts = [resolve(root, ref) for ref in dict.fromkeys(refs)]
    text = render(name, excerpts)
    count = text.count("\n") + 1
    if count > max_lines:
        raise RefError(
            f"the pack would be {count} lines, over --max-lines {max_lines}; name narrower refs "
            "(a heading's subsection, a line range, '::*' for an outline) rather than cut it short"
        )
    pack = root / PACK_DIR / f"{name}.md"
    pack.parent.mkdir(parents=True, exist_ok=True)
    manifest = {
        "version": VERSION,
        "name": name,
        "max_lines": max_lines,
        "refs": [e.ref for e in excerpts],
        "excerpts": [
            {"ref": e.ref, "path": e.path, "ranges": [list(r) for r in e.ranges], "sha256": e.digest()}
            for e in excerpts
        ],
        "pack_sha256": _sha(text),
    }
    pack.write_bytes(text.encode("utf-8"))
    _manifest_path(pack).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return pack, count


def _load_manifest(pack: Path) -> dict[str, Any]:
    manifest_file = _manifest_path(pack)
    try:
        data = json.loads(manifest_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ManifestError(f"cannot read the manifest {manifest_file}: {exc}") from exc
    if not isinstance(data, dict) or data.get("version") != VERSION:
        raise ManifestError(f"{manifest_file} is not a version-{VERSION} manifest")
    refs = data.get("refs")
    if not isinstance(refs, list) or not refs or not all(isinstance(r, str) for r in refs):
        raise ManifestError(f"{manifest_file} holds no refs")
    excerpts = data.get("excerpts")
    if not isinstance(data.get("name"), str) or not isinstance(excerpts, list):
        raise ManifestError(f"{manifest_file} is missing its name or excerpts")
    if not all(isinstance(e, dict) for e in excerpts):
        raise ManifestError(f"{manifest_file} has an excerpt that is not an object")
    return data


def check(root: Path, pack: Path) -> tuple[int, list[str]]:
    """``(exit code, report lines)``. Never edits anything."""
    try:
        manifest = _load_manifest(pack)
    except RefError as exc:
        return CANNOT_VERIFY, [f"CANNOT VERIFY: {exc}"]
    recorded = {e.get("ref"): e.get("sha256") for e in manifest["excerpts"]}
    problems: list[str] = []
    excerpts: list[Excerpt] = []
    for ref in manifest["refs"]:
        try:
            excerpt = resolve(root, ref)
        except RefError as exc:
            problems.append(f"STALE: {ref}: {exc}")
            continue
        excerpts.append(excerpt)
        if excerpt.digest() != recorded.get(ref):
            problems.append(f"STALE: {ref}: {excerpt.path} changed since the pack was built")
    if problems:
        return DIFFERS, problems + ["run `context_pack.py refresh` on it, or read the files directly"]
    try:
        on_disk = pack.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return CANNOT_VERIFY, [f"CANNOT VERIFY: cannot read {pack}: {exc}"]
    expected = render(str(manifest["name"]), excerpts)
    if on_disk != expected or _sha(on_disk) != manifest.get("pack_sha256"):
        return DIFFERS, [f"CHANGED: {pack} is not what its refs render; it was edited. Refresh it."]
    return OK, [f"OK: {len(excerpts)} excerpt(s) match their sources exactly"]


def refresh(root: Path, pack: Path) -> tuple[Path, int]:
    manifest = _load_manifest(pack)
    max_lines = manifest.get("max_lines")
    return build(
        root,
        str(manifest["name"]),
        list(manifest["refs"]),
        max_lines if isinstance(max_lines, int) else DEFAULT_MAX_LINES,
    )


# ------------------------------------------------------------------ command line


def _pack_arg(raw: str) -> Path:
    path = Path(raw)
    return path if path.is_absolute() else Path.cwd() / path


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="context_pack.py", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    make = sub.add_parser("build", help="write .claude/scratch/context/NAME.md from REFs")
    make.add_argument("name")
    make.add_argument("refs", nargs="+")
    make.add_argument("--max-lines", type=int, default=DEFAULT_MAX_LINES)
    for command in ("check", "refresh"):
        sub.add_parser(command).add_argument("pack")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return OK if exc.code == 0 else USAGE_ERROR

    root = repo_root(Path.cwd())
    try:
        if args.command == "check":
            code, report = check(root, _pack_arg(args.pack))
            print("\n".join(report))
            return code
        if args.command == "refresh":
            pack, count = refresh(root, _pack_arg(args.pack))
        else:
            if not _NAME.match(args.name):
                print("context_pack: NAME is lowercase letters, digits, '.', '_' or '-'", file=sys.stderr)
                return USAGE_ERROR
            pack, count = build(root, args.name, args.refs, args.max_lines)
    except ManifestError as exc:
        print(f"context_pack: CANNOT VERIFY: {exc}; nothing written", file=sys.stderr)
        return CANNOT_VERIFY
    except RefError as exc:
        print(f"context_pack: {exc}; nothing written", file=sys.stderr)
        return USAGE_ERROR if args.command == "build" else DIFFERS
    print(f"BUILT: {pack.relative_to(root).as_posix()} ({count} lines)")
    return OK


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
