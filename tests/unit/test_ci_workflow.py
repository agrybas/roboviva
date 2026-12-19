# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The core jobs of ci.yml are the ones 07 section 2.3 names, and ci-pass requires every one.

ci.yml runs on every push to every branch and runs everything, so it has no ``changes`` job and
builds no package (``build``); the wheel checks live in tests/packaging.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CI = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

# 07 section 2.3 minus the jobs that belong to the adapter tracks (they arrive with their code),
# minus `changes` (no path filters) and `build` (no package is built in CI)
CORE_JOBS = {
    "lint",
    "types",
    "workflows-lint",
    "repo-checks",
    "layers",
    "schemas",
    "unit",
    "harness-new",
    "harness-legacy",
    "docs",
    "supply-chain",
}
ADAPTER_JOBS = {"cli-install-smoke", "image", "lambda-zip", "sam-lint"}


def _jobs() -> set[str]:
    section = CI.split("\njobs:\n", 1)[1]
    return set(re.findall(r"^  ([a-z][a-z0-9-]*):\s*$", section, flags=re.MULTILINE))


def _needs_of_ci_pass() -> set[str]:
    match = re.search(r"^  ci-pass:.*?needs: \[([^\]]*)\]", CI, flags=re.MULTILINE | re.DOTALL)
    assert match is not None
    return {name.strip() for name in match.group(1).split(",")}


def test_the_job_list_is_the_core_set_of_the_spec() -> None:
    assert _jobs() == CORE_JOBS | {"ci-pass"}
    assert not ADAPTER_JOBS & _jobs()


def test_ci_pass_requires_every_other_job() -> None:
    assert _needs_of_ci_pass() == _jobs() - {"ci-pass"}


def test_ci_pass_fails_on_anything_but_success() -> None:
    assert "if: always()" in CI.split("  ci-pass:", 1)[1]
    assert "jq -e 'all(.[]; .result == \"success\")'" in CI


def test_every_branch_push_runs_and_nothing_is_cancelled() -> None:
    head = CI.split("\njobs:\n", 1)[0]
    assert "branches: ['**']" in head
    assert "workflow_dispatch:" in head
    assert "pull_request" not in re.sub(r"#.*", "", head)
    assert "cancel-in-progress: false" in head
    assert "group: ci-${{ github.sha }}" in head


def test_no_job_builds_or_uploads_a_package() -> None:
    body = re.sub(r"(?m)^\s*#.*$", "", CI)
    assert "uv build" not in body
    assert "upload-artifact" not in body
    assert "twine" not in body


def test_the_spec_names_every_core_job() -> None:
    spec = (ROOT / "architecture" / "07-build-ci-and-security.md").read_text(encoding="utf-8")
    graph = spec.split("### 2.3", 1)[1].split("### 2.4", 1)[0]
    for job in CORE_JOBS | ADAPTER_JOBS:
        assert job in graph, job
