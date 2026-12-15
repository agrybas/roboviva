# Changelog

All notable changes to roboviva are recorded here, in the [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
format. This file is edited by hand: a pull request that changes `src/**` adds a line under
"Unreleased" (or carries the `no-changelog` label).

## [Unreleased]

### Added

- The core library: the `generate` contract (`Request`, `Result`, the error table), the RideWithGPS
  provider, the `classic` cue-sheet template, the PDF renderer with bundled Liberation Sans and a
  five-glyph symbol font, in-memory and filesystem cache and blob stores, and the extension points
  for providers, templates and renderers (`docs/extending.md`).
- `THIRD_PARTY_NOTICES` and the SIL OFL licence texts of the bundled fonts ship in the wheel.
- `tools/check_licenses.py` (licence allow-list) and `tools/check_wheel_availability.py` (every
  dependency has a wheel on every supported interpreter and platform) in CI.
