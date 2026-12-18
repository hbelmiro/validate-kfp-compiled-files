"""Unit tests for the action.yaml composite action definition."""

import re
import subprocess
from pathlib import Path

import pytest
import yaml

ACTION_PATH = Path(__file__).resolve().parents[1] / "action.yaml"


@pytest.fixture(scope="module")
def action() -> dict:
    """Load action.yaml as a parsed dict."""
    with open(ACTION_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f)


@pytest.fixture(scope="module")
def runs_steps(action: dict) -> list[dict]:
    """Return the composite action's steps."""
    return action["runs"]["steps"]


def test_requirements_file_input_is_optional(action: dict) -> None:
    """requirements-file must not be required (uv works without it)."""
    inputs = action["inputs"]
    assert "requirements-file" in inputs
    assert inputs["requirements-file"].get("required") is not True


def test_setup_uv_step_present(runs_steps: list[dict]) -> None:
    """The action must install uv itself via astral-sh/setup-uv (pinned SHA)."""
    uses = [step.get("uses", "") for step in runs_steps]
    setup_uv = [u for u in uses if u.startswith("astral-sh/setup-uv@")]
    assert len(setup_uv) == 1
    # Pinned by full commit SHA, not a mutable tag.
    ref = setup_uv[0].split("@", 1)[1]
    assert len(ref) == 40 and all(c in "0123456789abcdef" for c in ref)


def test_no_pip_install_step(runs_steps: list[dict]) -> None:
    """The action must not use pip directly."""
    pip_pattern = re.compile(r"\bpip3?\b|\bpython3?\s+-m\s+pip\b")
    for step in runs_steps:
        run = step.get("run", "")
        assert not pip_pattern.search(run)


def test_verify_step_uses_uv_run_no_project(runs_steps: list[dict]) -> None:
    """The verify step must run in an ephemeral env with kfp available."""
    verify = [s for s in runs_steps if "verify_kfp_compiled.py" in s.get("run", "")]
    assert len(verify) == 1
    run = verify[0]["run"]
    assert "uv run" in run
    assert "--no-project" in run
    assert '--with "kfp>=2.18.3"' in run


def test_verify_step_passes_requirements_file_as_with_requirements(
    runs_steps: list[dict],
) -> None:
    """When requirements-file is given it must flow into --with-requirements."""
    verify = next(s for s in runs_steps if "verify_kfp_compiled.py" in s.get("run", ""))
    assert '--with-requirements "$REQUIREMENTS_FILE"' in verify["run"]
    assert verify["env"]["REQUIREMENTS_FILE"] == "${{ inputs.requirements-file }}"


def test_verify_step_passes_untrusted_inputs_via_env(runs_steps: list[dict]) -> None:
    """Untrusted inputs must reach the shell via env vars, not interpolation."""
    verify = next(s for s in runs_steps if "verify_kfp_compiled.py" in s.get("run", ""))
    assert verify["env"]["MAP_FILE"] == "${{ inputs.pipelines-map-file }}"
    assert verify["env"]["COMPILE_ARGS"] == "${{ inputs.compile-args }}"
    run = verify["run"]
    assert "inputs.pipelines-map-file" not in run
    assert "inputs.compile-args" not in run
    assert "inputs.requirements-file" not in run
    assert '--map-file "$MAP_FILE"' in run
    assert '"--compile-args=$COMPILE_ARGS"' in run


def test_verify_step_modified_only_interpolation_is_guarded(
    runs_steps: list[dict],
) -> None:
    """modified-only must reach the shell only as a comparison ternary, never raw."""
    verify = next(s for s in runs_steps if "verify_kfp_compiled.py" in s.get("run", ""))
    run = verify["run"]
    assert (
        "${{ inputs.modified-only == 'true' && '--modified-only' || '' }}" in run
    ), "modified-only must use the guarded comparison ternary"
    # The guarded ternary above is the only place the input may appear.
    stripped = run.replace(
        "${{ inputs.modified-only == 'true' && '--modified-only' || '' }}", ""
    )
    assert "inputs.modified-only" not in stripped


def test_requirements_file_expansion_omits_flag_when_unset(
    runs_steps: list[dict],
) -> None:
    """The ${REQUIREMENTS_FILE:+...} form must expand to nothing when unset.

    First asserts the exact expansion form against action.yaml, then proves
    its bash behavior: dropping the ':+' suffix would pass an empty
    --with-requirements argument to uv.
    """
    verify = next(s for s in runs_steps if "verify_kfp_compiled.py" in s.get("run", ""))
    assert '${REQUIREMENTS_FILE:+--with-requirements "$REQUIREMENTS_FILE"}' in verify["run"]

    expansion = 'printf "[%s]" "${REQUIREMENTS_FILE:+--with-requirements "$REQUIREMENTS_FILE"}"'
    unset = subprocess.run(
        ["bash", "-c", expansion],
        capture_output=True,
        text=True,
        check=False,
        env={},
    )
    assert unset.stdout == "[]"

    set_ = subprocess.run(
        ["bash", "-c", expansion],
        capture_output=True,
        text=True,
        check=False,
        env={"REQUIREMENTS_FILE": "req.txt"},
    )
    assert set_.stdout == "[--with-requirements req.txt]"
