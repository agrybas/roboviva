# 04. AWS Lambda deployment

Specification of the serverless deployment of `/api/v1`: a thin handler in `src/roboviva/adapters/aws_lambda.py` that calls the core directly (it does not run the ASGI app), the S3 stores that back `Cache` and `BlobStore`, the deterministic zip build, and the SAM template in `deploy/aws/`. The shared presentation layer (`adapters/v1.py`) and the `/api/v1` contract are defined in [03 §4](03-http-service.md#4-the-versioned-api-apiv1); the core contract (`generate`, `Request`, `Result`, `Services`, ports, `ERROR_TABLE`) is in [`02-core-library.md`](02-core-library.md). CI jobs for the zip are in [07 §5](07-build-ci-and-security.md#5-lambda-zip-jobs-lambda-zip). The delivery order is milestones M23–M27 in [08](08-implementation-plan.md).

The Lambda serves the `/api/v1` operations only, always with the built-in `classic` template: a `template` query parameter is rejected by `Request.from_params` with 400 `invalid_request`, exactly as on the HTTP service. Request, result and error bodies are the core's pydantic models, serialised through the core (`problem_json` for errors). The delivery pipeline (build once, staging, prod, rollback) is in section 11. The legacy `/roboviva/...` endpoints, the HTML pages and the cache admin endpoints exist only on the HTTP service. The Lambda has no `/api/v1/pdfs/...` route (S3 or CloudFront serves the PDF) and serves no OpenAPI document.

---

## 1. Module layout

```
src/roboviva/adapters/
  aws_lambda.py          # handler(event, context); event parsing; response mapping; service wiring
  s3_store.py            # S3Cache, S3BlobStore, _Bucket (boto3 imported lazily)
  v1.py, _log.py         # shared with the HTTP service
deploy/aws/
  template.yaml          # SAM
  build_zip.py           # deterministic zip writer
  Makefile               # build/lambda-<arch>.zip, validate, smoke
tests/adapters/lambda/   # recorded events, moto contract tests, handler fuzz
tests/adapters/crosscheck/   # shared HTTP-vs-Lambda suite (section 9)
```

`roboviva[aws]` = `boto3`. boto3 is imported inside the `_Bucket` constructor only, never at module import, so importing `roboviva.adapters.s3_store` is free.

---

## 2. The handler

### 2.1 Event model

API Gateway HTTP API (payload format 2.0) and Lambda Function URLs use the same v2 event shape (`version: "2.0"`, `rawPath`, `rawQueryString`, lower-cased `headers`, `requestContext.http.method`, `requestContext.requestId`, `requestContext.stage`), so one parser serves both. REST API (v1-format) events are not supported and receive the handled 500.

```python
# top of aws_lambda.py, before any core import:
os.environ.setdefault("PYDANTIC_DISABLE_PLUGINS", "__all__")   # also set by the SAM Environment; no plugin can hook validation

def handler(event: Mapping[str, Any], context: Any) -> dict[str, Any]:
    head = False                                       # defined before anything can raise
    request_id = _request_id(event, context)           # never raises; falls back to context.aws_request_id, then "unknown"
    try:
        req = _to_v1_request(event, request_id)
        head = req.method == "HEAD"
        resp = v1.dispatch(_state().ctx, req)
    except RobovivaError as exc:                       # e.g. ConfigurationError from _state(): missing ROBOVIVA_AWS_BUCKET
        resp = v1.error_response_for(exc, request_id)  # problem_json(problem_from(exc)); 500 invalid_configuration
    except Exception:                                  # Exception, never BaseException
        log.exception("handler.unhandled", extra={"request_id": request_id})
        resp = v1.internal_error_response(request_id)  # problem_from(InternalError(...)); 500 internal_error
    return _to_lambda_response(resp, head=head)

def _to_v1_request(event, request_id) -> v1.V1Request:
    http = event["requestContext"]["http"]
    path = event["rawPath"]
    stage = event["requestContext"].get("stage")
    if stage and stage != "$default" and path.startswith(f"/{stage}/"):
        path = path[len(stage) + 1:]                   # API Gateway named-stage prefix
    return v1.V1Request(
        method=http["method"].upper(), path=urllib.parse.unquote(path),
        query=urllib.parse.parse_qs(event.get("rawQueryString", ""), keep_blank_values=True),
        headers={k.lower(): v for k, v in event.get("headers", {}).items()}, request_id=request_id)

def _to_lambda_response(r: v1.V1Response, *, head: bool) -> dict[str, Any]:
    return {"statusCode": r.status, "headers": dict(r.headers),
            "body": "" if head else r.body.decode("utf-8"), "isBase64Encoded": False}
```

- `rawQueryString` is parsed (not `queryStringParameters`, which comma-joins repeated keys) so `Request.from_params` rejects duplicates exactly as on the HTTP service.
- Bodies are always JSON or empty, so there is no base64 branch.
- The handler never raises to the gateway: malformed events and every unexpected exception become a problem response. A `RobovivaError` raised while building state (a missing bucket variable is `ConfigurationError`) is answered with its own problem body (500 `invalid_configuration`); any other exception is `internal_error`.
- The handler contains parsing and serialisation only. Delivery, validation, error mapping, CORS and the `generate` call are all in `v1.dispatch`, so there is no duplicated logic with the HTTP adapter. A unit test fails if `aws_lambda.py` imports core modules other than `Services`, `preload`, `errors`, `settings` and the stores.
- No per-call deadline exists: the core's `http_total_timeout` (default 20 s) bounds the upstream fetch, and the function timeout (29 s) exceeds it plus render time, so the Lambda answers exactly as the HTTP service does.
- There is no limiter or single-flight. Concurrency is bounded by optional reserved concurrency and API Gateway throttling. Concurrent invocations for one route may both render and `PutObject` byte-identical output; that is harmless.

### 2.2 State and cold start

```python
def _state() -> _State:
    global _STATE
    if _STATE is None:
        core, s = load_settings(None, Settings, AwsSettings)   # os.environ; one ConfigurationError lists every problem
        bucket = _Bucket(s)                            # imports boto3 here, lazily
        services = Services.from_env(settings=core, cache=S3Cache(bucket),
                                     blobs=S3BlobStore(bucket, presign_ttl=s.presign_ttl, public_base_url=s.public_base_url))
        _STATE = _State(v1.V1Context(services, v1.V1Settings(cors_origins=s.cors_origins, serves_pdfs=False)))
    return _STATE

try:
    _state()
    roboviva.api.preload()      # eager in INIT for predictable miss latency (see below): pydantic models, ReportLab, Liberation Sans, symbol font
except Exception:
    log.exception("warmup.failed")   # swallowed; _state() retries on the first request and reports a clear problem body
```

- Module-level warm-up runs in the init phase, so the first request does not pay for importing ReportLab and parsing fonts. A failure never crashes init.
- `preload()` is **eager** here, as specified by the core (`02-core-library.md`, section 8.4): it imports the sheet builder, pipeline, ReportLab and Pillow with `importlib.import_module`, independently of `__lazy_modules__` (which is inert on `python3.14` and, on a 3.15 runtime, would otherwise defer the sheet code until a cache miss). `aws_lambda.py` declares no `__lazy_modules__`.
- **Why eager in INIT, with the AWS facts it rests on.** Checked against the AWS documentation on 2026-12-13: (1) since 1 August 2025 the INIT phase of ZIP-packaged managed-runtime functions is billed like invocation time (it was previously unbilled), so moving work out of INIT saves no money; (2) the INIT phase is limited to 10 seconds, after which Lambda retries it at the first invocation under the function timeout (preload takes a small fraction of that); (3) Lambda may initialise environments ahead of invocation requests. A frequently repeated claim that INIT receives boosted CPU could not be confirmed in the documentation retrieved, so this decision does **not** rely on it. The argument is: on an on-demand cold start the request waits for INIT anyway, so doing the imports in INIT adds nothing to that first request's latency versus doing them lazily inside it, while a lazy first cache miss on an already-warm environment would add roughly 100 to 200 ms to the request the rider is waiting for; and any ahead-of-time initialisation takes the cost off the request path entirely. The price is that a cold start whose first request is a cache hit loads ReportLab it never uses; with scale this small and cold starts rare, the predictable miss latency is preferred. The cold-start report (section 8) records both numbers so the decision can be revisited with data.
- The stores take no clock: `stored_at` is written by the core from `Services.clock`.
- Creating the boto3 client performs no API call.
- The zip ships precompiled bytecode (section 6) because `/var/task` is read-only; without it each cold start recompiles botocore and ReportLab.
- SnapStart is a possible later optimisation and not part of the default template.

### 2.3 Request flow

`API Gateway or Function URL event -> handler -> V1Request -> v1.dispatch -> v1.get_sheet -> Request.from_params(query, delivery=REFERENCE) -> generate (S3Cache HEAD, blobs.stat HEAD, conditional upstream fetch, render when changed, PutObject) -> 302 Location = result.artifact.url`.

On an unchanged upstream validator, S3 is touched by exactly two HEAD requests (the core calls `cache.get` and then `blobs.stat`; this is accepted) and nothing is rendered or uploaded. The URL is then produced locally.

---

## 3. S3 stores (`adapters/s3_store.py`)

Two classes implement the two core ports; one class cannot implement both because `Cache.get` returns a `CacheEntry` while `BlobStore.get` returns bytes. They share one lazily created `_Bucket` (boto3 client, bucket name, key prefix).

```python
class S3Cache(Cache):
    def __init__(self, bucket: _Bucket) -> None: ...
    def get(self, key: str) -> CacheEntry | None: ...          # one HeadObject; decode META_* metadata
    def put(self, key: str, entry: CacheEntry) -> None: ...    # documented no-op: the blob write already carried the metadata
    def delete(self, key: str) -> bool: ...                    # no-op returning False (admin is not on Lambda); not a ListableCache

class S3BlobStore(BlobStore):
    def __init__(self, bucket: _Bucket, *, presign_ttl: int = 300, public_base_url: str | None = None) -> None: ...
    def put(self, key: str, data: bytes, *, content_type: str, metadata: Mapping[str, str] | None = None) -> BlobInfo: ...
    def get(self, key: str) -> bytes | None: ...               # GetObject; NoSuchKey -> None
    def stat(self, key: str) -> BlobInfo | None: ...           # HeadObject
    def delete(self, key: str) -> bool: ...                    # DeleteObject (not granted to the function role)
    def url_for(self, key: str) -> str: ...
```

### 3.1 Key scheme

Object key = `ROBOVIVA_AWS_PREFIX` (default `sheets/`) + `stores.keys.artifact_key("ridewithgps", id, "pdf")`, for example `sheets/ridewithgps/54079314.pdf`. Every method calls `validate_key`. Keys are stable and human readable, so a CloudFront URL for a sheet never changes.

### 3.2 Object attributes

`S3BlobStore.put` issues one `PutObject` carrying the body, system metadata and user metadata together, so the validator can never disagree with the body.

| Attribute | Value |
|---|---|
| `Content-Type` | `application/pdf` (from the call) |
| `Content-Disposition` | `inline; filename="<name>.pdf"` |
| `Cache-Control` | `no-cache` (clients and CloudFront revalidate against S3 by ETag, so an edited route is never served stale) |
| User metadata `validator` | core `META_VALIDATOR`: the upstream ETag, stored as given. A weak validator such as `W/"abc"` is legal metadata; a moto-backed test with botocore parameter validation asserts this, and a reversible encoding is added only if a test shows S3 rejects a value. |
| User metadata `fingerprint` | core `META_FINGERPRINT`: `<version>:<renderer>:<revision>`; a mismatch is a miss |
| User metadata `stored-at` | core `META_STORED_AT`: epoch seconds from `Services.clock`, written by the core |
| User metadata `sha256` | store-private: hex SHA-256 of the body, computed by `put` and read back by `stat` into `BlobInfo.sha256`. `ChecksumSHA256` is not used (it needs `ChecksumMode=ENABLED` on HEAD and is base64 encoded). |

No route name or other non-ASCII data goes into metadata.

### 3.3 Read and write semantics

- `S3Cache.get`: one `HeadObject`; `NoSuchKey`/404 gives `None`; if the core `META_*` keys are absent the result is `None` (the object is treated as not cached). A 403 or other client error on a read is logged and treated as a miss by the core. A failed **write** (`S3BlobStore.put`) raises; `generate` maps it to `StorageFailed` (503 `storage_failed`), which is how a misconfigured role becomes loud.
- `S3BlobStore.stat` reads `size`, `content_type`, `stored_at` (from metadata, falling back to `LastModified`) and `sha256`.
- Conditional semantics: an unchanged upstream validator with a matching fingerprint skips rendering entirely; S3 sees only the two HEADs.

### 3.4 URLs

`url_for(key)`:
- If `ROBOVIVA_AWS_PUBLIC_BASE_URL` is set (CloudFront in front of the bucket), return `<base>/<object key>`. This URL is stable and unsigned.
- Otherwise return a SigV4 presigned `get_object` URL with `ExpiresIn = presign_ttl` (default 300 s, maximum 3600), virtual-hosted style, regional endpoint, signed locally with no network call. The function role's credentials sign it, and the role has `s3:GetObject` on the prefix.

Both are returned in the 302 `Location` with `Cache-Control: no-cache`, so a short-lived presigned URL is never reused from a browser cache.

### 3.5 Client configuration and lifecycle

boto3 client: `Config(connect_timeout=2, read_timeout=5, retries={"max_attempts": 3, "mode": "standard"}, signature_version="s3v4", s3={"addressing_style": "virtual"}, user_agent_extra="roboviva/<version>")`. The bucket has SSE-S3, public access blocked, a TLS-only policy, no versioning, and a lifecycle rule that expires `sheets/` objects `ExpirationDays` (default 90) after the last write and aborts incomplete multipart uploads after one day. Re-rendered sheets reset the clock. DynamoDB is not used: a HEAD request carries everything the cache needs.

---

## 4. Settings

`AwsSettings` is a frozen `SettingsBase` subclass (pydantic-settings, environment only) loaded together with the core `Settings` by `load_settings(env, Settings, AwsSettings)`, so one `ConfigurationError` lists every problem across both. A Lambda without a bucket cannot return a redirect, so `ROBOVIVA_AWS_BUCKET` is mandatory and is set by the template.

| Variable | Default | Notes |
|---|---|---|
| `ROBOVIVA_AWS_BUCKET` | none (required) | set by the SAM template |
| `ROBOVIVA_AWS_PREFIX` | `sheets/` | |
| `ROBOVIVA_AWS_PRESIGN_TTL` | `300` | seconds, 60 to 3600 |
| `ROBOVIVA_AWS_PUBLIC_BASE_URL` | unset | CloudFront base URL; when set, URLs are unsigned |
| `ROBOVIVA_CORS_ORIGINS` | empty | comma list or `*` |
| Core variables | see [02 §7](02-core-library.md#7-settings-robovivasettings) | HTTP timeouts, `ROBOVIVA_HTTP_TOTAL_TIMEOUT`, size cap, API key, user agent |

---

## 5. Sizing and runtime

| Setting | Value | Reason |
|---|---|---|
| Runtime | `python3.14` (managed runtime, Amazon Linux 2023) | listed on the AWS runtimes page (deprecation 2029-06-30, block-create 2029-07-31, block-update 2029-08-31); the same page states that all supported managed runtimes support both x86_64 and arm64. Zip packaging only, no container image. The library supports 3.12 and later; the Lambda is deployed on 3.14 only. The managed runtime's patch release is controlled by AWS and floats within 3.14; the repository's exact 3.14.x pin governs the build and test environment, and precompiled bytecode is valid across 3.14 patch releases (the bytecode magic number changes between minor versions). The deployment pin moves to `python3.15` only when the trigger in [07 §2.7](07-build-ci-and-security.md#27-python-version-matrix) is met; the weekly 3.15 "next" leg builds a cp315 zip and smoke-tests it in `public.ecr.aws/lambda/python:3.15-arm64` without deploying it. |
| Architecture | `arm64` default (`x86_64` selectable) | cheaper and faster for pure Python; the zip is built per architecture |
| Memory | 1536 MB (parameter, 512 to 4096) | Lambda CPU scales with memory (about one vCPU at 1769 MB) and rendering is CPU bound; tune with Lambda Power Tuning on the 120-cue approval route |
| Timeout | 29 s (parameter, minimum 25) | one second under the API Gateway HTTP API integration limit; must exceed `http_total_timeout` (20 s) plus render time |
| Ephemeral storage | default 512 MB | unused: ReportLab renders in memory |
| VPC | none | the function needs outbound internet for the route provider; no NAT cost |
| Reserved concurrency | unset in the template default; the prod parameter file sets **10** | reserving fails on accounts with a low concurrency limit, so the default stays unset; prod caps blast radius and cost |
| Throttling | API Gateway default route settings, 10 rps / burst 20 (parameters) | the only rate limit; the Function URL frontend cannot throttle |
| Bundle size | under 200 MB unzipped, enforced in CI | shared by ReportLab, Pillow, `pydantic-core` (a compiled wheel, about 2.3 MB compressed, about 11 MB for the whole pydantic stack unpacked), boto3/botocore and the bundled fonts (Liberation Sans and the symbol font only, about 2 MB); pruning botocore data is an option once measured |
| Cold start | pydantic import and model construction add tens of milliseconds to the init phase | `preload()` runs in the init phase (latency rationale in section 2.2, no CPU-boost assumption); the measurement is reported (section 8), not gated on wall-clock |

---

## 6. Deterministic zip build

The zip is built in CI from the same `uv.lock` as every other artefact, for the Lambda platform and architecture. The compiled dependencies are `pydantic-core` and Pillow (ReportLab and pydantic itself are pure Python); both publish `cp314` manylinux wheels for aarch64 and x86_64 (`--python-version 3.14` selects them), and a missing wheel makes `--only-binary :all:` fail the build. The project itself is the **wheel produced once by the CI `build` job**, installed with `--no-deps`; the zip job never builds from source.

```bash
# deploy/aws/Makefile (also used by CI)
ARCH ?= arm64
WHEEL ?= dist/roboviva-*.whl                  # downloaded from the single `build` job (07, section 4)
PLATFORM_arm64  = aarch64-manylinux_2_28
PLATFORM_x86_64 = x86_64-manylinux_2_28
export SOURCE_DATE_EPOCH ?= $(shell git log -1 --format=%ct)

build/lambda-$(ARCH).zip:
	rm -rf build/pkg && mkdir -p build/pkg dist
	uv export --frozen --no-dev --extra aws --no-emit-project --format requirements-txt -o build/requirements.txt   # hashes included
	uv pip install --target build/pkg --python-version 3.14 --python-platform $(PLATFORM_$(ARCH)) \
	    --only-binary :all: --require-hashes --no-deps --no-compile -r build/requirements.txt
	uv pip install --target build/pkg --no-deps --no-compile --python-version 3.14 $(WHEEL)   # the wheel CI built once; never rebuilt here
	rm -rf build/pkg/bin
	python3.14 -m compileall -q -j1 --invalidation-mode unchecked-hash -s build/pkg -p /var/task build/pkg
	python deploy/aws/build_zip.py build/pkg $@
```

- `--only-binary :all:` with `--require-hashes` and `--no-deps` (everything is pinned by the export) makes the install fully determined by the lockfile; a missing manylinux wheel fails the build.
- Bytecode is precompiled deterministically: `unchecked-hash` pycs embed no mtimes and never stat their sources; `-s/-p` rewrites `co_filename` to `/var/task/...` so output is independent of the build directory; `-j1` fixes ordering. The compiling interpreter must be CPython 3.14 (the runtime's bytecode magic number); CI uses the exact 3.14.x pin from `.python-version`.
- `build_zip.py` writes entries sorted by path with `date_time=(1980,1,1,0,0,0)`, fixed modes (0644 files, 0755 directories), level-9 deflate and no extra fields, and prints the SHA-256.
- boto3 is bundled (it comes from the `[aws]` extra in the lockfile) so the dependency set is pinned and scanned.
- Package data included: Liberation Sans and the symbol glyph font under `roboviva/renderers/pdf/assets/fonts/` and their licences.
- CI builds the zip twice and compares digests: arm64 on every relevant pull request, x86_64 on tags and nightly (see [07 §5](07-build-ci-and-security.md#5-lambda-zip-jobs-lambda-zip)).

### 6.1 Smoke test

On an arm64 runner, inside `public.ecr.aws/lambda/python:3.14-arm64` with the zip unpacked to `/var/task`: import the handler, run `preload()`, render a fixture route and assert that the **cue sheet** and `pdf_summary(pdf_bytes)` equal the host's. The PDF SHA-256 is never compared across environments (byte identity holds within one environment only; zlib builds differ). The step also asserts that `pydantic_core` and `PIL` import from the unpacked zip (proving the platform wheels), and, when both architectures were built (tags, nightly), that the arm64 and x86_64 zips yield the same `pdf_summary`. A second step invokes the handler with a recorded event against an in-process moto and checks that no `.pyc` is written at runtime. The moto server, where one is used, binds an ephemeral port and is torn down in a `finally`.

---

## 7. SAM template (`deploy/aws/template.yaml`)

```yaml
AWSTemplateFormatVersion: "2010-09-09"
Transform: AWS::Serverless-2016-10-31
Description: Roboviva /api/v1 on Lambda

Parameters:
  Architecture:        {Type: String, Default: arm64, AllowedValues: [arm64, x86_64]}
  CodeZip:             {Type: String, Default: ../../build/lambda-arm64.zip}
  MemorySize:          {Type: Number, Default: 1536, MinValue: 512, MaxValue: 4096}
  TimeoutSeconds:      {Type: Number, Default: 29, MinValue: 25, MaxValue: 29}   # must exceed http_total_timeout (20 s) + render
  ReservedConcurrency: {Type: String, Default: ""}       # empty = unreserved; deploy/aws/params/prod.json sets 10
  EnvName:             {Type: String, Default: staging, AllowedValues: [staging, prod]}
  DeploymentType:      {Type: String, Default: AllAtOnce, AllowedValues: [AllAtOnce, Linear10PercentEvery1Minute, Canary10Percent5Minutes]}
  AlarmEmail:          {Type: String, Default: ""}       # empty = alarms exist but notify nobody
  ExpirationDays:      {Type: Number, Default: 90}
  PresignTtlSeconds:   {Type: Number, Default: 300, MinValue: 60, MaxValue: 3600}
  ThrottleRate:        {Type: Number, Default: 10}
  ThrottleBurst:       {Type: Number, Default: 20}
  Frontend:            {Type: String, Default: HttpApi, AllowedValues: [HttpApi, FunctionUrl]}
  EnableCloudFront:    {Type: String, Default: "false", AllowedValues: ["true", "false"]}
  CorsOrigins:         {Type: String, Default: ""}
  LogRetentionDays:    {Type: Number, Default: 30}

Conditions:
  UseHttpApi:  !Equals [!Ref Frontend, HttpApi]
  UseFnUrl:    !Equals [!Ref Frontend, FunctionUrl]
  UseCdn:      !Equals [!Ref EnableCloudFront, "true"]
  HasReserved: !Not [!Equals [!Ref ReservedConcurrency, ""]]
  HasAlarmEmail: !Not [!Equals [!Ref AlarmEmail, ""]]

Resources:
  SheetBucket:
    Type: AWS::S3::Bucket
    DeletionPolicy: Retain
    UpdateReplacePolicy: Retain
    Properties:
      PublicAccessBlockConfiguration: {BlockPublicAcls: true, BlockPublicPolicy: true, IgnorePublicAcls: true, RestrictPublicBuckets: true}
      BucketEncryption: {ServerSideEncryptionConfiguration: [{ServerSideEncryptionByDefault: {SSEAlgorithm: AES256}}]}
      OwnershipControls: {Rules: [{ObjectOwnership: BucketOwnerEnforced}]}
      LifecycleConfiguration:
        Rules:
          - {Id: expire-sheets, Status: Enabled, Prefix: sheets/, ExpirationInDays: !Ref ExpirationDays}
          - {Id: abort-mpu, Status: Enabled, AbortIncompleteMultipartUpload: {DaysAfterInitiation: 1}}
      CorsConfiguration: {CorsRules: [{AllowedMethods: [GET, HEAD], AllowedOrigins: ["*"], AllowedHeaders: ["*"], MaxAge: 600}]}

  SheetBucketPolicy:             # one policy resource; the CloudFront statement is conditional
    Type: AWS::S3::BucketPolicy
    Properties:
      Bucket: !Ref SheetBucket
      PolicyDocument:
        Version: "2012-10-17"
        Statement:
          - Sid: DenyInsecureTransport
            Effect: Deny
            Principal: "*"
            Action: "s3:*"
            Resource: [!GetAtt SheetBucket.Arn, !Sub "${SheetBucket.Arn}/*"]
            Condition: {Bool: {"aws:SecureTransport": "false"}}
          - !If
            - UseCdn
            - Sid: AllowCloudFrontRead
              Effect: Allow
              Principal: {Service: cloudfront.amazonaws.com}
              Action: s3:GetObject
              Resource: !Sub "${SheetBucket.Arn}/sheets/*"
              Condition: {StringEquals: {"AWS:SourceArn": !Sub "arn:${AWS::Partition}:cloudfront::${AWS::AccountId}:distribution/${Cdn}"}}
            - !Ref AWS::NoValue

  ApiLogGroup:
    Type: AWS::Logs::LogGroup
    Properties: {LogGroupName: !Sub "/aws/lambda/${AWS::StackName}-api", RetentionInDays: !Ref LogRetentionDays}

  ApiFunction:
    Type: AWS::Serverless::Function
    DependsOn: ApiLogGroup
    Properties:
      FunctionName: !Sub "${AWS::StackName}-api"
      CodeUri: !Ref CodeZip          # a zip path: `sam package` uploads it unmodified (no `sam build`); the digest is verified after upload
      AutoPublishAlias: live         # every deploy publishes an immutable version; API Gateway targets the alias
      DeploymentPreference:
        Type: !Ref DeploymentType
        Alarms: [!Ref ErrorsAlarm, !Ref ThrottlesAlarm]
        Hooks: {PreTraffic: !Ref PreTrafficSmoke}
      Handler: roboviva.adapters.aws_lambda.handler
      Runtime: python3.14
      Architectures: [!Ref Architecture]
      MemorySize: !Ref MemorySize
      Timeout: !Ref TimeoutSeconds
      ReservedConcurrentExecutions: !If [HasReserved, !Ref ReservedConcurrency, !Ref "AWS::NoValue"]
      LoggingConfig: {LogFormat: JSON, LogGroup: !Ref ApiLogGroup}
      Environment:
        Variables:
          ROBOVIVA_AWS_BUCKET: !Ref SheetBucket
          ROBOVIVA_AWS_PREFIX: sheets/
          ROBOVIVA_AWS_PRESIGN_TTL: !Ref PresignTtlSeconds
          ROBOVIVA_AWS_PUBLIC_BASE_URL: !If [UseCdn, !Sub "https://${Cdn.DomainName}/", ""]
          ROBOVIVA_CORS_ORIGINS: !Ref CorsOrigins
          PYDANTIC_DISABLE_PLUGINS: __all__     # no entry-point scan on the generate path
      Policies:                  # least privilege; logs scoped to our own group
        - Statement:
            - {Effect: Allow, Action: [s3:GetObject, s3:PutObject], Resource: !Sub "${SheetBucket.Arn}/sheets/*"}
            - Effect: Allow
              Action: s3:ListBucket          # without it HeadObject on a missing key answers 403, not 404
              Resource: !GetAtt SheetBucket.Arn
              Condition: {StringLike: {"s3:prefix": ["sheets/*"]}}
            - {Effect: Allow, Action: [logs:CreateLogStream, logs:PutLogEvents], Resource: !Sub "${ApiLogGroup.Arn}:*"}
      Events:
        Api: {Type: HttpApi, Condition: UseHttpApi, Properties: {ApiId: !Ref HttpApi, Path: /api/v1/{proxy+}, Method: ANY}}
      FunctionUrlConfig: !If [UseFnUrl, {AuthType: NONE, InvokeMode: BUFFERED}, !Ref "AWS::NoValue"]

  PreTrafficSmoke:               # runs before the alias moves to the new version; failure rolls back automatically
    Type: AWS::Serverless::Function
    Properties:
      FunctionName: !Sub "CodeDeployHook_${AWS::StackName}-smoke"   # the CodeDeploy service role may only invoke hooks with this prefix
      Runtime: python3.14
      Handler: index.handler
      Timeout: 30
      InlineCode: |               # about 25 lines: invoke the NEW version with recorded events, report to CodeDeploy
        import json, os, boto3
        def handler(event, ctx):
            cd, lam = boto3.client("codedeploy"), boto3.client("lambda")
            ok = False
            try:
                new = os.environ["CurrentVersion"]      # set by SAM on pre/post-traffic hook functions: the ARN of the new version
                for path, want in (("/api/v1/health", 200), ("/api/v1/sheets", 400)):   # 400: missing source is rejected by Request.from_params
                    ev = {"version": "2.0", "rawPath": path, "rawQueryString": "",
                          "headers": {}, "requestContext": {"requestId": "predeploy", "stage": "$default",
                                                            "http": {"method": "GET"}}}
                    out = json.load(lam.invoke(FunctionName=new, Payload=json.dumps(ev).encode())["Payload"])
                    assert out["statusCode"] == want, (path, out["statusCode"])
                ok = True
            finally:
                cd.put_lifecycle_event_hook_execution_status(deploymentId=event["DeploymentId"],
                    lifecycleEventHookExecutionId=event["LifecycleEventHookExecutionId"],
                    status="Succeeded" if ok else "Failed")
      Policies:
        - Statement:
            - {Effect: Allow, Action: lambda:InvokeFunction, Resource: !Sub "arn:${AWS::Partition}:lambda:${AWS::Region}:${AWS::AccountId}:function:${AWS::StackName}-api:*"}
            - {Effect: Allow, Action: codedeploy:PutLifecycleEventHookExecutionStatus, Resource: "*"}
      DeploymentPreference: {Enabled: false}

  ErrorsAlarm:
    Type: AWS::CloudWatch::Alarm
    Properties:
      Namespace: AWS/Lambda
      MetricName: Errors
      Dimensions: [{Name: FunctionName, Value: !Sub "${AWS::StackName}-api"}]
      Statistic: Sum
      Period: 300
      EvaluationPeriods: 1
      Threshold: 0
      ComparisonOperator: GreaterThanThreshold
      TreatMissingData: notBreaching
      AlarmActions: !If [HasAlarmEmail, [!Ref AlarmTopic], []]
  ThrottlesAlarm:
    Type: AWS::CloudWatch::Alarm
    Properties:
      Namespace: AWS/Lambda
      MetricName: Throttles
      Dimensions: [{Name: FunctionName, Value: !Sub "${AWS::StackName}-api"}]
      Statistic: Sum
      Period: 300
      EvaluationPeriods: 1
      Threshold: 0
      ComparisonOperator: GreaterThanThreshold
      TreatMissingData: notBreaching
      AlarmActions: !If [HasAlarmEmail, [!Ref AlarmTopic], []]
  DurationAlarm:                 # p99 above 80% of the 29 s timeout; further alarms: HttpApi 5xx count and p99 latency
    Type: AWS::CloudWatch::Alarm
    Properties:
      Namespace: AWS/Lambda
      MetricName: Duration
      Dimensions: [{Name: FunctionName, Value: !Sub "${AWS::StackName}-api"}]
      ExtendedStatistic: p99
      Period: 300
      EvaluationPeriods: 1
      Threshold: 23000
      ComparisonOperator: GreaterThanThreshold
      TreatMissingData: notBreaching
      AlarmActions: !If [HasAlarmEmail, [!Ref AlarmTopic], []]
  AlarmTopic:
    Type: AWS::SNS::Topic
    Condition: HasAlarmEmail
    Properties:
      Subscription: [{Protocol: email, Endpoint: !Ref AlarmEmail}]

  HttpApi:
    Type: AWS::Serverless::HttpApi
    Condition: UseHttpApi
    Properties:
      DefaultRouteSettings: {ThrottlingRateLimit: !Ref ThrottleRate, ThrottlingBurstLimit: !Ref ThrottleBurst}
      # CORS is answered by the handler (ROBOVIVA_CORS_ORIGINS); not configured here, to avoid duplicate headers.

  # Optional CloudFront (EnableCloudFront=true): a Distribution `Cdn` with an OriginAccessControl on SheetBucket
  # (SigningBehavior always, sigv4), the Managed-CachingOptimized cache policy (min TTL 1 s; honours the objects'
  # `Cache-Control: no-cache`), GET/HEAD only, redirect-to-https, and a security-headers response policy.
  # The conditional bucket-policy statement above is the matching grant.

Outputs:
  ApiUrl:      {Condition: UseHttpApi, Value: !Sub "https://${HttpApi}.execute-api.${AWS::Region}.amazonaws.com/api/v1/"}
  FunctionUrl: {Condition: UseFnUrl, Value: !GetAtt ApiFunctionUrl.FunctionUrl}
  BucketName:  {Value: !Ref SheetBucket}
```

Notes:
- **IAM**: the role can get and put objects under `sheets/*`, list the bucket with prefix `sheets/*` (needed so a missing key is a 404), and write its own log group. It cannot delete, touch other prefixes or buckets, or call any other service. Presigned URLs are signed with this role's credentials, so they grant exactly `GetObject` on one key.
- The bucket is never public. Clients reach PDFs only through presigned URLs, or through CloudFront with origin access control.
- `DeletionPolicy: Retain` stays on the bucket and is not parameterised (CloudFormation accepts a conditional there only under the `AWS::LanguageExtensions` transform, which is unnecessary here). Staging is a long-lived stack that is updated, never torn down, so no bucket name is leaked; deleting a stack for good is a manual operation that empties and then removes the bucket.
- `HttpApi` is the default frontend because it can throttle; the Function URL frontend cannot, and has `AuthType: NONE` (the service is public and unauthenticated by design). Pair it with an edge rate limit or accept the exposure.
- **Alias and rollback.** `AutoPublishAlias: live` makes every deployment an immutable version and `DeploymentType: AllAtOnce` is the default: CodeDeploy runs the `PreTrafficSmoke` hook against the new version before the alias moves, and rolls back automatically if the hook or an alarm fails. Gradual types remain selectable by parameter, but a low-traffic service gives a canary window with no invocations and so no alarm signal; the pre-traffic hook, not traffic volume, is the check. Manual rollback is `aws lambda update-alias --name live --function-version <previous>` (instant). Verify, when the template is first deployed, that SAM attaches both the HttpApi event and, if used, the Function URL to the alias.
- `TimeoutSeconds` has a minimum of 25 so a deployment cannot configure a timeout below the core's upstream budget plus render time.

---

## 8. Tests

- **Recorded events** (`tests/adapters/lambda/events/*.json`, scrubbed of account ids and addresses): API Gateway HTTP API on `$default`, on a named stage, Function URL, repeated query keys, HEAD, and a REST (v1-format) event expecting the handled 500. A scrub script produces the committed fixtures from real captures.
- **Handler fuzz**: events with missing keys and wrong types always yield a dict with a `statusCode`; the path where `_to_v1_request` raises (so no request object exists) is covered explicitly; a missing bucket variable yields the 500 `invalid_configuration` problem body.
- **moto** (`mock_aws`) for S3: HEAD/PUT/presign, metadata round trip including a weak ETag value and the store-private `sha256`, `NoSuchKey` versus an injected 403 `ClientError`, and the `META_*`-absent case returning `None`. The S3 classes also run the core's `CacheContract` and `BlobStoreContract` mixins (the same suites the filesystem and in-memory stores run).
- **Import hygiene**: importing `roboviva.adapters.s3_store` does not import boto3.
- **Cold start**: a deterministic test checks the set and count of modules imported by `aws_lambda` plus `preload()` against a recorded list (no unexpected heavy imports; boto3 only after `_state()`), and `-X importtime` cumulative figures are reported with a 2x headroom threshold that warns but never fails. Wall-clock budgets are not gated on shared runners.

---

## 9. Shared cross-check suite (`tests/adapters/crosscheck/`)

The requirement: the same `/api/v1` requests, sent to the HTTP service and to the Lambda handler, produce the same answers.

```python
class Transport(Protocol):
    def call(self, method: str, target: str, headers: Mapping[str, str] = {}) -> Answer: ...
    def resolve_pdf(self, answer: Answer) -> bytes | None: ...
@dataclass
class Answer:
    status: int; content_type: str | None; body: bytes; location: str | None
    upstream_requests: int; renders: int
```

- `HttpTransport` runs `create_app(services=...)` through the stdlib ASGI driver with filesystem stores; `resolve_pdf` GETs the `Location` path on the same app.
- `LambdaTransport` builds a v2 event from a template event (so its shape tracks the recorded fixtures), invokes `handler` under moto with the S3 stores; `resolve_pdf` reads the object named by the presigned URL's key through the blob store.
- Both are built from one `build_services(store_pair)` helper: the same `ScriptedHttpClient(script)`, a frozen clock, and either the real ReportLab renderer (same process and environment, so byte equality is legitimate) or a `FakeRenderer` for error cases.
- Cases (`cases.json`, kept outside `harness/corpus`): success on the approval fixtures (read-only); a repeat call with an unchanged ETag; a changed ETag; every `invalid_request` and `invalid_source` variant; the SSRF hostile and valid tables; upstream 404, 500, timeout, unreachable and invalid JSON; forced render failure; forced store write failure (503 on both); `format` values; unknown, repeated and empty parameters; unknown path; wrong method.
- Per case, both transports must give equal status, `Content-Type`, body bytes (problem bodies are byte-equal because the core builds them), resolved PDF bytes (starting `%PDF-`), upstream request count and render count. `Location`, `X-Request-Id` and `Date` are the only excluded fields.
- It runs as a dedicated step of the `unit` job ([07 §3.1](07-build-ci-and-security.md#3-jobs-details-and-gates)), so a drift in either adapter fails with a readable diff of the two `Answer` values, and `unit` is part of the required `ci-pass` aggregate.

---

## 10. Operational notes

- Set `ROBOVIVA_CORS_ORIGINS` only if browser clients on other origins call `/api/v1`; following the 302 to a presigned URL from a browser also needs the bucket CORS rule (present in the template).
- Presigned URLs live `ROBOVIVA_AWS_PRESIGN_TTL` seconds; clients must follow the redirect immediately, and the 302 is `no-cache`.
- The first request after a deployment that changes the renderer revision re-renders each route once (a fingerprint mismatch is a miss, and no conditional header is sent upstream).
- A CloudFront distribution is optional and off by default; enabling it changes `Location` to a stable unsigned URL.

---

## 11. Delivery: environments, deploy workflow, rollback

### 11.1 Environments

Two GitHub environments map to two stacks in one AWS account: `staging` (deployed automatically from `master` after green CI; it is also the integration test of the template and its IAM) and `prod` (deployed by the release pipeline after a manual approval). Stack names are `roboviva-staging` and `roboviva-prod`. Whether staging lives in a separate AWS account is an open decision (`09-open-questions.md`); the design needs no change for it, because every account-specific value is an environment variable of the GitHub environment (`AWS_DEPLOY_ROLE_ARN`, `AWS_REGION`, `SAM_ARTIFACT_BUCKET`).

Per-environment parameter files hold the values that differ and are changeable without editing the template: `deploy/aws/params/staging.json` and `deploy/aws/params/prod.json` (`EnvName`, `ReservedConcurrency`, `DeploymentType`, `AlarmEmail`, `ThrottleRate`, `ThrottleBurst`, `ExpirationDays`). Provisional production values: `ReservedConcurrency` 10, `DeploymentType` `AllAtOnce` with the pre-traffic hook, `AlarmEmail` set to the maintainer's address.

### 11.2 `deploy-aws.yml`

A reusable workflow (`workflow_call`, also `workflow_dispatch` for redeploys and rollbacks).

| | |
|---|---|
| Inputs | `environment` (`staging` or `prod`), `artifact-run-id` (the CI run whose zip is deployed), `architecture` (default `arm64`) |
| Steps | 1. download `lambda-<arch>.zip` and `SHA256SUMS` from that run and `sha256sum -c`; 2. assume the environment's role by OIDC; 3. record the current `live` alias version (the rollback target); 4. `sam deploy --template-file deploy/aws/template.yaml --stack-name roboviva-<env> --s3-bucket $SAM_ARTIFACT_BUCKET --capabilities CAPABILITY_IAM --no-confirm-changeset --no-fail-on-empty-changeset --parameter-overrides file://deploy/aws/params/<env>.json CodeZip=lambda-<arch>.zip` (no `sam build`: the zip is uploaded unmodified and the uploaded object's SHA-256 is compared with `SHA256SUMS`); 5. CodeDeploy runs the pre-traffic hook and moves the alias or rolls back; 6. run `deploy/smoke.sh <ApiUrl>` against the stack output; 7. on smoke failure, `aws lambda update-alias --name live --function-version <recorded>` and fail the job |
| Permissions | `id-token: write`, `contents: read` only |
| Concurrency | group `deploy-aws-<environment>`, `cancel-in-progress: false` |

### 11.3 Identity and bootstrap

- GitHub authenticates by OIDC; no long-lived AWS keys exist. There is one IAM role per environment. Its trust policy accepts only `token.actions.githubusercontent.com:sub = repo:<owner>/roboviva:environment:<env>` with `aud = sts.amazonaws.com`, never a `repo:...:*` wildcard.
- The deploy role can create IAM roles (SAM needs it), so it carries a permissions boundary and `iam:PassRole` restricted to `roboviva-*` role names; it cannot touch anything outside the stack's resources and the artefact bucket.
- `deploy/aws/bootstrap.yaml` is a small CloudFormation template applied once by hand per account: the GitHub OIDC provider, the two deploy roles with the boundary, the SAM artefact bucket (lifecycle: expire objects after 30 days so zips do not accumulate), and an AWS Budgets alert (provisional: USD 20 per month, e-mail). Its values are parameters.

### 11.4 Observability and operations

- Alarms (section 7): `Errors`, `Throttles`, `Duration` p99 above 23 s, and HttpApi 5xx count and p99 latency; they notify an SNS e-mail topic when `AlarmEmail` is set. Where alarms and failure issues go is an open decision; the parameters make it changeable.
- Logs are structured JSON (`LoggingConfig: LogFormat: JSON`); the core's `on_event` hook feeds them. There is no tracing SDK in the bundle (active tracing alone would give a Lambda segment and can be enabled later) and no dashboard; the console's function metrics suffice.
- A scheduled synthetic check (`deploy/smoke.sh` against the production URL, at most once per 15 minutes, using a cached route to be polite to the upstream) is described in [07 §8](07-build-ci-and-security.md#8-smoke-tests-monitoring-and-canaries).
- **Cache interplay during a deployment or rollback.** The fingerprint (`version:renderer:revision:template-id:template-version`) differs between releases, so while two versions are live each treats the other's S3 objects as misses and re-renders; this is correct and only wasteful. Do not change a renderer revision or template version in a patch release.
- **Secrets.** Non-secret configuration is SAM parameters and `Environment`. `ROBOVIVA_ADMIN_TOKEN` is never configured on the Lambda. `ROBOVIVA_RWGPS_API_KEY` is unused while the provider sends `api_key=None`. If a secret is ever needed it comes from a CloudFormation dynamic reference (Secrets Manager or SSM `SecureString`) resolved at deploy time into an environment variable, because the core reads configuration from the environment only and must not fetch secrets at runtime; note that the value is then visible in the function configuration to principals with `lambda:GetFunctionConfiguration`.
- The `python3.14` managed runtime is checked in the target region when the first deployment is made; `cfn-lint`'s runtime enumeration flags a removal later.
