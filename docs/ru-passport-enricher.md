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

The OCR service is a separate dependency; `make prod` installs the Flowsint
adapter but does not install OCR models. Obtain and deploy the service from
[RussianDocsOCR](https://github.com/protei300/RussianDocsOCR), following that
project's version-specific setup and security instructions. No files from an
unpublished outer repository are required by this adapter.

Set `RUDOCS_URL` to a service address reachable from the API/worker containers
and set `RUDOCS_API_KEY` to the service's key (or use Vault). A host's
`localhost` is not the containers' `localhost`. For a service container on the
same `flowsint_network_prod` Docker network with alias `rudocs`, use
`http://rudocs:8002`. Configure the OCR service with `PROCESSING_MODE=memory`.

Create a local `docs-input/` directory and use the supplied read-only mounts:

```bash
mkdir -p docs-input
chmod 700 docs-input
docker compose -f docker-compose.prod.yml -f docker-compose.ocr.yml up -d --build
```

The environment variables may be set in the repository's `.env`. With no OCR
service configured, the rest of Flowsint runs normally; passport recognition
will report that the service is unavailable. Verify recognition using the
upstream anonymised sample and the opt-in tests below before using the adapter.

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
