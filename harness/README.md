# Roboviva parity harness

An executable definition of what the legacy Python 2 service does, so a rewrite
can be **proven** equivalent rather than assumed to be.

The legacy code does not run on a modern machine — `legacy/roboviva/latex.py` is not
even valid Python 3 syntax — so the harness runs it inside a pinned container
and records what it produces. The Python 3 test suite then asserts the rewrite
reproduces those recordings.

```
corpus/     inputs, plain JSON, no Python
              ↓  run through the legacy code in the oracle container
golden/     committed expected outputs
              ↓  asserted by
tests/      Python 3 pytest suite  →  the rewrite (or the legacy code itself)
```

## Setup

Requires **Docker**. You do not need Python 2 or a TeX installation.

```bash
harness/oracle/fetch_debs.sh      # one-time, ~513MB, resumable
harness/oracle/run.sh build       # build the image (~2.5GB, slow first time)

python3 -m venv harness/.venv
harness/.venv/bin/pip install -r harness/requirements-dev.txt
```

On SELinux hosts (Fedora, RHEL) containers run with `--security-opt
label=disable` rather than a `:z` mount flag, so your working tree is never
relabelled.

## Running

```bash
cd harness

# The decisive check: the py3 suite against the py2 original.
# This MUST pass. If it fails, the harness is wrong, not the code.
../harness/.venv/bin/python -m pytest --sut=legacy

# Against the rewrite. Fails until the rewrite exists -- that is the point.
../harness/.venv/bin/python -m pytest

# Has RideWithGPS changed shape under the fixtures? (network, opt-in)
../harness/.venv/bin/python -m pytest -m live
```

**508 tests, ~30 seconds** against the legacy oracle.

The harness's own LaTeX -> markup translator has separate self-tests, which
need no container (and are not part of the parity count):

```bash
.venv/bin/python -m pytest selftest
```

## Regenerating goldens

```bash
harness/oracle/run.sh generate    # rewrite golden/ from the legacy code
harness/oracle/run.sh verify      # regenerate to a temp dir and diff
harness/oracle/run.sh shell       # poke at the legacy code interactively
```

`verify` must report *"goldens are reproducible"*. If it does not, either the
legacy code changed or the toolchain did — `golden/environment.json` records
the Python and pdfTeX versions the goldens were made with.

**A golden diff in a pull request is a behaviour change.** Review it as one.

## Layout

| Path | What |
|---|---|
| `corpus/*.json` | Input cases. Every case carries a `why` explaining what it pins. |
| `corpus/approval/` | Eleven real RideWithGPS routes, recorded verbatim. |
| `golden/` | Expected outputs, generated and committed. |
| `golden/markup/documents/*.txt`, `golden/approval/*.txt` | Whole cue sheets in ReportLab terms — the byte-exact rendering contract. |
| `oracle/` | Runs only inside the container: the Python 2 bridge and `generate.py`, plus `generate_markup.py` (Python 3) for the rendering goldens. |
| `tests/sut.py` | **The parity contract.** One adapter, two backends. |
| `tests/cuesheet.py` | The cue sheet: its shape, markup subset, validation and text form. |
| `tests/tex2markup.py` | Translates the legacy LaTeX into cue sheets. |
| `tests/conftest.py` | Corpus/golden loading and the `--sut` option. |
| `selftest/` | Tests of the translator itself, not of any SUT. |

## Adding a case

1. Add it to the relevant `corpus/build_*_corpus.py`, with a `why` that says
   what behaviour it pins. A case that cannot explain itself does not belong.
2. `python3 harness/corpus/build_*_corpus.py`
3. `harness/oracle/run.sh generate`
4. **Read the new golden.** It is the legacy behaviour, whatever that turns out
   to be — several cases here recorded the opposite of what the code appeared
   to do.
5. Add an assertion in `tests/` if the behaviour deserves a named test rather
   than just parity coverage.

Never write an expected value by hand. The whole point is that goldens are
observed, not asserted from a reading of the source.

## The rendering contract: ReportLab terms, not LaTeX

The legacy service renders with pdflatex; the rewrite renders with ReportLab.
Neither can produce the other's source, and two typesetters never produce
comparable PDFs. So rendering is contracted as the **cue sheet**: the content
of the page, expressed the way ReportLab expresses it.

| Legacy (LaTeX) | Contract (ReportLab terms) |
|---|---|
| `\textbf{x}`, `\emph{x}` / `\textit{x}` | `<b>x</b>`, `<i>x</i>` (Paragraph markup) |
| ` \newline \textit{note}` | `<br/><i>note</i>` |
| `\&`, `$<$`, `$\Rightarrow$` | `&amp;`, `&lt;`, `⇒` |
| `\textbackslash `, `\textunderscore `, `\$`, `\#`, `\%`, `\{`, `\}` | the plain characters |
| `\hspace{0pt}` | U+200B |
| `\rowcolor[gray]{0.8}`, `\rowcolor{yellow}` | `"#CCCCCC"`, `"#FFFF00"` (TableStyle `BACKGROUND`) |
| `\Mountain`, `\danger`, `\Plus` | `<glyph name="mountain\|danger\|first-aid"/>` |
| preamble, `\twocolumn`, `{\|c\|p{0.30in}\|p{2.25in}\|l\|}` | page size, margins and column widths in points |

`tests/cuesheet.py` documents the full shape. `tests/tex2markup.py` performs the
translation for the legacy side. It recognizes only the constructs
`latex.py` emits and raises on anything else, so nothing is ever dropped
silently. User characters LaTeX would have mangled (`~`, `^`, quotes) pass
through literally: the cue sheet records what roboviva meant to print, and the
PDF tier pins what pdflatex actually did with them.

Cue sheet goldens are text, one field per line, so a failure is a readable
unified diff:

```
row 2  background #FFFF00
  go   <glyph name="danger"/>
  at   1.0
  on   Gravel section
  for  1.0
```

PDFs are compared across implementations only on what typesetting cannot
change — whether a PDF is produced at all, and page size. Within each
implementation, every row's words must appear in order in that PDF's text
layer, checked against its own cue sheet.

## How the rewrite plugs in

`NewBackend` in `tests/sut.py` is a thin loader: it imports `tests/new_backend.py`
and calls `Ops.<operation>`. The rewrite is reached as an **installed package**,
never as `src/` on `sys.path`, so the harness venv stays `pytest`, `pypdf` and the
built wheel:

```bash
uv build
uv venv --python 3.14 harness/.venv           # or --python 3.12 for the floor leg
uv pip install --python harness/.venv -r harness/requirements-dev.txt
uv pip install --python harness/.venv dist/roboviva-*.whl
cd harness && .venv/bin/python -m pytest      # --sut=new is the default
```

The parity run is gated by a ratchet (`tools/check_harness_ratchet.py`): tests listed in
`tools/harness_expected_failures.txt` may fail, nothing else may, and the list may only
shrink relative to the base branch (a `Harness-Baseline-Growth: <reason>` trailer in the tip commit message allows growth; CI passes
`--base-sha`, the previous branch tip or the merge-base with `next-gen`, and a base it cannot resolve is a warning annotation). After a
milestone, regenerate the list from a local run:

```bash
cd harness && .venv/bin/python -m pytest -q --junitxml=../.harness-junit.xml; cd ..
uv run python tools/check_harness_ratchet.py --write .harness-junit.xml
```

Intentional divergences (below) are listed in `tests/divergences.py` and applied as
strict xfails by a hook in `tests/conftest.py` **only under `--sut=new`**, so
`--sut=legacy` stays green.

`tests/sut.py` defines every operation the harness exercises, as JSON in and
JSON out. The rewrite is free to use dataclasses, real enums, pydantic,
whatever — it only has to satisfy `NewBackend.call()`.

Cue entries cross the boundary as
`{instruction, description, absolute_distance, note, modifier, for_distance, color}`
and routes as `{name, id, entries, elevation_gain_ft, length_mi}`.

The rendering operations are `paragraph_markup`, `instruction_markup`,
`row_background`, `cue_row`, `cue_sheet` and `render_pdf` (see `NewBackend`).
`cue_sheet()` returns a dict, not text. The harness serializes it, so the
rewrite never formats a golden file. It should report exactly what it hands to
ReportLab, which makes the parity check cover the real rendering input.
`render_pdf()` renders with ReportLab and returns `sut.pdf_summary(pdf_bytes)`.

Until then `NewBackend` raises `NotImplementedError` naming the missing
operation — deliberately a failure and not a skip, so the work remaining is
always visible.

## Intentional divergences

When the rewrite should behave *differently* — and it should, in several places
— record it in [KNOWN_DIVERGENCES.md](KNOWN_DIVERGENCES.md) and mark the test
`xfail(strict=True)`. Strict means a divergence that later disappears fails the
build instead of passing quietly.

## Notes

- **Nothing in the test suite touches the network.** Fixtures are recorded
  deliberately by `oracle/record_fixtures.py`, and the container runs with
  `--network none`.
- **PDFs are compared by summary**, not bytes. See the rendering contract
  above. The cue sheet is the byte-exact contract; the legacy LaTeX is no
  longer stored, because the translator verifies its fixed template verbatim
  and nothing in it varies except what the cue sheet records.
- **The HTTP scenarios count renders** as `pdf_render_calls`. Legacy renders
  twice per regeneration, a pinned quirk.
- **The clock is frozen** during HTTP scenarios, because `/cache` renders ages
  as text.
- `corpus/approval/` fixtures have `route.track_points` stripped (93% of the
  payload, never read by the parser). The original size and SHA-256 are
  recorded in each file's `provenance` block.
