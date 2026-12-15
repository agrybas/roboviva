# Known divergences

Places where the rewrite deliberately behaves differently from the legacy
service. Accepted entries are listed under "Accepted divergences" at the end; the
candidates above them are the queue.

`legacy/docs/behavior-catalogue.md` records what the legacy system *does*. This file
records where we chose to differ, and why.

## Process

1. Decide the divergence is intentional. If you are not sure, it is a bug in
   the rewrite, not a divergence.
2. Add an entry below: what changes, why, and who is affected.
3. Mark the parity test `@pytest.mark.xfail(strict=True, reason="see
   KNOWN_DIVERGENCES.md#<anchor>")`.

`strict=True` matters: if the divergence later disappears, the build fails
instead of passing silently. A divergence that stops happening is news.

---

## Candidates awaiting a decision

Each of these is pinned by a passing test today. Changing any of them is
defensible; changing one *by accident* is not.

### Almost certainly fix

| Behaviour | Test | Note |
|---|---|---|
| `pdflatex` runs twice per regeneration | `test_regeneration_invokes_pdflatex_twice` | Pure waste. No output change. |
| `^` in a description aborts the whole render | `test_caret_in_a_description_produces_no_pdf_at_all` | Breaks a real public route. Fix by completing the escape set. |
| `/cache/purge` 500s on a missing PDF | `test_purge_500s_when_a_tracked_pdf_is_missing` | Unguarded `os.stat`. |
| `[start]` on the last cue raises `IndexError` | `test_start_tag_on_last_entry_raises_indexerror` | Guard it like the `end` branch already is. |
| Two `[start]` tags delete a cue | `test_two_start_tags_silently_drop_an_entry` | Silent data loss. |
| Cache age of exactly 60s shows "0.0 days" | `test_cache_age_boundaries_fall_through_to_days` | Off-by-one in the comparison chain. |
| Upstream 500 reported as a bad route id | `test_upstream_outage_is_reported_as_a_bad_route_number` | Misleads the rider. |
| `quick_threshold_mi` accepted and ignored | `test_quick_modifier_from_proximity` | Wire it up or delete it. |
| Non-Latin routes cannot render | `test_non_latin_routes_cannot_be_rendered` | Free on any Unicode-capable backend. |

### Needs a judgement call

| Behaviour | Test | The tension |
|---|---|---|
| Start/End/Generic rows are gray | `test_color_from_instruction[none_empty_string]` | Caused by a missing comma, but the output looks deliberate and has shipped for a decade. Fixing it changes every sheet ever produced. |
| All error pages return HTTP 200 | `test_every_error_branch_returns_http_200` | Deliberate presentation choice; costs monitoring and cache correctness. |
| Missing PDF returns 200, not 404 | `test_missing_pdf_returns_the_regen_page_at_200` | Same trade-off, plus the regen page is genuinely useful. |
| `/cache/remove` orphans the PDF file | `test_cache_remove_orphans_the_pdf_file` | Slow disk leak, or intentional "keep serving what we have"? |
| Cache admin endpoints are unauthenticated | `test_service_is_read_only_and_unauthenticated` | Low stakes today; a deployment decision for the rewrite. |
| `>` renders as `⇒` | `test_escape[greater_than]` | Almost certainly a cue-sheet convention worth keeping. |
| `Bear right` works, `bear right` does not | `test_slight_modifier_is_case_sensitive` | Fixing it changes existing sheets that happen to use lowercase. |
| A turn at mile 0 is never "quick" | `test_zero_previous_distance_skips_quick_check` | Same. |
| Emphasis does not work in route names | `test_emphasis_does_not_work_in_route_names` | Inconsistent with `tips.html`, but adding it changes existing titles. |
| `Sharp left onto Foo` keeps its prefix | `test_clean_description[sharp_left_NOT_stripped]` | Clear oversight; fixing it shortens real cue text. |
| Lowercase `right`/`left` types pass through | `test_unmapped_types_pass_through_as_literal_text` | Fixing means case-insensitive matching, which may catch other things. |

### Do not change without understanding why

| Behaviour | Test | Why it is load-bearing |
|---|---|---|
| `api_key=None` in the request URL | `test_request_url_carries_literal_api_key_none` | Removing it silently switches RideWithGPS to a response shape the parser cannot read. |
| `_escape` runs before `_format` | `test_user_text_cannot_inject_markup` | The injection boundary. Reversing it lets riders inject LaTeX (legacy) or Paragraph markup (rewrite). |
| Two-level cache keyed on the upstream ETag | `test_unchanged_etag_skips_rendering_entirely` | Avoids seconds of CPU per request. |
| Handler redirects rather than returning bytes | `test_route_request_redirects_to_the_pdf` | Gives each sheet a stable shareable URL. |

### Probably delete

| Thing | Note |
|---|---|
| `getETagAndCuesheet_viaCSV` | Unreachable from the app and non-functional upstream. Still public API with tests. |
| `getEtagForCSV` | Called by nothing; `UnboundLocalError` on three timeouts. |
| `Instruction.CROSSES`, `Instruction.CAT_5` | No RideWithGPS input produces either. |
| `static_beta/` | Referenced by no code. |
| `tex.escape_latex`, `tex2pdf`, `latex2dvi`, `tex2dvi` | Unused. |

### LaTeX behaviour that ReportLab will not reproduce

Rendering is contracted as the cue sheet in ReportLab terms (see the
README). These legacy behaviours come from pdflatex rather than from roboviva's
own logic, so a ReportLab renderer will differ by construction. The first group
is pinned by PDF-tier tests and needs an explicit decision (most are
improvements); the second is deliberately outside the contract.

| Behaviour | Test | Note |
|---|---|---|
| `~` prints as a non-breaking space | `test_tilde_renders_but_is_silently_wrong` | The cue sheet records `~`; ReportLab will print it. |
| `^` aborts the render | `test_caret_in_a_description_produces_no_pdf_at_all`, `test_a_real_public_route_cannot_be_rendered_at_all` | Also listed above. ReportLab renders it as text. |
| Greek/CJK cannot render | `test_non_latin_text_cannot_be_rendered`, `test_non_latin_routes_cannot_be_rendered`, `test_eight_of_eleven_real_routes_render` | Fixed by any Unicode TTF font. |
| `pdflatex` runs twice per regeneration | `test_regeneration_invokes_pdflatex_twice` (`pdf_render_calls == 2`) | Also listed above. |
| `make_latex.py` prints LaTeX on stdout | `test_make_latex_*` in `test_cli.py` | The rewrite has no LaTeX to print. Replace the CLI, or retire it. |

Not in the cue sheet contract, and not tested:

- **Typographic ligatures.** TeX turns `--` into an en dash, `'`/`` ` `` into
  curly quotes and `''` into `”`. The cue sheet keeps the typed characters.
- **`\emph` inside an italic note renders upright** (LaTeX's emphasis toggle).
  The cue sheet nests `<i>` in `<i>`, which ReportLab keeps italic.
- **Glyph sizes and offsets** (`\Large \danger`, `\large \Mountain`,
  `\raisebox{-0.15em}{\Plus}`), the `\arraystretch` of 1.15, and exact page
  breaks and page count. These are typesetting details; only "more than one
  page for a long route" is contracted.

---

## Accepted divergences

### A string route id is rejected, even by the debug text

**Status: pending human decision** (not on an accepted list; 06 section 3.4 plans no model-step
divergence). The strict xfail stays until the owner rules.

**Legacy:** `Route.__init__` stored `route_id` unvalidated, so a `Route` with the string id
`"6260667"` could be built and used by everything except the header (`latex._makeHeader`), and
`repr(Route)` printed it.
**Rewrite:** `Route` validates `id` when it is built (an `int` or `None`; a `str` or `bool` raises a
plain `TypeError`), for every operation. The failure moves from rendering to construction.
**Why:** 02 section 2.3, D23 and the M1 exit criterion require the `TypeError`; the
`cue_sheet` and `render_pdf` string-id goldens already expect it. The parity test that only formats
the route is the one place that shows the difference.
**Affects:** library callers that build such a route without rendering it, and anything that logs
the route's text (the repr is printed by the CLI and error paths in legacy).
**Tests:** test_cue_model.py::test_route_repr[string_id].

### `quick_threshold_mi` is honoured

**Legacy:** the parameter was accepted and ignored (0.1 hard-coded).
**Rewrite:** `rules.turn_modifier(point, quick_threshold_mi=0.1)` (harness op `modifier_for`) uses it; the default keeps every existing sheet unchanged.
**Why:** a parameter that is silently ignored is a trap ("Almost certainly fix").
**Affects:** no rider-visible change: the threshold is reachable only through the provider-private `turn_modifier` and the harness op; nothing passes a non-default value today.
**Tests:** none in the parity suite: the frozen corpus has no case that passes a threshold, and `test_quick_modifier_from_proximity` uses the default, so it does not diverge. Covered by the unit test `test_quick_threshold_is_honoured` in tests/unit/test_rwgps_rules.py.

### Upstream failures are not reported as a bad route id

**Legacy:** every RideWithGpsError (404, 500, three timeouts, empty body, malformed JSON) rendered
"'<id>' is not a valid RideWithGPS Route".
**Rewrite:** only a genuine not-found (404/410, and private 401/403) says so. Other upstream failures are
reported as upstream problems: the legacy page shows "Error querying RideWithGPS" (0xFA), `/api/v1` answers
502/504 with problem+json, the CLI exits 4 or 5 with an actionable one-line message.
**Why:** the rider is blamed for an outage (accepted fix, extended to all upstream failures by H3).
**Affects:** riders and monitoring: outages are now distinguishable.
**Tests (strict xfail):** test_rwgps_fetch.py::test_fetch_json[server_error_500_reported_as_bad_route],
test_rwgps_fetch.py::test_http_errors_all_report_unknown_route_id (the whole test, because its 500 half fails).
The two whole-scenario tests of the HTTP track, `test_upstream_outage_is_reported_as_a_bad_route_number` and
`test_endpoint_scenario[upstream_500_also_blames_the_route_id]`, are mapped when that track adds the `http`
operation.
Library-level timeout, empty-body and malformed-JSON cases keep their legacy error names and messages through
the harness shim and stay green (06 section 2.4, D37).

### Legacy-only API removed

**Legacy:** `ridewithgps.getETagAndCuesheet_viaCSV` and `getEtagForCSV` were public functions with tests. The CSV
endpoint now serves HTML, so the CSV path was non-functional, and `getEtagForCSV` raised `UnboundLocalError` after three
timeouts. `tex.escape_latex`, `tex2pdf`, `latex2dvi`, `tex2dvi` and the `static_beta/` folder were unused.
**Rewrite:** none of these is reimplemented. The harness operations `csv_rows_to_entries` and `fetch_csv` raise
`NotImplementedError("removed: see KNOWN_DIVERGENCES.md")`. `Instruction.CROSSES` and `Instruction.CAT_5` stay in the
enums, because the harness pins them and their removal is a separate decision.
**Why:** the brief lists this legacy-only API as slated for deletion. The CSV path cannot work against today's upstream.
**Affects:** nobody known. No code in the repository called the CSV functions, and `static_beta/` was referenced by
nothing.
**Tests:** test_rwgps_fetch.py::test_fetch_csv[basic], test_rwgps_fetch.py::test_fetch_csv[header_pruned],
test_rwgps_fetch.py::test_fetch_csv[embedded_newline_in_quoted_field], test_rwgps_fetch.py::test_fetch_csv[trailing_blank_line],
test_rwgps_fetch.py::test_fetch_csv[not_modified_304], test_rwgps_fetch.py::test_fetch_csv[html_instead_of_csv],
test_rwgps_fetch.py::test_csv_endpoint_returns_html_today, test_rwgps_fetch.py::test_csv_path_produces_no_name_and_no_elevation,
test_rwgps_fetch.py::test_csv_embedded_newline_is_swallowed_not_split.

### A `[start]` tag on the last cue is ignored instead of raising

**Legacy:** a `[start]` tag on the final cue raised `IndexError` (the `start` branch of `AdjustStartAndEnd` read the entry after it
without the guard the `end` branch has); the rider saw a failure page for a sheet that was merely tagged oddly.
**Rewrite:** the branch is guarded like the `end` branch: the tag is ignored, the sheet is produced, and the tag text stays in the
Go column of that row (as an `[end]` on the last cue already did). Every other emergent behaviour of the function is unchanged.
**Why:** an unguarded index ("Almost certainly fix").
**Affects:** riders who tag the final cue `[start]`: they get a sheet instead of an error page.
**Tests (strict xfail):** test_cue_utils.py::test_start_tag_on_last_entry_raises_indexerror,
test_cue_utils.py::test_adjust_start_and_end[start_at_last_index].

### Two `[start]` tags no longer delete a cue

**Legacy:** with two non-adjacent `[start]` tags the loop, deleting from the list it iterated, promoted both: the second
overwrote the first one's slot and removed another, so six cues came out as four and the first tagged cue vanished without a
message. With two adjacent tags no cue was lost: the earlier tag won and the later one printed a stray `start` in the Go column.
**Rewrite:** a pre-pass runs the unchanged legacy loop (with the last-cue guard above) once and notes which `[start]` tags it
promotes. If it promotes none or one, that run is the result: identical to legacy, including every `[end]` and every skipped or
adjacent tag. If it promotes two or more, the last one is the winner, every other `[start]` tag is cleared (that entry stays where
it was as an ordinary row: distances, text, note and row colour unchanged, Go column blank, because the original turn letter was
overwritten by the tag at parse time) and the legacy loop runs again on that. Clearing tags shifts the loop's skips, so in that case
an `[end]` can be applied or skipped differently from legacy. If the winner is not promoted in the second run, the next earlier
promoted tag is tried, and if none is, the first run stands. A tagged cue in the first slot is still replaced when another tag is
promoted, because slot 0 is the row a promotion replaces.
**Why:** silent data loss ("Almost certainly fix").
**Affects:** riders who tag more than one cue `[start]` (and, in the same routes, also `[end]`): no `[start]` cue is lost any more
(checked over every ordering of up to six interior cues; except one tagged into slot 0, which a provider cannot produce).
**Tests (strict xfail):** test_cue_utils.py::test_two_start_tags_silently_drop_an_entry,
test_cue_utils.py::test_adjust_start_and_end[two_start_tags]. Unit tests: tests/unit/test_start_end.py (every small ordering of
`start`/`end`, compared with a transcription of the legacy loop).

### A star after a backslash no longer opens emphasis

**Status: pending human decision** (not on an accepted list: the bug is in roboviva's own
`_format`, not in pdflatex). There is no strict xfail: no parity test diverges and no golden can
contain the case.

**Legacy:** `latex._format` writes `\*` for a star set off by whitespace, then lets the emphasis
regexes start at that star. Rider text such as `" ** a*"` came out as `\\emph{* a}`: in a supertabular
cell a row break followed by the stray text `emph{* a}`.
**Rewrite:** the star stays literal (`** a*`); `(?<!\\)` guards the emphasis pattern in `sheet/markup.py`.
**Why:** the cue sheet contract cannot express the legacy output (the harness translator raises on
it), and a faithful port would fail the translation and give the rider an internal error.
**Affects:** text with a star after a whitespace-delimited `*` or `**`, for example `" ** a*"`.
**Tests:** none in the parity suite (the legacy output is outside the contract). Unit tests:
`TestAgainstLegacyFormat` in tests/unit/test_sheet_markup.py (every small input equals a transcription of
legacy `_format` except where legacy emitted the line break).

### A route without an id prints no route number

**Legacy:** `_makeHeader` formatted the id with `%d`, so an id of `None` raised `TypeError`.
**Rewrite:** `build_sheet` leaves the route number out of the header (nothing else changes).
**Why:** the model allows `id=None` (future file sources); "Route #None" or a crash is worse.
**Affects:** library callers only; every RideWithGPS route has an id.
**Tests:** none in the parity suite (the corpus has no such case). Unit test
`test_a_route_without_an_id_has_no_route_number` in tests/unit/test_sheet.py.

### A caret (and other LaTeX-special characters) no longer aborts the render

**Legacy:** one `^` in any cue destroyed the whole sheet (no PDF; "Guru Meditation: 0xFF"); `~` was consumed as a
non-breaking space.
**Rewrite:** user text is escaped for Paragraph markup before ReportLab sees it, so `^` and `~` print as themselves.
**Why:** completes the escape set by construction; ReportLab has no such specials ("Almost certainly fix", and the `~` row of
"LaTeX behaviour that ReportLab will not reproduce").
**Affects:** public route 5334050 now renders.
**Tests (strict xfail):** test_pdf_render.py::test_caret_in_a_description_produces_no_pdf_at_all,
test_pdf_render.py::test_pdf_matches_golden[caret_in_description],
test_pdf_render.py::test_tilde_renders_but_is_silently_wrong,
test_approval_routes.py::test_a_real_public_route_cannot_be_rendered_at_all,
test_approval_routes.py::test_approval_route_end_to_end[calculus-block]. (`test_pdf_matches_golden[tilde_in_description]`
passes, so it is not mapped.) Unit tests: tests/unit/test_pdf_render.py.

### Non-Latin route text renders

**Legacy:** Greek and CJK text made pdflatex fail; no PDF was produced.
**Rewrite:** a PDF is always produced. The bundled Liberation Sans covers Latin, Greek and Cyrillic, so those routes render fully.
Characters outside that coverage (CJK, Hangul, Thai and others) are drawn as the replacement character U+FFFD instead of
failing the sheet (H6: Liberation Sans only; a future template may bundle more fonts).
**Why:** a limitation of the 8-bit LaTeX font stack, fixed by any Unicode TTF for the scripts Liberation covers ("Almost
certainly fix"); the rest degrades instead of aborting.
**Not CJK support (H6):** the Japanese approval route renders only because uncovered characters are replaced; it is kept under
this entry as a rendering-does-not-fail case, not as evidence of Japanese coverage.
**Affects:** riders with Greek or Cyrillic route text, whose sheets now render; riders with Japanese or other uncovered scripts get
a sheet whose uncovered words show as replacement characters rather than no sheet (the cue sheet itself keeps the real text).
3 of the 11 approval routes were unrenderable in legacy.
**Tests (strict xfail):** test_pdf_render.py::test_non_latin_text_cannot_be_rendered[unicode_cjk-\u30bf],
test_pdf_render.py::test_non_latin_text_cannot_be_rendered[unicode_greek_name-\u03a6],
test_approval_routes.py::test_non_latin_routes_cannot_be_rendered[greek-name],
test_approval_routes.py::test_non_latin_routes_cannot_be_rendered[japanese-name-and-body],
test_approval_routes.py::test_eight_of_eleven_real_routes_render,
test_pdf_render.py::test_pdf_matches_golden[unicode_greek_name], test_pdf_render.py::test_pdf_matches_golden[unicode_cjk],
test_approval_routes.py::test_approval_route_end_to_end[greek-name],
test_approval_routes.py::test_approval_route_end_to_end[japanese-name-and-body] (each fails because legacy recorded
`rendered: false`).

<!--
Template:

### <short title>

**Legacy:** what it did.
**Rewrite:** what it does now.
**Why:** the reasoning.
**Affects:** who notices, and how.
**Tests:** the xfail'd test names.
-->
