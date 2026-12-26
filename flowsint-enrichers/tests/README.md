# flowsint-enrichers tests

Run from `flowsint-enrichers`:

```bash
AUTH_SECRET=test REDIS_URL=redis://127.0.0.1:6379/0 uv run python -m pytest tests -q
```

No network, Docker, databases or API keys are needed. A test that tries to
connect outside the machine fails. Tests in `integration/` are opt-in.

## Testing an enricher

Each registered enricher has `enrichers/test_<enricher name>.py`;
`test_coverage.py` fails otherwise. Near-identical enrichers can share a module
that lists their names in `COVERS`, as `test_dehashed.py` does.

Bugs found by a test are marked `xfail(strict=True)` with the issue number.
Once the bug is fixed the test fails until the mark is removed.

Fixtures from `conftest.py`:

- `make_enricher(cls, secrets, params)`: enricher with a fake vault, writing to `graph`;
- `http`: replies to `requests` and `safe_get` (`http.reply(...)`, `http.fail(...)`);
- `docker`: output of Docker based tools (`docker.reply(image, output)`; the output
  can be a function of the command);
- `graph`: `graph.nodes` and `graph.edges` the enricher wrote;
- `log_records`: `(level, message)` of every log call.

`run_pipeline(enricher, *values)` from `fakes.py` runs the same steps as
`Enricher.execute()`, but lets exceptions through.
See `test_phone_to_carrier.py` (HTTP) and `test_asn_to_cidrs.py` (Docker).
