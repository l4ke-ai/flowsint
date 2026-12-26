import socket

import pytest

from flowsint_core.core.logger import LoggerSingleton
from tests.fakes import FakeDocker, FakeGraph, FakeHttp, FakeMcp, FakeVault
from tests.logger import TestLogger

PUBLIC_IP = "93.184.216.34"


@pytest.fixture(autouse=True)
def setup_test_environment(monkeypatch):
    """Set up test environment variables.

    Dummy Neo4j credentials: the Neo4jConnection singleton requires them
    at construction, but driver creation is lazy — nothing connects.
    Without these, tests silently depend on the developer's local .env.
    """
    monkeypatch.setenv("NEO4J_URI_BOLT", "bolt://127.0.0.1:7687")
    monkeypatch.setenv("NEO4J_USERNAME", "neo4j")
    monkeypatch.setenv("NEO4J_PASSWORD", "test-password")
    monkeypatch.delenv("SSRF_ALLOWED_PRIVATE_HOSTS", raising=False)


@pytest.fixture(autouse=True)
def mock_logger(monkeypatch):
    """Automatically replace the production Logger with TestLogger for all tests."""
    monkeypatch.setattr("flowsint_core.core.logger.Logger", TestLogger)
    # Mock the emit_event_task to do nothing
    monkeypatch.setattr(
        "flowsint_core.core.logger.emit_event_task.delay", lambda *args, **kwargs: None
    )


@pytest.fixture(autouse=True)
def log_records(monkeypatch):
    """Record (level, message) of every log call.

    Enrichers bind the real Logger at import, so replacing the name in
    flowsint_core (above) does not reach them: without this they write to
    whatever PostgreSQL and Redis the environment points at.
    """
    records = []
    lost = []  # Without a sketch id the user never sees the message

    def record(self, log_id, sketch_id, level, content):
        # A bare string would be lost: an event must be a dict.
        message = content["message"]
        records.append((level.value, message))
        if sketch_id == "None":
            lost.append(message)

    logger = "flowsint_core.core.logger.LoggerSingleton."
    monkeypatch.setattr(
        logger + "_emit_event",
        record,
    )
    monkeypatch.setattr(logger + "_flush_batch", lambda self, force=False: None)
    monkeypatch.setattr(
        "flowsint_core.tasks.event.emit_status_event_task.apply",
        lambda *args, **kwargs: None,
    )
    yield records
    # Otherwise the batch worker sends them to PostgreSQL after the test.
    LoggerSingleton()._log_queue.queue.clear()
    assert not lost


@pytest.fixture(autouse=True)
def offline(request, monkeypatch):
    """Refuse connections that leave the machine and the Docker socket.

    Enrichers swallow exceptions, so attempts are also collected and fail the
    test at teardown. Host names resolve to a public address, which lets the
    SSRF guard pass without DNS. Opt-in integration tests are left alone.
    """
    attempts: list[str] = []
    if request.path.parent.name == "integration":
        yield attempts
        return

    real_getaddrinfo, real_connect = socket.getaddrinfo, socket.socket.connect

    def is_local(host):
        return host in (None, "", "localhost", "::1") or str(host).startswith("127.")

    def getaddrinfo(host, port, *args, **kwargs):
        try:
            socket.inet_pton(
                socket.AF_INET6 if ":" in str(host) else socket.AF_INET, host
            )
            literal = True
        except (OSError, TypeError):
            literal = False
        target = host if literal or is_local(host) else PUBLIC_IP
        return real_getaddrinfo(target, port, *args, **kwargs)

    def connect(self, address):
        if isinstance(address, tuple) and is_local(address[0]):
            return real_connect(self, address)
        attempts.append(f"connect {address}")
        raise OSError(f"network is disabled in tests: {address}")

    def guarded(real_lookup):
        def lookup(host):
            if is_local(host):  # http.server looks up its own address
                return real_lookup(host)
            attempts.append(f"DNS lookup {host}")
            raise socket.gaierror(f"DNS is disabled in tests: {host}")

        return lookup

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(socket.socket, "connect", connect)
    for name in ("gethostbyname", "gethostbyname_ex", "gethostbyaddr"):
        monkeypatch.setattr(socket, name, guarded(getattr(socket, name)))
    yield attempts
    assert not attempts, f"test reached outside: {attempts}"


@pytest.fixture
def http(monkeypatch, offline):
    fake = FakeHttp(offline)
    monkeypatch.setattr(
        "requests.adapters.HTTPAdapter.send",
        lambda self, request, **kwargs: fake.send(request),
    )
    return fake


@pytest.fixture
def docker(monkeypatch, offline):
    fake = FakeDocker(offline)
    monkeypatch.setattr("tools.dockertool.from_env", lambda: fake)
    return fake


@pytest.fixture
def mcp():
    fake = FakeMcp()
    fake.url = fake.start()
    yield fake
    fake.stop()


@pytest.fixture
def graph():
    return FakeGraph()


@pytest.fixture
def make_enricher(graph):
    """Build an enricher writing to `graph`, with `secrets` in its vault."""

    def make(cls, secrets=None, params=None):
        enricher = cls(
            sketch_id="s", scan_id="t", vault=FakeVault(secrets or {}), params=params
        )
        # Not every enricher's constructor takes graph_service.
        enricher._graph_service = graph
        return enricher

    return make
