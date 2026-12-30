# Russian passport scan enricher (`file_to_ru_passport`)

Reads a scan or photo of a Russian internal passport and adds the person to the
graph. Recognition is done by a **local** [RussianDocsOCR](https://github.com/protei300/RussianDocsOCR)
service; nothing leaves the host.

All examples use the anonymised samples shipped with RussianDocsOCR. Never commit
real passport scans, and never put real field values into tests or logs.

## What it does

- Input: a `File` node (`.jpg`, `.jpeg`, `.png`, up to 15 MB) whose scan is [uploaded](file-metadata-enricher.md#uploaded-files) or lies in `RUDOCS_INPUT_DIR`.
- Posts the scan to `POST /api/v1/recognize`; only recognised text fields come back (no images requested).
- Drops fields below `min_confidence` (default `0.6`). Weak fields are dropped, never guessed.
- Checks the number against the [machine-readable zone](#check-of-the-number).
- Documents that are not a passport (driving licence, SNILS, ...) produce nothing.
- Output in the sketch:
  - `Individual` (name, birth date, gender),
  - `Identifier` with `scheme=passport_ru`, `country=RU` (series + number), unless the check found it wrong,
  - `Individual -[EXTRACTED_FROM]-> File` and `Individual -[HAS_IDENTIFIER]-> Identifier`.
- The scan is not stored. Logs carry only the document type and counts, never field values.

## Check of the number

Passports issued since 1 July 2011 repeat the number at the bottom of the photo page, in a line with check
digits (layout: FMS order No. 279 of 30.06.2011). The service returns this line, the enricher compares:

| The zone | The number | Message in the log of the sketch |
|---|---|---|
| All check digits match, same number | added | matches the machine-readable zone |
| All check digits match, another number | **not added** | NOT added, copy it from the scan |
| Absent, not read, or a check digit does not match | added | compare the number with the scan |

A mismatched number is not replaced with the one from the zone: a person decides. Any single wrong digit in the
zone is caught; two wrong digits pass in about one case of ten, so the zone alone confirms nothing.

Tried on 30.12.2026 with RussianDocsOCR 4.13.0 on its one invented passport, `synth_01_INTPASSPORT_2011`,
rotated, blurred and compressed in 75 random ways: 62 numbers confirmed, all of them right; 1 misread number
found and not added; 2 right numbers left unchecked; in 10 the service gave no number. This is one document in
many photos, so the share on real passports is still unknown.

## Quality

Measured on 27.12.2026 with RussianDocsOCR 4.13.0 on the 100 invented passports of
[MIDV-2020](https://arxiv.org/abs/2107.00396), `min_confidence` 0.6. Share of documents where the field is right:

| Field | Original images | Scans | Phone photos |
|---|---|---|---|
| Surname | 1.00 | 1.00 | 0.90 |
| Name | 1.00 | 1.00 | 0.93 |
| Patronymic | 1.00 | 1.00 | 0.91 |
| Birth date | 1.00 | 1.00 | 0.93 |
| Gender | 1.00 | 1.00 | 0.94 |
| **Series and number** | **0.54** | **0.61** | **0.63** |

> [!WARNING]
> **Compare the number with the scan unless the log says it matches the machine-readable zone.** The digit 1 is often read as 4, most of all as the third digit of
> the series, and the service is as confident as in a right number. On scans this is the only mistake. The numbers
> of MIDV-2020 are printed in a font that may differ from real passports, so on them the share can be different. The table was measured before the check of the number.

Four photos of 100 were not taken for a passport. The others are taken in low light, at an angle, with glare or on
a busy background. How to repeat: [`scripts/passport-quality`](../scripts/passport-quality/README.md).

## Configuration

| Variable | Where | Meaning |
|---|---|---|
| `RUDOCS_URL` | api, celery | Service URL, default `http://rudocs:8002`. Environment only: a user-editable param would be an SSRF primitive. |
| `RUDOCS_API_KEY` | api, celery (or Vault secret of the same name) | `X-API-Key` of the service. |
| `RUDOCS_INPUT_DIR` | api, celery | Directory of the scans that are not uploaded, default `/data/docs`. Other paths are rejected. |

Param `min_confidence` (0–1) is set per run in the UI.

## Running the service

`docker-compose.rudocs.yml` adds the `rudocs` service and gives api and celery read-only
access to the directory with scans. It publishes no port. From the root of the repository:

```bash
make check-env   # creates .env if there is none
printf 'RUDOCS_API_KEY=%s\nRUDOCS_JWT_SECRET=%s\n' "$(openssl rand -hex 16)" "$(openssl rand -hex 16)" >> .env
mkdir -m 700 docs-input
setfacl -m u:1001:rx,d:u:1001:r docs-input   # the user of api and celery, the default is for new files
docker compose -f docker-compose.prod.yml -f docker-compose.rudocs.yml up -d --build
```

Put the scans in `docs-input/`, or set `RUDOCS_DOCS_DIR` in `.env` to another directory. Without
both `-f` files a later `up` starts api and celery without the service.

The image is built from RussianDocsOCR 4.13.0, which Docker downloads from GitHub (Docker Compose
2.17 or later). Its own Dockerfile does not work: the `.dockerignore` omits `ocr_postprocessing/`,
and `Pillow==13.0.0` has no wheel for the Python 3.10 base image. `rudocs/Dockerfile` uses
Python 3.12 with the upstream pins unchanged, CPU only, no web UI. The models (~418 MB) are
downloaded and checksum-verified at build time.

`/health` answers `ok` even when the models failed to load; the real check is a
`/api/v1/recognize` call (503 "runtime is not ready" means the models are unreadable).

Passport scans are personal data and biometrics (the photo). Keep them only in
`docs-input/` (git-ignored, closed to other users) and read [SECURITY.md](https://github.com/protei300/RussianDocsOCR/blob/main/SECURITY.md) of RussianDocsOCR before use.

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
