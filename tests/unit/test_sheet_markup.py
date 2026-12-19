# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The markup boundary (02 section 5.4): escape before format, a closed output alphabet.

The expected values of the parity cases are read from the harness goldens, never written here.
"""

import ast
import itertools
import json
import re
import tomllib
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from roboviva.model.enums import Instruction
from roboviva.sheet import markup
from roboviva.sheet.markup import (
    Escaped,
    bold,
    check_markup,
    colored,
    escape_user_text,
    format_emphasis,
    instruction_markup,
    italic,
    join,
    on_markup,
    paragraph_markup,
    render_markup,
)

HARNESS = Path(__file__).resolve().parents[2] / "harness"
_TAG = re.compile(
    r"</?(?:b|i)>|<br/>|</font>|<font color=\"#[0-9A-F]{6}\">|<glyph name=\"[a-z-]+\"/>"
)


def _json(*parts: str) -> list[dict[str, Any]]:
    return json.loads(HARNESS.joinpath(*parts).read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def _pairs(name: str) -> list[Any]:
    corpus = _json("corpus", "markup", f"{name}.json")
    golden = {g["name"]: g for g in _json("golden", "markup", f"{name}.json")}
    return [pytest.param(case, golden[case["name"]], id=case["name"]) for case in corpus]


class TestParity:
    """The same cases the harness runs, in process (the harness runs them through the wheel)."""

    @pytest.mark.parametrize(("case", "golden"), _pairs("escape") + _pairs("emphasis"))
    def test_paragraph_markup(self, case: dict[str, Any], golden: dict[str, Any]) -> None:
        assert golden["ok"]
        assert paragraph_markup(case["text"]) == golden["result"]

    @pytest.mark.parametrize(("case", "golden"), _pairs("instruction"))
    def test_instruction_markup(self, case: dict[str, Any], golden: dict[str, Any]) -> None:
        assert golden["ok"]
        assert instruction_markup(case["instruction"], case["modifier"]) == golden["result"]


class TestInjectionBoundary:
    def test_escape_runs_before_emphasis(self) -> None:
        # Emphasis first would turn the rider's own markup into trusted markup; escaping first
        # leaves it as text and only the rider's asterisks become tags.
        assert paragraph_markup("**<b>x</b>**") == "<b>&lt;b⇒x&lt;/b⇒</b>"
        assert paragraph_markup("*<font color=red>x</font>*") == (
            "<i>&lt;font color=red⇒x&lt;/font⇒</i>"
        )

    @pytest.mark.parametrize(
        "text",
        [
            "<script>alert(1)</script>",
            "a & b &amp; c &lt;",
            '<font color="#FF0000">x</font>',
            '<glyph name="danger"/>',
            "<br/>",
            r"\textbf{x}",
            r"\newline",
            r"\glyph{danger}",
            r"\textcolor{#FF0000}{x}",
            "a\\",
            "\\{",
            "{}",
        ],
    )
    def test_user_text_cannot_inject_markup(self, text: str) -> None:
        out = paragraph_markup(text)
        check_markup(out)
        assert not _TAG.search(out), out

    @given(st.text())
    def test_any_text_stays_inside_the_subset_and_gains_no_trusted_tags(self, text: str) -> None:
        out = paragraph_markup(text)
        check_markup(out)
        # Only the rider's asterisks can make tags, and only <b> and <i>.
        assert not re.search(r"<(?:br/|/font|font |glyph)", out)
        if "*" not in text:
            assert not _TAG.search(out)

    @given(st.text(alphabet=st.sampled_from(list("*_\\{}<>&$#|% abc\n\u200b\u00a0"))))
    def test_a_dense_alphabet_of_specials_never_breaks_the_translation(self, text: str) -> None:
        check_markup(paragraph_markup(text))
        check_markup(render_markup(escape_user_text(text)))
        check_markup(on_markup(text, text, show_notes=True))
        check_markup(instruction_markup(text, text))

    @given(st.text(), st.text(), st.booleans())
    def test_on_cells_stay_inside_the_subset(self, description: str, note: str, show: bool) -> None:
        check_markup(on_markup(description, note, show_notes=show))

    def test_the_alphabet_is_closed(self) -> None:
        for bad in (r"\unknown", r"\textbf", "{", "}", "<", ">", "&", r"\glyph{Bad Name}", "$x$"):
            with pytest.raises(ValueError):  # noqa: PT011 - the message differs per construct
                render_markup(Escaped(bad))

    def test_colour_must_be_upper_case_hex(self) -> None:
        for bad in ("red", "#ff0000", "#FFF", '#FF0000"><b>'):
            with pytest.raises(ValueError, match="colour"):
                colored(escape_user_text("x"), bad)
        with pytest.raises(ValueError, match="colour"):
            render_markup(Escaped(r"\textcolor{red}{x}"))

    def test_check_markup(self) -> None:
        assert check_markup('<b><font color="#FFFFFF">x</font></b>&amp;&lt;') == (
            '<b><font color="#FFFFFF">x</font></b>&amp;&lt;'
        )
        for bad in (
            "<", ">", "&", "&gt;", "<u>x</u>", '<font color="red">', "<glyph name='x'/>",
            # a deletion-based check would splice these into valid entities
            "&a<b>mp;", "&&amp;lt;", "&l&amp;t;", "&<i>lt;", "&am<br/>p;x",
            # unbalanced or crossed elements
            "</b>x", "<b>x", '<font color="#000000">x', "<b><i>x</b></i>", "<i></b>",
        ):  # fmt: skip
            with pytest.raises(ValueError, match="outside the contract"):
                check_markup(bad)


def _legacy_format(text: str) -> str:
    """A literal transcription of legacy ``_format`` (no lookbehind), on escaped text."""
    flags = re.ASCII
    text = re.sub(r"\s\*\s", lambda _: r" \* ", text, flags=flags)
    text = re.sub(r"\s\*\*\s", lambda _: r" \*\* ", text, flags=flags)
    for _ in range(2):
        text = re.sub(r"(\*\*)(?!\s)((\\.|[^\\\*])*?[^\s\\])\1", r"\\textbf{\2}", text, flags=flags)
        text = re.sub(r"\*(?!\s)((\\.|[^\\\*])*?[^\s\\*])\*", r"\\emph{\1}", text, flags=flags)
    return re.sub(r"\\(\*|_)", r"\1", text)


class TestAgainstLegacyFormat:
    """The one deliberate difference from legacy ``_format``, and nothing else."""

    @staticmethod
    def _inputs() -> list[str]:
        alphabet = "*\\_ a\n"
        return ["".join(chars) for n in range(7) for chars in itertools.product(alphabet, repeat=n)]

    def test_equal_except_where_legacy_emitted_a_line_break_for_a_star(self) -> None:
        differing = 0
        for text in self._inputs():
            escaped = escape_user_text(text)
            legacy = _legacy_format(escaped)
            if re.search(r"\\\\(?:emph|textbf)\{", legacy):  # legacy: "\\" + stray text
                differing += 1
                assert "\\\\emph" not in format_emphasis(escaped)
                continue
            assert format_emphasis(escaped) == legacy, repr(text)
        assert differing > 0  # the guard is exercised: e.g. " ** a*"

    def test_no_small_input_ever_fails_the_translation(self) -> None:
        for text in self._inputs():
            check_markup(paragraph_markup(text))
        specials = "*\\_{}<>$&|%# a\n\u200b"
        for n in range(5):
            for chars in itertools.product(specials, repeat=n):
                check_markup(paragraph_markup("".join(chars)))

    def test_an_escaped_star_never_opens_emphasis(self) -> None:
        assert paragraph_markup(" ** a*") == "** a*"
        assert paragraph_markup("x * *y* z") == "x * <i>y</i> z"


ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "roboviva"


def _call_names(source: str) -> list[str]:
    """Return the name of every call in ``source``, for ``f(x)`` and ``m.f(x)`` alike."""
    names: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name):
                names.append(func.id)
            elif isinstance(func, ast.Attribute):
                names.append(func.attr)
    return names


def _escape_hatches(source: str) -> list[str]:
    """Return the ways typing can be bypassed in ``source``: ``cast``, ``Any``, ``type: ignore``."""
    found = [name for name in _call_names(source) if name == "cast"]
    for node in ast.walk(ast.parse(source)):
        named = node.id if isinstance(node, ast.Name) else getattr(node, "attr", None)
        if named == "Any":
            found.append("Any")
    found += ["type: ignore"] * len(re.findall(r"#\s*type:\s*ignore", source))
    return found


def _names_escaped(source: str) -> bool:
    """Whether ``source`` mentions the name at all; any spelling of a forgery needs it."""
    return "Escaped" in source


class TestEscapedIsNotForgeable:
    """``Escaped`` is a NewType, so the rule is enforced here: nothing else may mint one."""

    @staticmethod
    def _calls(name: str) -> dict[str, int]:
        found: dict[str, int] = {}
        for path in sorted(SRC.rglob("*.py")):
            rel = path.relative_to(SRC).as_posix()
            count = _call_names(path.read_text(encoding="utf-8")).count(name)
            if count:
                found[rel] = count
        return found

    def test_only_the_markup_module_calls_escaped(self) -> None:
        assert set(self._calls("Escaped")) == {"sheet/markup.py"}

    def test_the_scan_sees_attribute_calls_and_casts(self) -> None:
        # The forgeries a plain `Name` match misses: `markup.Escaped(x)` and a cast through Any.
        assert _call_names("import m\nm.Escaped(x)") == ["Escaped"]
        assert _call_names("import m\nm.render_markup(typing.cast(typing.Any, x))") == [
            "render_markup",
            "cast",
        ]
        assert _escape_hatches("render_markup(cast(Any, x))") == ["cast", "Any"]
        assert _escape_hatches("import typing\nx = typing.cast(typing.Any, y)") == ["cast", "Any"]
        assert _escape_hatches("x = y  # type: ignore[assignment]") == ["type: ignore"]
        assert _escape_hatches("x = y  #type:ignore") == ["type: ignore"]
        assert _escape_hatches("x = y  #  type:  ignore") == ["type: ignore"]
        assert _escape_hatches("render_markup(escape_user_text(x))") == []

    def test_no_sheet_module_but_markup_has_a_typing_escape_hatch(self) -> None:
        # `Escaped` is only a type: a `cast(Any, ...)` or an ignore comment would mint one for free,
        # so the builder and the rows (which compose markup) may not use any of them.
        offenders = {
            rel: hatches
            for path in sorted((SRC / "sheet").glob("*.py"))
            if path.name != "markup.py"
            and (hatches := _escape_hatches(path.read_text(encoding="utf-8")))
            for rel in [path.name]
        }
        assert offenders == {}

    def test_escaped_is_not_exported(self) -> None:
        assert "Escaped" not in markup.__all__

    def test_no_other_module_names_it(self) -> None:
        """Not an import, an alias, a ``getattr`` string or ``__call__``: the name at all."""
        for path in sorted(SRC.rglob("*.py")):
            if path.name == "markup.py" and path.parent.name == "sheet":
                continue
            assert not _names_escaped(path.read_text(encoding="utf-8")), path

    def test_the_name_scan_sees_the_planted_forgeries(self) -> None:
        planted = [
            "from roboviva.sheet.markup import Escaped as E\nE(x)",
            'getattr(m, "Escaped")(x)',
            "m.Escaped.__call__(x)",
            "vars(m)['Escaped'](x)",
        ]
        assert all(_names_escaped(source) for source in planted)
        assert not _names_escaped("render_markup(escape_user_text(x))")

    def test_the_builder_and_rows_may_hold_no_expression_of_type_any(self) -> None:
        """``render_markup(json.loads(s))`` has no ``Any`` name; mypy's override catches it."""
        with (ROOT / "pyproject.toml").open("rb") as handle:
            config = tomllib.load(handle)
        overrides = config["tool"]["mypy"]["overrides"]
        (strict,) = [o for o in overrides if o.get("disallow_any_expr")]
        # every sheet module but markup.py, which is the one that mints Escaped
        sheet_modules = {f"roboviva.sheet.{p.stem}" for p in (SRC / "sheet").glob("*.py")}
        sheet_modules -= {"roboviva.sheet.markup"}
        sheet_modules = {
            m.replace("roboviva.sheet.__init__", "roboviva.sheet") for m in sheet_modules
        }
        assert set(strict["module"]) == sheet_modules

    def test_the_two_steps_run_inside_the_sheet_package_only(self) -> None:
        for name in ("format_emphasis", "render_markup"):
            outside = {rel for rel in self._calls(name) if not rel.startswith("sheet/")}
            assert outside == set(), (name, outside)


class TestEscape:
    def test_every_special_has_its_legacy_spelling(self) -> None:
        assert paragraph_markup("& < > \\ _ $ # | % { }") == "&amp; &lt; ⇒ \\ _ $ # | % { }"

    def test_zero_width_space_survives(self) -> None:
        assert paragraph_markup("a\u200bb") == "a\u200bb"

    def test_whitespace_is_collapsed_ascii_only_and_trimmed(self) -> None:
        assert paragraph_markup("  a \t\r\n b  ") == "a b"
        assert paragraph_markup("a\u00a0\u00a0b") == "a\u00a0\u00a0b"  # NBSP is the rider's
        assert paragraph_markup("") == ""

    def test_collapse_happens_after_emphasis(self) -> None:
        # Legacy formatted the uncollapsed text and the contract collapses what is left, so a
        # run of whitespace around a star never changes which stars the emphasis rules see.
        assert paragraph_markup("a *  * b") == "a * * b"
        assert paragraph_markup("a *\n* b") == "a * * b"

    def test_escape_is_an_escaped_alphabet_not_markup(self) -> None:
        escaped = escape_user_text("<&>")
        assert "<" not in escaped.replace("$<$", "")
        assert render_markup(escaped) == "&lt;&amp;⇒"

    def test_format_takes_escaped_text(self) -> None:
        assert render_markup(format_emphasis(escape_user_text("**a** *b*"))) == "<b>a</b> <i>b</i>"


class TestInstruction:
    @pytest.mark.parametrize(
        ("instruction", "label"),
        [
            (Instruction.CAT_1, "1"),
            (Instruction.CAT_5, "5"),
            (Instruction.CAT_HC, "HC"),
            (Instruction.SUMMIT, "End"),
        ],
    )
    def test_climbs_are_a_glyph_over_a_label(self, instruction: Instruction, label: str) -> None:
        assert instruction_markup(instruction, "") == (
            f'<glyph name="mountain"/><br/><b>{label}</b>'
        )

    def test_symbols(self) -> None:
        assert instruction_markup(Instruction.DANGER, "") == '<glyph name="danger"/>'
        assert instruction_markup(Instruction.FIRST_AID, "") == '<glyph name="first-aid"/>'

    def test_the_modifier_is_ignored_by_a_glyph(self) -> None:
        assert instruction_markup(Instruction.DANGER, "Q") == '<glyph name="danger"/>'

    def test_custom_text_is_escaped_and_bold(self) -> None:
        assert instruction_markup("R&D <x>", "B") == "<b>BR&amp;D &lt;x⇒</b>"

    def test_no_empty_bold(self) -> None:
        assert instruction_markup("", "") == ""
        assert instruction_markup(Instruction.NONE, "") == ""


class TestOnCell:
    def test_the_note_is_an_italic_second_line(self) -> None:
        assert on_markup("Foo St.", "watch out", show_notes=True) == "Foo St.<br/><i>watch out</i>"

    def test_a_note_stands_in_for_a_blank_description(self) -> None:
        assert on_markup("", "Regroup", show_notes=True) == "Regroup"
        assert on_markup("  \t", "Regroup", show_notes=True) == "Regroup"

    def test_hidden_notes_drop_the_second_line_only(self) -> None:
        assert on_markup("Foo St.", "watch out", show_notes=False) == "Foo St."
        assert on_markup("", "Regroup", show_notes=False) == "Regroup"  # the only text there is

    def test_emphasis_works_in_description_and_note(self) -> None:
        assert on_markup("**a**", "*b*", show_notes=True) == "<b>a</b><br/><i><i>b</i></i>"

    def test_a_zero_width_space_is_not_blank(self) -> None:
        assert on_markup("\u200b", "n", show_notes=True) == "\u200b<br/><i>n</i>"


class TestCombinators:
    def test_composition(self) -> None:
        part = escape_user_text("x & y")
        assert render_markup(bold(colored(part, "#FFFFFF"))) == (
            '<b><font color="#FFFFFF">x &amp; y</font></b>'
        )
        assert render_markup(join(italic(part), italic(part, when=False))) == (
            "<i>x &amp; y</i> x &amp; y"
        )
        assert render_markup(join()) == ""

    def test_empty_elements_vanish(self) -> None:
        empty = escape_user_text("")
        assert render_markup(bold(empty)) == ""
        assert render_markup(italic(bold(empty))) == ""

    def test_the_public_names(self) -> None:
        assert set(markup.__all__) >= {"escape_user_text", "format_emphasis", "paragraph_markup"}
