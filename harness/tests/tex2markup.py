"""Translate the legacy renderer's LaTeX into ReportLab terms.

The legacy service renders through pdflatex; the rewrite renders through
ReportLab. Neither can produce the other's source, so the parity contract is
the content both describe: a cue sheet expressed the way ReportLab expresses
it -- Paragraph markup for text, TableStyle-style hex colours for row
backgrounds, and page/table geometry in points. See cuesheet.py for the shape.

This module is the legacy half of that translation. It is a recognizer for a
CLOSED set of constructs -- the ones roboviva/latex.py emits -- not a general
LaTeX parser. Anything outside that set raises TexParseError rather than being
dropped or guessed at, so a construct the legacy code starts emitting can never
slip through the parity check unnoticed.

Translation principle: roboviva's OWN constructs are translated to what they
mean (`\\&` -> `&amp;`, `\\textbf{x}` -> `<b>x</b>`, `$\\Rightarrow$` -> `⇒`).
Characters that reached LaTeX unescaped from user text (`~`, `^`, quotes,
`--`) are passed through LITERALLY: the cue sheet records what roboviva meant
to print. What pdflatex then did to them -- `~` became a non-breaking space,
`^` aborted the render -- is LaTeX behaviour, pinned separately by the PDF
tier and listed in KNOWN_DIVERGENCES.md.

Whitespace is collapsed (runs of ASCII whitespace -> one space, none around
<br/>, none at either end), because both TeX and ReportLab's Paragraph
collapse it; the difference is never visible.
"""
import re

__all__ = ["TexParseError", "inline", "background", "row", "document",
           "TABLE_HEAD", "LAYOUT"]


class TexParseError(Exception):
    """The legacy code emitted LaTeX this translator does not recognize.

    A harness bug, never a legacy behaviour: generation and tests let it
    propagate instead of recording it as an outcome.
    """


# ---------------------------------------------------------------------------
# Colours. \rowcolor arguments from latex.py:99-101, and the table head's
# \rowcolor[gray]{0} / \textcolor{white} from latex.py:221-225. Hex, as
# reportlab.lib.colors.HexColor takes them.
# ---------------------------------------------------------------------------
_ROW_COLOURS = {
    "{yellow}": "#FFFF00",       # xcolor yellow = rgb(1, 1, 0)
    "[gray]{0.8}": "#CCCCCC",    # gray 0.8 = rgb(0.8, 0.8, 0.8)
}
_TEXT_COLOURS = {"white": "#FFFFFF"}

# ---------------------------------------------------------------------------
# Glyphs. ReportLab has no equivalent of these font macros; the rewrite will
# draw them as images or symbol-font characters. The cue sheet names them with
# the one tag the harness defines itself: <glyph name="..."/>.
# ---------------------------------------------------------------------------
_CLIMB = re.compile(  # latex.py:22 -- mountain with the category label beneath
    r"\$\\underset\{\\textbf\{([^{}\\]*)\}\}\{\\text\{\\large \\Mountain\}\}\$")
_DANGER = "\\Large \\danger "                 # latex.py:41
_FIRST_AID = "\\raisebox{-0.15em}{\\Plus} "   # latex.py:43

# Math-mode escapes from _escape (latex.py:56-58).
_MATH = {
    "$|$": "|",
    "$<$": "&lt;",
    "$\\Rightarrow$": "\u21d2",   # '>' is deliberately drawn as an arrow
}
# Control symbols from _escape (latex.py:53-55, 59-61).
_SYMBOLS = {"$": "$", "#": "#", "&": "&amp;", "%": "%", "{": "{", "}": "}"}

_WORD = re.compile(r"\\([A-Za-z]+)")


def _group(src, i):
    """Return (body, end) for the {...} group that opens at src[i]."""
    if i >= len(src) or src[i] != "{":
        raise TexParseError("expected '{' at %d in %r" % (i, src))
    depth = 0
    j = i
    while j < len(src):
        c = src[j]
        if c == "\\":
            j += 2          # an escaped character never opens or closes
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return src[i + 1:j], j + 1
        j += 1
    raise TexParseError("unbalanced braces in %r" % src)


def _tokens(src):
    """Translate inline LaTeX into a list of markup fragments."""
    out = []
    i = 0
    n = len(src)
    while i < n:
        c = src[i]

        m = _CLIMB.match(src, i)
        if m:
            out += ['<glyph name="mountain"/>', "<br/>", "<b>"]
            out += _tokens(m.group(1)) + ["</b>"]
            i = m.end()
            continue
        if src.startswith(_DANGER, i):
            out.append('<glyph name="danger"/>')
            i += len(_DANGER)
            continue
        if src.startswith(_FIRST_AID, i):
            out.append('<glyph name="first-aid"/>')
            i += len(_FIRST_AID)
            continue

        if c == "$":
            for tex, markup in _MATH.items():
                if src.startswith(tex, i):
                    out.append(markup)
                    i += len(tex)
                    break
            else:
                raise TexParseError("unrecognized math at %d in %r" % (i, src))
            continue

        if c == "\\":
            m = _WORD.match(src, i)
            if not m:
                sym = src[i + 1:i + 2]
                if sym not in _SYMBOLS:
                    raise TexParseError("unknown control symbol \\%s in %r"
                                        % (sym, src))
                out.append(_SYMBOLS[sym])
                i += 2
                continue
            name, j = m.group(1), m.end()
            if name in ("textbf", "emph", "textit"):
                body, j = _group(src, j)
                tag = "b" if name == "textbf" else "i"
                out += ["<%s>" % tag] + _tokens(body) + ["</%s>" % tag]
            elif name == "textcolor":
                colour, j = _group(src, j)
                body, j = _group(src, j)
                if colour not in _TEXT_COLOURS:
                    raise TexParseError("unknown colour %r" % colour)
                out += ['<font color="%s">' % _TEXT_COLOURS[colour]]
                out += _tokens(body) + ["</font>"]
            elif name == "newline":
                out.append("<br/>")
            elif name in ("textbackslash", "textunderscore"):
                # _escape writes these with ONE trailing space as the word
                # terminator (latex.py:51-52). That space is part of the
                # construct; anything after it is the user's.
                out.append("\\" if name == "textbackslash" else "_")
                if src.startswith(" ", j):
                    j += 1
            elif name == "hspace":
                arg, j = _group(src, j)
                if arg != "0pt":
                    raise TexParseError("unexpected \\hspace{%s}" % arg)
                out.append("\u200b")     # latex.py:62 -- a zero-width space
            else:
                raise TexParseError("unknown command \\%s in %r" % (name, src))
            i = j
            continue

        if c in "{}&<>":
            # Never emitted bare: braces are escaped, & is the column
            # separator, < and > are rewritten into math.
            raise TexParseError("bare %r at %d in %r" % (c, i, src))

        out.append(c)
        i += 1
    return out


def inline(src):
    """Translate one piece of inline LaTeX (a cell, a header) to markup."""
    text = "".join(_tokens(src))
    text = re.sub(r"[ \t\r\n]+", " ", text)
    text = re.sub(r" ?<br/> ?", "<br/>", text)
    # \textbf{} (an instruction-less row, latex.py:46) draws nothing; an empty
    # element is not part of the contract.
    while True:
        stripped = re.sub(r"<(b|i)></\1>", "", text)
        if stripped == text:
            break
        text = stripped
    return text.strip(" ")


def background(arg):
    """A _entryColor result (latex.py:92-102) -> hex colour or None."""
    if arg is None:
        return None
    if arg not in _ROW_COLOURS:
        raise TexParseError("unknown \\rowcolor argument %r" % arg)
    return _ROW_COLOURS[arg]


# ---------------------------------------------------------------------------
# Rows: "%s %s & %5.1f & %s%s & %s \\ \hline"  (latex.py:132-137)
# ---------------------------------------------------------------------------
_ROW_END = " \\\\ \\hline"
_ROWCOLOR = re.compile(r"\\rowcolor(\[gray\]\{0\.8\}|\{yellow\})")
_NUMBER = re.compile(r"-?\d+\.\d")


def _split_cells(body):
    cells, depth, start, i = [], 0, 0, 0
    while i < len(body):
        c = body[i]
        if c == "\\":
            i += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        elif c == "&" and depth == 0:
            cells.append(body[start:i])
            start = i + 1
        i += 1
    cells.append(body[start:])
    return cells


def _number(cell, allow_empty):
    s = cell.strip()
    if s == "" and allow_empty:
        return ""
    if not _NUMBER.fullmatch(s):
        raise TexParseError("expected a %%5.1f number, got %r" % cell)
    return s


def row(line):
    """One supertabular row -> {background, go, at, on, for}."""
    if not line.endswith(_ROW_END):
        raise TexParseError("row does not end with \\\\ \\hline: %r" % line)
    body = line[:-len(_ROW_END)]
    colour = None
    m = _ROWCOLOR.match(body)
    if m:
        colour = background(m.group(1))
        body = body[m.end():]
    if not body.startswith(" "):
        raise TexParseError("malformed row start: %r" % line)
    cells = _split_cells(body[1:])
    if len(cells) != 4:
        raise TexParseError("expected 4 cells, got %d: %r" % (len(cells), line))
    go, at, on, for_ = cells
    return {"background": colour, "go": inline(go),
            "at": _number(at, allow_empty=False), "on": inline(on),
            "for": _number(for_, allow_empty=True)}


# ---------------------------------------------------------------------------
# Whole documents (latex.py:139-241). Everything outside \lhead, \rhead and
# the rows is a fixed template; it is compared verbatim, so any change to it
# raises instead of being silently absorbed into the constants below.
# ---------------------------------------------------------------------------
_PREAMBLE = r'''
\documentclass[11pt]{article}
\usepackage[left=0.20in,right=0.20in,top=0.7in,bottom=0.25in]{geometry}
\geometry{letterpaper}
\usepackage{colortbl}
\usepackage{supertabular}
\usepackage{amsmath}
\usepackage{helvet}
\usepackage{fourier}
\usepackage{bbding}
\usepackage[alpine]{ifsym}
\usepackage{fancyhdr}
\usepackage{lastpage}

\pagestyle{fancy}
\fancyhf{}'''

_BODY_START = r'''
\fancyfoot[C]{\footnotesize{\emph{Page~\thepage~of~\pageref{LastPage}}}}
\setlength{\footskip}{0.0in}
\setlength{\headsep}{0.2in}

\renewcommand{\familydefault}{\sfdefault}

\begin{document}
\renewcommand{\arraystretch}{1.15}
\twocolumn
\tablehead{
  \hline
  \rowcolor[gray]{0}
  \textbf{\textcolor{white}{Go}} &
  \textbf{\textcolor{white}{At}} &
  \textbf{\textcolor{white}{On}} &
  \textbf{\textcolor{white}{For}} \\
  \hline
}
\tabletail{\hline}
\tablelasttail{\hline}
\begin{center}
  \begin{supertabular}{|c|p{0.30in}|p{2.25in}|l|}
  \hline
'''

_FOOTER = r'''
\end{supertabular}
\end{center}
\end{document}
'''

_IN = 72.0   # points per inch


def _pt(inches):
    return round(inches * _IN, 3)


# What the fixed template means, in ReportLab units (points). Each value cites
# the template line it comes from; the template itself is verified verbatim.
LAYOUT = {
    # \geometry{letterpaper} -> reportlab.lib.pagesizes.letter
    "page": {
        "size": [612, 792],
        # geometry left/right/top/bottom
        "margins": {"left": _pt(0.20), "right": _pt(0.20),
                    "top": _pt(0.7), "bottom": _pt(0.25)},
        "columns": 2,                          # \twocolumn
    },
    # \usepackage{helvet} + \familydefault=\sfdefault, [11pt] class option
    "font": {"name": "Helvetica", "size": 11},
    # \fancyfoot[C]{\footnotesize{\emph{Page~\thepage~of~\pageref{LastPage}}}}
    # \footnotesize at 11pt is 9pt. {page} / {pages} are placeholders for
    # the page number and the page count.
    "footer": {"center": "<i>Page {page} of {pages}</i>", "size": 9},
}

# The table head, repeated on every page (\tablehead): black row, white bold.
TABLE_HEAD = {
    "background": "#000000",
    "cells": ['<b><font color="#FFFFFF">%s</font></b>' % c
              for c in ("Go", "At", "On", "For")],
}

# {|c|p{0.30in}|p{2.25in}|l|}: centred, two fixed-width wrapping columns, left.
# \hline plus | rules on every cell: a full grid at LaTeX's default
# \arrayrulewidth of 0.4pt.
_TABLE = {
    "align": "CENTER",                         # \begin{center}
    "columns": [
        {"align": "CENTER", "width": None, "wrap": False},
        {"align": "LEFT", "width": _pt(0.30), "wrap": True},
        {"align": "LEFT", "width": _pt(2.25), "wrap": True},
        {"align": "LEFT", "width": None, "wrap": False},
    ],
    "grid": {"width": 0.4, "color": "#000000"},
    "repeat_rows": 1,
}

_HEAD_SIZE = 10   # \small at 11pt (latex.py:203, :207)


def _header_command(doc, i, name):
    """Parse '\n\\<name>{\\small ...}' at doc[i]; return (markup, end)."""
    lead = "\n\\%s" % name
    if not doc.startswith(lead, i):
        return None, i
    body, j = _group(doc, i + len(lead))
    if not body.startswith("\\small "):
        raise TexParseError("\\%s without \\small: %r" % (name, body))
    return inline(body[len("\\small "):]), j


def document(doc):
    """A whole makeLatex document -> the cue sheet dict (see cuesheet.py)."""
    if not doc.startswith(_PREAMBLE):
        raise TexParseError("preamble differs from the latex.py template")
    i = len(_PREAMBLE)
    left, i = _header_command(doc, i, "lhead")
    right, i = _header_command(doc, i, "rhead")
    if right is None:
        raise TexParseError("missing \\rhead")
    if not doc.startswith(_BODY_START, i):
        raise TexParseError("document setup differs from the latex.py template")
    i += len(_BODY_START)
    if not doc.endswith(_FOOTER):
        raise TexParseError("footer differs from the latex.py template")
    body = doc[i:len(doc) - len(_FOOTER)]

    rows = []
    if body:
        terminator = _ROW_END + "\n"
        if not body.endswith(terminator):
            raise TexParseError("trailing text after the last row: %r"
                                % body[-80:])
        for piece in body[:-len(terminator)].split(terminator):
            rows.append(row(piece + _ROW_END))

    sheet = {
        "page": LAYOUT["page"],
        "font": LAYOUT["font"],
        "header": {"left": left, "right": right, "size": _HEAD_SIZE},
        "footer": LAYOUT["footer"],
        "table": dict(_TABLE, head=TABLE_HEAD, rows=rows),
    }
    # Hand back fresh containers so callers can never mutate the constants.
    import copy
    return copy.deepcopy(sheet)
