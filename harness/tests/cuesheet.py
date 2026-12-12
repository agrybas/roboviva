"""The cue sheet: the parity contract between the legacy and ReportLab renderers.

pdflatex and ReportLab cannot be compared through their sources (one emits
LaTeX, the other builds Python objects) or their PDFs (typesetting differs in
every detail that does not matter). What both MUST agree on is the content of
the sheet, so that is what the harness compares -- expressed in ReportLab's own
terms, so the rewrite can report exactly what it hands to ReportLab:

    cue_sheet(route) -> {
      "page":   {"size": [612, 792],                       # pagesizes.letter
                 "margins": {"left", "right", "top", "bottom"},   # points
                 "columns": 2},                            # frames per page
      "font":   {"name": "Helvetica", "size": 11},
      "header": {"left": markup | None, "right": markup, "size": 10},
      "footer": {"center": markup, "size": 9},     # {page}, {pages} placeholders
      "table":  {
        "align": "CENTER",                         # Table(hAlign=...)
        "columns": [{"align", "width" (points | None = auto), "wrap"}] x 4,
        "grid": {"width": 0.4, "color": "#000000"},   # ("GRID", ...) command
        "repeat_rows": 1,                          # Table(repeatRows=...)
        "head": {"background": hex, "cells": [markup] x 4},
        "rows": [ROW, ...],
      },
    }

    ROW = {"background": hex | None,    # ("BACKGROUND", ...) command
           "go":  markup,                # instruction glyph or text
           "at":  "12.3",                # distance from start, %.1f
           "on":  markup,                # description, note
           "for": "0.4" | ""}            # distance to the next cue

`markup` is ReportLab Paragraph markup restricted to this subset:

    <b>...</b>   <i>...</i>   <br/>   <font color="#RRGGBB">...</font>
    &amp;  &lt;                         (the only entities; '>' never occurs)
    <glyph name="mountain|danger|first-aid"/>

<glyph/> is the one tag ReportLab does not define: the rewrite will draw these
symbols as images or symbol-font characters, and reports them by name here.
Text is otherwise literal Unicode, whitespace-collapsed, with no empty <b></b>
or <i></i> elements.

The harness, not the rewrite, owns the text form: to_text() renders a cue
sheet as the line-oriented document stored in golden/markup/ and shown as a
unified diff when a comparison fails.
"""
import difflib
import re
import unicodedata

_MARKUP_TAG = re.compile(
    r'<(?:/?b|/?i|br/|/font|font color="#[0-9A-F]{6}"'
    r'|glyph name="(?:mountain|danger|first-aid)"/)>')


class CueSheetError(Exception):
    """A cue sheet does not have the contract's shape."""


def _check(cond, msg):
    if not cond:
        raise CueSheetError(msg)


def check_markup(value, where):
    _check(isinstance(value, str), "%s: expected markup string, got %r"
           % (where, value))
    rest = _MARKUP_TAG.sub("", value)
    rest = rest.replace("&amp;", "").replace("&lt;", "")
    _check("<" not in rest and ">" not in rest and "&" not in rest,
           "%s: markup outside the contract subset: %r" % (where, value))


def check_row(row, where="row"):
    _check(isinstance(row, dict) and set(row) ==
           {"background", "go", "at", "on", "for"},
           "%s: expected keys background/go/at/on/for, got %r" % (where, row))
    _check(row["background"] is None or
           re.fullmatch(r"#[0-9A-F]{6}", str(row["background"])),
           "%s: background must be '#RRGGBB' or None" % where)
    check_markup(row["go"], where + ".go")
    check_markup(row["on"], where + ".on")
    # Strings, not floats: the contract is what is printed ("%.1f"), and a
    # float would hide rounding and the 0.0-renders-empty rule.
    _check(isinstance(row["at"], str) and
           re.fullmatch(r"-?\d+\.\d", row["at"]),
           "%s.at: expected a %%.1f string, got %r" % (where, row["at"]))
    _check(isinstance(row["for"], str) and
           (row["for"] == "" or re.fullmatch(r"-?\d+\.\d", row["for"])),
           "%s.for: expected '' or a %%.1f string, got %r"
           % (where, row["for"]))


def check(sheet):
    """Validate a cue sheet's shape, so a rewrite gets a precise error."""
    _check(isinstance(sheet, dict) and set(sheet) ==
           {"page", "font", "header", "footer", "table"},
           "cue sheet: expected keys page/font/header/footer/table")
    t = sheet["table"]
    _check(set(t) == {"align", "columns", "grid", "repeat_rows", "head",
                      "rows"}, "table: unexpected keys %r" % sorted(t))
    if sheet["header"]["left"] is not None:
        check_markup(sheet["header"]["left"], "header.left")
    check_markup(sheet["header"]["right"], "header.right")
    check_markup(sheet["footer"]["center"], "footer.center")
    for i, cell in enumerate(t["head"]["cells"]):
        check_markup(cell, "table.head.cells[%d]" % i)
    for i, row in enumerate(t["rows"]):
        check_row(row, "table.rows[%d]" % i)


# ---------------------------------------------------------------------------
# Text form
# ---------------------------------------------------------------------------
def _num(x):
    return "auto" if x is None else ("%g" % x)


def show(value):
    """Make a value unambiguous on one line.

    Backslash is doubled; anything invisible or line-breaking (U+200B,
    U+00A0, tabs, newlines) is written as \\u{XXXX}. Plain spaces stay.
    """
    if value is None:
        return "(none)"
    out = []
    for ch in str(value):
        if ch == "\\":
            out.append("\\\\")
        elif ch != " " and unicodedata.category(ch) in (
                "Cc", "Cf", "Zs", "Zl", "Zp"):
            out.append("\\u{%04X}" % ord(ch))
        else:
            out.append(ch)
    return "".join(out)


def _row_lines(label, row):
    lines = ["%s  background %s" % (label, show(row["background"]))]
    for key in ("go", "at", "on", "for"):
        lines.append(("  %-4s %s" % (key, show(row[key]))).rstrip())
    return lines


def to_text(sheet):
    """Render a cue sheet as the canonical text document."""
    check(sheet)
    p, f, h, ft, t = (sheet["page"], sheet["font"], sheet["header"],
                      sheet["footer"], sheet["table"])
    m = p["margins"]
    lines = [
        "# Roboviva cue sheet -- parity harness canonical form (cuesheet.py)",
        "page.size          %s x %s" % (_num(p["size"][0]), _num(p["size"][1])),
        "page.margins       left %s  right %s  top %s  bottom %s"
        % (_num(m["left"]), _num(m["right"]), _num(m["top"]),
           _num(m["bottom"])),
        "page.columns       %s" % p["columns"],
        "font               %s %s" % (f["name"], _num(f["size"])),
        "header.left        size %s  %s" % (_num(h["size"]), show(h["left"])),
        "header.right       size %s  %s" % (_num(h["size"]), show(h["right"])),
        "footer.center      size %s  %s" % (_num(ft["size"]),
                                            show(ft["center"])),
        "table.align        %s" % t["align"],
    ]
    for i, col in enumerate(t["columns"], 1):
        lines.append("table.column %d     %s  width %s%s"
                     % (i, col["align"], _num(col["width"]),
                        "  wrap" if col["wrap"] else ""))
    lines += [
        "table.grid         %s %s" % (_num(t["grid"]["width"]),
                                      t["grid"]["color"]),
        "table.repeat_rows  %s" % t["repeat_rows"],
        "",
    ]
    head = dict(zip(("go", "at", "on", "for"), t["head"]["cells"]),
                background=t["head"]["background"])
    lines += _row_lines("table.head", head)
    for i, row in enumerate(t["rows"], 1):
        lines.append("")
        lines += _row_lines("row %d" % i, row)
    return "\n".join(lines) + "\n"


def diff(expected, actual, expected_name="golden", actual_name="sut"):
    """Unified diff of two text cue sheets, for assertion messages."""
    return "".join(difflib.unified_diff(
        expected.splitlines(True), actual.splitlines(True),
        expected_name, actual_name))


# ---------------------------------------------------------------------------
# Visible text, for checking a PDF against the cue sheet it was rendered from
# ---------------------------------------------------------------------------
def visible_words(markup):
    """The words a reader sees in a markup string, normalized for matching.

    Tags and glyphs are dropped, entities decoded, accents and ligatures folded
    (NFKD), and only word characters kept -- PDF text extraction splits kerned
    words ("Y ellow") and reorders punctuation, but never loses a letter.
    """
    text = re.sub(r"<[^>]*>", " ", markup or "")
    text = text.replace("&lt;", "<").replace("&amp;", "&")
    return [_fold(w) for w in re.findall(r"\w+", text) if _fold(w)]


def _fold(text):
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if c.isalnum()).casefold()


def words_in_order(words, page_text):
    """Return the first word not found, in order, in the PDF text (or None)."""
    haystack = _fold(page_text)
    pos = 0
    for w in words:
        hit = haystack.find(w, pos)
        if hit < 0:
            return w
        pos = hit + len(w)
    return None
