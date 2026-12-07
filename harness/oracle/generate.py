# -*- coding: utf-8 -*-
"""Run the corpus through the legacy code and write harness/golden/.

Covers everything except rendering: strings, the cue model, the RideWithGPS
layer, HTTP and the CLI. Rendering goldens -- cue sheets in ReportLab terms and
PDF summaries -- come from generate_markup.py, which runs right after this.

Runs INSIDE the oracle container, under python2, importing bridge.py so the
operations are literally the same ones `pytest --sut=legacy` exercises. There
is no second implementation to drift.

    harness/oracle/run.sh generate    # write goldens
    harness/oracle/run.sh verify      # regenerate to a temp dir and diff

Golden files are JSON with sorted keys and a trailing newline so that `git
diff` on a regenerated set is meaningful in review.
"""
import json
import os
import sys

import bridge  # noqa: E402  (adds the legacy package to sys.path on import)

HERE = os.path.dirname(os.path.abspath(__file__))
HARNESS = os.path.normpath(os.path.join(HERE, ".."))
CORPUS = os.path.join(HARNESS, "corpus")

def _http_args(c):
    args = {"steps": c["steps"], "script": c["script"]}
    for opt in ("pdf_fails", "no_cache_dir", "real_pdf", "start_time"):
        if opt in c:
            args[opt] = c[opt]
    return args


def _fetch_args(c):
    """Fetch cases carry an optional api_key; everything else is uniform."""
    args = {"route_id": c["route_id"], "etag": c.get("etag"),
            "script": c["script"]}
    if "api_key" in c:
        args["api_key"] = c["api_key"]
    return args


# corpus file -> (bridge op, kwargs builder from the case dict)
STRING_SUITES = [
    ("strings/clean_description.json", "clean_description",
     lambda c: {"description": c["description"]}),
    ("strings/parse_custom_instruction.json", "parse_custom_instruction",
     lambda c: {"description": c["description"]}),
    ("strings/instruction_str_to_cue.json", "instruction_str_to_cue",
     lambda c: {"instruction_str": c["instruction_str"]}),
    ("strings/color_from_instruction.json", "color_from_instruction",
     lambda c: {"instruction": c["instruction"]}),
    ("model/entry_repr.json", "entry_repr",
     lambda c: {"entry": c["entry"]}),
    ("model/route_repr.json", "route_repr",
     lambda c: {"route": c["route"]}),
    ("model/adjust_start_end.json", "adjust_start_and_end",
     lambda c: {"route": c["route"]}),
    ("rwgps/fetch_json.json", "fetch_json", _fetch_args),
    ("rwgps/parse_json.json", "fetch_json", _fetch_args),
    ("rwgps/approval.json", "fetch_json", _fetch_args),
    ("rwgps/fetch_csv.json", "fetch_csv", _fetch_args),
    ("http/endpoints.json", "http", _http_args),
    ("cli/scripts.json", "cli",
     lambda c: {"script_name": c["script_name"], "argv": c["argv"],
                "script": c["script"]}),
]


def load(relpath):
    with open(os.path.join(CORPUS, relpath), "rb") as fh:
        return json.loads(fh.read().decode("utf-8"))


def dump(out_root, relpath, obj):
    path = os.path.join(out_root, relpath)
    d = os.path.dirname(path)
    if not os.path.isdir(d):
        os.makedirs(d)
    text = json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False)
    with open(path, "wb") as fh:
        fh.write(text.encode("utf-8"))
        fh.write(b"\n")
    return path


def run_case(op, kwargs):
    """Invoke a bridge op, recording either its value or its exception.

    An exception is a legitimate golden: several legacy paths raise, and the
    rewrite has to raise the same way.
    """
    try:
        return {"ok": True, "result": bridge.OPS[op](kwargs)}
    except Exception as exc:
        return {"ok": False, "error": {
            "type": type(exc).__name__,
            "message": bridge._safe_str(exc),
        }}


def generate_strings(out_root):
    written = []
    for relpath, op, build_args in STRING_SUITES:
        cases = load(relpath)
        results = []
        for c in cases:
            r = run_case(op, build_args(c))
            r["name"] = c["name"]
            results.append(r)
        written.append(dump(out_root, relpath, results))
        n_err = len([r for r in results if not r["ok"]])
        print("  %-46s %3d cases%s" % (
            relpath, len(results),
            (" (%d raise)" % n_err) if n_err else ""))
    return written


def generate_env(out_root):
    """Record the environment the goldens were produced in.

    If a golden ever changes, the first question is whether the code changed or
    the toolchain did. This answers it.
    """
    import subprocess
    try:
        pdftex = subprocess.check_output(
            ["pdflatex", "--version"]).decode("utf-8").splitlines()[0]
    except Exception as exc:
        pdftex = "unavailable: %s" % exc
    env = {
        "python": sys.version.replace("\n", " "),
        "default_encoding": sys.getdefaultencoding(),
        "pdflatex": pdftex,
        "enums": bridge.OPS["enums"]({}),
    }
    dump(out_root, "environment.json", env)
    print("  %-46s" % "environment.json")


def main(argv):
    out_root = argv[1] if len(argv) > 1 else os.path.join(HARNESS, "golden")
    print("writing goldens to %s" % out_root)
    generate_env(out_root)
    generate_strings(out_root)
    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
