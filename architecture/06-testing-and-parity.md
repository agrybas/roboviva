# 06. Testing and parity specification

Scope: how the rewrite is proven equivalent to the legacy service (the harness, `NewBackend`, the divergence mechanism and entries), the shared test doubles, the first-party unit and contract tests, and the adapter test suites in summary. Package structure, types and contracts are in [`02-core-library.md`](02-core-library.md); the HTTP service in [`03-http-service.md`](03-http-service.md), the Lambda in [`04-aws-lambda.md`](04-aws-lambda.md), the CLI in [`05-cli.md`](05-cli.md); CI jobs in [`07-build-ci-and-security.md`](07-build-ci-and-security.md). Where those documents own a test suite, this file summarises it and cross-references; it does not restate it.

Definition of done for any pipeline or rendering work (project brief): `cd harness && pytest` (default `--sut=new`) is green. The only allowed failures are `xfail(strict=True)` tests that map to an accepted entry in `harness/KNOWN_DIVERGENCES.md`. `pytest --sut=legacy` stays green at all times (it proves the harness itself).

**`classic` is the template the harness exercises.** `NewBackend` never passes a template to `build_sheet`, `generate` or `render_pdf`, so every cue sheet, PDF summary and scenario the harness compares is produced by the built-in `classic` template ([02 §11](02-core-library.md#11-templates-robovivatemplates)); `build_sheet(route)` and `build_sheet(route, CLASSIC)` are the same call. There is no divergence entry for the template layer: parity through `classic` is exact, and any edit to a `CLASSIC` value that alters a dump is a golden diff reviewed as a behaviour change.

Rules that apply throughout: nothing under `legacy/`, `harness/golden/` or `harness/corpus/` is modified; no expected value is ever written by hand (new behaviour gets new tests outside the parity suite); the harness venv does not depend on the rewrite's stack beyond the installed SUT (`harness/requirements-dev.txt` stays pytest + pypdf).

---------------------------------------------------------------------------------------------------

## 1. Test tiers and locations

| Tier | Location | Runs against | Purpose |
|---|---|---|---|
| Parity (harness) | `harness/tests/` (existing) | installed wheel via `NewBackend` | Behavioural equivalence with legacy goldens |
| Unit | `tests/unit/` | source tree, installed editable | Per-module behaviour, properties, security; pydantic model validation; the template layer |
| Contract | `tests/contract/` | in-memory fakes, FS stores, moto S3 | Ports and extension points hold for every implementation |
| Packaging | `tests/packaging/` | built wheel, subprocesses | Import hygiene, wheel contents, size, licences |
| Adapters | `tests/cli/`, `tests/adapters/{http,lambda,crosscheck}/` | installed wheel / ASGI driver / moto | Specified in [05 §12](05-cli.md#12-tests), [03 §8](03-http-service.md#8-tests-owned-by-the-service), [04 §8](04-aws-lambda.md#8-tests) and [§9](04-aws-lambda.md#9-shared-cross-check-suite-testsadapterscrosscheck) |
| Live canary | `harness/tests/test_live_canary.py` (existing), nightly job | real RideWithGPS | Payload-shape drift, TLS roots on uv-managed Python |

Test doubles shared by all tiers live in `tests/support/roboviva_testing/` (never in the wheel, section 5). `harness/tests/new_backend.py` prepends `tests/support` to `sys.path`; adapter tests do the same through their `conftest.py`; the CLI subprocess shim sets `PYTHONPATH` (section 7).

---------------------------------------------------------------------------------------------------

## 2. Harness backend (`NewBackend`)

### 2.1 Files and ownership

| File | Owner | Content |
|---|---|---|
| `harness/tests/sut.py` | core | `NewBackend` thin loader (below); nothing else in the file changes |
| `harness/tests/new_backend.py` | core | `Ops` class: all pure and fetch operations, error shim, `ScriptedHttpClient` wiring |
| `harness/tests/new_backend_http.py` | HTTP ([03 §7](03-http-service.md#7-harness-http-operation-harnesstestsnew_backend_httppy)) | the `http` op: app factory plus stdlib ASGI driver |
| `harness/tests/new_backend_cli.py` | CLI ([05 §12.3](05-cli.md#123-harness-integration-and-divergences)) | the `cli` op: console script in a subprocess with the shim |
| `harness/tests/divergences.py` | shared | the strict-xfail map (section 3) |
| `harness/tests/conftest.py` | core | one `pytest_collection_modifyitems` hook (section 3); no other change |

### 2.2 Loader

```python
class NewBackend:
    def __init__(self) -> None:
        import new_backend                       # same directory as sut.py
        self._ops = new_backend.Ops()

    def call(self, op: str, **args):
        fn = getattr(self._ops, op, None)
        if fn is None:
            raise NotImplementedError("the rewrite does not implement %r yet. Run the suite against the "
                                      "legacy oracle with --sut=legacy to verify the harness itself." % op)
        return fn(**args)

    def close(self) -> None:
        self._ops.close()
```

The harness venv is created with `uv venv --python 3.14 harness/.venv` (the pin, resolved to the exact `.python-version` patch; the floor leg uses `--python 3.12`, section 9) and installs `harness/requirements-dev.txt` plus the built wheel with the server extra: `uv pip install "dist/roboviva-*.whl[server]"`. The SUT is always the installed package, never `src/` on `sys.path`. `harness/README.md` documents these commands and the table in section 3.4.

### 2.3 Operation map (JSON in, JSON out)

| Harness op | Implementation |
|---|---|
| `ping` | `{"python": sys.version, "roboviva": roboviva.__version__}` |
| `enums` | `{"Instruction": {m.name: m.value ...}, "Modifier": ..., "Color": ...}` |
| `color_from_instruction` | `roboviva.pipeline.colors.color_from_instruction` |
| `adjust_start_and_end` | `Route.model_validate(route)`, then `route.model_copy(update={"entries": apply_start_end_tags(route.entries)}).model_dump(mode="json")` |
| `entry_repr`, `route_repr` | `str(Entry.model_validate(...))`, `str(Route.model_validate(...))` (the legacy fixed-width format; the pydantic `__repr__` stays default) |
| `clean_description`, `parse_custom_instruction`, `instruction_str_to_cue`, `modifier_for`, `entry_from_rwgps` | `roboviva.providers.ridewithgps.rules.*`; `modifier_for` passes `quick_threshold_mi` through |
| `csv_rows_to_entries`, `fetch_csv` | `raise NotImplementedError("removed: see KNOWN_DIVERGENCES.md")`; the callers are in the divergence map |
| `fetch_json` | `ScriptedHttpClient(script)` plus `roboviva.api.fetch_route` (resolve, fetch, finalize); returns `{ok, etag, route, requests}`; failures go through the error shim (2.4) |
| `paragraph_markup`, `instruction_markup`, `row_background`, `cue_row` | `roboviva.sheet.markup` / `roboviva.sheet.rows` |
| `cue_sheet` | `build_sheet(Route.model_validate(route)).model_dump(mode="json")` (default template: `classic`) |
| `render_pdf` | `PdfRenderer().render(build_sheet(Route.model_validate(route)))` then `sut.pdf_summary(bytes)`; honours `save_to` |
| `http` | `new_backend_http.py`: `create_app(settings=None, *, services=...)` driven by a minimal stdlib ASGI driver (asyncio, about 50 lines, no httpx and no `TestClient`); `Services(http=ScriptedHttpClient(script), cache=FileSystemCache(root), blobs=FileSystemBlobStore(root), clock=FakeClock, renderers=<registry with CountingRenderer>)`. Steps `advance_clock` mutate the clock; `delete_pdf` calls `blobs.delete(artifact_key("ridewithgps", str(id), "pdf"))`; the result's `pdf_render_calls` is the counter; the shim sends the admin bearer token (admin enabled with a test token); `no_cache_dir` is modelled as "store root unwritable" (the root's parent is a regular file; D30). See [03 §7](03-http-service.md#7-harness-http-operation-harnesstestsnew_backend_httppy). |
| `cli` | `new_backend_cli.py`: runs the installed console script (section 7) |

Notes that keep parity honest:
* `Route.model_validate` raises a plain `TypeError` for a string or boolean id (the field's `mode="before"` validator; pydantic does not wrap `TypeError` into `ValidationError`); the string-id golden expects exactly that error type from `render_pdf`/`cue_sheet`. Harness dicts that pydantic rejects for any other reason surface as `ValidationError` and fail the test visibly.
* Harness JSON is `model_dump(mode="json")`: enum members dump as their legacy string values, tuples as lists, `CueRow.for_` as `"for"` (serialisation alias), `None` is kept, and `CueSheet.template` is excluded; the dump is compared to the goldens unchanged, so no translation layer exists in the backend.
* `HttpRequest.headers` contains only semantic headers (no defaults), so recorded requests equal the goldens (`headers == {}` without an ETag). The default client adds `User-Agent`/`Accept-Encoding` at transport level only.
* The harness serialises cue sheets itself (`cuesheet.to_text`); `CueSheet.model_dump(mode="json")` must satisfy `cuesheet.check`.
* `render_pdf` uses the real renderer. HTTP scenarios use `CountingRenderer` unless `real_pdf` is set.

### 2.4 Error shim (keyed on structure, never on message text)

Fetch goldens record legacy exception type names and messages. `Ops._legacy_error(exc)` translates a core error into the legacy `{type, message}` only where legacy behaviour is preserved, and it keys on `(code, reason, structured fields)` (D15, D37):

| Core error | Shim output | Parity |
|---|---|---|
| `RouteNotFound` (404) | `RideWithGpsError` / `Unknown Route ID: <id>` (rebuilt from `ref.key`) | preserved |
| `UpstreamUnreachable(reason in {"timeout","budget"})` | `RideWithGpsError` / `No data from RideWithGPS after 3 tries` | preserved |
| `UpstreamInvalidResponse(reason="empty")` | `RideWithGpsError` / `No data from RideWithGPS after 3 tries` | preserved |
| `UpstreamInvalidResponse(reason="undecodable")` | `RideWithGpsError` / `"Error decoding JSON output:\n %s" % exc.detail` (detail = body, truncated at 2000 chars) | preserved |
| `UpstreamInvalidResponse(reason="shape", missing_key="route")` | `KeyError` / `'route'` | preserved |
| `UpstreamUnavailable(reason="http_status")` (5xx) | its true class and message | **diverges (H3 entry)** |
| anything else | its own class name | fails visibly |

Why timeouts, empty bodies and malformed JSON stay green: at library level legacy already treated them as generic upstream failures with their own messages; H3 changes what the rider is told (the HTTP error page and class), which only the whole-scenario HTTP tests observe. So `test_retries_exactly_three_times_on_timeout`, `test_timeout_then_success_recovers`, `test_malformed_and_empty_bodies_take_different_paths` and `fetch_json[three_timeouts_exhausts_retries]`, `[empty_body]`, `[malformed_json]` pass unchanged.

### 2.5 `ScriptedHttpClient` obligations (the harness-side network)

Implements the corpus script format `[{"status","headers","body"} | {"raise":"timeout"} | {"raise":"http","status":N}]`, plus first-party-only verbs `{"raise":"dns"|"connect"|"tls"}` and `{"delay": seconds}` used by unit tests (the corpus never uses them). It records `{url, headers, timeout}` per attempt, with header keys capitalised the way urllib2 recorded them (`name.capitalize()`, giving `If-none-match`), and raises `AssertionError` when the script is exhausted ("the code made N requests but the script only defines M"), mirroring `harness/oracle/stub_net.py`. Redirect and compression behaviour are not modelled (the client is the port, not the transport).

---------------------------------------------------------------------------------------------------

## 3. The divergence mechanism

### 3.1 Why a map, not markers

Unconditional `@pytest.mark.xfail(strict=True)` on a parity test would XPASS and therefore fail under `--sut=legacy`, which must stay green. Strict xfails are therefore applied only when `--sut=new`, from one data file. Nobody edits `paired()` or the test bodies (D15).

### 3.2 `harness/tests/divergences.py`

```python
"""Test node id -> KNOWN_DIVERGENCES.md anchor.  Applied only under --sut=new."""
PDFLATEX_TWICE = "KNOWN_DIVERGENCES.md#pdflatex-runs-twice-per-regeneration"
UPSTREAM_BLAME = "KNOWN_DIVERGENCES.md#upstream-failures-are-not-reported-as-a-bad-route-id"
...
DIVERGENCES: dict[str, str] = {
    # "<file>::<test>[<param id>]": <anchor>
}
```
Sections are added by each owner (core: pure/fetch/render entries; HTTP: scenario entries; CLI: the `test_cli.py` entries). The anchors are the headings of the entries in section 4. Node ids are written as `file.py::test_name[param]`; the loader normalises directory prefixes.

### 3.3 Hook (`harness/tests/conftest.py`)

```python
def pytest_collection_modifyitems(config, items):
    if config.getoption("--sut") != "new":
        return
    for item in items:
        key = f"{item.path.name}::{item.name}"           # item.name includes [param id]
        anchor = DIVERGENCES.get(key)
        if anchor:
            item.add_marker(pytest.mark.xfail(strict=True, reason=f"see {anchor}"))
    # A map entry matching no collected test is an error: stale divergences must not linger.
    unknown = set(DIVERGENCES) - {f"{i.path.name}::{i.name}" for i in items}
    if unknown and not config.getoption("-k") and not config.getoption("-m"):
        raise pytest.UsageError(f"divergences.py lists unknown tests: {sorted(unknown)}")
```
A CI check also asserts every anchor exists as a heading in `harness/KNOWN_DIVERGENCES.md`, and every accepted entry's tests appear in the map.

### 3.4 Divergences added per implementation step (also tabulated in `harness/README.md`)

| Step | Adds |
|---|---|
| Model and colour rule | the string route id is rejected at construction (strict xfail `route_repr[string_id]`; **pending owner decision**) |
| RideWithGPS rules | `quick_threshold_mi` (an entry whose Tests line names the unit test; no parity xfail, because the frozen corpus passes no threshold) |
| Fetch | upstream failures (H3), CSV/legacy API removal |
| `[start]/[end]` | two entries, one per fix (the last-cue guard and the later of two `[start]` tags), each with its own strict xfails and corpus cases |
| Sheet | no xfail: sheet parity is exact. Two entries without a test mapping: a star after a backslash no longer opens emphasis (**pending owner decision**), and a route without an id prints no route number |
| PDF renderer | caret and non-Latin (strict xfails, caret and tilde mapped as one entry). The double-render entry belongs to the HTTP track, where its `http`-op tests can run |
| HTTP adapter | age bands, purge, admin auth, cache dir at startup (section 4) |
| CLI | `make_latex.py` retired, progress to stderr, usage exit 2, error exit codes, atomic write (section 4) |

### 3.5 Tests that the xfail map must NOT hide

Strict xfail on a combined test also hides unrelated failures in it. Two such tests get companion first-party tests outside the parity suite:
* `test_approval_route_end_to_end` for the three routes legacy could not render (`calculus-block-5334050`, `greek-name-56811933`, `japanese-name-and-body-56784512`) asserts the cue sheet golden first and then the PDF. These three ids go in the map under the PDF divergence entries; `tests/parity_extra/test_approval_sheets.py` re-asserts their **sheet** goldens (`assert_sheet_matches`) and that the PDF renders with the expected text layer, so sheet parity is still enforced. For the Japanese route the companion test asserts that the PDF renders, has the contracted page size, and that the Latin words of each row appear in order in the text layer; uncovered characters appear as U+FFFD by design. The Japanese route stays under the "Non-Latin route text renders" entry as written: it renders and its uncovered glyphs are replaced, which is **not** CJK support (H6).
* `test_pdf_matches_golden[caret_in_description]`, `[unicode_*]` similarly keep their `cue_sheet` goldens through `test_cue_sheet_matches_golden`, which passes.

---------------------------------------------------------------------------------------------------

## 4. KNOWN_DIVERGENCES.md entries to add (draft text)

Entries follow the file's template (Legacy / Rewrite / Why / Affects / Tests). "Tests" lists the node ids that go into `divergences.py`. Items on the "Almost certainly fix" and "LaTeX behaviour ReportLab will not reproduce" lists are pre-approved; the entries marked **(brief)** are mandated by the project brief; none other is added without the owner's decision. This section holds the complete text of every entry; [03 §3.9](03-http-service.md#39-behaviour-deltas-to-record-in-harnessknown_divergencesmd) and [05 §12.3](05-cli.md#123-harness-integration-and-divergences) summarise the ones their adapters cause. The **(brief)** marker is an annotation here and is not part of the heading written to `KNOWN_DIVERGENCES.md`; anchors in `divergences.py` are derived from the heading without it.

```markdown
### pdflatex runs twice per regeneration

**Legacy:** every cache miss ran the TeX toolchain twice (views.py:87 and :102).
**Rewrite:** one render per regeneration; `pdf_render_calls` is 1.
**Why:** pure waste; no output change.
**Affects:** nobody observable; CPU use halves.
**Tests:** test_http_endpoints.py::test_regeneration_invokes_pdflatex_twice,
test_changed_etag_triggers_a_fresh_render, test_unchanged_etag_skips_rendering_entirely, and every
`test_endpoint_scenario[...]` whose golden `pdf_render_calls` is 2 (derived mechanically from the golden).
Not affected (count is 1 in both): test_write_failure_happens_between_the_two_pdflatex_calls and
`unwritable_cache_dir_guru_0xCE`.

### A caret (and other LaTeX-special characters) no longer aborts the render

**Legacy:** one `^` in any cue destroyed the whole sheet (no PDF; "Guru Meditation: 0xFF").
**Rewrite:** user text is escaped for Paragraph markup, so `^` prints; `~` prints as a tilde rather than a
non-breaking space.
**Why:** completes the escape set by construction (ReportLab has no such specials).
**Affects:** public route 5334050 now renders.
**Tests:** test_pdf_render.py::test_caret_in_a_description_produces_no_pdf_at_all,
test_pdf_matches_golden[caret_in_description], [tilde_in_description];
test_approval_routes.py::test_a_real_public_route_cannot_be_rendered_at_all,
test_approval_route_end_to_end[calculus-block-5334050].

### Non-Latin route text renders

**Legacy:** Greek and CJK text made pdflatex fail; no PDF was produced.
**Rewrite:** a PDF is always produced. The bundled Liberation Sans covers Latin, Greek and Cyrillic, so those routes render fully. Characters outside that coverage (CJK, Hangul, Arabic, Hebrew, Thai, Indic) are drawn as the replacement character U+FFFD instead of failing the sheet (H6: Liberation Sans only; a future template may bundle more fonts).
**Why:** a limitation of the 8-bit LaTeX font stack, fixed by any Unicode TTF for the scripts Liberation covers ("Almost certainly fix"); the rest degrades instead of aborting.
**Not CJK support (H6):** the Japanese approval route renders only because uncovered characters are replaced; it is kept under this entry as a rendering-does-not-fail case, not as evidence of Japanese coverage.
**Affects:** riders with Greek or Cyrillic route text, whose sheets now render; riders with Japanese or other uncovered scripts get a sheet whose uncovered words show as replacement characters rather than no sheet (the cue sheet itself, and therefore any non-PDF medium, keeps the real text). 3 of the 11 approval routes were unrenderable in legacy.
**Tests:** test_non_latin_text_cannot_be_rendered, test_non_latin_routes_cannot_be_rendered,
test_eight_of_eleven_real_routes_render, test_pdf_matches_golden[unicode_greek_name], [unicode_cjk],
test_approval_route_end_to_end[greek-name-56811933], [japanese-name-and-body-56784512] (each fails because legacy recorded `rendered: false`).

### `[start]` / `[end]` tag fixes

**Legacy:** `[start]` on the last cue raised IndexError; two `[start]` tags deleted a cue.
**Rewrite:** the last-cue case is guarded like the `end` branch; with two `[start]` tags the later one wins
and the earlier entry stays as an ordinary row. Other emergent behaviours (negative `for` on a first-cue
`[start]`, `[end]` on the last cue ignored) are unchanged.
**Why:** an unguarded index and silent data loss ("Almost certainly fix").
**Affects:** riders who tag cues with `[start]`; no cue is lost any more.
**Tests:** test_start_tag_on_last_entry_raises_indexerror, test_two_start_tags_silently_drop_an_entry and
their `adjust_start_end` corpus cases.

### `quick_threshold_mi` is honoured

**Legacy:** the parameter was accepted and ignored (0.1 hard-coded).
**Rewrite:** `modifier_for(entry, quick_threshold_mi=0.1)` uses it; the default keeps every existing sheet unchanged.
**Why:** a parameter that is silently ignored is a trap ("Almost certainly fix").
**Affects:** library callers that pass a threshold; nobody using defaults.
**Tests:** test_rwgps_parsing.py::test_quick_modifier_from_proximity (the case passing a threshold).

### Upstream failures are not reported as a bad route id

**Legacy:** every RideWithGpsError (404, 500, three timeouts, empty body, malformed JSON) rendered
"'<id>' is not a valid RideWithGPS Route".
**Rewrite:** only a genuine not-found (404/410, and private 401/403) says so. Other upstream failures are
reported as upstream problems: the legacy page shows "Error querying RideWithGPS" (0xFA), `/api/v1` answers
502/504 with problem+json, the CLI exits 4 or 5 with an actionable one-line message.
**Why:** the rider is blamed for an outage (accepted fix, extended to all upstream failures by H3).
**Affects:** riders and monitoring: outages are now distinguishable.
**Tests (strict xfail):** test_rwgps_fetch.py::test_fetch_json[server_error_500_reported_as_bad_route],
test_http_errors_all_report_unknown_route_id (the whole test, because its 500 half fails),
test_upstream_outage_is_reported_as_a_bad_route_number,
test_endpoint_scenario[upstream_500_also_blames_the_route_id].
Library-level timeout, empty-body and malformed-JSON cases keep their legacy error names and messages through
the harness shim and stay green (section 2.4).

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
**Tests:** test_rwgps_fetch.py::test_fetch_csv[*], test_csv_endpoint_returns_html_today,
test_csv_path_produces_no_name_and_no_elevation, test_csv_embedded_newline_is_swallowed_not_split, and any other test
that calls `fetch_csv` or `csv_rows_to_entries`. The node ids are collected from the harness when the entry is written.

### (brief) Cache admin endpoints are disabled by default and require a bearer token

**Legacy:** `/roboviva/cache`, `/roboviva/cache/remove/<id>` and `/roboviva/cache/purge/<n>` were open to anyone who could
reach the service. Any visitor could list the cache or wipe it.
**Rewrite:** the endpoints answer with the legacy 404 page unless `ROBOVIVA_ADMIN_ENABLED=true`. When enabled they need
`ROBOVIVA_ADMIN_TOKEN` (at least 32 characters) sent as `Authorization: Bearer <token>`. A missing or wrong token gets a
401 with `WWW-Authenticate: Bearer`. Query-string, cookie and Basic credentials are not accepted. The endpoints exist only
on the HTTP service, not on Lambda. Markup, sorting and behaviour are otherwise unchanged.
**Why:** the brief makes admin endpoints disabled by default and token-protected. Header-only auth avoids CSRF on the
state-changing GET endpoints.
**Affects:** operators who used the pages from a browser. The `Remove` links in the `/cache` table cannot send the header,
so the pages are now a curl/script surface.
**Tests:** none become xfail. The harness `http` op enables admin with a test token and sends it on every request, so
`test_service_is_read_only_and_unauthenticated` and the admin scenarios keep passing. New tests in
`tests/adapters/http/` cover disabled (404), missing header (401), wrong token (401) and correct token (200).

### (brief) The service creates its cache directory at startup

**Legacy:** `pdf_cache/` was gitignored and never created by the app. A freshly cloned service answered its first route
request with "Guru Meditation: 0xCE - Error writing PDF" until someone created the directory by hand.
**Rewrite:** when the HTTP service builds its default stores, it creates `ROBOVIVA_CACHE_DIR` (mode 0700) at startup, and
the filesystem store also creates its root on first write. A store write failure still produces the 0xCE page.
**Why:** the brief requires the image to run with zero configuration.
**Affects:** nobody negatively. New deployments work on the first request.
**Tests:** none become xfail. The harness `no_cache_dir` flag is modelled as "store root unwritable": the root's parent is
a regular file, so every write raises `OSError` and `generate` raises `StorageFailed`. This keeps
`test_endpoint_scenario[unwritable_cache_dir_guru_0xCE]`,
`test_every_error_branch_returns_http_200[unwritable_cache_dir_guru_0xCE-...]`,
`test_write_failure_happens_between_the_two_pdflatex_calls` and
`test_missing_cache_dir_is_the_fresh_clone_experience` exercising the 0xCE branch. The entry documents this mapping.

### Cache ages of exactly 60 s and 3600 s are shown correctly

**Legacy:** the age chain `if age < 60 … elif age > 60 and age < 3600 … elif age > 3600 and age < 86400 … else` matched no
branch at exactly 60 or 3600 seconds. Those ages fell through to the days case and showed "0.0 days".
**Rewrite:** the bands are `< 60` (seconds), `< 3600` (minutes), `< 86400` (hours), else days. Exactly 60 s shows
"1 min" and exactly 3600 s shows "1 hr".
**Why:** an off-by-one in the comparison chain ("Almost certainly fix").
**Affects:** operators reading `/roboviva/cache`.
**Tests:** test_http_endpoints.py::test_cache_age_boundaries_fall_through_to_days[cache_age_exactly_60],
[cache_age_exactly_3600]; test_endpoint_scenario[cache_age_exactly_60], [cache_age_exactly_3600].

### Purging no longer fails when a tracked PDF is missing

**Legacy:** `/roboviva/cache/purge/<n>` called `os.stat` unguarded on each retained entry. A cache entry whose PDF had been
removed by hand took the whole endpoint down with a 500, at a point that varied by dbm backend.
**Rewrite:** entries are snapshotted before any change. A missing blob counts as 0 bytes. An expired entry with a missing
blob is reported `DELETED`, and a retained one is listed normally. The page renders with status 200.
**Why:** an unguarded `os.stat` ("Almost certainly fix").
**Affects:** operators. A hand-cleaned cache no longer breaks purge.
**Tests:** test_http_endpoints.py::test_purge_500s_when_a_tracked_pdf_is_missing;
test_endpoint_scenario[cache_purge_missing_pdf_raises_500].

### (brief) make_latex.py is retired

**Legacy:** `make_latex.py ROUTE_ID` fetched the route and printed the LaTeX document to stdout, preceded by `%`-escaped
progress lines so the stream could be piped to `pdflatex`. A wrong argument count printed `Usage: <argv0> route_id` to
stdout and exited 1. A non-numeric id raised an uncaught `ValueError`.
**Rewrite:** there is no `make_latex.py` and no equivalent. The rewrite renders with ReportLab and has no LaTeX to print.
To inspect what would be rendered, use the library's cue sheet (`roboviva.sheet.build_sheet`). The harness `cli` op raises
`SutError("Retired", …)` for this script.
**Why:** the brief retires `make_latex.py` because no LaTeX is left to print.
**Affects:** anyone who piped `make_latex.py` into their own TeX toolchain to customise the layout. No such user is known;
the script was a developer aid.
**Tests:** test_cli.py::test_cli_invocation[make_latex_no_args], [make_latex_too_many_args], [make_latex_non_numeric],
[make_latex_happy]; test_wrong_argument_count_prints_usage_and_exits_1[make_latex_no_args], [make_latex_too_many_args];
test_non_numeric_route_id_is_an_uncaught_traceback; test_make_latex_prefixes_progress_with_latex_comments;
test_make_latex_emits_the_document_on_stdout; test_make_latex_exits_zero_on_success;
test_cli_uses_the_json_api_not_the_csv_one.

### (brief) make_pdf.py becomes `roboviva`; progress moves to stderr

**Legacy:** `python2 make_pdf.py ROUTE_ID` printed three progress lines to **stdout**
(`Downloading route from ridewithgps...  Done [etag: …]`, `Generating latex...  Done.`,
`Rendering PDF to '<id>.pdf'...  Done.`) and then wrote `<id>.pdf`.
**Rewrite:** the installed console script `roboviva SOURCE` writes the same `<id>.pdf` in the current directory, replacing
an existing one as before, and exits 0. Stdout stays **empty** unless `-o -` is given, in which case it carries the PDF
bytes. Progress goes to stderr with new wording (`Fetching RideWithGPS route 123...`, `Rendering "<name>" (...)...`,
`Saved 123.pdf`). The ETag appears only with `-v`, and `-q` silences progress.
**Why:** stdout is reserved for the result so `roboviva 123 -o - | lpr` works; progress on stdout would corrupt the PDF.
"Generating latex" no longer describes anything. The brief requires progress on stderr.
**Affects:** scripts that parsed `make_pdf.py`'s stdout, for example to scrape the ETag. The output file, its name, the
overwrite behaviour and the success exit code are unchanged.
**Tests:** test_cli.py::test_cli_invocation[make_pdf_happy]; test_make_pdf_progress_is_not_comment_escaped.

### (brief) Usage errors exit 2 and print argparse usage to stderr

**Legacy:** a wrong number of arguments printed `Usage: <argv[0]> route_id` to **stdout** and exited **1**.
**Rewrite:** argparse prints `usage: roboviva [...] SOURCE` and a one-line error to **stderr** and exits **2**, the
POSIX/argparse convention. `--help` prints full help to stdout and exits 0. Exit 1 now means "internal error".
**Why:** the brief requires distinct exit codes for usage errors, and diagnostics belong on stderr. `--help` and
`--version` are now discoverable.
**Affects:** scripts that check for exit 1 or grep stdout for `Usage:`.
**Tests:** test_cli.py::test_cli_invocation[make_pdf_no_args];
test_wrong_argument_count_prints_usage_and_exits_1[make_pdf_no_args].

### (brief) A mistyped route id, or any other failure, is a one-line error with a specific exit code

**Legacy:** `int(argv[1])` was unguarded, so `make_pdf.py abc` printed a Python `ValueError` traceback to stderr and
exited 1. Network failures, 404s and render failures likewise escaped as uncaught `RideWithGpsError`/`ValueError`
tracebacks with exit 1.
**Rewrite:** every failure prints one line, `roboviva: <message>`, to stderr with no traceback. The exit code comes from
the core's error table:

| Exit | Meaning |
|---:|---|
| 2 | invalid input or setting |
| 3 | route not found or private |
| 4 | provider error |
| 5 | network problem or timeout |
| 6 | render failure |
| 7 | could not save |
| 130 | interrupted |
| 1 | internal bug (traceback only with `--debug`) |

**Why:** the brief says user errors never print a traceback and must have distinct exit codes. Riders cannot act on a
traceback.
**Affects:** scripts that relied on exit 1 for every failure. "Non-zero means failure" still holds.
**Tests:** no parity test exercises a `make_pdf.py` failure. The legacy `ValueError` case
(`test_non_numeric_route_id_is_an_uncaught_traceback`) runs through the retired `make_latex.py` and is xfailed under
that entry. The new behaviour is pinned by `tests/cli/test_errors.py`.

### (brief) The output file is written atomically

**Legacy:** `make_pdf.py` opened `<id>.pdf` with `'wb'` *before* rendering. As a result:
- a render failure left a truncated, empty `<id>.pdf` in place of the previous sheet;
- if `<id>.pdf` was a symlink, the PDF was written through it to the link's target, and through hard links to every
  linked name.

**Rewrite:** the PDF is written to a hidden temp file in the same folder and renamed over the target only when complete.
- A failed or interrupted run leaves any previous `<id>.pdf` untouched.
- A symlink or hard link at the target is replaced by a regular file, and the file it pointed at is not modified (D38).
- A hard kill (`kill -9`, power loss) mid-write can leave a `.<name>.roboviva-*.tmp` file. This is documented, and it is
  not cleaned up automatically (D39).
- Overwriting the default `<route_id>.pdf` is legacy behaviour and unchanged (H4).

**Why:** the brief says never to write to a file the user did not name, and a failed run should not destroy the rider's
last good sheet.
**Affects:** only someone who deliberately made `<id>.pdf` a link to another file.
**Tests:** none in the parity suite. Pinned by `tests/cli/test_output.py`.
```

**What stays exactly as legacy (no entry, no xfail)**: `http://` upstream scheme and the literal `api_key=None` (H1); gray Start/End rows; `>` rendering as the arrow; case-sensitive `Bear`; the mile-0 quick rule; no emphasis in route names; `Sharp` not stripped; lowercase instruction types passing through; HTTP 200 error and missing-PDF pages on legacy endpoints; `/cache/remove` leaving the blob. Changing any of these needs a separate owner decision.

---------------------------------------------------------------------------------------------------

## 5. Test doubles (`tests/support/roboviva_testing/`)

Never packaged. They prove the extension points: a new provider, template or renderer is one module registered through the public registries, with no core change.

```python
# scripted_http.py
class ScriptedHttpClient:                 # implements ports.HttpClient (section 2.5)
    def __init__(self, script, *, record_to: str | None = None): ...
    requests: list[dict]                  # {"url", "headers", "timeout"}; headers capitalised urllib2-style
    def get(self, request: HttpRequest) -> HttpResponse: ...     # raises HttpTimeout / HttpConnectionError per script verb

# fakes.py
class FakeClock: ...                      # callable; .advance(seconds); starts at a given epoch
class FakeProvider:                       # name "fake", label "Fake", access REMOTE, claims "fake:<n>"
    hints = ("a fake route",); fetch returns scripted Route/validator (also Route(id=None));
    counts fetches; honours validator -> NotModified
class LocalFakeProvider(FakeProvider):    # access LOCAL: proves the allow_local_sources gate
class FakeTemplate:                       # factory returning a valid Template instance (id "fake-a4", version "1"):
    # A4 page, ONE column, printer_friendly=True (with a PrinterPalette), body 9 pt, family "Helvetica", density compact
    # (row_padding 2, show_notes False), labels in another language ("Tour","Bei","Auf","Fur"), medium "pdf".
    # Variants: FakeTemplate(medium="txt") for the fake renderer; FakeTemplate(id="classic") to prove duplicate rejection.
class FakeRenderer:                       # name "txt", extension "txt", revision "1"; render(sheet) -> row text bytes
class CountingRenderer:                   # wraps a renderer or returns the oracle's exact 20-byte stub
                                          # b"%PDF-1.4 stub\n%%EOF\n"; .calls
class FailingRenderer:                    # plain class, no args: raises RenderFailed (render-failure tests)
class CrashingRenderer:                   # plain class, no args: raises RuntimeError (internal-error tests)

# contracts.py   (mixins; each implementation's test module subclasses and supplies a factory)
class CacheContract, BlobStoreContract, HttpClientContract, ProviderContract, RendererContract, TemplateContract
```

`FailingRenderer` and `CrashingRenderer` are plain classes because registry specs are `"module:Class"` strings instantiated without arguments; there is no `"module:Class.factory"` form. The CLI subprocess shim patches `roboviva.renderers.registry._BUILTIN["pdf"]` to `"roboviva_testing.fakes:FailingRenderer"` (or `CrashingRenderer`); registries read `_BUILTIN` at call time ([02 §4.2](02-core-library.md#42-registry), [§5.5](02-core-library.md#55-renderer-protocol-and-registry)), so no production hook exists.

Extension-point tests (`tests/contract/test_extension_points.py`):
* A `FakeProvider` registered through `ProviderRegistry.register` runs `generate` end to end with in-memory stores: resolve, fetch, finalize, sheet, render; conditional skip on equal validator; fingerprint mismatch ignores the stored validator; `Route(id=None)` header omits "Route #".
* `LocalFakeProvider` is invisible to `generate` unless `Services.allow_local_sources=True`; a path-like source over a default `Services` is `invalid_source`.
* A `FakeRenderer` registered through `RendererRegistry.register` serves `Request(format="txt", template=<a txt-medium template>)`, produces artifact key `fake/<n>.<template>.txt`, and renderer-registry errors name the available formats.
* A `FakeTemplate` registered through `TemplateRegistry.register` and selected with `Request(template="fake-a4")` (library level; the transports do not accept `template`) runs `generate` end to end with the real PDF renderer: the artifact key is `fake/<n>.fake-a4.pdf` while the `classic` key stays `fake/<n>.pdf`; `Result.template` is `TemplateRef(id="fake-a4", version="1")`; the stored fingerprint contains `fake-a4:1`; bumping the template version makes the stored artifact a miss (no `If-None-Match` sent) and rendering again; the same route rendered under `classic` and `fake-a4` produces two distinct artifacts that do not collide in a shared store.
* The same `FakeTemplate` proves the sheet builder takes every style from the template: the CueSheet reports A4 `[595.2756, 841.8898]`, one column, the fake labels and sizes, the printer palette backgrounds, and no notes (density); the PDF page size is A4 and the text layer carries the fake labels.
* `FakeTemplate(medium="txt")` with a registered `FakeRenderer` serves `Request(format="txt", template="fake-txt")`, proving a new medium needs only a template and a renderer; `Request(format="pdf", template="fake-txt")` is `invalid_request` (medium mismatch).
* Over every transport-facing path the template stays fixed: `Request.from_params({"source": ["1"], "template": ["fake-a4"]})` raises `InvalidRequest` (unknown parameter), and the CLI, `/api/v1` and Lambda suites each assert that `template` is rejected (see 05, 03, 04).
* None of these touch a core module, which is the extension-point acceptance criterion.

---------------------------------------------------------------------------------------------------

## 6. First-party unit, contract and packaging tests

### 6.1 Layout

```
tests/
  unit/
    test_model.py            enums pinned to legacy values; Entry/Route coercion, str id -> TypeError, id=None, __str__ format
    test_models_pydantic.py  validation tests for every model (see 6.2): frozen, extra forbidden, coercion, aliases, JSON round trips
    test_templates.py        template models, registry, classic (see 6.2); builder consumption is in test_sheet.py
    test_schemas.py          docs/schemas/*.json equal the generated schemas of the ten public models (02 §2.5)
    test_lazy_modules.py     __lazy_modules__ declarations and behaviour (6.2)
    test_language_level.py   every model is pydantic-complete on every leg; text opens name their encoding; guarded newer-than-3.12 features
    test_colors.py           colour rule table (including "" and "R" gray)
    test_rules_rwgps.py      clean_description, tags, mapping, modifier incl. threshold, to_entry order (colour before tag)
    test_source_rwgps.py     source matching + hostile/valid URL table (below)
    test_parse_rwgps.py      sentinels, unit conversion (exact floats), field-name inversion
    test_provider_rwgps.py   URL, headers, retries, status classification, validators, events, no secrets in events
    test_start_end.py        loop-for-loop port against corpus; the two fixes
    test_sheet_markup.py     escape/format/render ordering, injection properties (hypothesis), ZWSP, whitespace collapse, the `Escaped` forgery scan
    test_sheet.py            builder: header rules (truncated climb, 0 climb, name escaped not formatted), the consumption table, the eleven approval sheets
    test_errors.py           ERROR_TABLE exhaustive over ErrorCode; messages one line, no URL/path/repr; errors.py imports without pydantic
    test_problem.py          Problem model: problem()/problem_from() shape, problem_json byte-equals json.dumps(sort_keys, compact) for every ErrorCode
    test_contract.py         Request validation (translated to InvalidRequest) and from_params (unknown incl. template/duplicate/empty/overlong), Result.model_dump, artifact_key with templates
    test_settings.py         pydantic-settings: bool grammar, defaults, injected env mapping, SecretStr never echoed, ONE collected ConfigurationError (core + adapter vars, one line), the _MappingEnvSource hook pinned against the locked pydantic-settings
    test_api.py              generate algorithm with fakes: every branch of 02 §6.3
    test_events.py           detail schema per Stage; callback raising Exception -> InternalError; KeyboardInterrupt propagates
    test_urllib_client.py    loopback http.server: redirects (allow-list, no downgrade, If-None-Match preserved across 301),
                             size cap, gzip bomb, total budget, timeout, TLS error mapping
    test_stores_memory.py    contracts
    test_stores_fs.py        contracts + robustness (below)
    test_check_licenses.py   the licence allow-list and wheel-availability tools
    test_ci_workflow.py      ci.yml has the core jobs of 07 section 2.3 and ci-pass requires every one
    test_docs.py             docs/*.md: the examples run, the error table equals ERROR_TABLE, named modules exist
    test_pdf_markup.py       to_reportlab pure; identity for covered text; glyph rewriting; uncovered characters -> U+FFFD (Liberation coverage table); control-char stripping
    test_pdf_render.py       pages, repeat head, text layer via pypdf, /Title from plain name, determinism (A-B-A, threads)
    test_keys.py             artifact_key/validate_key traversal table
    test_version.py          _version.__version__ == pyproject version
  contract/                  test_extension_points.py, test_template_contract.py, test_cache_contract.py, test_blobstore_contract.py, test_http_contract.py
  packaging/
    test_import_time.py      module-set gate (below): `import roboviva`, the lazy exports, `generate`, the PDF renderer, `preload()`, the cache hit
    test_help_path.py        the fast path's module set (`_version`, `_userdirs`, `errors`, `providers.hints`), its import profile, and the pydantic plugin rule
    test_lazy_imports.py     `__lazy_modules__` behaviour (the 3.15 cases skip below 3.15)
    test_wheel.py            Liberation fonts, symbol font and licence texts present; no other font file shipped; wheel under the fixed 4 MB ceiling; licence expression and `THIRD_PARTY_NOTICES`
    test_headers.py          every .py carries the AGPL-3.0-or-later SPDX/copyright header
  conftest.py                network guard (autouse), Hypothesis profiles; shared by every tier below tests/
  parity_extra/              test_approval_sheets.py (section 3.5)
  tools/ (repo)              check_lazy_modules.py (02 §8.4), check_wheel_size.py, check_headers.py, check_fixtures.py, gen_schemas.py
  cli/ adapters/            see 05-cli.md, 03-http-service.md, 04-aws-lambda.md
```

### 6.2 Highlights worth specifying

* **SSRF table (source matching).** Valid: `54079314`, `https://ridewithgps.com/routes/54079314`, `http://ridewithgps.com/routes/1`, `ridewithgps.com/routes/1`, `https://www.ridewithgps.com/routes/1/`, with query and fragment. Invalid (`invalid_source`, no network call): `0`, `-5`, `000`, `1e5`, `ridewithgps.com.evil.com/routes/1`, `evil.com/routes/1`, `https://user:pw@ridewithgps.com/routes/1`, `https://ridewithgps.com:8443/routes/1`, `https://ridewithgps.com/routes/abc`, `https://ridewithgps.com/users/1`, `file:///etc/passwd`, `//ridewithgps.com/routes/1`, IDN look-alike hosts, over-long ids. In every valid case the fetched URL is rebuilt from the integer id.
* **Injection properties (hypothesis).** For arbitrary user text, `paragraph_markup` output contains only the allowed tags and entities (`cuesheet.check_markup` passes), never an unescaped `<` or `&`; `escape` runs before `format` (inverting the order is detected by a targeted example).
* **Determinism.** Per environment, on the 3.14.x pin: render fixture A, B, A in one process; byte-equal A. Two threads rendering A concurrently; byte-equal. Cross-environment (OS matrix, Lambda smoke vs host): compare `pdf_summary` and the cue sheet only (zlib vs zlib-ng changes Flate output; D19).
* **Lazy-import tests (`test_lazy_modules.py`, `tests/packaging/test_lazy_imports.py`, [02 §8.4](02-core-library.md#84-lazy-imports-pep-810-__lazy_modules__-h10)).**
  * *Static (every leg):* `tools/check_lazy_modules.py` fails when a name in a module's `__lazy_modules__` has no plain module-level `import`/`from` statement outside `try`/`with` (dead or silently eager), when a model module declares the list, when a module uses the `lazy import` keyword, or when the list appears in a help-path module.
  * *Inert on 3.12-3.14 (floor and pin; deployments are on 3.14 until the pin moves, H9):* the declarations are plain lists; behaviour is identical to eager imports; no test or gate depends on laziness.
  * *Lazy on 3.15 (the weekly next leg; skipped below 3.15):* after `import roboviva.api` the names `roboviva.sheet.builder` and `roboviva.pipeline.finalize` are absent from `sys.modules` and present in `sys.lazy_modules`; an `UNCHANGED` (cache-hit) `generate` against in-memory stores loads neither them nor ReportLab/PIL; the following cache-miss `generate` loads them and renders a PDF whose `pdf_summary` equals the same render on 3.12; `preload()` loads all of them eagerly on both versions; `from roboviva.api import ...` of a lazily bound name reifies on first use.
  * *Cache hit on every leg:* an `UNCHANGED` `generate` does not import `reportlab` or `PIL` on any version (the `renderers/pdf/__init__` split), and `renderers.get("pdf")` alone does not import them.
  * *Stress (weekly, non-blocking, part of the 3.15 "next" leg):* the unit and contract suites run once on 3.15 with `PYTHON_LAZY_IMPORTS=all` to expose any import-time side effect that depends on eager loading.
* **Startup gate on the floor and pin legs.** `tests/support/startup_gate.py` ([05 §8.1](05-cli.md#81-modules-that-must-not-load-on---help-or---version)) runs on the 3.12 leg and on the 3.14 pin leg of `cli-install-smoke`, and on the 3.15 next leg when it runs; the deny-list assertions against `sys.modules` are identical, a deny-listed module may appear in `sys.lazy_modules` on 3.15 without failing the gate, and the 3.12 result is the authoritative one.
* **Language-level tests (`test_language_level.py`).** Every model is `__pydantic_complete__` on every leg (catches the 3.12/3.13 forward-reference `NameError` that 3.14+ hides); no module imports a model-annotation name under `TYPE_CHECKING`; every text `open()`, `read_text()` and `write_text()` names its encoding and the 3.12 leg runs without `PYTHONUTF8`, with a route name containing non-ASCII characters through the CLI output and the filesystem store sidecars; features above 3.12 appear only behind `sys.version_info` guards (ruff `py312` and mypy `python_version = "3.12"` enforce syntax and stdlib API statically).
* **Float-versus-int guard (`classic`).** For every document in the corpus `CueSheet.model_dump(mode="json")["page"]["size"]` equals the golden's page size numerically (`612.0 == 612`), and `cuesheet.to_text(sheet)` is byte-identical to the golden text, so the float page sizes of the pydantic model can never change a text golden (`cuesheet._num` prints `%g`).
* **Pure markup rewrite.** `to_reportlab(m, coverage, symbol_size) == m` for text with no glyph tags, no characters outside Liberation's coverage and no control characters, so the cue sheet equals what is handed to ReportLab in every case the harness compares. Characters outside the coverage table become U+FFFD; the glyph tags become the symbol font run.
* **Pydantic validation tests (`test_models_pydantic.py`).** Every model: instances are frozen (assignment raises) and hashable where fields are; unknown keys are rejected (`extra="forbid"`); `Entry` coerces ints and numeric strings to float as legacy `float()` did and rejects non-numeric text; enum fields accept legacy value strings and reject others; `Route.id` rejects `"123"` and `True` with a plain `TypeError` and accepts `None`; `model_dump(mode="json")` of `Entry`, `Route` and `CueSheet` has exactly the harness key sets (`CueRow` dumps `"for"`, `CueSheet` omits `template` and `title`), round-trips through `model_validate` (a `CueSheet` only with its excluded `template` and `title` re-attached), and tuples dump as lists; `Markup` rejects a disallowed tag, an unescaped `<` or `&` and a `<font>` with a non-hex colour (fail-closed injection boundary); `Request` validation failures surface as `InvalidRequest` from `Request(...)`, `Request.model_validate(...)` and `from_params`; `CacheEntry.model_validate_json` of a corrupt sidecar fails (the store treats it as a miss); `HttpRequest` rejects an empty `allowed_hosts` where the client requires it; `Result.model_dump(mode="json")` never contains `data`.
* **Template-layer tests (`test_templates.py`).**
  * *Valid means renderable:* a Hypothesis test builds templates around the validity boundary (wide margins, wide fixed columns, big padding, large type, up to four columns) and renders a minimal sheet for every one that validates; none may raise. `CLASSIC` with 66 pt left and right margins validates and renders, with 72 pt it fails at construction.
  * *Models:* every `Template` validates its coherence rules (printer-friendly without a palette, footer without both placeholders, fixed column widths plus cell padding wider than the frame, margins and padding that leave no room for a row, non-positive sizes, bad id grammar all fail at construction); `CLASSIC` is a valid template whose `id` is `classic` and whose `medium` is `pdf`.
  * *Registry:* `TemplateRegistry.default()` reads `_BUILTIN` at call time (a patched spec is honoured); an unknown id is `InvalidRequest` naming the available ids; duplicate `register` is rejected; a spec whose attribute is not a `Template` or whose id differs from its key is a `ConfigurationError`; no entry points are consulted.
  * *`classic` parity:* `build_sheet(route)` equals `build_sheet(route, CLASSIC)` for the whole fixture set; the sheet dump for the harness corpus routes equals the goldens (this is also what the harness asserts independently); a source scan asserts no page-size, margin, colour-hex, font-name or label literal occurs in `sheet/` or `renderers/` outside `templates/classic.py` (allow-listed structural strings such as markup tags and the `Helvetica` family lookup table in the PDF renderer's font module).
  * *Builder consumption:* with `FakeTemplate` variants, each template field changes exactly the CueSheet fields listed in 02 §11.4 (page size and margins, columns, font, sizes, labels, head/row colours, printer palette, notes and elevation switches) and nothing else.
  * *Renderer reads styling:* the PDF produced for `FakeTemplate` has the A4 page size, the requested column count, and honours `column_gap`, `row_padding`, `column_padding` and `symbol_scale` taken from `sheet.template`.
  * *Cache keys:* `artifact_key` for `classic` is unqualified, for any other template carries the id, and a template version change alters the fingerprint but not the key.
  * *Transports:* `Request.from_params` rejects `template`; `generate` rejects an unknown template and a medium mismatch.
  * *Contract mixin (`tests/contract/test_template_contract.py`, `TemplateContract`):* for every registered template (the built-in `classic` and the fake templates) the builder yields a valid `CueSheet` for a fixture route, `template.medium` names a registered renderer, and the template round-trips through `model_validate(model_dump(mode="json"))` unchanged.
  * *`classic` parameter pin:* one unit test asserts the literal parameters of `CLASSIC` (Letter, margins, 2 columns, `Helvetica` 11/10/9, column widths, colours, labels, version `"1"`), so a template edit surfaces as a template diff before it becomes a parity failure.
  * *Non-breaking selection contract:* a `Request` without `template` defaults to `classic`; `from_params` rejects `template` and the generated schema of `Request` documents the optional `template` field with default `classic`; these tests are the ones that flip deliberately, together with the schema snapshots, when selection is enabled.
  * *Property tests:* Hypothesis generates `Template` parameters (sizes, colours, column counts and widths, label strings); every accepted template builds a valid CueSheet and every rejected one fails with `ValidationError` at construction, never later.
  * *Determinism:* the A-B-A and two-thread render test is parametrised over `classic` and the fake template.
* **Store robustness (FS).** A kill at any step of a write leaves the whole previous or the whole new pair of blob and sidecar (a miss for a new key), and orphan temps are ignored; several processes writing the same key leave one writer's whole pair (blob, digest, metadata and entry from the same writer); a blob committed during `Cache.put`/`delete` is not rolled back; a writer stalled past the grace period causes a miss, never stale bytes; the contract mixins call `seed(key, entry)` before every `put`, so an S3 implementation can write the object metadata the entry needs; traversal keys (`../`, absolute, backslash, NUL, Windows drive) are rejected by `validate_key`; unwritable root raises `OSError` from `put` and reads are a miss (D30); sidecar is the commit marker; root created lazily with mode 0700.
* **BaseException.** An `on_event` callback raising `KeyboardInterrupt` propagates out of `generate` unchanged (D34).
* **Import hygiene (pydantic is allowed on the generate path and forbidden on the help/version path).** A subprocess that imports `roboviva` and `roboviva.adapters.cli` and runs `roboviva --help` / `--version` asserts that none of `pydantic`, `pydantic_core`, `pydantic_settings`, `reportlab`, `PIL`, `fastapi`, `starlette`, `uvicorn`, `boto3`, `botocore`, `urllib.request`, `truststore` is in `sys.modules` (the canonical `--help` list is in [05 §8.1](05-cli.md#81-modules-that-must-not-load-on---help-or---version)). A second subprocess runs `from roboviva import generate` plus an attribute access and asserts pydantic **is** loaded and ReportLab is not. Module-set is the enforcing gate; wall-clock timing is informational.
* **Licence gate.** `tools/check_licenses.py` (`repo-checks`, with every extra installed, and on the built wheel in `build`) checks the runtime closure of the lock and the bundled fonts against the 02 section 8.2 allow-list.
* **Wheel gates.** One fixed 4 MB ceiling on the roboviva wheel (Liberation Sans only, H6; a single constant in `tools/check_wheel_size.py`, no baseline file or ratchet, D41); a wheel-availability step (`tools/check_wheel_availability.py`) resolves the dependencies wheels-only for the seven platforms of 02 section 8.2 (the five rider targets and the two Lambda ones) ([02 §8.2](02-core-library.md#82-dependencies-licences-wheel-availability)); Lambda's separate unzipped-size gate is in [04 §5](04-aws-lambda.md#5-sizing-and-runtime).
* **Network guard.** `tests/conftest.py` installs an autouse fixture that patches `socket.socket.connect` (and `connect_ex`) to raise `AssertionError("network access in a test")` for any address that is not loopback or an `AF_UNIX` path, unless the test carries `@pytest.mark.allow_network` (used only by the live tier). Loopback stays open for the urllib-client tests and the local moto/ASGI fixtures. The harness gets the same guard from `new_backend.Ops` for the lifetime of a `--sut=new` session, except for tests marked `live`; it is a few lines of the standard library, not the `pytest-socket` dependency. Subprocess tests cannot be patched in-process, so the CLI shim fixtures also set `http_proxy`/`https_proxy` to `http://127.0.0.1:9` (discard port) and the shim writes a proof file named by `ROBOVIVA_TEST_SHIM_PROOF` when it loads; the test fails if the run finished without the proof file, so an unloaded shim fails fast instead of reaching ridewithgps.com.
* **Hypothesis profiles.** `tests/conftest.py` registers `ci` (`derandomize=True`, `deadline=None`, `max_examples=100`, `print_blob=True`), `nightly` (random seeds, `deadline=None`, `max_examples=500`) and `dev` (library defaults); the CI jobs select one with `HYPOTHESIS_PROFILE` (pull requests `ci`, the scheduled run `nightly`). The `.hypothesis` example database is cached and restored only for the nightly run, so a pull request never depends on stored state.
* **Fixture scrub check.** `tools/check_fixtures.py` scans the first-party fixtures (`tests/**/fixtures/**`, `tests/support/**`, recorded API Gateway / Function URL events, `cases.json`, `docs/**`) and fails on AWS account ids inside ARNs, `AKIA`/`ASIA` access key ids, bearer-token and JWT shapes, `x-amz-security-token`, and IPv4 addresses other than loopback and the documentation ranges (192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24). The frozen `harness/corpus/**`, `harness/golden/**` and `legacy/**` are out of scope (they are recorded public data and must not be edited); secret scanning of the whole repository is a separate CI concern ([07](07-build-ci-and-security.md)).
* **Schema snapshots.** `tests/unit/test_schemas.py` compares `docs/schemas/*.json` with the generated schemas (02 §2.5); `tools/gen_schemas.py` regenerates them.
* **Version and headers.** `_version.py` equals the pyproject version; every new `.py` has the licence header (checker script runs in CI).
* **Error table exhaustiveness.** One core test enumerates every `ErrorCode` for status, exit code, retryable and a message example. Each adapter has its own exhaustiveness test over the same enum (HTTP legacy page map; CLI exit mapping); no adapter keeps a status or exit dictionary.

### 6.3 Coverage and gates

Coverage is measured with `--cov-branch` on Linux only and uploaded as a build artifact (no external coverage service). The core gate is **90%** on `src/roboviva` excluding `adapters/` (line plus branch; `if TYPE_CHECKING:`, `__main__` blocks, `@overload` stubs, `raise NotImplementedError` and `...` bodies are excluded). Each adapter carries its own gate in its own specification (the default is 85%). The cross-OS subset is not gated on coverage. mypy `--strict` covers `src` and `tests`. Ruff `S` rules replace a separate bandit job.

Timing-based assertions are avoided. Wall-clock import or cold-start budgets are informational; the enforcing checks are module sets and module counts. Tests use `tmp_path` and never a shared directory, so the process-wide render lock and parallel runs do not interact. `pytest-rerunfailures` is used only on the live tier; failing tests elsewhere are fixed, not re-run.

---------------------------------------------------------------------------------------------------

## 7. CLI tests (summary; full specification in 05-cli.md)

* The `cli` harness op locates the console script as `Path(sys.executable).parent / ("roboviva.exe" if os.name == "nt" else "roboviva")`, never through `shutil.which` (a rider's global install could shadow it). It runs in a fresh temp cwd with `PYTHONPATH = <shim dir> + os.pathsep + tests/support`.
* The shim is `tests/support/cli_shim/sitecustomize.py`. It reads only `ROBOVIVA_TEST_*` variables, replaces the single attribute `roboviva.net.default_http_client` with a factory returning a `ScriptedHttpClient` loaded from `ROBOVIVA_TEST_HTTP_SCRIPT`, and (render-failure tests) patches `_BUILTIN["pdf"]` to `FailingRenderer`/`CrashingRenderer`. No production code reads these variables.
* Parity result: `make_pdf.py` branches run the real script; `make_latex.py` raises `SutError("Retired", ...)`. Of `test_cli.py`, 1 test passes (`test_make_pdf_writes_route_id_pdf_into_the_cwd`: exit 0, `files_created == ["123.pdf"]`) and 15 are strict xfails under the CLI entries of section 4.
* First-party suite `tests/cli/` (exit codes for every `ErrorCode`, stderr one-liners without tracebacks, stdout cleanliness with `-o -`, overwrite rules per H4, atomic replace of symlinks and hard links per D38, temp-file residue per D39, Windows locked-file message, `--debug`, configuration precedence, bad env listing every problem with exit 2, SIGINT 130) is specified in [05 §12.2](05-cli.md#122-subprocess-suite).
* Timing-sensitive CLI cases (Windows file-lock message, SIGINT exit 130) synchronise with events and use generous timeouts, are skipped where the platform semantics differ, and are never retried.
* Install smoke (the `cli-install-smoke` job; legs per D47: three legs, `macos-15`, `ubuntu-24.04` and `windows-2025`, on pull requests that do not touch `src/**`, `pyproject.toml`, `uv.lock` or `tests/support/**`, otherwise five legs, which is also what `master`, tags and the nightly run use): clean `uv tool install --managed-python --python V --no-build <wheel>` with V = 3.14 (the pin) and, in the floor leg, V = 3.12 (the leg layout is owned by [05](05-cli.md) and [07](07-build-ci-and-security.md); both versions must run the startup gate); `--version`, `--help`, `roboviva abc` exits 2, an offline render through the shim of the **Greek** approval route 56811933 (`tests/support/scripts/greek_route.json`; the Japanese route has no glyph coverage after H6, so it proves nothing about fonts) with a PDF structure check, the startup Gate 1 script `tests/support/startup_gate.py` (stdlib-only, owned by [05 §8.1](05-cli.md#81-modules-that-must-not-load-on---help-or---version), which holds the canonical allow- and deny-lists), and `uvx --from <wheel> roboviva --version`. Nightly (not per PR): real fetch of route `54079314` on three OSes with uv-managed Python (validates the http-to-https redirect, truststore roots and the font path).

---------------------------------------------------------------------------------------------------

## 8. HTTP service and Lambda tests (summary; full specification in 03-http-service.md and 04-aws-lambda.md)

* **HTTP** (`tests/adapters/http/`): per-route contract from the route table; every `ErrorCode` produces the status and body from `ERROR_TABLE`/`problem_from`; legacy page map exhaustive over `ErrorCode`; HEAD/OPTIONS; unknown, duplicate and empty parameters (rejected by `Request.from_params`; the adapter test only asserts the 400 mapping); SSRF table; 304 on stored PDFs; CORS; OpenAPI diff against the checked-in file; admin auth (disabled, 401, 200); body and URI limits; absolute `Location` with and without `ROBOVIVA_PUBLIC_BASE_URL`. The harness `http` op reproduces every whole-scenario golden except the divergences in section 4.
* **Lambda** (`tests/adapters/lambda/`): recorded, scrubbed events (HTTP API default stage, named stage, Function URL, duplicate query keys, HEAD, a REST-format event expecting the handled 500); handler fuzz (always returns a dict with `statusCode`, including when request conversion fails); `moto` S3 for `S3Cache`/`S3BlobStore` (HEAD/PUT/presign, metadata round trip, 404 vs injected 403, `sha256` metadata, `S3Cache.get` returns `None` without `META_*` keys); `boto3` not imported by importing `adapters.s3_store`; both S3 classes run the shared `CacheContract`/`BlobStoreContract`.
* The moto server used by the Lambda smoke binds an ephemeral port and is torn down in a `finally`; contract tests use in-process `mock_aws`.
* **Cross-check** (`tests/adapters/crosscheck/`, a step of `unit` that stays inside the `ci-pass` aggregate, D49e): the same scripted cases go through the HTTP app (stdlib ASGI driver) and the Lambda handler (moto) built from one `build_services` helper with a frozen clock and the real renderer. Per case, equal: status, content type, problem-body bytes (core-built, so byte-equal), resolved PDF bytes (same process and environment, so byte equality is legitimate here), upstream request count and render count. Excluded: `Location`, `X-Request-Id`, `Date`. Cases include success, repeat with unchanged ETag (render count unchanged), changed ETag, every `invalid_request`/`invalid_source` variant, SSRF vectors, upstream 404/500/timeout/unreachable/invalid JSON, forced render failure, forced store write failure (503 on both), unknown path and wrong method.

---------------------------------------------------------------------------------------------------

## 9. CI jobs that run tests

The job graph, runners, path filters and workflow files are in [07 §2.3](07-build-ci-and-security.md#23-ciyml-job-graph-and-the-aggregator); jobs are named, never numbered (D46). This section states what the test jobs must guarantee. The jobs that run the tests specified here are: `layers` (packaging and import-time tests), `unit` (unit, contract and adapter tests with coverage on Linux; the determinism tests and the HTTP/Lambda cross-check run as steps of this job and therefore sit inside the `ci-pass` aggregate, D49e), `harness-new` (`--sut=new` against the built wheel), `harness-legacy` (`--sut=legacy` plus `oracle verify`), `build` (wheel gates), `cli-install-smoke` (which executes `tests/support/startup_gate.py`, the startup Gate 1 implementation owned by [05](05-cli.md); there is no separate startup-gates job), `schemas`, `repo-checks` (licence headers, fixture scrub, version equality, golden guard) and the scheduled `live-canary`.

**Python version matrix (H9).** The library floor is 3.12 and the deployment pin is one exact 3.14.x; both are exercised on every pull request. 3.13 follows [07 §2.7](07-build-ci-and-security.md). 3.15 is a weekly, non-blocking "next" leg that tracks the trigger for moving the pin (all of: 3.15.4 or later released; pydantic-core and boto3 list 3.15 in their classifiers; a full green 3.15 run including harness, determinism and the Lambda smoke on the 3.15 arm64 image; preferably before the first PyPI release; the move follows D57; see [02 §1.7](02-core-library.md#17-python-versions-and-the-language-level-h9)). The 3.15 column is the full set run once to evaluate that trigger; none of it blocks a pull request.

| Job / test set | 3.12 (floor) | 3.13 | 3.14.x (pin) | 3.15 (weekly, non-blocking next) |
|---|---|---|---|---|
| `unit` (unit, contract, packaging, language-level tests) | every PR, Linux; **mandatory** | per 07 §2.7 | every PR: Linux full plus the platform subset (macOS arm64, Windows, Linux arm64) | weekly, Linux |
| `harness-new` (`--sut=new`, wheel installed in the venv) | every PR, Linux (the wheel installed into a 3.12 venv; the harness tests run under that interpreter) | | every PR, Linux | weekly, Linux (wheel in a 3.15 venv) |
| `harness-legacy` (container oracle) | independent of the matrix | | | |
| determinism (A-B-A, two threads, byte identity) | `pdf_summary` and cue sheet compared with the pin; byte equality recorded as information only | | **the byte-identity check**, within the one environment | A-B-A and `pdf_summary` equivalence with the pin; informational |
| `cli-install-smoke` | floor leg of the install matrix (runs `startup_gate.py` with eager semantics) | | pin leg (`startup_gate.py`; `__lazy_modules__` inert) | latest 3.15 leg (`startup_gate.py` with `__lazy_modules__` active) |
| import-time and lazy-import tests | module-set tests; lazy tests skipped | | module-set tests; lazy tests skipped | module-set tests plus the lazy tests |
| Lambda zip and HTTP image | | | the managed `python3.14` runtime / pinned 3.14 base image | smoke on the 3.15 arm64 image (trigger item 3 only; nothing deploys) |

Failures on the 3.12 leg that do not occur on the pin are expected classes of bug (pydantic forward references, default text encoding, newer-API use) and are fixed in the library, never by raising the floor.

**The legacy run and the oracle.**
* `harness-legacy` runs `pytest --sut=legacy` and `oracle verify` in the same job (verification needs no network: `--network none`). It runs on every pull request that touches `harness/**`, `legacy/**` or `.github/workflows/**`, unconditionally every week, and on manual dispatch; it is required through the aggregate check whenever it runs. A change to `harness/tests/divergences.py`, `conftest.py` or `sut.py` therefore cannot break `--sut=legacy` unnoticed, which the xfail-only-under-`--sut=new` design depends on.
* The oracle image is pinned (`FROM debian:bullseye-slim@sha256:...`) and published content-addressed as `ghcr.io/<owner>/roboviva-oracle:<sha256 of harness/oracle/** and legacy/**>`; the job pulls that tag and builds locally only if it is absent (for example a fork). `run.sh` already honours `ROBOVIVA_ORACLE_IMAGE`. The 513 MB package download from the archived Debian mirror happens only when the image is rebuilt, never in an ordinary run.
* The legacy side is frozen. Goldens are **never** re-recorded in an ordinary change: a change under `harness/golden/**`, `harness/corpus/**` or `legacy/**` is allowed only with the `golden regeneration` label (the `golden-guard` check reads the label), and the regeneration itself is a manual workflow that runs `run.sh generate` and uploads the diff. This implements "a golden diff is a behaviour change" and the rule that expected values are never written by hand.

**Live checks.** `pytest -m live` (payload-shape drift) and the three-OS install canary never run on pull requests and are never required. The install canary runs nightly and the fixture-drift check weekly, each with a descriptive `User-Agent` and one request per route. A failure opens or updates **one** tracking issue only after two consecutive failures (the upstream does blip) and the issue closes on the next success; the job must not be `continue-on-error` (a silently green failure is the thing to avoid). Until the first PyPI release the canary installs the wheel built from `master`; afterwards it installs the latest release and the `master` wheel. The workflow details are in [07](07-build-ci-and-security.md).

A pull request that changes a golden is a behaviour change and is reviewed as one; a pull request that adds a `divergences.py` row must add or reference the matching `KNOWN_DIVERGENCES.md` entry in the same change.
