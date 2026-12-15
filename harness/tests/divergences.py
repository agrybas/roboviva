# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""Test node id -> KNOWN_DIVERGENCES.md anchor.  Applied only under --sut=new.

Each entry marks one parity test as a strict xfail against the rewrite (see conftest.py).
Add the matching entry to harness/KNOWN_DIVERGENCES.md in the same change.  Node ids are
"<file>::<test name>[<param id>]", e.g. "test_cue_sheet.py::test_x[case]".
"""

STRING_ROUTE_ID = "KNOWN_DIVERGENCES.md#a-string-route-id-is-rejected-even-by-the-debug-text"

UPSTREAM_BLAME = "KNOWN_DIVERGENCES.md#upstream-failures-are-not-reported-as-a-bad-route-id"
CSV_REMOVED = "KNOWN_DIVERGENCES.md#legacy-only-api-removed"
TWO_STARTS = "KNOWN_DIVERGENCES.md#two-start-tags-no-longer-delete-a-cue"
START_ON_LAST = "KNOWN_DIVERGENCES.md#a-start-tag-on-the-last-cue-is-ignored-instead-of-raising"

CARET = (
    "KNOWN_DIVERGENCES.md#a-caret-and-other-latex-special-characters-no-longer-aborts-the-render"
)
NON_LATIN = "KNOWN_DIVERGENCES.md#non-latin-route-text-renders"

DIVERGENCES: dict[str, str] = {
    # Model (M1)
    "test_cue_model.py::test_route_repr[string_id]": STRING_ROUTE_ID,
    # RideWithGPS fetch (M4): the route-blaming 500 (H3; timeouts, empty and malformed bodies keep
    # their legacy names through the shim in new_backend.py and stay green)
    "test_rwgps_fetch.py::test_fetch_json[server_error_500_reported_as_bad_route]": UPSTREAM_BLAME,
    "test_rwgps_fetch.py::test_http_errors_all_report_unknown_route_id": UPSTREAM_BLAME,
    # The CSV path is not reimplemented (the brief's legacy-only API)
    "test_rwgps_fetch.py::test_fetch_csv[basic]": CSV_REMOVED,
    "test_rwgps_fetch.py::test_fetch_csv[header_pruned]": CSV_REMOVED,
    "test_rwgps_fetch.py::test_fetch_csv[embedded_newline_in_quoted_field]": CSV_REMOVED,
    "test_rwgps_fetch.py::test_fetch_csv[trailing_blank_line]": CSV_REMOVED,
    "test_rwgps_fetch.py::test_fetch_csv[not_modified_304]": CSV_REMOVED,
    "test_rwgps_fetch.py::test_fetch_csv[html_instead_of_csv]": CSV_REMOVED,
    "test_rwgps_fetch.py::test_csv_endpoint_returns_html_today": CSV_REMOVED,
    "test_rwgps_fetch.py::test_csv_path_produces_no_name_and_no_elevation": CSV_REMOVED,
    "test_rwgps_fetch.py::test_csv_embedded_newline_is_swallowed_not_split": CSV_REMOVED,
    # [start]/[end] (M5): the last-cue guard, and the later of two [start] tags wins
    "test_cue_utils.py::test_start_tag_on_last_entry_raises_indexerror": START_ON_LAST,
    "test_cue_utils.py::test_adjust_start_and_end[start_at_last_index]": START_ON_LAST,
    "test_cue_utils.py::test_two_start_tags_silently_drop_an_entry": TWO_STARTS,
    "test_cue_utils.py::test_adjust_start_and_end[two_start_tags]": TWO_STARTS,
    # PDF renderer (M8): LaTeX behaviour ReportLab does not reproduce, from the accepted lists
    "test_pdf_render.py::test_caret_in_a_description_produces_no_pdf_at_all": CARET,
    "test_pdf_render.py::test_pdf_matches_golden[caret_in_description]": CARET,
    "test_pdf_render.py::test_tilde_renders_but_is_silently_wrong": CARET,
    "test_approval_routes.py::test_a_real_public_route_cannot_be_rendered_at_all": CARET,
    "test_approval_routes.py::test_approval_route_end_to_end[calculus-block]": CARET,
    "test_pdf_render.py::test_non_latin_text_cannot_be_rendered[unicode_cjk-\\u30bf]": NON_LATIN,
    "test_pdf_render.py::test_non_latin_text_cannot_be_rendered[unicode_greek_name-\\u03a6]": NON_LATIN,  # noqa: E501
    "test_pdf_render.py::test_pdf_matches_golden[unicode_greek_name]": NON_LATIN,
    "test_pdf_render.py::test_pdf_matches_golden[unicode_cjk]": NON_LATIN,
    "test_approval_routes.py::test_non_latin_routes_cannot_be_rendered[greek-name]": NON_LATIN,
    "test_approval_routes.py::test_non_latin_routes_cannot_be_rendered[japanese-name-and-body]": NON_LATIN,  # noqa: E501
    "test_approval_routes.py::test_eight_of_eleven_real_routes_render": NON_LATIN,
    "test_approval_routes.py::test_approval_route_end_to_end[greek-name]": NON_LATIN,
    "test_approval_routes.py::test_approval_route_end_to_end[japanese-name-and-body]": NON_LATIN,  # noqa: E501
    # "<file>::<test>[<param id>]": "KNOWN_DIVERGENCES.md#<anchor>",
}
