"""scripts/context_pack.py: a pack says only what its sources say, and knows when it is stale.

An implementer treats a pack as the spec. The failures that matter are the
ones that would put words in the spec's mouth: an excerpt that differs from
its source, a pack edited by hand, a stale pack reported current, a section
cut short, or a ref that resolves to the wrong one of two places. Each has a
test here, and so does each path a pack must never quote.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"

SPEC = """\
# The spec

## Decisions

### C1. One rule

Rule one text.

```python
# not a heading, it is in a fence
x = 1
```

### C2. Another rule

Rule two text.

## Order of work

### Step 1

Do the thing.
"""

CODE = """\
import math

#: The limit, documented.
#: Second line.
LIMIT = 7


@staticmethod
def helper(a: int,
           b: int) -> int:
    return a + b


class Thing:
    \"\"\"Doc.\"\"\"

    def method(self) -> int:
        return 1

    async def other(self, x: int) -> None: ...
"""


@pytest.fixture()
def cp(monkeypatch: pytest.MonkeyPatch) -> Iterator[ModuleType]:
    spec = importlib.util.spec_from_file_location("context_pack", SCRIPTS / "context_pack.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "context_pack", module)
    spec.loader.exec_module(module)
    yield module


@pytest.fixture()
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitignore").write_text(".claude/scratch/\nlogs/\n", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "spec.md").write_text(SPEC, encoding="utf-8")
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "mod.py").write_text(CODE, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path.resolve()


def _excerpt_text(cp: ModuleType, repo: Path, ref: str) -> list[str]:
    """The source lines a ref resolves to, line numbers stripped."""
    return [line.split(" | ", 1)[1] for line in cp.resolve(repo, ref).body() if not line.endswith("| ...")]


# ------------------------------------------------------------------ resolving


def test_a_section_runs_to_the_next_heading_at_its_level_and_ignores_fenced_hashes(
    cp: ModuleType, repo: Path
) -> None:
    lines = _excerpt_text(cp, repo, "docs/spec.md#C1. One rule")
    assert lines[0] == "### C1. One rule"
    assert "# not a heading, it is in a fence" in lines
    assert lines[-1] == "```"
    assert not any("C2" in line for line in lines)


def test_a_higher_level_section_takes_its_subsections_whole(cp: ModuleType, repo: Path) -> None:
    lines = _excerpt_text(cp, repo, "docs/spec.md#Decisions")
    assert "### C2. Another rule" in lines and "Rule two text." in lines
    assert "## Order of work" not in lines


def test_a_unique_prefix_names_a_heading_and_an_ambiguous_one_fails(cp: ModuleType, repo: Path) -> None:
    assert _excerpt_text(cp, repo, "docs/spec.md#C2.")[0] == "### C2. Another rule"
    with pytest.raises(cp.RefError, match="matches 2 headings"):
        cp.resolve(repo, "docs/spec.md#C")
    with pytest.raises(cp.RefError, match="no heading"):
        cp.resolve(repo, "docs/spec.md#C9.")


def test_every_excerpt_line_is_the_source_line_with_its_own_number(cp: ModuleType, repo: Path) -> None:
    source = SPEC.splitlines()
    for ref in ("docs/spec.md#Decisions", "docs/spec.md:3-9", "docs/spec.md", "pkg/mod.py::*"):
        for line in cp.resolve(repo, ref).body():
            number, _, text = line.partition(" | ")
            if text == "...":
                continue
            lines = source if ref.startswith("docs") else CODE.splitlines()
            assert lines[int(number) - 1] == text, (ref, line)


def test_a_python_symbol_brings_its_decorators_and_the_comments_above_it(cp: ModuleType, repo: Path) -> None:
    assert _excerpt_text(cp, repo, "pkg/mod.py::LIMIT") == [
        "#: The limit, documented.",
        "#: Second line.",
        "LIMIT = 7",
    ]
    helper = _excerpt_text(cp, repo, "pkg/mod.py::helper")
    assert helper[0] == "@staticmethod" and helper[-1] == "    return a + b"
    assert _excerpt_text(cp, repo, "pkg/mod.py::Thing.method") == [
        "    def method(self) -> int:",
        "        return 1",
    ]
    with pytest.raises(cp.RefError, match="no definitions of 'nope'"):
        cp.resolve(repo, "pkg/mod.py::Thing.nope")


def test_an_outline_is_signature_lines_only(cp: ModuleType, repo: Path) -> None:
    lines = _excerpt_text(cp, repo, "pkg/mod.py::*")
    assert lines == [
        "@staticmethod",
        "def helper(a: int,",
        "           b: int) -> int:",
        "class Thing:",
        "    def method(self) -> int:",
        "    async def other(self, x: int) -> None: ...",
    ]


@pytest.mark.parametrize(
    "ref, message",
    [
        ("docs/spec.md:0-3", "not within"),
        ("docs/spec.md:5-999", "not within"),
        ("docs/spec.md:9-5", "not within"),
        ("docs/missing.md", "not a file"),
        ("../outside.md", "outside the repository"),
        ("docs/spec.md::Name", "Python only"),
        ("C:/x/spec.md", "repo-relative"),
    ],
)
def test_a_ref_that_does_not_resolve_is_refused(cp: ModuleType, repo: Path, ref: str, message: str) -> None:
    (repo.parent / "outside.md").write_text("x\n", encoding="utf-8")
    with pytest.raises(cp.RefError, match=message):
        cp.resolve(repo, ref)


@pytest.mark.parametrize("name", [".env", ".env.local", "deploy.pem", "id.key"])
def test_a_secret_bearing_path_is_never_quoted(cp: ModuleType, repo: Path, name: str) -> None:
    (repo / name).write_text("ALPACA_PAPER_API_KEY=value\n", encoding="utf-8")
    with pytest.raises(cp.RefError, match="secret-bearing"):
        cp.resolve(repo, name)


def test_env_example_is_quotable_and_ignored_paths_are_not(cp: ModuleType, repo: Path) -> None:
    (repo / ".env.example").write_text("ALPACA_PAPER_API_KEY=\n", encoding="utf-8")
    assert _excerpt_text(cp, repo, ".env.example") == ["ALPACA_PAPER_API_KEY="]
    (repo / "logs").mkdir()
    (repo / "logs" / "app.log").write_text('{"event": "x"}\n', encoding="utf-8")
    with pytest.raises(cp.RefError, match="git-ignored"):
        cp.resolve(repo, "logs/app.log")


# ------------------------------------------------------------------ build and check


def _build(cp: ModuleType, repo: Path, *refs: str) -> Path:
    assert cp.main(["build", "step-1", *refs]) == cp.OK
    return repo / ".claude" / "scratch" / "context" / "step-1.md"


def test_build_then_check_is_ok(cp: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pack = _build(cp, repo, "docs/spec.md#Step 1", "pkg/mod.py::*")
    assert "BUILT: .claude/scratch/context/step-1.md" in capsys.readouterr().out
    assert cp.main(["check", str(pack)]) == cp.OK
    assert "OK: 2 excerpt(s)" in capsys.readouterr().out


def test_a_source_edit_makes_the_pack_stale_and_refresh_makes_it_current(
    cp: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pack = _build(cp, repo, "docs/spec.md#Step 1")
    (repo / "docs" / "spec.md").write_text(SPEC.replace("Do the thing.", "Do the other thing."), encoding="utf-8")
    assert cp.main(["check", str(pack)]) == cp.DIFFERS
    assert "STALE: docs/spec.md#Step 1" in capsys.readouterr().out
    assert cp.main(["refresh", str(pack)]) == cp.OK
    assert "Do the other thing." in pack.read_text(encoding="utf-8")
    assert cp.main(["check", str(pack)]) == cp.OK


def test_lines_that_only_moved_are_stale_too(cp: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The pack cites line numbers, so a shifted section is a wrong citation."""
    pack = _build(cp, repo, "docs/spec.md#Step 1")
    (repo / "docs" / "spec.md").write_text("Preamble.\n\n" + SPEC, encoding="utf-8")
    assert cp.main(["check", str(pack)]) == cp.DIFFERS


def test_a_hand_edited_pack_is_changed_not_ok(cp: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pack = _build(cp, repo, "docs/spec.md#C1. One rule")
    text = pack.read_text(encoding="utf-8")
    pack.write_text(text.replace("Rule one text.", "Rule one text, except on Fridays."), encoding="utf-8")
    assert cp.main(["check", str(pack)]) == cp.DIFFERS
    assert "CHANGED" in capsys.readouterr().out


def test_a_ref_that_stops_resolving_is_stale(cp: ModuleType, repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pack = _build(cp, repo, "docs/spec.md#C2. Another rule")
    (repo / "docs" / "spec.md").write_text(SPEC.replace("### C2. Another rule", "### C2. Renamed"), encoding="utf-8")
    assert cp.main(["check", str(pack)]) == cp.DIFFERS
    assert "no heading" in capsys.readouterr().out
    assert cp.main(["refresh", str(pack)]) == cp.DIFFERS


def test_a_missing_or_foreign_manifest_cannot_verify(cp: ModuleType, repo: Path) -> None:
    pack = _build(cp, repo, "docs/spec.md#Step 1")
    manifest = pack.with_suffix(".json")
    manifest.write_text(json.dumps({"version": 99}), encoding="utf-8")
    assert cp.main(["check", str(pack)]) == cp.CANNOT_VERIFY
    assert cp.main(["refresh", str(pack)]) == cp.CANNOT_VERIFY
    manifest.unlink()
    assert cp.main(["check", str(pack)]) == cp.CANNOT_VERIFY


def test_one_bad_ref_writes_nothing(cp: ModuleType, repo: Path) -> None:
    assert cp.main(["build", "step-1", "docs/spec.md#Step 1", "docs/spec.md#C9."]) == cp.USAGE_ERROR
    assert not (repo / ".claude" / "scratch" / "context" / "step-1.md").exists()


def test_a_pack_over_the_limit_fails_rather_than_truncating(cp: ModuleType, repo: Path) -> None:
    assert cp.main(["build", "step-1", "docs/spec.md", "--max-lines", "20"]) == cp.USAGE_ERROR
    assert not (repo / ".claude" / "scratch" / "context" / "step-1.md").exists()


@pytest.mark.parametrize("name", ["Step 1", "../escape", "", "UPPER"])
def test_a_pack_name_is_a_plain_slug(cp: ModuleType, repo: Path, name: str) -> None:
    assert cp.main(["build", name, "docs/spec.md#Step 1"]) == cp.USAGE_ERROR


def test_the_pack_has_no_text_its_sources_and_the_fixed_header_do_not_supply(cp: ModuleType, repo: Path) -> None:
    """Strip the fixed header, the ref headings and the fences: every remaining line is a source line."""
    pack = _build(cp, repo, "docs/spec.md#Decisions", "pkg/mod.py::Thing")
    header = cp.render("step-1", []).splitlines()
    body = pack.read_text(encoding="utf-8").splitlines()[len(header) :]
    sources = {"docs/spec.md": SPEC.splitlines(), "pkg/mod.py": CODE.splitlines()}
    current = ""
    for line in body:
        if line.startswith("## "):
            current = line[3:].split("#")[0].split("::")[0]
            continue
        if line in ("", "```text", "```") or line.startswith("`"):
            continue
        number, _, text = line.partition(" | ")
        assert sources[current][int(number) - 1] == text
