# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Template models and the template registry (the builder and classic arrive with M6/M7)."""

from typing import Any

import pytest
from pydantic import ValidationError
from roboviva_testing.fakes import FakeTemplate

from roboviva.errors import ConfigurationError, InvalidRequest
from roboviva.model.enums import Color
from roboviva.templates import registry as registry_module
from roboviva.templates.base import PAGE_SIZES_PT, Template
from roboviva.templates.registry import TemplateRegistry


def _with(template: Template, **changes: Any) -> Template:
    """Rebuild a template through validation with changed top-level sections."""
    return Template.model_validate({**template.model_dump(), **changes})


def _layout(template: Template, **changes: Any) -> dict[str, Any]:
    return {**template.layout.model_dump(), **changes}


class TestModel:
    def test_the_fake_template_is_valid_and_unlike_classic(self) -> None:
        fake = FakeTemplate()
        assert (fake.id, fake.version, fake.medium) == ("fake-a4", "1", "pdf")
        assert fake.layout.size == "a4"
        assert fake.layout.columns == 1
        assert fake.layout.printer_friendly
        assert fake.colors.printer is not None
        assert fake.density.show_notes is False

    def test_variants(self) -> None:
        assert FakeTemplate(medium="txt").medium == "txt"
        assert FakeTemplate(id="classic").id == "classic"
        assert FakeTemplate(version="2").version == "2"

    def test_round_trips_through_json(self) -> None:
        fake = FakeTemplate()
        assert Template.model_validate(fake.model_dump(mode="json")) == fake
        assert Template.model_validate_json(fake.model_dump_json()) == fake

    def test_is_frozen_and_hashable(self) -> None:
        fake = FakeTemplate()
        with pytest.raises(ValidationError):
            fake.id = "x"  # type: ignore[misc]
        assert hash(fake) == hash(FakeTemplate())

    def test_unknown_keys_are_rejected(self) -> None:
        with pytest.raises(ValidationError):
            _with(FakeTemplate(), surprise=1)

    @pytest.mark.parametrize("bad_id", ["", "Classic", "-x", "a" * 33, "a.b", "a_b", "é"])
    def test_bad_id_grammar(self, bad_id: str) -> None:
        with pytest.raises(ValidationError):
            _with(FakeTemplate(), id=bad_id)

    def test_printer_friendly_requires_a_palette(self) -> None:
        fake = FakeTemplate()
        colors = {**fake.colors.model_dump(), "printer": None}
        with pytest.raises(ValidationError, match=r"needs colors\.printer"):
            _with(fake, colors=colors)

    @pytest.mark.parametrize("footer", ["Page {page}", "of {pages}", "none"])
    def test_footer_needs_both_placeholders(self, footer: str) -> None:
        fake = FakeTemplate()
        with pytest.raises(ValidationError, match=r"labels\.footer must contain"):
            _with(fake, labels={**fake.labels.model_dump(), "footer": footer})

    def test_fixed_columns_must_fit_the_frame(self) -> None:
        fake = FakeTemplate()
        columns = [dict(c) for c in (c.model_dump() for c in fake.layout.table_columns)]
        columns[2]["width"] = 5000
        with pytest.raises(ValidationError, match="do not fit"):
            _with(fake, layout=_layout(fake, table_columns=columns))

    def test_frame_width_accounts_for_the_gap(self) -> None:
        fake = FakeTemplate()  # one column; widths sum to 268.8; a 2-column frame is 261.6 wide
        wide = (PAGE_SIZES_PT["a4"][0] - 72 - 10) / 2
        assert wide < 268.8
        with pytest.raises(ValidationError, match="do not fit"):
            _with(fake, layout=_layout(fake, columns=2, column_gap=10))

    @pytest.mark.parametrize(
        ("section", "field"),
        [("typography", "body_size"), ("typography", "header_size"), ("typography", "footer_size")],
    )
    @pytest.mark.parametrize("value", [0, -1])
    def test_sizes_must_be_positive(self, section: str, field: str, value: float) -> None:
        fake = FakeTemplate()
        with pytest.raises(ValidationError):
            _with(fake, **{section: {**getattr(fake, section).model_dump(), field: value}})

    def test_a_colour_must_be_upper_case_hex(self) -> None:
        fake = FakeTemplate()
        for bad in ("#ccc", "CCCCCC", "#cccccc", "#GGGGGG", "red"):
            with pytest.raises(ValidationError):
                _with(fake, colors={**fake.colors.model_dump(), "gray_row": bad})

    def test_columns_must_be_at_least_one(self) -> None:
        fake = FakeTemplate()
        with pytest.raises(ValidationError):
            _with(fake, layout=_layout(fake, columns=0))

    def test_unknown_page_size(self) -> None:
        fake = FakeTemplate()
        with pytest.raises(ValidationError):
            _with(fake, layout=_layout(fake, size="tabloid"))

    def test_row_background(self) -> None:
        colors = FakeTemplate().colors
        assert colors.row_background(Color.NONE, printer=False) is None
        assert colors.row_background(Color.GRAY, printer=False) == "#CCCCCC"
        assert colors.row_background(Color.YELLOW, printer=False) == "#FFFF00"
        assert colors.row_background(Color.GRAY, printer=True) == "#EEEEEE"
        assert colors.row_background(Color.YELLOW, printer=True) == "#DDDDDD"
        assert colors.row_background(Color.NONE, printer=True) is None

    def test_page_sizes(self) -> None:
        assert PAGE_SIZES_PT["letter"] == (612.0, 792.0)
        assert PAGE_SIZES_PT["a4"] == (595.2756, 841.8898)
        with pytest.raises(TypeError):
            PAGE_SIZES_PT["x"] = (1.0, 1.0)  # type: ignore[index]


class TestBuiltinSpec:
    def test_classic_is_the_one_built_in_spec(self) -> None:
        assert registry_module._BUILTIN == {"classic": "roboviva.templates.classic:CLASSIC"}

    def test_until_m6_classic_is_a_configuration_error_not_a_bad_request(self) -> None:
        # TODO(M6): templates/classic.py exists then, and this test is replaced by "classic loads".
        with pytest.raises(ConfigurationError, match="template 'classic' could not be loaded"):
            TemplateRegistry.default().get("classic")


@pytest.mark.usefixtures("no_builtins")
class TestRegistry:
    def test_a_registry_starts_empty_without_built_ins(self) -> None:
        assert TemplateRegistry.default().ids() == []

    def test_register_and_get(self) -> None:
        registry = TemplateRegistry.default()
        fake = FakeTemplate()
        registry.register(fake)
        assert registry.get("fake-a4") is fake
        assert registry.ids() == ["fake-a4"]

    def test_unknown_id_is_invalid_request_naming_the_available_ids(self) -> None:
        registry = TemplateRegistry.default()
        registry.register(FakeTemplate())
        with pytest.raises(InvalidRequest) as caught:
            registry.get("nope")
        assert caught.value.message == "unknown template 'nope'; available: fake-a4"

    def test_duplicate_register_is_rejected(self) -> None:
        registry = TemplateRegistry.default()
        registry.register(FakeTemplate())
        with pytest.raises(ConfigurationError, match="already registered"):
            registry.register(FakeTemplate(version="2"))

    def test_builtin_specs_are_read_at_call_time(self, monkeypatch: pytest.MonkeyPatch) -> None:
        registry = TemplateRegistry.default()
        monkeypatch.setitem(registry_module._BUILTIN, "fake-a4", "roboviva_testing.fakes:FAKE_A4")
        assert registry.ids() == ["fake-a4"]
        assert registry.get("fake-a4") == FakeTemplate()
        assert registry.get("fake-a4") is registry.get("fake-a4")  # loaded once

    def test_a_builtin_id_cannot_be_registered_again(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setitem(registry_module._BUILTIN, "classic", "roboviva_testing.fakes:FAKE_A4")
        with pytest.raises(ConfigurationError, match="already registered"):
            TemplateRegistry.default().register(FakeTemplate(id="classic"))

    @pytest.mark.parametrize(
        "spec",
        [
            "roboviva_testing.fakes:NOPE",  # no such attribute
            "roboviva_testing.nope:X",  # no such module
            "roboviva_testing.fakes:PDF_STUB",  # not a Template
            "roboviva_testing.fakes:FAKE_A4",  # a Template whose id differs from the key
        ],
    )
    def test_a_bad_spec_is_a_configuration_error(
        self, spec: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setitem(registry_module._BUILTIN, "other", spec)
        with pytest.raises(ConfigurationError, match="template 'other'"):
            TemplateRegistry.default().get("other")

    def test_registries_are_independent(self) -> None:
        one, two = TemplateRegistry.default(), TemplateRegistry.default()
        one.register(FakeTemplate())
        assert two.ids() == []
