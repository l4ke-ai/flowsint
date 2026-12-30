"""Pytest configuration for flowsint-himera tests."""

import os

# Required when flowsint-core is imported, nothing connects
os.environ.setdefault("AUTH_SECRET", "test-secret-please-ignore")
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:6379/0")
