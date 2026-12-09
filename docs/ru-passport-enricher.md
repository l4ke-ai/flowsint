# Russian passport scan enricher (`file_to_ru_passport`)

Reads a scan or photo of a Russian internal passport and adds the person to the
graph. Recognition is done by a **local** [RussianDocsOCR](https://github.com/protei300/RussianDocsOCR)
service; nothing leaves the host.

All examples use the anonymised samples shipped with RussianDocsOCR. Never commit
real passport scans, and never put real field values into tests or logs.

## What it does

- Input: a `File` node (`.jpg`, `.jpeg`, `.png`, up to 15 MB) whose scan lies in `RUDOCS_INPUT_DIR`.
- Posts the scan to `POST /api/v1/recognize`; only recognised text fields come back (no images requested).
- Drops fields below `min_confidence` (default `0.6`). Weak fields are dropped, never guessed.
- Documents that are not a passport (driving licence, SNILS, ...) produce nothing.
- Output in the sketch:
  - `Individual` (name, birth date, gender),
  - `Identifier` with `scheme=passport_ru`, `country=RU` (series + number),
  - `Individual -[EXTRACTED_FROM]-> File` and `Individual -[HAS_IDENTIFIER]-> Identifier`.
- The scan is not stored. Logs carry only the document type and counts, never field values.

## Configuration

| Variable | Where | Meaning |
|---|---|---|
| `RUDOCS_URL` | api, celery | Service URL, default `http://rudocs:8002`. Environment only: a user-editable param would be an SSRF primitive. |
| `RUDOCS_API_KEY` | api, celery (or Vault secret of the same name) | `X-API-Key` of the service. |
| `RUDOCS_INPUT_DIR` | api, celery | Directory the scans must live in, default `/data/docs`. Paths outside it are rejected. |

Param `min_confidence` (0–1) is set per run in the UI.

## Running the service

RussianDocsOCR 4.13.0 does not build from its own Dockerfile (its `.dockerignore`
omits `ocr_postprocessing/`, and `Pillow==13.0.0` has no wheel for the Python 3.10
base image). `docker/rudocs/Dockerfile` in the outer repository works around both:
Python 3.12, upstream pins unchanged, CPU only, no web UI, models (~418 MB)
downloaded and checksum-verified at build time.

`docker-compose.local.yml` defines the `rudocs` service (`PROCESSING_MODE=memory`, bound to
`127.0.0.1:8002`) and mounts `docs-input/` read-only at `/data/docs` into api and celery:

```bash
export RUDOCS_API_KEY=$(openssl rand -hex 16) RUDOCS_JWT_SECRET=$(openssl rand -hex 16)
docker compose -f docker-compose.prod.yml -f ../docker-compose.local.yml build rudocs
docker compose -f docker-compose.prod.yml -f ../docker-compose.local.yml up -d rudocs
```

`/health` answers `ok` even when the models failed to load; the real check is a
`/api/v1/recognize` call (503 "runtime is not ready" means the models are unreadable).

Passport scans are personal data and biometrics (the photo). Keep them only in
`docs-input/` (git-ignored, mode 700) and read `RussianDocsOCR/SECURITY.md` before use.

## Tests

- Unit tests (no network): `tests/enrichers/test_file_to_ru_passport.py`.
- Opt-in integration tests in `flowsint-enrichers/tests/integration/`, skipped unless
  `RUDOCS_LIVE_TEST=1`:
  - `test_rudocs_live.py`: enricher against a running RussianDocsOCR.
  - `test_rudocs_graph.py`: scan → `Enricher.execute` → Neo4j. Needs a **throwaway** Neo4j
    (`NEO4J_TEST_URI`, `NEO4J_TEST_PASSWORD`), never the one with real sketches; test nodes
    are deleted afterwards.
  Both need `AUTH_SECRET` and `REDIS_URL` set (dummy values are fine), as in CI.

`Enricher.execute` swallows exceptions and returns `[]`, so integration tests must
assert `Logger.error` explicitly. The first end-to-end run found that a numeric
param default (`0.6`) made `execute` fail silently: core validates every param as a
string, so defaults must be strings.
