# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Roboviva contributors
"""The one entry point: ``generate(request, services) -> Result`` (02 section 6.3).

``generate`` raises only ``RobovivaError`` subclasses; an unexpected ``Exception`` becomes an
``InternalError`` with its ``__cause__`` kept. ``KeyboardInterrupt`` and ``SystemExit`` are not
``Exception`` and propagate unchanged.

``__lazy_modules__`` (PEP 810, 02 section 8.4) lets Python 3.15 defer the sheet builder and the
pipeline until a cache miss needs them. On 3.12 to 3.14 the list is inert and the imports below
behave as written. ``preload`` imports everything eagerly on every version.
"""

# Inert before Python 3.15. Each name must also be imported by a plain statement further down
# (tools/check_lazy_modules.py). Nothing a cache hit needs is listed.
__lazy_modules__ = ["roboviva.pipeline.finalize", "roboviva.sheet.builder"]

import importlib
import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING

from roboviva import __version__
from roboviva.contract import (
    DEFAULT_TEMPLATE_ID,
    Artifact,
    Delivery,
    Outcome,
    Request,
    Result,
    SourceRef,
    TemplateRef,
)
from roboviva.errors import (
    ConfigurationError,
    InternalError,
    InvalidRequest,
    RenderFailed,
    RobovivaError,
    StorageFailed,
)
from roboviva.events import Event, Stage
from roboviva.pipeline.finalize import finalize_route
from roboviva.ports import META_FINGERPRINT, META_STORED_AT, META_VALIDATOR, CacheEntry
from roboviva.providers.base import FetchContext, Fetched, FetchOutcome, NotModified, Provider
from roboviva.providers.registry import resolve_source
from roboviva.renderers.base import Renderer
from roboviva.services import Services
from roboviva.sheet.builder import build_sheet
from roboviva.stores.keys import artifact_key
from roboviva.templates.base import Template

if TYPE_CHECKING:
    from roboviva.sheet.model import CueSheet

__all__ = ["fetch_route", "generate", "preload", "resolve_source"]

log = logging.getLogger("roboviva")

_INTERNAL_MESSAGE = "an unexpected error occurred; please report it"
_UNCONDITIONAL = "a provider answered not-modified to an unconditional fetch"


@contextmanager
def _only_roboviva_errors() -> Iterator[None]:
    """Let ``RobovivaError`` through; wrap any other ``Exception`` as ``InternalError``."""
    try:
        yield
    except RobovivaError:
        raise
    except Exception as exc:
        log.exception("unexpected error")
        raise InternalError(_INTERNAL_MESSAGE, detail=f"{type(exc).__name__}: {exc}") from exc


def _emitter(svc: Services) -> Callable[[Event], None]:
    return svc.on_event if svc.on_event is not None else _no_event


def _no_event(event: Event) -> None:
    """Drop an event: no ``on_event`` hook is configured."""


def _fetched(outcome: FetchOutcome) -> FetchOutcome:
    """Apply the provider-neutral stages to a fetched route; a ``NotModified`` has no route."""
    if isinstance(outcome, Fetched):
        # exactly once per fetched route (the stages are not idempotent)
        return Fetched(route=finalize_route(outcome.route), validator=outcome.validator)
    return outcome


def fetch_route(
    source: str, services: Services, *, validator: str | None = None
) -> tuple[Provider, SourceRef, FetchOutcome]:
    """Resolve ``source``, fetch it and finalize the route."""
    with _only_roboviva_errors():
        provider, ref = services.providers.resolve(source, allow_local=services.allow_local_sources)
        ctx = FetchContext(http=services.http, settings=services.settings, emit=_emitter(services))
        return provider, ref, _fetched(provider.fetch(ref, validator=validator, ctx=ctx))


def preload() -> None:
    """Import the generate path eagerly and register the fonts (Lambda init, service startup).

    Eager on every Python version, whatever ``__lazy_modules__`` says: the point is predictable
    latency for the first request (02 section 8.1). The CLI never calls it.
    """
    for name in (
        "roboviva.contract",
        "roboviva.model",
        "roboviva.pipeline.finalize",
        "roboviva.sheet.builder",
        "roboviva.templates.base",
        "PIL.Image",
    ):
        importlib.import_module(name)
    importlib.import_module("roboviva.renderers.pdf.engine").prepare()  # ReportLab and the fonts


def generate(request: Request, services: Services | None = None) -> Result:
    """Fetch, build and render one cue sheet, reusing the stored artifact when upstream agrees."""
    with _only_roboviva_errors():
        svc = services if services is not None else Services.from_env()
        return _generate(request, svc)


def _generate(request: Request, svc: Services) -> Result:
    renderer = svc.renderers.get(request.format)
    template = svc.templates.get(request.template)
    if template.medium != renderer.name:
        raise InvalidRequest(
            f"template '{template.id}' produces {template.medium}, not {request.format}"
        )
    if request.delivery is Delivery.REFERENCE and svc.blobs is None:
        raise ConfigurationError("delivery 'reference' needs a blob store, but none is configured")
    provider, ref = svc.providers.resolve(request.source, allow_local=svc.allow_local_sources)
    akey = artifact_key(ref.provider, ref.key, renderer.extension, template=template.id)
    fingerprint = (
        f"{__version__}:{renderer.name}:{renderer.revision}:{template.id}:{template.version}"
    )
    emit = _emitter(svc)
    ctx = FetchContext(http=svc.http, settings=svc.settings, emit=emit)

    validator = _stored_validator(svc, akey, fingerprint)
    outcome = provider.fetch(ref, validator=validator, ctx=ctx)
    if isinstance(outcome, Fetched) and validator and outcome.validator == validator:
        outcome = NotModified(validator=validator)  # hash-validator providers skip rendering too
        emit(
            Event(
                stage=Stage.NOT_MODIFIED,
                source=f"{ref.provider}/{ref.key}",
                template=template.id,
                detail={"validator": validator},
            )
        )

    if isinstance(outcome, NotModified):
        if validator is None:
            raise InternalError(_INTERNAL_MESSAGE, detail=_UNCONDITIONAL)
        unchanged = _unchanged(svc, request, ref, template, renderer, akey, validator)
        if unchanged is not None:
            return unchanged
        outcome = provider.fetch(ref, validator=None, ctx=ctx)  # the blob vanished: refetch once
        if not isinstance(outcome, Fetched):
            raise InternalError(_INTERNAL_MESSAGE, detail=_UNCONDITIONAL)

    route = finalize_route(outcome.route)  # exactly once; generate does not use fetch_route
    sheet = build_sheet(route, template)
    label = f"{ref.provider}/{ref.key}"
    emit(
        Event(
            stage=Stage.RENDER_START,
            source=label,
            template=template.id,
            detail={
                "name": route.name or "",
                "length_mi": route.length_mi,
                "entries": len(route.entries),
            },
        )
    )
    started = time.perf_counter()
    data = _render(renderer, sheet, ref)  # exactly one render per regeneration
    emit(
        Event(
            stage=Stage.RENDER_DONE,
            source=label,
            template=template.id,
            detail={"seconds": time.perf_counter() - started, "bytes": len(data)},
        )
    )

    artifact: Artifact | None = None
    if svc.blobs is not None:
        now = svc.clock()
        try:
            info = svc.blobs.put(  # the blob first, the cache entry second
                akey,
                data,
                content_type=renderer.content_type,
                metadata={
                    META_VALIDATOR: outcome.validator,
                    META_FINGERPRINT: fingerprint,
                    META_STORED_AT: str(now),
                },
            )
            if svc.cache is not None:
                svc.cache.put(
                    akey,
                    CacheEntry(validator=outcome.validator, stored_at=now, fingerprint=fingerprint),
                )
            artifact = Artifact(
                key=akey,
                content_type=renderer.content_type,
                size=info.size,
                url=svc.blobs.url_for(akey),
            )
        except Exception as exc:
            if request.delivery is Delivery.REFERENCE:
                raise StorageFailed(
                    f"could not store the {renderer.name} sheet; try again later",
                    detail=f"{type(exc).__name__}: {exc}",
                ) from exc
            log.warning("could not store %s: %s", akey, exc)
            emit(
                Event(
                    stage=Stage.WARNING,
                    source=label,
                    template=template.id,
                    detail={
                        "message": f"could not store the {renderer.name} sheet; continuing",
                        "code": StorageFailed.code.value,
                    },
                )
            )
    return Result(
        source=ref,
        outcome=Outcome.RENDERED,
        template=TemplateRef(id=template.id, version=template.version),
        content_type=renderer.content_type,
        filename=_filename(ref, template, renderer),
        data=data if request.delivery is Delivery.BYTES else None,
        artifact=artifact,
        validator=outcome.validator,
    )


def _render(renderer: Renderer, sheet: "CueSheet", ref: SourceRef) -> bytes:
    """Render, giving a ``RenderFailed`` the public message of 02 section 6.2.

    A renderer knows the sheet, not the route, so its own message cannot say which route to report.
    The original message and detail stay in ``detail`` and the original error is the ``__cause__``.
    """
    try:
        return renderer.render(sheet)
    except RenderFailed as exc:
        raise RenderFailed(
            f"could not make the {renderer.name.upper()} for route {ref.key}; "
            "please report this route number",
            detail=exc.detail or exc.message,
            reason=exc.reason,
        ) from exc


def _filename(ref: SourceRef, template: Template, renderer: Renderer) -> str:
    stem = ref.key if template.id == DEFAULT_TEMPLATE_ID else f"{ref.key}.{template.id}"
    return f"{stem}.{renderer.extension}"


def _stored_validator(svc: Services, akey: str, fingerprint: str) -> str | None:
    """The stored validator, only if its fingerprint matches and its blob still exists."""
    if svc.cache is None or svc.blobs is None:
        return None
    try:
        entry = svc.cache.get(akey)
        if (
            entry is not None
            and entry.fingerprint == fingerprint
            and svc.blobs.stat(akey) is not None
        ):
            return entry.validator
    except Exception:
        log.warning("cache read failed for %s; treating it as a miss", akey, exc_info=True)
    return None


def _unchanged(
    svc: Services,
    request: Request,
    ref: SourceRef,
    template: Template,
    renderer: Renderer,
    akey: str,
    validator: str,
) -> Result | None:
    """The result for an unchanged upstream, or None if the stored blob has vanished."""
    if svc.blobs is None:
        raise InternalError(_INTERNAL_MESSAGE, detail="not-modified without a stored artifact")
    try:
        if request.delivery is Delivery.BYTES:
            data = svc.blobs.get(akey)  # None means the blob vanished since the trust check
            size = None if data is None else len(data)
        else:
            data = None
            info = svc.blobs.stat(akey)  # a 302 must not point at a deleted object: re-stat
            size = None if info is None else info.size
    except Exception:
        log.warning("blob read failed for %s; refetching", akey, exc_info=True)
        return None
    if size is None:
        return None
    return Result(
        source=ref,
        outcome=Outcome.UNCHANGED,
        template=TemplateRef(id=template.id, version=template.version),
        content_type=renderer.content_type,
        filename=_filename(ref, template, renderer),
        data=data,
        artifact=Artifact(
            key=akey,
            content_type=renderer.content_type,
            size=size,
            url=svc.blobs.url_for(akey),
        ),
        validator=validator,
    )
