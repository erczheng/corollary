"""tests/scope_guard.py: a test that reads docs or web files must say so.

The gate keeps a backend pass across edits it believes no backend test reads.
A test that reads one without the ``whole_tree`` marker makes that belief
false, and nothing else would notice: the gate would go on answering green.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]

CONFTEST = f"""
import sys
from pathlib import Path
sys.path.insert(0, {str(REPO)!r})
from tests.scope_guard import ScopeGuard

def pytest_configure(config):
    config.pluginmanager.register(ScopeGuard(Path(__file__).parent))
"""

TESTS = """
import os
import shutil
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]

def test_reads_a_doc():
    (ROOT / "docs" / "spec.md").read_text()

@pytest.mark.whole_tree
def test_reads_a_doc_and_says_so():
    (ROOT / "docs" / "spec.md").read_text()

def test_reads_the_code():
    (ROOT / "corollary" / "engine.py").read_text()

def test_reads_a_web_file_the_backend_depends_on():
    (ROOT / "web" / "src" / "lib" / "types.ts").read_text()

def test_lists_a_directory():
    os.listdir(ROOT / "docs")

def test_swallows_the_error():
    try:
        open(ROOT / "web" / "missing.css")
    except OSError:
        pass

def test_reads_a_relative_path(monkeypatch):
    monkeypatch.chdir(ROOT / "docs")
    open("spec.md").close()

@pytest.fixture(scope="module")
def doc():
    return (ROOT / "CLAUDE.md").read_text()

@pytest.mark.whole_tree
def test_reads_through_a_module_fixture_and_says_so(doc):
    pass

def test_reuses_what_the_module_fixture_read(doc):
    pass

@pytest.fixture(scope="module")
def from_doc(doc):
    return len(doc)

def test_reuses_it_through_another_fixture(from_doc):
    pass

def test_uses_no_such_fixture():
    pass

class TestOverride:
    @pytest.fixture(scope="class")
    def doc(self, doc):
        return len(doc)

    @pytest.mark.whole_tree
    def test_extends_the_module_fixture_and_says_so(self, doc):
        pass

    def test_extends_the_module_fixture(self, doc):
        pass

SPEC = pytest.param("docs/spec.md", marks=pytest.mark.whole_tree)

@pytest.fixture(scope="module", params=[SPEC, "corollary/engine.py"])
def one_file(request):
    return (ROOT / request.param).read_text()

def test_answers_for_its_own_parameter_only(one_file):
    pass

def test_copies_a_doc(tmp_path):
    shutil.copy2(ROOT / "docs" / "spec.md", tmp_path / "copy.md")

def test_lists_the_current_directory(monkeypatch):
    monkeypatch.chdir(ROOT / "docs")
    os.listdir()

@pytest.mark.skipif(os.name != "nt", reason="these name the same file on Windows only")
def test_spells_the_path_another_way():
    (ROOT / "DOCS" / "spec.md").read_text()

@pytest.mark.skipif(os.name != "nt", reason="a Windows prefix")
def test_uses_an_extended_path():
    open("\\\\\\\\?\\\\" + str(ROOT / "docs" / "spec.md")).close()

@pytest.fixture()
def breaks():
    yield
    (ROOT / "docs" / "spec.md").read_text()
    raise RuntimeError("teardown failed")

@pytest.mark.whole_tree
def test_whose_teardown_fails(breaks):
    pass

def test_after_it_is_not_blamed():
    pass

def test_reads_a_directory_outside_the_repo(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "spec.md").write_text("x")
"""


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    for path, text in {
        "pyproject.toml": '[tool.pytest.ini_options]\nmarkers = ["whole_tree: reads it all"]\n',
        "conftest.py": CONFTEST,
        "tests/test_reads.py": TESTS,
        "docs/spec.md": "x\n",
        "CLAUDE.md": "x\n",
        "corollary/engine.py": "x = 1\n",
        "web/src/lib/types.ts": "export {}\n",
    }.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding="utf-8")
    return root


def _pytest(project: Path) -> str:
    argv = [sys.executable, "-m", "pytest", "-p", "no:xdist", "-p", "no:cacheprovider", "-q", "-rA"]
    done = subprocess.run(argv, cwd=project, capture_output=True, text=True, encoding="utf-8", timeout=120)
    return done.stdout + done.stderr


def test_an_unmarked_read_outside_the_backends_files_fails_the_test(project: Path) -> None:
    out = _pytest(project)
    failed = set(re.findall(r"^ERROR tests/test_reads\.py::(?:\w+::)?(\w+)", out, re.MULTILINE))
    windows = {"test_spells_the_path_another_way", "test_uses_an_extended_path"}
    assert failed == {
        "test_reads_a_doc",
        "test_lists_a_directory",
        "test_swallows_the_error",
        "test_reads_a_relative_path",
        "test_reuses_what_the_module_fixture_read",
        "test_reuses_it_through_another_fixture",
        "test_extends_the_module_fixture",
        "test_copies_a_doc",
        "test_lists_the_current_directory",
        "test_whose_teardown_fails",  # for its own error, not the guard's
    } | (windows if sys.platform == "win32" else set()), out
    assert "docs/spec.md" in out and "whole_tree" in out


def test_a_read_while_importing_a_test_module_stops_the_run(project: Path) -> None:
    # It belongs to no test, so no marker could answer for it.
    (project / "tests" / "test_reads.py").write_text(
        "from pathlib import Path\nSPEC = Path('docs/spec.md').read_text()\n\ndef test_spec():\n    assert SPEC\n",
        encoding="utf-8",
    )
    out = _pytest(project)
    assert "docs/spec.md" in out and " passed" not in out, out


def test_this_suite_is_guarded(pytestconfig: pytest.Config) -> None:
    from tests.scope_guard import ScopeGuard

    assert any(isinstance(plugin, ScopeGuard) for plugin in pytestconfig.pluginmanager.get_plugins())
