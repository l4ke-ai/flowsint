"""The stand: the real API and a real worker, with a scripted world outside.

    cd flowsint-api && uv run python -m tests.stand

It needs only Redis. PostgreSQL is replaced by SQLite in a temporary file, Neo4j by
a graph in memory (or NEO4J_TEST_URI is used). Everything is gone when it stops.
See docs/developers/e2e.md.
"""

import os
import signal
import sys
import tempfile
from pathlib import Path

PORT = int(os.environ.get("STAND_PORT", "5051"))


def main() -> None:
    # Leave the usual way when stopped, for the temporary files to be deleted
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    directory = tempfile.TemporaryDirectory(prefix="flowsint-stand-")
    # Before anything of Flowsint is imported, a .env file must not win
    os.environ.update(
        AUTH_SECRET="the-stand-has-no-secrets",
        REDIS_URL=os.environ.get("STAND_REDIS_URL", "redis://127.0.0.1:6379/9"),
        DATABASE_URL=f"sqlite:///{directory.name}/stand.db",
        MASTER_VAULT_KEY_V1="base64:qnHTmwYb+uoygIw9MsRMY22vS5YPchY+QOi/E79GAvM=",
        FLOWSINT_FILES_DIR=str(Path(directory.name) / "files"),
        OPENROUTER_API_KEY="invented-key",
        LLM_PROVIDER="mistral",
    )

    from pkgutil import resolve_name

    import uvicorn
    from celery.contrib.testing.worker import start_worker

    from flowsint_core.core.celery import celery
    from flowsint_core.core.models import Base
    from flowsint_core.core.postgre_db import engine

    from . import graph, outside

    def replace(path: str, value: object) -> None:
        owner, name = path.rsplit(".", 1)
        setattr(resolve_name(owner), name, value)

    Base.metadata.create_all(engine)
    model = outside.Model()
    # Long enough to see the progress of the analysis
    model.delay_s = float(os.environ.get("STAND_MODEL_DELAY", "0.5"))
    outside.replace_outside(replace, model)
    repositories = graph.neo4j() if "NEO4J_TEST_URI" in os.environ else graph.memory()
    replace("flowsint_core.core.graph.service.Neo4jGraphRepository", repositories)

    from app.main import app

    celery.control.purge()
    with start_worker(
        celery, pool="threads", concurrency=4, perform_ping_check=False, loglevel="INFO"
    ):
        uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
