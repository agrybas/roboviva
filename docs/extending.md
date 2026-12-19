# Extending roboviva

A new route source (provider), a new look (template) and a new output format (medium, served by a
renderer) are each one small piece of code registered through a public registry. None of them needs
a change to the core. Every example below runs as written: `tests/unit/test_docs.py` executes the
Python blocks of this file in order, in one namespace, offline.

Registries are configured before they are shared between threads. `register` rejects a duplicate
name with `ConfigurationError`, and there is no entry-point discovery: nothing is loaded unless you
register it or it is a built-in.

## Set up

```python
from typing import ClassVar

from roboviva import Request, Services, generate

svc = Services.from_env({})  # defaults; the registries start with the built-ins only
```

## A provider

A provider turns a source string into a `SourceRef` (`match`) and a `SourceRef` into a `Route`
(`fetch`). It is stateless and thread-safe and raises only `RobovivaError`.

- `match` returns `None` for "not mine", so the next provider gets its turn. It raises
  `InvalidSource` for "mine, but invalid", which stops the search with a precise message.
- `fetch` receives the validator the cache stored for this artifact (an ETag, or a content hash).
  Return `NotModified(validator)` when the upstream still has that version, and `generate` reuses the
  stored artifact without rendering. Otherwise return `Fetched(route, validator)`.
- `access` is `Access.REMOTE` for anything reachable from untrusted input, and `Access.LOCAL` for
  providers that touch the local machine; those are skipped unless `Services.allow_local_sources`.
- Network access goes through `ctx.http` (the `HttpClient` port), and progress through `ctx.emit`.
  Never import an HTTP library in a provider.

```python
from roboviva.contract import SourceRef
from roboviva.errors import InvalidSource
from roboviva.model import Entry, Route
from roboviva.providers.base import Access, FetchContext, Fetched, FetchOutcome, NotModified


class DemoProvider:
    name: ClassVar[str] = "demo"
    label: ClassVar[str] = "Demo"
    access: ClassVar[Access] = Access.REMOTE
    hint: ClassVar[str] = "a demo:<number> route"

    def match(self, source: str) -> SourceRef | None:
        head, sep, tail = source.partition(":")
        if head != "demo" or not sep:
            return None  # not mine
        if not tail.isdigit():
            raise InvalidSource(f"demo route numbers are digits, got '{tail[:20]}'")  # mine, but bad
        return SourceRef(provider=self.name, key=tail, display=f"Demo route {tail}")

    def fetch(self, ref: SourceRef, *, validator: str | None, ctx: FetchContext) -> FetchOutcome:
        current = "v1"
        if validator == current:
            return NotModified(validator=current)
        entries = (
            Entry(instruction="", description="Start of route", absolute_distance=0.0,
                  for_distance=1.0),
            Entry(instruction="L", description="Main St.", absolute_distance=1.0,
                  for_distance=1.5),
            Entry(instruction="", description="End of route", absolute_distance=2.5),
        )
        route = Route(entries=entries, length_mi=2.5, id=int(ref.key), name="Demo loop")
        return Fetched(route=route, validator=current)


svc.providers.register(DemoProvider())
result = generate(Request(source="demo:7"), svc)
assert result.data is not None and result.data.startswith(b"%PDF-")
assert result.filename == "7.pdf"
```

`SourceRef.key` must be safe as an artifact-key segment and a filename stem (no dot). The artifact is
stored under `<provider>/<key>.<extension>`, with the template id before the extension for any
template but `classic`. A built-in provider is a module plus one line in
`roboviva/providers/hints.py` (`BUILTIN`, a lazy `"module:Class"` spec with its static hints), so
that the command line's help text can name it without importing it.

Messages a provider raises are public: one line, actionable, no URL, path or repr
(see [errors.md](errors.md)).

## A template

A template is plain, frozen, validated data: typography, colours, page layout, density and labels.
There is no subclassing and no behaviour to override. A malformed template fails when it is
created, never in the middle of a request. The simplest way to make one is to start from `CLASSIC`:

```python
from roboviva.templates.base import Template
from roboviva.templates.classic import CLASSIC

data = CLASSIC.model_dump()
data.update(id="wide", version="1", title="Wide margins")
data["layout"]["margins"] = {"left": 54, "right": 54, "top": 54, "bottom": 54}
wide = Template.model_validate(data)

svc.templates.register(wide)
result = generate(Request(source="demo:7", template="wide"), svc)
assert result.filename == "7.wide.pdf"
assert (result.template.id, result.template.version) == ("wide", "1")
```

- `id` is the registry key and an artifact-key segment: 1 to 32 lowercase letters, digits or hyphens.
- `version` must change with **any** change to the parameters. It is part of the cache fingerprint
  (`<roboviva>:<renderer>:<revision>:<template>:<version>`), so a new version regenerates stored sheets.
- `medium` names the renderer the template targets (`"pdf"`). A request whose `format` disagrees is
  `InvalidRequest`.
- Labels are plain text, not markup. `route_number` may use `{id}`, and `footer` must use `{page}`
  and `{pages}`.
- A template that validates renders: the validator checks that the fixed column widths, the cell
  padding and the page margins leave room for the table, and it fails at construction otherwise.

`template` is a library-level field of `Request`. Transports (HTTP, Lambda, the command line) accept
only `source` and `format`, so templates are chosen by the embedding program.

## A medium (a renderer)

A renderer turns a `CueSheet` into bytes. The sheet is the medium-independent intermediate: page
geometry, a header, a footer and a table whose cells are `Markup`, a closed subset of tags
(`<b>`, `<i>`, `<font color="#RRGGBB">`, `<br/>`, `<glyph name="..."/>`, `&amp;`, `&lt;`). A renderer
reads the sheet, and the template it carries (`sheet.template`), and nothing else: it never imports a
provider or the pipeline. `render` is pure and raises `RenderFailed` on any internal error.

```python
import html
import re

from roboviva.sheet.model import CueSheet


class TextRenderer:
    name: ClassVar[str] = "txt"  # the medium: registry key, Template.medium and Request.format
    content_type: ClassVar[str] = "text/plain; charset=utf-8"
    extension: ClassVar[str] = "txt"
    revision: ClassVar[str] = "1"  # bump with any change of output; part of the fingerprint

    def render(self, sheet: CueSheet) -> bytes:
        def plain(markup: str) -> str:
            return html.unescape(re.sub(r"<[^>]*>", "", markup.replace("<br/>", " ")))

        lines = [plain(sheet.header.left or ""), plain(sheet.header.right)]
        lines += [
            " | ".join(plain(cell) for cell in (row.go, row.at, row.on, row.for_))
            for row in sheet.table.rows
        ]
        return "\n".join(lines).encode("utf-8")


svc.renderers.register(TextRenderer())
plain_template = Template.model_validate(
    {**CLASSIC.model_dump(), "id": "plain", "version": "1", "title": "Plain text", "medium": "txt"}
)
svc.templates.register(plain_template)

result = generate(Request(source="demo:7", format="txt", template="plain"), svc)
assert result.filename == "7.plain.txt"
assert result.data is not None
assert "Main St." in result.data.decode("utf-8")
```

A built-in renderer is a lazy `"module:Class"` entry in `roboviva/renderers/registry.py`, and its
module must not import its heavy dependencies at import time (the PDF renderer imports ReportLab
inside `render`, so obtaining it costs nothing and a cache hit never loads ReportLab).

## Rules every extension follows

- Respect the layering enforced by `lint-imports`: providers see the ports, not the network
  implementation or the stores; templates are data; renderers do not reach back to providers or the
  pipeline.
- Rider-controlled text (route names, descriptions, notes) only reaches a renderer as `Markup`,
  through the sheet builder. Never build markup from route text yourself.
- Do not read the environment or the clock. Settings arrive as `ctx.settings`, and time through
  `Services.clock`.
- Test with the shared contract mixins in `tests/support/roboviva_testing/contracts.py` and the
  fakes in `fakes.py`: `ProviderContract`, `TemplateContract`, `RendererContract`, and the
  `ScriptedHttpClient` for upstream replies. They are test-only and never ship in the wheel.
