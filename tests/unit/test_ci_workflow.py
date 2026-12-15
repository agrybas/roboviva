# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The core jobs of ci.yml are the ones 07 section 2.3 names, and ci-pass requires every one."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CI = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

# 07 section 2.3 minus the jobs that belong to the adapter tracks (they arrive with their code)
CORE_JOBS = {
    "changes",
    "lint",
    "types",
    "workflows-lint",
    "repo-checks",
    "layers",
    "schemas",
    "unit",
    "build",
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


def test_ci_pass_tolerates_skipped_jobs_but_not_failed_ones() -> None:
    assert "if: always()" in CI.split("  ci-pass:", 1)[1]
    assert 'all(.[]; .result == "success" or .result == "skipped")' in CI


def test_the_spec_names_every_core_job() -> None:
    spec = (ROOT / "architecture" / "07-build-ci-and-security.md").read_text(encoding="utf-8")
    graph = spec.split("### 2.3", 1)[1].split("### 2.4", 1)[0]
    for job in CORE_JOBS | ADAPTER_JOBS:
        assert job in graph, job
