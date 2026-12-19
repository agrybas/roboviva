#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Licence allow-list for the runtime dependencies and the bundled fonts (02 section 8.2, 07 7.4).

* **Dependencies.** The runtime closure of ``uv.lock`` (the base dependencies and the ``server`` and
  ``aws`` extras; the dev group never ships) is checked against the allow-list: MIT, BSD-2-Clause,
  BSD-3-Clause, Apache-2.0, ISC, HPND, MIT-CMU and PSF-2.0. SIL OFL-1.1 is for font files only, and
  MPL-2.0 (data files only) does not occur in the runtime set, so neither is accepted for a
  package. The packages of the pydantic stack and the other base dependencies must be in the lock
  with their expected licence, and the lock must not have lost one. A transitive package of an extra
  that is not named here is accepted when its licence is on the list. The licence is read from the
  installed distribution's metadata (``License-Expression``, else the classifiers, else the
  ``License`` text); a package that is not installed is only checked by name unless
  ``--require-installed`` is given (CI syncs every extra and passes it).
* **Fonts.** Exactly the five bundled font files may exist, each family with its licence text, and
  the texts must be the SIL OFL 1.1. With ``--wheel`` the same check runs on the built wheel, which
  must also carry the AGPL text, ``THIRD_PARTY_NOTICES`` and an OFL-1.1 licence expression.

Usage: check_licenses.py [--lock uv.lock] [--wheel WHEEL] [--require-installed]
"""

from __future__ import annotations

import argparse
import importlib.metadata
import re
import tomllib
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from importlib.metadata import PackageMetadata

ROOT = Path(__file__).resolve().parent.parent
FONT_DIR = "roboviva/renderers/pdf/assets/fonts/"
FONT_DIR_IN_TREE = ROOT / "src" / FONT_DIR

PACKAGE_ALLOWED = frozenset(
    {"MIT", "BSD-2-Clause", "BSD-3-Clause", "Apache-2.0", "ISC", "HPND", "MIT-CMU", "PSF-2.0"}
)
FONT_ALLOWED = frozenset({"OFL-1.1"})

# The base dependencies (02 section 8.2 / 07 section 7.4): name -> licences it may carry.
EXPECTED_BASE: Mapping[str, frozenset[str]] = {
    "pydantic": frozenset({"MIT"}),
    "pydantic-core": frozenset({"MIT"}),
    "pydantic-settings": frozenset({"MIT"}),
    "annotated-types": frozenset({"MIT"}),
    "typing-inspection": frozenset({"MIT"}),
    "typing-extensions": frozenset({"PSF-2.0"}),
    "python-dotenv": frozenset({"BSD-3-Clause"}),
    "reportlab": frozenset({"BSD-3-Clause"}),
    "pillow": frozenset({"MIT-CMU", "HPND"}),
    "charset-normalizer": frozenset({"MIT"}),
    "truststore": frozenset({"MIT"}),
}
# The extras' own packages (checked when they are in the lock's closure).
EXPECTED_EXTRAS: Mapping[str, frozenset[str]] = {
    "fastapi": frozenset({"MIT"}),
    "starlette": frozenset({"BSD-3-Clause"}),
    "uvicorn": frozenset({"BSD-3-Clause"}),
    "h11": frozenset({"MIT"}),
    "boto3": frozenset({"Apache-2.0"}),
    "botocore": frozenset({"Apache-2.0"}),
}

# Packages that only a platform marker reaches (a Windows-only runtime dependency, say). CI runs on
# Linux and cannot install them, so their licence cannot be read there: each must be named here
# with the licence it was reviewed under, and is then checked by name. Empty today.
EXPECTED_MARKED: Mapping[str, frozenset[str]] = {}

EXPECTED_FONT_FILES = frozenset(
    {
        "LiberationSans-Bold.ttf",
        "LiberationSans-BoldItalic.ttf",
        "LiberationSans-Italic.ttf",
        "LiberationSans-Regular.ttf",
        "RobovivaSymbols.ttf",
    }
)
FONT_EXTENSIONS = (
    ".ttf",
    ".otf",
    ".ttc",
    ".otc",
    ".woff",
    ".woff2",
    ".pfb",
    ".pfa",
    ".afm",
    ".dfont",
)
# licence file -> a phrase it must contain (compared case-insensitively, whitespace collapsed)
LICENCE_FILES: Mapping[str, str] = {
    "licenses/LiberationSans-OFL.txt": "SIL OPEN FONT LICENSE Version 1.1",
    "licenses/NotoSansSymbols2-OFL.txt": "SIL OPEN FONT LICENSE Version 1.1",
    "licenses/RobovivaSymbols-NOTICE.txt": "SIL Open Font License 1.1",
}

_ALIASES: Mapping[str, str] = {
    "mit": "MIT",
    "mit license": "MIT",
    "bsd": "BSD-3-Clause",
    "bsd license": "BSD-3-Clause",
    "bsd-3-clause": "BSD-3-Clause",
    "bsd 3-clause": "BSD-3-Clause",
    "bsd-2-clause": "BSD-2-Clause",
    "apache": "Apache-2.0",
    "apache-2.0": "Apache-2.0",
    "apache 2.0": "Apache-2.0",
    "apache license 2.0": "Apache-2.0",
    "apache software license": "Apache-2.0",
    "isc license": "ISC",
    "python software foundation license": "PSF-2.0",
    "psf-2.0": "PSF-2.0",
    "mit-cmu": "MIT-CMU",
    "historical permission notice and disclaimer (hpnd)": "HPND",
}
_CLASSIFIER = "License :: OSI Approved :: "
# "BSD license", "BSD 3-Clause license" and so on; never the 4-clause (advertising) form
_BSD_TEXT = re.compile(
    r"^bsd(?!.*(?:4|four|advertis))(?:[ -]*[23][ -]clause)?(?: licen[cs]e)?$", re.I
)


def _spdx(token: str) -> str | None:
    return _ALIASES.get(token.strip().lower())


def licence_expression(metadata: PackageMetadata) -> str | None:
    """The package's licence as an SPDX expression, or None when it cannot be read.

    ``License-Expression`` wins. Otherwise every ``License ::`` classifier must map to an id (joined
    with AND, the stricter reading of a dual licence); one that does not map makes the licence
    unreadable, and the free text is never consulted to overrule it. Without classifiers the free
    ``License`` text must be one of the known names or a 2- or 3-clause BSD text. Anything else is
    None, which the gate reports as a problem: the reading fails closed.
    """
    expression = metadata.get("License-Expression")
    if expression:
        return str(expression).strip()
    declared = [c for c in metadata.get_all("Classifier") or [] if c.startswith("License ::")]
    if declared:
        # every licence classifier must be an OSI one that maps; any other (proprietary, "Other")
        # makes the licence unreadable, and the free text never overrules it
        ids = [
            _spdx(c.removeprefix(_CLASSIFIER)) if c.startswith(_CLASSIFIER) else None
            for c in declared
        ]
        if all(ids):
            return " AND ".join(dict.fromkeys(i for i in ids if i))
        return None
    text = str(metadata.get("License") or "").strip()
    first = re.split(r"[\n(,;]", text, maxsplit=1)[0].strip()
    found = _spdx(first) or _spdx(text)
    if found is None and _BSD_TEXT.match(first):
        found = "BSD-3-Clause"
    return found


def accepts(expression: str, allowed: frozenset[str]) -> bool:
    """Whether an SPDX expression is satisfiable from ``allowed`` (``OR`` picks, ``AND`` all)."""
    tokens: list[str] = re.findall(r"\(|\)|[^\s()]+", expression)
    position = 0

    def peek() -> str | None:
        return tokens[position] if position < len(tokens) else None

    def take() -> str:
        nonlocal position
        position += 1
        return tokens[position - 1] if position <= len(tokens) else ""

    def atom() -> bool:
        if peek() == "(":
            take()
            value = disjunction()
            if peek() != ")":
                return False  # unbalanced
            take()
            return value
        token = take()
        return token.removesuffix("+") in allowed

    def conjunction() -> bool:
        value = atom()
        while peek() == "AND":
            take()
            value = atom() and value
        return value

    def disjunction() -> bool:
        value = conjunction()
        while peek() == "OR":
            take()
            value = conjunction() or value
        return value

    if not tokens:
        return False
    result = disjunction()
    return result and position == len(tokens)


def _closure(lock: Mapping[str, object]) -> tuple[dict[str, str], set[str]]:
    """The runtime set as ``{name: "base" | extra}``, and the names only a marker reaches."""
    packages = {p["name"]: p for p in lock["package"]}  # type: ignore[attr-defined]
    root = next(p for p in packages.values() if p.get("source", {}).get("editable") == ".")
    origin: dict[str, str] = {}
    unconditional: set[str] = set()

    def visit(edges: Sequence[Mapping[str, object]], where: str, *, conditional: bool) -> None:
        for edge in edges:
            name = str(edge["name"])
            marked = conditional or "marker" in edge
            if not marked:
                unconditional.add(name)
            package = packages[name]
            # a dependency's own extras pull in the optional dependencies it names
            for extra in edge.get("extra", []):  # type: ignore[attr-defined]
                visit(
                    package.get("optional-dependencies", {}).get(extra, []),
                    where,
                    conditional=marked,
                )
            if name in origin:
                continue
            origin[name] = where
            visit(package.get("dependencies", []), where, conditional=marked)

    visit(root.get("dependencies", []), "base", conditional=False)
    for extra, deps in sorted(root.get("optional-dependencies", {}).items()):
        visit(deps, extra, conditional=False)
    return origin, set(origin) - unconditional


def runtime_closure(lock: Mapping[str, object]) -> dict[str, str]:
    """Every package the project ships with, as ``{name: "base" | extra name}``.

    Dependency markers are ignored, so the set is a superset of what any one platform installs.
    """
    return _closure(lock)[0]


def _installed_metadata(name: str) -> PackageMetadata | None:
    try:
        return importlib.metadata.metadata(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def check_packages(
    lock: Mapping[str, object],
    metadata_of: Callable[[str], PackageMetadata | None] = _installed_metadata,
    *,
    require_installed: bool = False,
) -> tuple[list[str], list[str]]:
    """Return ``(problems, notes)`` for the runtime closure of ``lock``."""
    origin, marked = _closure(lock)
    problems: list[str] = []
    notes: list[str] = []
    problems += [
        f"{name}: expected in the resolved runtime set but missing from uv.lock"
        for name in sorted(EXPECTED_BASE)
        if origin.get(name) != "base"
    ]
    problems += [
        f"{name}: a new base dependency; name it in 02 section 8.2 and EXPECTED_BASE"
        for name, where in sorted(origin.items())
        if where == "base" and name not in EXPECTED_BASE
    ]
    for name, where in sorted(origin.items()):
        expected = EXPECTED_BASE.get(name) or EXPECTED_EXTRAS.get(name)
        metadata = metadata_of(name)
        if metadata is None:
            if name in marked:
                if name in EXPECTED_MARKED:
                    notes.append(f"{name}: only a platform marker reaches it; checked by name")
                else:
                    problems.append(
                        f"{name}: only a platform marker reaches it and it is not installed here; "
                        "name it with its licence in EXPECTED_MARKED"
                    )
            elif require_installed:
                problems.append(f"{name}: not installed, so its licence cannot be read")
            else:
                notes.append(f"{name}: not installed here, checked by name only")
            continue
        expression = licence_expression(metadata)
        if expression is None:
            problems.append(f"{name}: no licence could be read from its metadata")
        elif not accepts(expression, PACKAGE_ALLOWED):
            problems.append(f"{name} ({where}): licence {expression!r} is not on the allow-list")
        elif expected is not None and not accepts(expression, expected):
            problems.append(
                f"{name}: licence {expression!r} is not the expected {sorted(expected)}"
            )
    return problems, notes


def check_fonts(files: Mapping[str, Callable[[], bytes]]) -> list[str]:
    """Check the bundled fonts. ``files`` maps names relative to the fonts folder to readers."""
    problems: list[str] = []
    fonts = {n for n in files if n.lower().endswith(FONT_EXTENSIONS)}
    for extra in sorted(fonts - EXPECTED_FONT_FILES):
        problems.append(f"font file {extra}: not on the allow-list (no other font may ship)")
    for missing in sorted(EXPECTED_FONT_FILES - fonts):
        problems.append(f"font file {missing}: expected but missing")
    for name, phrase in LICENCE_FILES.items():
        if name not in files:
            problems.append(f"{name}: the licence text of a bundled font is missing")
            continue
        text = " ".join(files[name]().decode("utf-8", errors="replace").split()).lower()
        if phrase.lower() not in text:
            problems.append(f"{name}: does not read as {phrase!r}")
    return problems


def _tree_files() -> dict[str, Callable[[], bytes]]:
    return {
        p.relative_to(FONT_DIR_IN_TREE).as_posix(): p.read_bytes
        for p in sorted(FONT_DIR_IN_TREE.rglob("*"))
        if p.is_file()
    }


def check_wheel(wheel: Path) -> list[str]:
    """The font and licence checks on a built wheel, plus the metadata a scanner reads."""
    problems: list[str] = []
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
        files = {
            n.removeprefix(FONT_DIR): (lambda n=n: archive.read(n))
            for n in names
            if n.startswith(FONT_DIR) and not n.endswith("/")
        }
        problems += check_fonts(files)
        for required in ("LICENSE", "THIRD_PARTY_NOTICES"):
            if not any(n.endswith(f".dist-info/licenses/{required}") for n in names):
                problems.append(f"{required}: not shipped in the wheel's licence files")
        (meta_name,) = [n for n in names if n.endswith(".dist-info/METADATA")]
        expression = next(
            (
                line.split(":", 1)[1].strip()
                for line in archive.read(meta_name).decode("utf-8").splitlines()
                if line.startswith("License-Expression:")
            ),
            "",
        )
    allowed = PACKAGE_ALLOWED | FONT_ALLOWED
    everything = allowed | {"AGPL-3.0-or-later"}
    # both licences are mandatory: dropping either from the allowed set must make it fail
    covers = not accepts(expression, everything - {"AGPL-3.0-or-later"}) and not accepts(
        expression, everything - {"OFL-1.1"}
    )
    if not covers or not accepts(expression, everything):
        problems.append(f"wheel License-Expression {expression!r} must cover the code and OFL-1.1")
    return problems


def main(argv: Sequence[str] | None = None) -> int:
    """Run the checks; return the exit code."""
    parser = argparse.ArgumentParser(description="Licence allow-list check")
    parser.add_argument("--lock", type=Path, default=ROOT / "uv.lock")
    parser.add_argument("--wheel", type=Path, help="also check this built wheel")
    parser.add_argument("--require-installed", action="store_true")
    args = parser.parse_args(argv)
    with args.lock.open("rb") as handle:
        lock = tomllib.load(handle)
    problems, notes = check_packages(lock, require_installed=args.require_installed)
    problems += check_fonts(_tree_files())
    if args.wheel is not None:
        problems += check_wheel(args.wheel)
    for note in notes:
        print(f"note: {note}")
    for problem in problems:
        print(f"LICENCE: {problem}")
    if not problems:
        print(f"check_licenses: ok ({len(runtime_closure(lock))} runtime packages, 5 fonts)")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
