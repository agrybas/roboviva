# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The markup boundary: rider text becomes ReportLab Paragraph markup (02 sections 5.3 and 5.4).

Descriptions, notes, custom ``[tag]`` instructions and route names are editable by anyone on
RideWithGPS. They are *escaped first*, and only then given emphasis, so the ``<b>``/``<i>`` that
emphasis introduces is trusted output and never input. That order is the injection boundary
(``test_user_text_cannot_inject_markup``). Nothing in this package hands rider text to ReportLab
without going through ``escape_user_text``.

Method (02 section 5.4, "porting risk"): legacy ``_format`` runs two regex passes over text that
was already escaped *into LaTeX*, so its ``\\.`` alternatives interact with ``\\textbackslash``.
The port therefore keeps the legacy intermediate alphabet, ``Escaped``, between the three steps
and maps it to markup in a last, strict pass:

    escape_user_text  ->  format_emphasis  ->  render_markup

``Escaped`` is a distinct type, so passing rider text where escaped text belongs (or the other way
round) is a type error. The last pass recognises a closed set of constructs and raises on
anything else, so the output can only contain the contract's tag subset. ``CueSheet`` validates
every ``Markup`` field a second time, so a bug here fails closed instead of reaching a renderer.

Two deliberate differences from the 02 section 5.4 wording, both forced by byte parity with the
goldens: whitespace is collapsed once, at the end (legacy formatted the uncollapsed text, and
collapsing earlier changes which ``*`` the emphasis regexes see), and the escape step returns the
``Escaped`` intermediate rather than markup.
"""

import re
from typing import Annotated, Literal, NewType

from pydantic import AfterValidator

from roboviva.model.enums import Instruction

__all__ = [
    "Markup",
    "bold",
    "check_markup",
    "colored",
    "escape_user_text",
    "format_emphasis",
    "instruction_markup",
    "italic",
    "join",
    "on_markup",
    "paragraph_markup",
    "render_markup",
]

# The escape alphabet: only this module reads or writes it. A NewType is advisory to mypy, so the
# rule "Escaped(...) is called in this file only" is enforced by test_sheet_markup.py (an AST scan).
Escaped = NewType("Escaped", str)

# The ReportLab Paragraph subset the contract allows (harness/tests/cuesheet.py).
_TOKEN = re.compile(
    r'(?P<open><(?P<o>b|i)>|<font color="#[0-9A-F]{6}">)'
    r"|(?P<close></(?P<c>b|i|font)>)"
    r'|<br/>|<glyph name="(?:mountain|danger|first-aid)"/>|&amp;|&lt;|[^<>&]'
)
_HEX = re.compile(r"#[0-9A-F]{6}")


def check_markup(value: str) -> str:
    """Return ``value`` if it is inside the markup subset; raise ``ValueError`` otherwise.

    The value is tokenised, never rewritten, so no deletion can splice a new entity or tag out of
    what is left: every character is part of exactly one allowed token, and the ``<b>``, ``<i>``
    and ``<font>`` elements are properly nested and closed.
    """
    stack: list[str] = []
    position = 0
    while position < len(value):
        token = _TOKEN.match(value, position)
        if token is None:
            raise ValueError(f"markup outside the contract subset: {value!r}")
        if token["open"]:
            stack.append(token["o"] or "font")
        elif token["close"] and (not stack or stack.pop() != token["c"]):
            raise ValueError(f"markup outside the contract subset (nesting): {value!r}")
        position = token.end()
    if stack:
        raise ValueError(f"markup outside the contract subset (unclosed): {value!r}")
    return value


Markup = Annotated[str, AfterValidator(check_markup)]

_ASCII = re.ASCII  # legacy Python 2 patterns had no re.UNICODE: \s is ASCII whitespace only


# ---------------------------------------------------------------------------
# Step 1: escape (port of latex._escape)
# ---------------------------------------------------------------------------
def escape_user_text(text: str) -> Escaped:
    """Neutralise every character that means something to the renderer.

    ``&``, ``<`` and ``>`` become entities or the arrow; the backslash, ``_ $ # | % { }`` stay
    literal; U+200B survives as a line-break opportunity.
    """
    out = re.sub(r"\\([^\\]?)", r"\\textbackslash \1", text)
    out = out.replace("_", r"\textunderscore ")
    out = out.replace("$", r"\$")
    out = out.replace("#", r"\#")
    out = out.replace("&", r"\&")
    out = out.replace("|", "$|$")
    out = out.replace("<", "$<$")
    out = out.replace(">", r"$\Rightarrow$")
    out = out.replace("%", r"\%")
    out = out.replace("{", r"\{")
    out = out.replace("}", r"\}")
    out = out.replace("\u200b", r"\hspace{0pt}")
    return Escaped(out)


# ---------------------------------------------------------------------------
# Step 2: emphasis (port of latex._format)
# ---------------------------------------------------------------------------
# A star right after a backslash is the escaped star that format_emphasis wrote for a star set
# off by whitespace (``\*``); it can never open an emphasis element. Legacy had no such guard, so
# rider text like ``" ** a*"`` made it emit ``\\emph{...}`` (a LaTeX line break and stray text);
# here the star stays literal. Pending human decision: harness/KNOWN_DIVERGENCES.md, "A star after
# a backslash no longer opens emphasis". The strong pattern needs no guard (``\**`` never occurs).
_STRONG = re.compile(r"(\*\*)(?!\s)((\\.|[^\\\*])*?[^\s\\])\1", _ASCII)
_EMPHASIS = re.compile(r"(?<!\\)\*(?!\s)((\\.|[^\\\*])*?[^\s\\*])\*", _ASCII)


def format_emphasis(escaped: Escaped) -> Escaped:
    """``**strong**`` and ``*emphasis*`` of already escaped text (two passes, as legacy)."""
    text = re.sub(r"\s\*\s", lambda _: r" \* ", escaped, flags=_ASCII)
    text = re.sub(r"\s\*\*\s", lambda _: r" \*\* ", text, flags=_ASCII)
    for _ in range(2):
        text = _STRONG.sub(r"\\textbf{\2}", text)
        text = _EMPHASIS.sub(r"\\emph{\1}", text)
    return Escaped(re.sub(r"\\(\*|_)", r"\1", text))


# ---------------------------------------------------------------------------
# Composition in the escape alphabet (trusted constructs only)
# ---------------------------------------------------------------------------
def join(*parts: Escaped, sep: Literal["", " "] = " ") -> Escaped:
    """Concatenate escaped pieces with a trusted separator."""
    return Escaped(sep.join(parts))


def bold(escaped: Escaped) -> Escaped:
    """``<b>`` around escaped text."""
    return Escaped(r"\textbf{" + escaped + "}")


def italic(escaped: Escaped, *, when: bool = True) -> Escaped:
    """``<i>`` around escaped text, or the text unchanged when ``when`` is false."""
    return Escaped(r"\emph{" + escaped + "}") if when else escaped


def colored(escaped: Escaped, color: str) -> Escaped:
    """A ``<font color>`` run; ``color`` must be ``#RRGGBB`` (upper case)."""
    if not _HEX.fullmatch(color):
        raise ValueError(f"not a #RRGGBB colour: {color!r}")
    return Escaped(r"\textcolor{" + color + "}{" + escaped + "}")


_NEWLINE = Escaped(r"\newline")
_BLANK = Escaped("")


def _textit(escaped: Escaped) -> Escaped:
    return Escaped(r"\textit{" + escaped + "}")


def _glyph(name: str) -> Escaped:
    return Escaped(r"\glyph{" + name + "}")


# ---------------------------------------------------------------------------
# Step 3: map the alphabet to markup (port of the harness's tex2markup, for the closed set)
# ---------------------------------------------------------------------------
_MATH = {"$|$": "|", "$<$": "&lt;", "$\\Rightarrow$": "\u21d2"}
_SYMBOLS = {"$": "$", "#": "#", "&": "&amp;", "%": "%", "{": "{", "}": "}"}
_WORD = re.compile(r"\\([A-Za-z]+)")
_NAME = re.compile(r"[a-z-]+")


def _group(src: str, start: int) -> tuple[str, int]:
    """The body and end of the ``{...}`` group opening at ``src[start]``."""
    if start >= len(src) or src[start] != "{":
        raise ValueError(f"expected '{{' at {start} in {src!r}")
    depth = 0
    index = start
    while index < len(src):
        char = src[index]
        if char == "\\":
            index += 2  # an escaped character never opens or closes a group
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return src[start + 1 : index], index + 1
        index += 1
    raise ValueError(f"unbalanced braces in {src!r}")


def _tokens(src: str) -> list[str]:
    out: list[str] = []
    index = 0
    while index < len(src):
        char = src[index]
        if char == "$":
            for tex, markup in _MATH.items():
                if src.startswith(tex, index):
                    out.append(markup)
                    index += len(tex)
                    break
            else:
                raise ValueError(f"unrecognised math at {index} in {src!r}")
        elif char == "\\":
            word = _WORD.match(src, index)
            if word is None:
                symbol = src[index + 1 : index + 2]
                if symbol not in _SYMBOLS:
                    raise ValueError(f"unknown control symbol in {src!r}")
                out.append(_SYMBOLS[symbol])
                index += 2
            else:
                chunk, index = _command(src, word.group(1), word.end())
                out += chunk
        elif char in "{}&<>":
            # Never present: rider braces are escaped, "&" is an entity, "<" and ">" are math.
            raise ValueError(f"bare {char!r} at {index} in {src!r}")
        else:
            out.append(char)
            index += 1
    return out


def _command(src: str, name: str, end: int) -> tuple[list[str], int]:
    """The markup of the ``\\name`` command whose name ends at ``end``, and where it stops."""
    if name in ("textbf", "emph", "textit"):
        body, end = _group(src, end)
        tag = "b" if name == "textbf" else "i"
        return [f"<{tag}>", *_tokens(body), f"</{tag}>"], end
    if name == "textcolor":
        color, end = _group(src, end)
        body, end = _group(src, end)
        if not _HEX.fullmatch(color):
            raise ValueError(f"unknown colour {color!r}")
        return [f'<font color="{color}">', *_tokens(body), "</font>"], end
    if name == "glyph":
        glyph, end = _group(src, end)
        if not _NAME.fullmatch(glyph):
            raise ValueError(f"unknown glyph {glyph!r}")
        return [f'<glyph name="{glyph}"/>'], end
    if name == "newline":
        return ["<br/>"], end
    if name in ("textbackslash", "textunderscore"):
        # The escape step writes these with ONE trailing space as the word terminator; that
        # space belongs to the construct, and anything after it is the rider's.
        if src.startswith(" ", end):
            end += 1
        return ["\\" if name == "textbackslash" else "_"], end
    if name == "hspace":
        arg, end = _group(src, end)
        if arg != "0pt":
            raise ValueError(f"unexpected hspace {arg!r}")
        return ["\u200b"], end
    raise ValueError(f"unknown command {name!r} in {src!r}")


def render_markup(escaped: Escaped) -> Markup:
    """Markup of escaped text: whitespace collapsed, no empty ``<b>``/``<i>``, trimmed.

    Raises ``ValueError`` on anything outside the closed set the escape step and the trusted
    combinators produce (never reachable from rider text).
    """
    text = "".join(_tokens(escaped))
    text = re.sub(r"[ \t\r\n]+", " ", text)  # ASCII whitespace only: NBSP is the rider's
    text = re.sub(r" ?<br/> ?", "<br/>", text)
    while True:  # an empty element draws nothing and is not part of the contract
        stripped = re.sub(r"<(b|i)></\1>", "", text)
        if stripped == text:
            break
        text = stripped
    return check_markup(text.strip(" "))


# ---------------------------------------------------------------------------
# The operations the sheet needs
# ---------------------------------------------------------------------------
def paragraph_markup(text: str) -> Markup:
    """Rider text to markup: escape, then emphasis. THE ORDER IS THE INJECTION BOUNDARY."""
    return render_markup(format_emphasis(escape_user_text(text)))


_CLIMBS = {
    Instruction.CAT_1.value: "1",
    Instruction.CAT_2.value: "2",
    Instruction.CAT_3.value: "3",
    Instruction.CAT_4.value: "4",
    Instruction.CAT_5.value: "5",
    Instruction.CAT_HC.value: "HC",
    Instruction.SUMMIT.value: "End",
}


def instruction_markup(instruction: str, modifier: str) -> Markup:
    """The Go cell: a climb glyph over its label, a symbol glyph, or the bold escaped text."""
    if instruction in _CLIMBS:
        label = escape_user_text(_CLIMBS[instruction])
        return render_markup(join(_glyph("mountain"), _NEWLINE, bold(label), sep=""))
    if instruction == Instruction.DANGER.value:
        return render_markup(_glyph("danger"))
    if instruction == Instruction.FIRST_AID.value:
        return render_markup(_glyph("first-aid"))
    return render_markup(bold(escape_user_text(modifier + instruction)))


def on_markup(description: str, note: str, *, show_notes: bool) -> Markup:
    """The On cell: the description, then the note as an italic second line.

    A note stands in for a blank description. ``show_notes=False`` drops only the second line,
    so a cue whose only text is its note still says something.
    """
    escaped_note = escape_user_text(note)
    escaped_description = escape_user_text(description)
    line = _BLANK
    if note:
        if escaped_description.strip() == "":
            line = escaped_note  # promoted: the note is the description
        elif show_notes:
            line = join(_BLANK, _NEWLINE, _textit(escaped_note))  # legacy: " \newline \textit{..}"
    parts = (format_emphasis(escaped_description), format_emphasis(line))
    return render_markup(join(*parts, sep=""))
