# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The shared pydantic base of every roboviva model (02-core-library.md section 2.1).

Imports pydantic, so it is not on the ``--help``/``--version`` path.
"""

from pydantic import BaseModel, ConfigDict


class Model(BaseModel):
    """Frozen, hashable, strict about unknown keys; lax about numeric coercion."""

    model_config = ConfigDict(
        frozen=True,  # immutable and hashable (tuples, not lists, for sequences)
        extra="forbid",  # harness dicts and API payloads are exact
        strict=False,  # lax coercion where legacy coerced; strictness is opted into per field
        populate_by_name=True,  # fields with a wire alias also accept their attribute name
        serialize_by_alias=True,  # model_dump() emits wire names without by_alias=True
        revalidate_instances="never",
    )
