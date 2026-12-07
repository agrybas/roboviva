"""The contract's rendering operations, implemented over the legacy code.

The Python 2 renderer only speaks LaTeX. Each operation here runs the legacy
function that produces the corresponding LaTeX, through the bridge, and
translates the result into ReportLab terms with tex2markup. Nothing is
reimplemented: every value still comes from the legacy code.

`bridge` is LegacyBackend.bridge -- a direct call into harness/oracle/bridge.py.
"""
import tex2markup


def paragraph_markup(bridge, text):
    # Descriptions and notes are escaped, THEN formatted (latex.py:113-131):
    # the order is the injection boundary, so the contract takes raw user text
    # and the composition, not either step alone.
    latex = bridge("format_markup", text=bridge("escape", text=text))
    return tex2markup.inline(latex)


def instruction_markup(bridge, instruction, modifier):
    return tex2markup.inline(bridge("instruction_to_latex",
                                    instruction=instruction, modifier=modifier))


def row_background(bridge, color):
    return tex2markup.background(bridge("entry_color", color=color))


def cue_row(bridge, entry):
    return tex2markup.row(bridge("entry_to_latex_row", entry=entry))


def cue_sheet(bridge, route):
    return tex2markup.document(bridge("make_latex", route=route))


def render_pdf(bridge, route, save_to=None):
    return bridge("render_pdf", latex=bridge("make_latex", route=route),
                  save_to=save_to)


OPS = {
    "paragraph_markup": paragraph_markup,
    "instruction_markup": instruction_markup,
    "row_background": row_background,
    "cue_row": cue_row,
    "cue_sheet": cue_sheet,
    "render_pdf": render_pdf,
}
