# flowsint-core
The repository containing the core components for flowsint.

It contains:
- Celery tasks
- Authentication
- NEO4J database connectors
- POSTGRESQL database connectors
- Enricher base class
- Enricher orchestrator
- Contract of the enricher registry (the registry itself is in flowsint-enrichers)
- Encrypted vault

## Testing

```bash
uv run pytest
```

> ⚠️ 🚧 Work in progress !.
