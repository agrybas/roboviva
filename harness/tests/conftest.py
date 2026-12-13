"""Pytest wiring for the parity harness.

    pytest harness/tests --sut=legacy   # against the Python 2 original
    pytest harness/tests                # against the rewrite (default)
    pytest harness/tests -m live        # opt-in RideWithGPS shape canary

Tests compare the SUT against committed goldens produced by
harness/oracle/generate.py. They never recompute an expected value in Python --
if a golden is missing the test fails rather than inventing one, because a
harness that can silently manufacture its own expectations proves nothing.
"""
import copy
import json
import os

import pytest

import cuesheet
from divergences import DIVERGENCES
from sut import Sut, make_backend
from tex2markup import TexParseError

HARNESS = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                        ".."))
CORPUS = os.path.join(HARNESS, "corpus")
GOLDEN = os.path.join(HARNESS, "golden")


def pytest_addoption(parser):
    parser.addoption(
        "--sut", action="store", default=os.environ.get("ROBOVIVA_SUT", "new"),
        choices=["new", "legacy"],
        help="which implementation to test: 'new' (the rewrite, default) or "
             "'legacy' (the Python 2 original, via the oracle container)")


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "live: hits ridewithgps.com; excluded unless -m live")


def _apply_divergences(config, items):
    """Mark accepted divergences as strict xfails -- under --sut=new only.

    An unconditional xfail(strict=True) would XPASS, and so fail, against the legacy
    oracle, which must stay green; hence one data file and this hook.
    """
    if config.getoption("--sut") != "new":
        return
    # Keys may carry a directory prefix ("tests/test_x.py::..."); only the file name counts.
    divergences = {k.rsplit("/", 1)[-1]: v for k, v in DIVERGENCES.items()}
    keys = set()
    for item in items:
        key = "%s::%s" % (item.path.name, item.name)  # item.name includes [param id]
        keys.add(key)
        anchor = divergences.get(key)
        if anchor:
            item.add_marker(pytest.mark.xfail(strict=True, reason="see %s" % anchor))
    # A stale entry must not linger. A run narrowed by -k, -m or explicit paths legitimately
    # collects less, so those only check entries for the files they did collect. A plain run
    # (testpaths from pytest.ini) is a full run.
    unknown = set(divergences) - keys
    if config.getoption("-k") or config.getoption("-m"):
        return
    if config.args_source is pytest.Config.ArgsSource.ARGS:
        files = {item.path.name for item in items}
        unknown = {k for k in unknown if k.split("::")[0] in files}
    if unknown:
        raise pytest.UsageError(
            "divergences.py lists unknown tests: %s" % sorted(unknown))


def pytest_collection_modifyitems(config, items):
    _apply_divergences(config, items)
    if config.getoption("-m") == "live":
        return
    skip_live = pytest.mark.skip(reason="needs network; run with -m live")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip_live)


@pytest.fixture(scope="session")
def sut(request):
    backend = make_backend(request.config.getoption("--sut"))
    s = Sut(backend)
    yield s
    s.close()


def _fetch_json(sut, c):
    return sut.fetch_json(c["route_id"], c.get("etag"), c["script"],
                          c.get("api_key", "__unset__"))


def _http(sut, c):
    return sut.http(c["steps"], c["script"],
                    pdf_fails=c.get("pdf_fails", False),
                    no_cache_dir=c.get("no_cache_dir", False),
                    real_pdf=c.get("real_pdf", False),
                    start_time=c.get("start_time"))


def _approval(sut, c):
    """Recorded payload -> Route -> cue sheet -> PDF, as generate_approval."""
    fetched = _fetch_json(sut, c)
    if not fetched["ok"]:
        raise AssertionError("fetch failed: %s" % fetched.get("error"))
    route = fetched["route"]
    return {"route": route, "sheet": sut.cue_sheet(route),
            "pdf": sut.render_pdf(route)}


# Keyed by the GOLDEN file a named test used to read. Each entry says which
# corpus file holds the inputs and how to run one case through the SUT, so
# run(golden_rel, name) yields the outcome the golden recorded for that case --
# but produced by the implementation under test. Mirrors oracle/generate.py
# and oracle/generate_markup.py; keep them in step.
RUNNERS = {
    "http/endpoints.json": ("http/endpoints.json", _http),
    "cli/scripts.json": ("cli/scripts.json",
                         lambda s, c: s.cli(c["script_name"], c["argv"],
                                            c["script"])),
    "rwgps/fetch_json.json": ("rwgps/fetch_json.json", _fetch_json),
    "rwgps/parse_json.json": ("rwgps/parse_json.json", _fetch_json),
    "rwgps/fetch_csv.json": ("rwgps/fetch_csv.json",
                             lambda s, c: s.fetch_csv(c["route_id"],
                                                      c.get("etag"),
                                                      c["script"])),
    "model/adjust_start_end.json": ("model/adjust_start_end.json",
                                    lambda s, c: s.adjust_start_and_end(
                                        c["route"])),
    "markup/rows.json": ("markup/rows.json",
                         lambda s, c: s.cue_row(c["entry"])),
    "markup/documents.json": ("markup/documents.json",
                              lambda s, c: s.cue_sheet(c["route"])),
    "pdf/documents.json": ("markup/documents.json",
                           lambda s, c: s.render_pdf(c["route"])),
    "approval/index.json": ("rwgps/approval.json", _approval),
}


def corpus_names(golden_rel):
    """Names of every case behind a RUNNERS key, in corpus order."""
    return [c["name"] for c in load_corpus(RUNNERS[golden_rel][0])]


@pytest.fixture(scope="session")
def run(sut):
    """Run one corpus case through the SUT and return its outcome.

        run("http/endpoints.json", "cache_empty")
          -> {"ok": True, "result": ...}  or  {"ok": False, "error": {type, message}}

    The same shape as a golden record, so a named test asserts on what the
    implementation actually did rather than on the committed file. Every
    operation is deterministic (frozen clock, scripted network), so outcomes
    are memoized for the session; callers get a deep copy.

    NotImplementedError is never recorded as an outcome. It propagates, so an
    unimplemented operation fails the test rather than satisfying one that
    expects an error.
    """
    cache = {}
    cases = {}

    def _run(golden_rel, name):
        key = (golden_rel, name)
        if key not in cache:
            corpus_rel, call = RUNNERS[golden_rel]
            if corpus_rel not in cases:
                cases[corpus_rel] = {c["name"]: c
                                     for c in load_corpus(corpus_rel)}
            if name not in cases[corpus_rel]:
                raise AssertionError("no corpus case %r in %s"
                                     % (name, corpus_rel))
            try:
                cache[key] = {"ok": True,
                              "result": call(sut, cases[corpus_rel][name])}
            except (NotImplementedError, TexParseError):
                # Not behaviours of the SUT: a missing operation, or LaTeX
                # the translator cannot read (a harness bug).
                raise
            except Exception as exc:
                cache[key] = {"ok": False, "error": {
                    "type": getattr(exc, "type_name", type(exc).__name__),
                    "message": getattr(exc, "message", str(exc))}}
        return copy.deepcopy(cache[key])

    return _run


def run_ok(run, golden_rel, name):
    """run() a case that must succeed, and return its result."""
    outcome = run(golden_rel, name)
    assert outcome["ok"], "%s %s failed: %s" % (golden_rel, name,
                                                outcome.get("error"))
    return outcome["result"]


def assert_sheet_matches(sheet, golden_rel, why=""):
    """Compare a cue sheet with its text golden, failing with a unified diff."""
    actual = cuesheet.to_text(sheet)
    expected = load_golden_text(golden_rel)
    if actual != expected:
        pytest.fail("cue sheet differs from harness/golden/%s\n  why: %s\n\n%s"
                    % (golden_rel, why,
                       cuesheet.diff(expected, actual, golden_rel, "sut")),
                    pytrace=False)


def assert_pdf_matches(summary, expected, sheet, label):
    """Check a rendered PDF against the legacy record and its own cue sheet.

    Across implementations only what does not depend on typesetting is
    compared: whether a PDF was produced at all, and the page size. Within an
    implementation, every row's visible words (At, On, For) must appear in the
    PDF's text layer in order, along with the header's -- so a renderer cannot
    drop or reorder what its own cue sheet says.
    """
    assert summary["rendered"] == expected["rendered"], (
        "%s: rendered=%r, legacy rendered=%r (%s)"
        % (label, summary["rendered"], expected["rendered"],
           summary.get("error_excerpt") or expected.get("error_excerpt")))
    if not summary["rendered"]:
        return
    sizes = {(p["width_pt"], p["height_pt"]) for p in summary["pages"]}
    legacy = {(p["width_pt"], p["height_pt"]) for p in expected["pages"]}
    assert sizes == legacy, "%s: page sizes %r, legacy %r" % (label, sizes,
                                                              legacy)
    text = " ".join(p["text"] for p in summary["pages"])
    words = []
    for row in sheet["table"]["rows"]:
        for cell in ("at", "on", "for"):
            words += cuesheet.visible_words(row[cell])
    missing = cuesheet.words_in_order(words, text)
    assert missing is None, (
        "%s: row text %r not found (in order) in the PDF text layer"
        % (label, missing))
    for side in ("left", "right"):
        for w in cuesheet.visible_words(sheet["header"][side]):
            assert cuesheet.words_in_order([w], text) is None, (
                "%s: header word %r missing from the PDF" % (label, w))


def load_corpus(relpath):
    """Load a corpus file, or fail the collection with a useful message."""
    path = os.path.join(CORPUS, relpath)
    if not os.path.exists(path):
        raise RuntimeError(
            "missing corpus %s -- run: python3 harness/corpus/build_corpus.py"
            % relpath)
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def load_golden(relpath):
    path = os.path.join(GOLDEN, relpath)
    if not os.path.exists(path):
        raise RuntimeError(
            "missing golden %s -- run: harness/oracle/run.sh generate"
            % relpath)
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def load_golden_text(relpath):
    """Load a golden that is a real file (a .txt cue sheet) rather than JSON."""
    path = os.path.join(GOLDEN, relpath)
    if not os.path.exists(path):
        raise RuntimeError(
            "missing golden %s -- run: harness/oracle/run.sh generate" % relpath)
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def paired(corpus_rel, golden_rel=None):
    """Zip a corpus file with its golden into pytest.param() triples.

    Returns (id, case, expected) tuples. A case with no golden is an error, not
    a skip: it means the goldens are stale.
    """
    golden_rel = golden_rel or corpus_rel
    cases = load_corpus(corpus_rel)
    golden = {g["name"]: g for g in load_golden(golden_rel)}
    out = []
    for c in cases:
        if c["name"] not in golden:
            raise RuntimeError(
                "corpus case %r in %s has no golden in %s -- regenerate with "
                "harness/oracle/run.sh generate" % (c["name"], corpus_rel, golden_rel))
        out.append(pytest.param(c, golden[c["name"]], id=c["name"]))
    return out


def assert_matches(sut_call, expected, case):
    """Compare a SUT invocation against a golden that may be a value or a raise.

    `case['why']` is surfaced in the failure message so a red test explains what
    behavior just changed instead of only showing two strings.
    """
    why = case.get("why", "")
    if expected["ok"]:
        try:
            got = sut_call()
        except Exception as exc:
            pytest.fail(
                "expected %r but the SUT raised %s: %s\n  case: %s\n  why: %s"
                % (expected["result"], type(exc).__name__, exc,
                   case["name"], why))
        assert got == expected["result"], (
            "\n  case: %s\n  why:  %s\n  expected: %r\n  actual:   %r"
            % (case["name"], why, expected["result"], got))
    else:
        with pytest.raises(Exception) as ei:
            sut_call()
        got_type = getattr(ei.value, "type_name", type(ei.value).__name__)
        assert got_type == expected["error"]["type"], (
            "\n  case: %s\n  why:  %s\n  expected %s, got %s: %s"
            % (case["name"], why, expected["error"]["type"], got_type, ei.value))
