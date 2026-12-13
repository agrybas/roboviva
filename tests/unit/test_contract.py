# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Request validation and from_params, Result's public shape, artifact keys with templates."""

import json
from typing import Any

import pytest
from pydantic import ValidationError

from roboviva.contract import (
    DEFAULT_TEMPLATE_ID,
    Artifact,
    Delivery,
    Outcome,
    Request,
    Result,
    SourceRef,
    TemplateRef,
)
from roboviva.errors import InvalidRequest
from roboviva.stores.keys import artifact_key


def test_defaults() -> None:
    request = Request(source="54079314")
    assert (request.format, request.template, request.delivery) == (
        "pdf",
        DEFAULT_TEMPLATE_ID,
        Delivery.BYTES,
    )
    assert DEFAULT_TEMPLATE_ID == "classic"


def test_source_is_stripped() -> None:
    assert Request(source="  54079314\n").source == "54079314"


@pytest.mark.parametrize(
    ("kwargs", "fragment"),
    [
        ({"source": ""}, "source must not be empty"),
        ({"source": "   "}, "source must not be empty"),
        ({"source": "x" * 2049}, "at most 2048"),
        ({"source": "a\x00b"}, "control characters"),
        ({"source": "a\tb"}, "control characters"),
        ({"source": "1", "template": "Classic"}, "template must be"),
        ({"source": "1", "template": ""}, "template must be"),
        ({"source": "1", "template": "a" * 33}, "template must be"),
        ({"source": "1", "template": "-x"}, "template must be"),
        ({"source": "1", "delivery": "teleport"}, "delivery"),
        ({"source": "1", "bogus": "x"}, "bogus"),
        ({}, "source"),
    ],
)
def test_validation_failures_are_invalid_request_not_validation_error(
    kwargs: dict[str, Any], fragment: str
) -> None:
    with pytest.raises(InvalidRequest, match=fragment) as caught:
        Request(**kwargs)
    assert isinstance(caught.value.__cause__, ValidationError)
    assert "\n" not in caught.value.message


def test_model_validate_and_json_also_raise_invalid_request() -> None:
    with pytest.raises(InvalidRequest):
        Request.model_validate({"source": ""})
    with pytest.raises(InvalidRequest):
        Request.model_validate_json('{"source": ""}')


def test_the_error_message_does_not_echo_the_input() -> None:
    with pytest.raises(InvalidRequest) as caught:
        Request(source="1", delivery="SECRET-VALUE")  # type: ignore[arg-type]
    assert "SECRET-VALUE" not in caught.value.message


def test_request_is_frozen_and_hashable() -> None:
    request = Request(source="1")
    with pytest.raises(ValidationError):
        request.source = "2"  # type: ignore[misc]
    assert hash(request) == hash(Request(source="1"))


class TestFromParams:
    def test_accepts_source_and_format(self) -> None:
        request = Request.from_params({"source": ["54079314"], "format": ["pdf"]})
        assert request == Request(source="54079314", format="pdf")

    def test_source_alone(self) -> None:
        assert Request.from_params({"source": ["1"]}).format == "pdf"

    def test_delivery_is_an_adapter_keyword(self) -> None:
        request = Request.from_params({"source": ["1"]}, delivery=Delivery.REFERENCE)
        assert request.delivery is Delivery.REFERENCE

    def test_delivery_is_not_a_client_parameter(self) -> None:
        with pytest.raises(InvalidRequest, match="unknown parameter 'delivery'"):
            Request.from_params({"source": ["1"], "delivery": ["reference"]})

    def test_template_is_rejected_as_an_unknown_parameter(self) -> None:
        with pytest.raises(InvalidRequest, match="unknown parameter 'template'"):
            Request.from_params({"source": ["1"], "template": ["fake-a4"]})

    @pytest.mark.parametrize("name", ["refresh", "SOURCE", "Source", "x"])
    def test_unknown_parameters_are_rejected(self, name: str) -> None:
        with pytest.raises(InvalidRequest, match="unknown parameter"):
            Request.from_params({"source": ["1"], name: ["1"]})

    def test_duplicates_are_rejected(self) -> None:
        with pytest.raises(InvalidRequest, match="'source' must be given once"):
            Request.from_params({"source": ["1", "2"]})

    @pytest.mark.parametrize("params", [{"source": [""]}, {"source": []}, {"source": ["  "]}])
    def test_empty_source_is_rejected(self, params: dict[str, list[str]]) -> None:
        with pytest.raises(InvalidRequest, match="must not be empty"):
            Request.from_params(params)

    def test_empty_format_is_rejected(self) -> None:
        with pytest.raises(InvalidRequest, match="'format' must not be empty"):
            Request.from_params({"source": ["1"], "format": [""]})

    def test_missing_source_is_rejected(self) -> None:
        with pytest.raises(InvalidRequest, match="'source' is required"):
            Request.from_params({"format": ["pdf"]})
        with pytest.raises(InvalidRequest, match="'source' is required"):
            Request.from_params({})

    @pytest.mark.parametrize("fmt", ["x" * 100000, "PDF\n", "pdf\n", "a b", "-pdf", "é"])
    def test_a_hostile_format_is_rejected(self, fmt: str) -> None:
        with pytest.raises(InvalidRequest, match="format must be"):
            Request.from_params({"source": ["1"], "format": [fmt]})

    @pytest.mark.parametrize("params", [{"source": "5"}, {"source": "54"}, {"source": b"54"}])
    def test_a_bare_string_value_is_a_programming_error(self, params: dict[str, object]) -> None:
        with pytest.raises(TypeError, match="sequence of values"):
            Request.from_params(params)  # type: ignore[arg-type]

    def test_overlong_source_is_rejected(self) -> None:
        with pytest.raises(InvalidRequest, match="at most 2048"):
            Request.from_params({"source": ["1" * 2049]})

    def test_a_hostile_parameter_name_is_not_echoed_whole(self) -> None:
        with pytest.raises(InvalidRequest) as caught:
            Request.from_params({"source": ["1"], "x" * 500 + "\n": ["1"]})
        assert len(caught.value.message) < 100
        assert "\n" not in caught.value.message


def test_the_schema_documents_the_limits() -> None:
    props = Request.model_json_schema()["properties"]
    assert props["source"]["maxLength"] == 2048
    assert props["template"]["pattern"] == props["format"]["pattern"]


def test_request_schema_documents_the_optional_template_default() -> None:
    schema = Request.model_json_schema()
    assert schema["properties"]["template"]["default"] == "classic"
    assert "template" not in schema.get("required", [])


def _result(**overrides: Any) -> Result:
    fields: dict[str, Any] = {
        "source": SourceRef(provider="fake", key="1", display="Fake route 1"),
        "outcome": Outcome.RENDERED,
        "template": TemplateRef(id="classic", version="1"),
        "content_type": "application/pdf",
        "filename": "1.pdf",
        "data": b"%PDF",
        "artifact": Artifact(key="fake/1.pdf", content_type="application/pdf", size=4, url=None),
        "validator": "v1",
    }
    return Result(**{**fields, **overrides})


def test_result_dump_never_contains_data() -> None:
    result = _result()
    assert result.data == b"%PDF"
    dumped = result.model_dump(mode="json")
    assert "data" not in dumped
    assert "data" not in json.loads(result.model_dump_json())
    assert dumped["outcome"] == "rendered"
    assert dumped["artifact"] == {
        "key": "fake/1.pdf",
        "content_type": "application/pdf",
        "size": 4,
        "url": None,
    }


def test_result_with_no_blob_store() -> None:
    assert _result(artifact=None, data=None).model_dump(mode="json")["artifact"] is None


def test_enum_values() -> None:
    assert {m.value for m in Delivery} == {"bytes", "reference"}
    assert {m.value for m in Outcome} == {"rendered", "unchanged"}


def test_result_has_no_to_dict_and_none_of_the_forbidden_names() -> None:
    for name in ("to_dict", "content", "stored", "unchanged", "media_type"):
        assert not hasattr(Result, name)


class TestArtifactKey:
    def test_classic_is_unqualified(self) -> None:
        assert artifact_key("ridewithgps", "54079314", "pdf") == "ridewithgps/54079314.pdf"
        assert (
            artifact_key("ridewithgps", "54079314", "pdf", template="classic")
            == "ridewithgps/54079314.pdf"
        )

    def test_other_templates_carry_their_id(self) -> None:
        assert (
            artifact_key("ridewithgps", "54079314", "pdf", template="compact-a4")
            == "ridewithgps/54079314.compact-a4.pdf"
        )

    def test_a_template_version_change_does_not_change_the_key(self) -> None:
        assert artifact_key("fake", "1", "pdf", template="fake-a4") == "fake/1.fake-a4.pdf"
