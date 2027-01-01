# Pure-protocol mode

This directory contains the optional pure-protocol upload mode added in RouteReplay 1.2.0.

## Upstream

- Project: `hust-nailong-sports` by `flyingpig233-cpu` (MIT)
- Snapshot: branch `feat/v61-backdated-upload`, commit `8f842b05fb6445795d7bff29203f69c9ea46f9ed`
- Source URL: https://github.com/flyingpig233-cpu/hust-nailong-sports
- The upstream repository was no longer reachable when this snapshot was vendored, so the files were copied from a local shallow clone. The license text is in `upstream/LICENSE`.

## Layout

- `upstream/hustrun/`: vendored protocol modules. RouteReplay only supplies credentials through `AuthConfig`; `pipeline.upload_route` and `check_session` accept an `auth` argument and do not read YAML/XML credential files.
- `versions.py`: sports-app protocol profiles for 1.1.0 and 1.2.1.
- `mapping.py`: RouteReplay route/pace mapping (loop/out-and-back, direction, random start, speed band) and WGS-84 to GCJ-02 conversion for protocol submissions.
- `dpapi.py`, `auth.py`: DPAPI-encrypted session storage, password/CAPTCHA login challenges and enterprise WeChat QR login.
- `service.py`: per-profile login/upload/batch state machine and calendar event append.
- `vendor/`: pinned runtime dependencies (`requests`, `urllib3`, `idna`, `certifi`, `charset_normalizer`, `PyCryptodome`), copied from upstream wheels.

## Boundaries

- The protocol mode submits directly to the school system. It never retries `savesports` or sensor upload writes automatically. Ambiguous network results are marked unknown and the user must verify the record manually.
- Only the current end time is submitted; the upstream `--end-time` historical-backfill option is intentionally not exposed.
- Passwords are never stored. Only the session fields returned by CAS are stored, encrypted with Windows DPAPI.
- Sensor upload failure after an accepted main record can be retried without adding another completion slice.

## Verification

The upstream unit tests (generator, signer, HTTP client, pipeline, profile) are adapted under `test/test_upstream_*.py`. RouteReplay-specific tests are in `test/test_protocol.py`; QR login parsing is covered by `test/test_qr_login.py`. No real school account was used by the automated tests.
