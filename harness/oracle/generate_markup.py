#!/usr/bin/env python3
"""Write the rendering goldens: cue sheets in ReportLab terms, and PDF summaries.

The legacy renderer emits LaTeX; the rewrite uses ReportLab. The contract
between them is the cue sheet (tests/cuesheet.py), so these goldens are
produced the way `pytest --sut=legacy` produces its values: the legacy LaTeX
operations, through the bridge, translated by tests/tex2markup.py. There is no
second implementation to drift.

Runs INSIDE the oracle container under python3, right after generate.py, with
ROBOVIVA_ORACLE_LOCAL=1 so the bridge runs as a direct python2 subprocess:

    harness/oracle/run.sh generate    # both generators
    harness/oracle/run.sh verify      # regenerate to a temp dir and diff

Writes:
    markup/{escape,emphasis,instruction,row_background,rows}.json
    markup/documents.json + markup/documents/<case>.txt
    pdf/documents.json
    approval/index.json + approval/<route>.txt
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
HARNESS = os.path.normpath(os.path.join(HERE, ".."))
CORPUS = os.path.join(HARNESS, "corpus")
sys.path.insert(0, os.path.join(HARNESS, "tests"))

from cuesheet import to_text                     # noqa: E402
from sut import LegacyBackend, Sut, SutError     # noqa: E402


def load(relpath):
    with open(os.path.join(CORPUS, relpath), encoding="utf-8") as fh:
        return json.load(fh)


def write(out_root, relpath, text):
    path = os.path.join(out_root, relpath)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def dump(out_root, relpath, obj):
    write(out_root, relpath,
          json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n")


def outcome(fn):
    """A legacy failure is a legitimate golden; a harness failure is not.

    Only SutError -- an exception raised by the legacy code -- is recorded.
    Anything else (a TexParseError from the translator, a dead bridge) stops
    generation, so a harness bug can never be committed as expected behaviour.
    """
    try:
        return {"ok": True, "result": fn()}
    except SutError as exc:
        return {"ok": False,
                "error": {"type": exc.type_name, "message": exc.message}}


def report(relpath, results):
    n_err = len([r for r in results if not r["ok"]])
    print("  %-46s %3d cases%s" % (relpath, len(results),
                                   (" (%d raise)" % n_err) if n_err else ""))


# corpus file -> how to run one case through the contract
SUITES = [
    ("markup/escape.json", lambda s, c: s.paragraph_markup(c["text"])),
    ("markup/emphasis.json", lambda s, c: s.paragraph_markup(c["text"])),
    ("markup/instruction.json",
     lambda s, c: s.instruction_markup(c["instruction"], c["modifier"])),
    ("markup/row_background.json", lambda s, c: s.row_background(c["color"])),
    ("markup/rows.json", lambda s, c: s.cue_row(c["entry"])),
]


def generate_suites(sut, out_root):
    for relpath, call in SUITES:
        results = []
        for c in load(relpath):
            r = outcome(lambda: call(sut, c))
            r["name"] = c["name"]
            results.append(r)
        dump(out_root, relpath, results)
        report(relpath, results)


def generate_documents(sut, out_root):
    """Whole cue sheets as text files, plus a PDF summary of each.

    The .txt is the byte-exact contract and is meant to be read in review.
    """
    index, pdfs = [], []
    for c in load("markup/documents.json"):
        sheet = outcome(lambda: sut.cue_sheet(c["route"]))
        if sheet["ok"]:
            rel = "markup/documents/%s.txt" % c["name"]
            write(out_root, rel, to_text(sheet["result"]))
            index.append({"name": c["name"], "ok": True, "file": rel})
        else:
            index.append({"name": c["name"], "ok": False,
                          "error": sheet["error"]})
        pdf = outcome(lambda: sut.render_pdf(c["route"]))
        pdf["name"] = c["name"]
        pdfs.append(pdf)
    dump(out_root, "markup/documents.json", index)
    report("markup/documents.json", index)
    dump(out_root, "pdf/documents.json", pdfs)
    unrendered = [p for p in pdfs if p["ok"] and not p["result"]["rendered"]]
    print("  %-46s %3d cases (%d did not render)"
          % ("pdf/documents.json", len(pdfs), len(unrendered)))


def generate_approval(sut, out_root):
    """The end-to-end tier: recorded fixture -> Route -> cue sheet -> PDF.

    The "does a real cue sheet still come out identical" check, and the one to
    watch during the rewrite.
    """
    index = []
    for c in load("rwgps/approval.json"):
        args = {k: c[k] for k in ("route_id", "etag", "script") if k in c}
        if "api_key" in c:
            args["api_key"] = c["api_key"]
        fetched = outcome(lambda: sut.fetch_json(**args))
        if not fetched["ok"] or not fetched["result"]["ok"]:
            index.append({"name": c["name"], "ok": False, "stage": "fetch",
                          "error": fetched.get("error")
                          or fetched["result"]["error"]})
            continue
        route = fetched["result"]["route"]
        sheet = outcome(lambda: sut.cue_sheet(route))
        if not sheet["ok"]:
            index.append({"name": c["name"], "ok": False,
                          "stage": "cue_sheet", "error": sheet["error"]})
            continue
        rel = "approval/%s.txt" % c["name"]
        write(out_root, rel, to_text(sheet["result"]))
        pdf = outcome(lambda: sut.render_pdf(route))
        index.append({
            "name": c["name"], "ok": True, "cue_sheet": rel,
            "route_id": c["route_id"],
            "entry_count": len(route["entries"]),
            "route_name": route["name"],
            "length_mi": route["length_mi"],
            "elevation_gain_ft": route["elevation_gain_ft"],
            "pdf": pdf["result"] if pdf["ok"] else {"error": pdf["error"]},
        })
    dump(out_root, "approval/index.json", index)
    n_fail = len([i for i in index if not i["ok"]])
    print("  %-46s %3d routes%s" % ("approval/index.json", len(index),
                                    (" (%d failed)" % n_fail) if n_fail else ""))


def main(argv):
    out_root = argv[1] if len(argv) > 1 else os.path.join(HARNESS, "golden")
    print("writing rendering goldens to %s" % out_root)
    sut = Sut(LegacyBackend())
    try:
        generate_suites(sut, out_root)
        generate_documents(sut, out_root)
        generate_approval(sut, out_root)
    finally:
        sut.close()
    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
