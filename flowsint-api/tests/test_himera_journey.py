"""From a Himera report to what enrichers find by the data in it.

The whole way is the real one: the routes, the analysis, the import, the launch and
the tasks of the worker. Only the model and the services outside are scripted, see
stand/outside.py. Every step takes its input from the result of the previous one.
"""

import os
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

import pytest
from sqlalchemy.orm import sessionmaker

from flowsint_core.core.celery import celery
from flowsint_core.core.logger import Logger
from flowsint_himera.config import HimeraSettings
from tests.stand import graph as graphs
from tests.stand import outside

SUBJECT = "ПЕТРОВ ПЁТР СЕРГЕЕВИЧ (1985-04-03)"
NAMESAKE = "ПЕТРОВ ПЁТР СЕРГЕЕВИЧ [кандидат"
VK = "https://vk.com/id123456789"
# What the report says about its subject, checked by hand
FACTS = {
    (SUBJECT, "HAS_DOCUMENT", "passport 0000123456"),
    (SUBJECT, "HAS_IDENTIFIER", "INN 770123456703"),
    (SUBJECT, "HAS_IDENTIFIER", "SNILS 11223344595"),
    (SUBJECT, "HAS_PHONE", "+79990001122"),
    (SUBJECT, "HAS_PHONE", "+74950001122"),
    (SUBJECT, "HAS_PHONE", "+79165551234"),
    (SUBJECT, "HAS_EMAIL", outside.EMAIL),
    (SUBJECT, "HAS_USERNAME", outside.USERNAME),
    (SUBJECT, "HAS_SOCIAL_ACCOUNT", VK),
    (SUBJECT, "HAS_SOCIAL_ACCOUNT", "petrov_ps"),
    (SUBJECT, "WORKED_AT", "ООО ВЕКТОР"),
    ("petrov_ps", "SOCIAL_ACCOUNT_USES_USERNAME", outside.USERNAME),
}
# What the enrichers find by the email and the username of the report
FOUND = {
    (outside.EMAIL, "HAS_GRAVATAR"),
    (outside.EMAIL, "HAS_DOMAIN"),
    (outside.USERNAME, "HAS_SOCIAL_ACCOUNT"),
}

Edge = Tuple[str, str, str]


@pytest.fixture
def model():
    return outside.Model()


@pytest.fixture(
    params=[
        "memory",
        pytest.param(
            "neo4j",
            marks=pytest.mark.skipif(
                "NEO4J_TEST_URI" not in os.environ, reason="NEO4J_TEST_URI is not set"
            ),
        ),
    ]
)
def journey(request, monkeypatch, client, db_session, model, tmp_path):
    monkeypatch.setenv("FLOWSINT_FILES_DIR", str(tmp_path))
    monkeypatch.setenv("OPENROUTER_API_KEY", "invented-key")
    monkeypatch.setattr(
        HimeraSettings,
        "from_env",
        classmethod(lambda cls, env=None: HimeraSettings(backoff_base_s=0)),
    )
    outside.replace_outside(monkeypatch.setattr, model)
    open_graph = getattr(graphs, request.param)()
    monkeypatch.setattr(
        "flowsint_core.core.graph.service.Neo4jGraphRepository", open_graph
    )
    sessions = sessionmaker(bind=db_session.get_bind())
    for module in (
        "flowsint_himera.tasks",
        "flowsint_core.tasks.running",
        "flowsint_core.core.logger",
    ):
        monkeypatch.setattr(f"{module}.SessionLocal", sessions)
    for event in ("emit_event_task", "emit_status_event_task"):
        monkeypatch.setattr(
            f"flowsint_core.tasks.event.{event}.apply", lambda **kwargs: None
        )

    def run_at_once(name, args, kwargs, task_id):
        celery.tasks[name].apply(args=args, kwargs=kwargs, task_id=task_id)

    import flowsint_core.tasks.enricher  # noqa: F401  # registers the tasks
    import flowsint_himera.tasks  # noqa: F401

    monkeypatch.setattr(celery, "send_task", run_at_once)
    yield Journey(client)
    # What is not written yet would go to the database of the application
    Logger.flush()


class Journey:
    """What a user does in the interface, by the requests it makes."""

    def __init__(self, client: Any) -> None:
        self._client = client
        user = {"email": "analyst@example.com", "password": "invented-password-1"}
        self.request("POST", "/auth/register", json={**user, "username": "analyst"})
        token = self.request(
            "POST",
            "/auth/token",
            data={"username": user["email"], "password": user["password"]},
        )
        self._headers = {"Authorization": f"Bearer {token['access_token']}"}
        investigation = self.request(
            "POST", "/investigations/create", json={"name": "Case", "description": ""}
        )
        sketch = self.request(
            "POST",
            "/sketches/create",
            json={
                "title": "Report",
                "description": "",
                "investigation_id": investigation["id"],
            },
        )
        self.sketch_id = sketch["id"]

    _headers: Dict[str, str] = {}

    def request(self, method: str, path: str, **kwargs: Any) -> Any:
        response = self._client.request(
            method, f"/api{path}", headers=self._headers, **kwargs
        )
        assert response.status_code < 300, response.text
        return response.json()

    def analyze(self, **form: Any) -> Dict[str, Any]:
        path = f"/sketches/{self.sketch_id}/import/himera"
        report = ("report.pdf", outside.report_pdf(), "application/pdf")
        started = self.request("POST", path, files={"file": report}, data=form)
        analysis: Dict[str, Any] = self.request("GET", f"{path}/{started['id']}")
        return analysis

    def confirm(self, analysis: Dict[str, Any], **choice: Any) -> Dict[str, Any]:
        path = f"/sketches/{self.sketch_id}/import/himera/{analysis['id']}/execute"
        summary: Dict[str, Any] = self.request("POST", path, json=choice)
        return summary

    def graph(self) -> Dict[str, Any]:
        graph: Dict[str, Any] = self.request("GET", f"/sketches/{self.sketch_id}/graph")
        return graph

    def node(self, label: str, type_: str) -> Dict[str, Any]:
        """The one node with the label: nothing may be found twice."""
        [node] = [
            n
            for n in self.graph()["nds"]
            if (n["nodeLabel"], n["nodeType"].lower()) == (label, type_)
        ]
        return dict(node)

    def enrich(self, label: str, type_: str, enricher: str) -> Dict[str, Any]:
        """Launch it on a node of the graph and return the scan."""
        body = {
            "node_ids": [self.node(label, type_)["id"]],
            "sketch_id": self.sketch_id,
        }
        launched = self.request("POST", f"/enrichers/{enricher}/launch", json=body)
        scan: Dict[str, Any] = self.request("GET", f"/scans/{launched['id']}")
        return scan

    def edges(self) -> Set[Edge]:
        graph = self.graph()
        labels = {n["id"]: n["nodeLabel"] for n in graph["nds"]}
        found = [
            (labels[e["source"]], e["label"], labels[e["target"]]) for e in graph["rls"]
        ]
        return set(found)


def labels(journey: Journey, type_: str) -> List[str]:
    return sorted(
        n["nodeLabel"] for n in journey.graph()["nds"] if n["nodeType"].lower() == type_
    )


@pytest.fixture
def imported(journey):
    """The report is analyzed and what is found in it is in the graph."""
    journey.confirm(journey.analyze(), include_source_records=False)
    return journey


def test_report_becomes_a_graph_with_its_evidence(journey):
    analysis = journey.analyze()
    assert (analysis["status"], analysis["error"]) == ("completed", None)
    # Nothing is written before the user confirms
    assert journey.graph()["nds"] == []

    summary = journey.confirm(analysis, include_source_records=False)

    assert (summary["status"], summary["errors"]) == ("completed", [])
    assert journey.edges() == FACTS
    email = journey.node(outside.EMAIL, "email")["nodeProperties"]
    assert email["source"] == "himera"
    assert (email["himera_records"], email["himera_pages"]) == (["p03-01"], [3])
    evidence = [
        edge["properties"]
        for edge in journey.graph()["rls"]
        if edge["label"] == "HAS_EMAIL"
    ]
    assert [e["page_start"] for e in evidence] == [3]
    assert outside.EMAIL in evidence[0]["evidence"]


def test_records_of_the_report_are_linked_to_what_they_mention(journey):
    journey.confirm(journey.analyze(), include_source_records=True)

    sources = {
        source
        for source, label, to in journey.edges()
        if (label, to) == ("MENTIONS", VK)
    }
    [record] = sources
    assert "p03-01" in record


def test_what_is_found_in_the_report_leads_further(imported):
    before = imported.edges()

    gravatar = imported.enrich(outside.EMAIL, "email", "email_to_gravatar")
    domain = imported.enrich(outside.EMAIL, "email", "email_to_domain")
    accounts = imported.enrich(
        outside.USERNAME, "username", "username_to_socials_sherlock"
    )

    for scan in (gravatar, domain, accounts):
        assert (scan["status"], scan["error"]) == ("COMPLETED", None)
    # New facts continue the ones of the report, which are all in place
    assert before <= imported.edges()
    new = imported.edges() - before
    assert {(source, label) for source, label, _ in new} == FOUND
    assert labels(imported, "domain") == ["example.com"]
    assert {
        n["nodeProperties"]["profile_url"]
        for n in imported.graph()["nds"]
        if n["nodeType"] == "socialaccount"
    } >= {f"https://{site}/{outside.USERNAME}" for site in outside.SITES}
    # The email of the report has not lost its source
    email = imported.node(outside.EMAIL, "email")["nodeProperties"]
    assert (email["source"], email["himera_pages"]) == ("himera", [3])


def test_what_an_enricher_found_leads_further_as_well(imported):
    imported.enrich(outside.EMAIL, "email", "email_to_domain")
    before = imported.edges()

    scan = imported.enrich("example.com", "domain", "domain_to_ip")

    assert (scan["status"], scan["error"]) == ("COMPLETED", None)
    address = outside.ADDRESSES["example.com"]
    assert imported.edges() - before == {("example.com", "RESOLVES_TO", address)}


def test_reader_of_the_tutorial_gets_the_report_of_the_tests():
    tutorial = Path(__file__).resolve().parents[2] / "docs" / "tutorial"
    assert (tutorial / "demo-report.pdf").read_bytes() == outside.report_pdf()


def test_the_way_done_twice_gives_the_same_graph(journey):
    def go():
        analysis = journey.analyze()
        journey.confirm(analysis, include_source_records=True)
        journey.enrich(outside.EMAIL, "email", "email_to_gravatar")
        journey.enrich(outside.USERNAME, "username", "username_to_socials_sherlock")
        graph = journey.graph()
        return analysis["id"], len(graph["nds"]), len(graph["rls"]), journey.edges()

    assert go() == go()


def test_new_analysis_of_the_same_report_repeats_nothing(imported):
    before = len(imported.graph()["nds"]), len(imported.graph()["rls"])

    imported.confirm(imported.analyze(force="true"), include_source_records=False)

    assert (len(imported.graph()["nds"]), len(imported.graph()["rls"])) == before


def test_namesake_is_not_the_subject(imported):
    people = labels(imported, "individual")

    assert len(people) == 2 and SUBJECT in people
    [namesake] = [person for person in people if person != SUBJECT]
    assert namesake.startswith(NAMESAKE)
    # Neither the person nor what belongs to them is linked to the subject
    known = {to for source, _, to in imported.edges() if source == SUBJECT}
    strangers = {"+79160000000", outside.UNLUCKY_EMAIL, "passport 4500999888"}
    assert not known & {namesake, *strangers}


@pytest.mark.parametrize(
    "missing, types, relations",
    [
        (["Email"], {"email"}, {"HAS_EMAIL"}),
        (
            ["SocialAccount", "Username"],
            {"socialaccount", "username"},
            {"HAS_SOCIAL_ACCOUNT", "HAS_USERNAME", "SOCIAL_ACCOUNT_USES_USERNAME"},
        ),
    ],
)
def test_what_the_report_does_not_have_is_not_invented(
    journey, model, missing, types, relations
):
    model.without = missing

    analysis = journey.analyze()
    summary = journey.confirm(analysis, include_source_records=False)

    assert (analysis["status"], summary["errors"]) == ("completed", [])
    assert not {n["nodeType"] for n in journey.graph()["nds"]} & types
    assert journey.edges() == {f for f in FACTS if f[1] not in relations}


def test_failed_analysis_is_shown_and_leaves_no_graph(journey, model):
    from flowsint_himera.openrouter import OpenRouterHTTPError

    model.error = OpenRouterHTTPError(402, "no credits left")

    analysis = journey.analyze()

    assert analysis["status"] == "failed"
    assert "402" in analysis["error"]
    assert (analysis["result"], journey.graph()["nds"]) == (None, [])


def test_failed_enricher_is_not_a_success(imported):
    before = imported.edges()

    scan = imported.enrich(outside.UNLUCKY_EMAIL, "email", "email_to_gravatar")

    assert scan["status"] == "FAILED"
    assert "no network" in scan["error"]
    assert imported.edges() == before
