# Errors

`roboviva.generate` raises one family of exceptions, `roboviva.errors.RobovivaError`, and nothing
else. An unexpected exception (a bug, a library failure) is wrapped in `InternalError` with the
original on `__cause__`, so a caller never has to catch `Exception`. A `Result` is only ever a
success; a failure is always an error. `KeyboardInterrupt` and `SystemExit` pass through untouched.

The set of codes is closed. There is no `route_too_large`, `upstream_timeout` or `overloaded`.

## The error table

Every transport (the command line, the HTTP service, the Lambda handler) maps an error to its own
status through `roboviva.errors.ERROR_TABLE`, one `ErrorInfo` per `ErrorCode`, so the three cannot
disagree.

<!-- docs-sync: the rows below are checked against roboviva.errors.ERROR_TABLE by tests/unit/test_docs.py -->

| Code | Exception | HTTP | CLI exit | Retryable | Raised when |
|---|---|---|---|---|---|
| `invalid_request` | `InvalidRequest` | 400 | 2 | no | A parameter is unknown, repeated, empty or malformed (this includes `template`, which transports do not accept); the source is empty or too long; the format or template is unknown; the template targets another medium than the format |
| `invalid_source` | `InvalidSource` | 400 | 2 | no | No provider claims the source, or a provider claims it and rejects it (a bad id, a host that is not allowed) |
| `route_not_found` | `RouteNotFound` | 404 | 3 | no | The upstream has no such route (404, 410), or it is private (401, 403; `reason == "private"`) |
| `upstream_unavailable` | `UpstreamUnavailable` | 502 | 4 | yes | The upstream answered 5xx, 429 or another unexpected status (`retry_after` is set when the upstream sent one) |
| `upstream_invalid_response` | `UpstreamInvalidResponse` | 502 | 4 | no | The body was empty, undecodable, of the wrong shape or over the size cap |
| `upstream_unreachable` | `UpstreamUnreachable` | 504 | 5 | yes | DNS, connect or TLS failed, or the tries or the total time budget ran out (`reason` says which) |
| `render_failed` | `RenderFailed` | 500 | 6 | no | A renderer raised |
| `storage_failed` | `StorageFailed` | 503 | 7 | yes | The delivery is `REFERENCE` and a store write failed |
| `invalid_configuration` | `ConfigurationError` | 500 | 2 | no | A `ROBOVIVA_*` value is bad, a registry spec cannot be loaded, or `REFERENCE` delivery has no blob store |
| `internal_error` | `InternalError` | 500 | 1 | no | Anything else |

The command line owns three exit codes outside the table: 0 for success, 7 for a local output
failure, and 130 for an interrupt.

## What an error carries

| Attribute | Meaning |
|---|---|
| `message` | Public: one line, actionable, no URL, path or repr. This is what a rider sees and what a `Problem` body carries. |
| `detail` | For logs only. It never appears in a response. |
| `reason` | A short slug that says which case within a code: `timeout`, `budget`, `dns`, `connect`, `tls`, `http_status`, `empty`, `undecodable`, `shape`, `too_large`, `encoding`, `redirect`, `transport`, `not_found`, `private`. |
| `retry_after` | Seconds, when the upstream sent a `Retry-After` in seconds. |
| `info` | The `ERROR_TABLE` row of the error's code. |

`UpstreamInvalidResponse.missing_key` names the missing field when `reason == "shape"`.
`ConfigurationError.problems` lists every problem found, so one run reports them all.

## Messages

The wording belongs to the core. The examples below are exact, with the values filled in.

| Situation | Message |
|---|---|
| No provider claims the source | `'abc' is not a RideWithGPS route number or a ridewithgps.com/routes/<id> link` |
| Route missing (404, 410) | `route 54079314 was not found on RideWithGPS; check the number` |
| Route private (401, 403) | `route 54079314 is private on RideWithGPS` |
| Upstream 5xx, 429 or other status | `RideWithGPS had a problem (HTTP 503); try again later` |
| Upstream body unreadable | `RideWithGPS sent a response Roboviva could not read; try again later` |
| DNS failure | `could not look up ridewithgps.com; check your internet connection` |
| Connect failure | `could not connect to ridewithgps.com; check your internet connection` |
| Timeouts or the time budget | `ridewithgps.com did not respond in time (3 tries); try again later` |
| TLS failure | `secure connection to ridewithgps.com failed (certificate problem); see "Network errors" in the README` |
| Render failure | `could not make the PDF for route 54079314; please report this route number` |
| Bad environment | `ROBOVIVA_HTTP_TIMEOUT must be a number of seconds, got 'fast'; ROBOVIVA_HTTP_ATTEMPTS must be a whole number from 1 to 10, got 'many'` (every problem on one line; the command line adds its own settings, such as `ROBOVIVA_CACHE`, to the same line) |

An unknown format or template names what is available: `unknown template 'x'; available: classic`.
A source that is echoed in a message is shortened and made printable (`roboviva.errors.safe_echo`).

## Problem bodies

`roboviva.errors.problem_from(error)` builds the RFC 9457 `application/problem+json` body of a core
error, and `problem_json(body)` serialises it. Adapters serialise through those two functions and
nowhere else, so the HTTP and Lambda bodies are byte-equal.

```json
{"code":"route_not_found","detail":"route 54079314 was not found on RideWithGPS; check the number","retryable":false,"status":404,"title":"Route not found","type":"urn:roboviva:error:route_not_found"}
```

The keys are in alphabetical order. `detail` is the public `message`, never the log `detail`. The
`type` is `urn:roboviva:error:<code>`. `roboviva.errors` itself does not import pydantic: `Problem`,
`problem`, `problem_from` and `problem_json` are served on first access from `roboviva.problem`,
which keeps the command line's `--help` path light.

## Storage failures are not always errors

With the default `Delivery.BYTES`, a failed store write does not fail the call: the bytes are
returned and a `WARNING` event (`code: "storage_failed"`) is emitted. Only `Delivery.REFERENCE`,
where the artifact in the store is the answer, raises `StorageFailed`. A failed cache or blob read
is a miss, never an error.

## Catching errors

```python
from roboviva import Request, generate
from roboviva.errors import RobovivaError, RouteNotFound

try:
    result = generate(Request(source="54079314"))
except RouteNotFound as exc:
    print(exc.message)            # route 54079314 was not found on RideWithGPS; check the number
except RobovivaError as exc:
    print(exc.info.exit_code, exc.message)
```
