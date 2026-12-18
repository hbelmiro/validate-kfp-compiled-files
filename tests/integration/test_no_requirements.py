"""Integration tests: the action works with uv and no requirements.txt.

These run as part of the default `uv run pytest -v` too; use
`-m integration` to select only them or `-m "not integration"` to skip.
The fixture fails (not skips) if `kfp dsl compile` errors.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
VERIFY_SCRIPT = REPO_ROOT / "verify_kfp_compiled.py"
REQUIREMENTS = REPO_ROOT / "tests" / "integration" / "requirements.txt"

PIPELINE_PY = """\
from kfp import dsl


@dsl.component
def hello() -> str:
    return "hi"


@dsl.pipeline(name="minimal")
def minimal_pipeline() -> str:
    return hello().output
"""


def _uv_run(cwd: Path, *cmd: str) -> subprocess.CompletedProcess:
    """Run cmd via uv inside cwd, ignoring any surrounding project."""
    return subprocess.run(
        ["uv", *cmd],
        capture_output=True,
        text=True,
        check=False,
        cwd=cwd,
    )


@pytest.fixture
def pipeline_dir(tmp_path: Path) -> Path:
    """A minimal pipeline repo with no pyproject.toml or requirements.txt."""
    py_file = tmp_path / "minimal_pipeline.py"
    py_file.write_text(PIPELINE_PY, encoding="utf-8")

    # Compile the fixture with kfp from the workspace integration-env package.
    result = _uv_run(
        REPO_ROOT,
        "run",
        "--project",
        str(REPO_ROOT),
        "--package",
        "integration-env",
        "--directory",
        str(tmp_path),
        "--",
        "kfp",
        "dsl",
        "compile",
        "--py",
        str(py_file),
        "--output",
        "minimal_pipeline.yaml",
    )
    if result.returncode != 0:
        pytest.fail(f"kfp dsl compile failed for fixture: {result.stderr}")

    (tmp_path / "map.json").write_text(
        json.dumps({"minimal_pipeline.py": "minimal_pipeline.yaml"}), encoding="utf-8"
    )
    return tmp_path


def _run_verify(cwd: Path, *extra_uv_args: str) -> subprocess.CompletedProcess:
    """Run the verifier the way action.yaml does: ephemeral uv env."""
    return _uv_run(
        cwd,
        "run",
        "--no-project",
        "--with",
        "kfp>=2.18.3",
        *extra_uv_args,
        "python",
        str(VERIFY_SCRIPT),
        "--map-file",
        "map.json",
    )


def _assert_success(result: subprocess.CompletedProcess) -> None:
    assert result.returncode == 0, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"


@pytest.mark.integration
def test_verify_passes_without_requirements(pipeline_dir: Path) -> None:
    """Verification succeeds in a bare dir with no requirements.txt."""
    _assert_success(_run_verify(pipeline_dir))


@pytest.mark.integration
def test_verify_fails_on_stale_yaml(pipeline_dir: Path) -> None:
    """Mutating the yaml makes verification fail with an out-of-date report."""
    (pipeline_dir / "minimal_pipeline.yaml").write_text("stale: true\n", encoding="utf-8")
    result = _run_verify(pipeline_dir)
    assert result.returncode == 1, f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    assert "is out of date" in result.stdout


@pytest.mark.integration
def test_verify_with_requirements_file(pipeline_dir: Path) -> None:
    """The optional requirements-file path still works via --with-requirements."""
    _assert_success(_run_verify(pipeline_dir, "--with-requirements", str(REQUIREMENTS)))
