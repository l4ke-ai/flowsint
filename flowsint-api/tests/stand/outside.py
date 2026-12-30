"""The outside world of the stand: a scripted model and scripted services.

Everything of Flowsint is real, only what it asks is not. The report, the person in
it and every answer are invented, see docs/developers/e2e.md.
"""

import hashlib
import importlib.util
import json
import os
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

import requests

HIMERA_TESTS = Path(__file__).resolve().parents[3] / "flowsint-himera" / "tests"

EMAIL = "petrov.ps@example.com"
# The service does not answer about the email of the namesake
UNLUCKY_EMAIL = "p.petrov@example.org"
USERNAME = "petrov_ps"
SITES = ("forum.example", "photo.example")
# Addresses for documentation, nobody has them
ADDRESSES = {"example.com": "192.0.2.10", "example.org": "192.0.2.20"}


def load_fakes() -> Any:
    """The scripted model of the tests of flowsint-himera."""
    name = "himera_fakes"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, HIMERA_TESTS / "fakes.py")
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def report_pdf() -> bytes:
    pdf: bytes = load_fakes().synthetic_pdf()
    return pdf


class Model:
    """OpenRouter with a model that reads the report without mistakes.

    `without` are types of entities it does not find, as if the report had none.
    `error` is raised instead of an answer.
    """

    def __init__(self) -> None:
        self.without: Iterable[str] = ()
        self.error: Optional[Exception] = None
        self.delay_s = 0.0

    def client(self, *args: Any, **kwargs: Any) -> Any:
        fakes = load_fakes()
        records = fakes.perfect_records_handler()
        entities = fakes.perfect_entities_handler()

        def read_records(name: str, messages: List[Dict[str, Any]]) -> Any:
            return self.error or records(name, messages)

        def read_entities(name: str, messages: List[Dict[str, Any]]) -> Any:
            found = entities(name, messages)
            left = [e for e in found["entities"] if e["type"] not in self.without]
            ids = {e["entity_id"] for e in left}
            return {
                "entities": left,
                "relationships": [
                    r
                    for r in found["relationships"]
                    if {r["source_entity_id"], r["target_entity_id"]} <= ids
                ],
            }

        client = fakes.FakeOpenRouter(
            {"himera_records": read_records, "himera_entities": read_entities},
            delay_s=self.delay_s,
        )
        client.get_balance = self._balance
        return client

    @staticmethod
    async def _balance() -> Any:
        from flowsint_himera.openrouter import Balance

        return Balance(remaining_usd=4.2, total_usage=0.8, total_credits=5.0)


def _answer(url: str, status: int, body: Any = None) -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response.url = url
    response.encoding = "utf-8"
    response._content = json.dumps(body).encode() if body is not None else b""
    response._content_consumed = True  # type: ignore[attr-defined]
    return response


def _md5(email: str) -> str:
    return hashlib.md5(email.encode()).hexdigest()


def answer_http(request: requests.PreparedRequest) -> requests.Response:
    """Gravatar knows one email. Nothing else is available."""
    url = request.url or ""
    if url.startswith("https://www.gravatar.com/") and _md5(UNLUCKY_EMAIL) not in url:
        if _md5(EMAIL) not in url:
            return _answer(url, 404)
        if "/avatar/" in url:
            return _answer(url, 200)
        profile = {"displayName": "Пётр П.", "currentLocation": "Тверь"}
        return _answer(url, 200, {"entry": [profile]})
    raise requests.ConnectionError(f"the stand has no network: {url}")


def run_sherlock(command: List[str]) -> subprocess.CompletedProcess:
    username, report = command[1], command[command.index("-o") + 1]
    found = SITES if username == USERNAME else ()
    Path(report).write_text(
        "".join(f"https://{site}/{username}\n" for site in found), encoding="utf-8"
    )
    return subprocess.CompletedProcess(command, 0, "", "")


def find_address(host: str) -> str:
    if host in ADDRESSES:
        return ADDRESSES[host]
    raise socket.gaierror(socket.EAI_NONAME, f"the stand does not know {host}")


def replace_outside(replace: Callable[[str, Any], None], model: Model) -> None:
    """`replace(path, value)` is monkeypatch.setattr or its like."""
    real_run = subprocess.run

    def run(command: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(command, list) and command[:1] == ["sherlock"]:
            return run_sherlock(command)
        return real_run(command, *args, **kwargs)

    os.environ.setdefault("OPENROUTER_API_KEY", "invented-key")
    replace("flowsint_himera.openrouter.OpenRouterClient", model.client)
    replace(
        "requests.adapters.HTTPAdapter.send",
        lambda self, request, **kwargs: answer_http(request),
    )
    replace("subprocess.run", run)
    replace("socket.gethostbyname", find_address)
