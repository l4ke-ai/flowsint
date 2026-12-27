"""People, companies and records are invented; the answers have the shape of yente 5.6."""

import json

import pytest
import requests

from flowsint_core.core.enums import EventLevel
from flowsint_enrichers.individual.to_opensanctions import IndividualToOpenSanctions
from flowsint_enrichers.opensanctions import PUBLIC_API, iso_date
from flowsint_enrichers.organization.to_opensanctions import (
    OrganizationToOpenSanctions,
)
from flowsint_types.individual import Individual
from flowsint_types.organization import Organization
from tests.fakes import run_pipeline

COVERS = ["individual_to_opensanctions", "organization_to_opensanctions"]
SERVER = "http://yente:8000"
NAME = "Выдуманный Пётр Иванович"
KEY = "invented-key-0001"


def candidate(number=1, reasons=("name_match",), topics=("sanction",), **properties):
    return {
        "id": f"inv-{number}",
        "caption": NAME,
        "schema": "Person",
        "properties": {"name": [NAME], "topics": list(topics), **properties},
        "datasets": ["inv_sanctions"],
        "last_change": "2026-06-01T00:00:00",
        "score": 1.0,
        "match": True,
        "explanations": {
            "name_match": {"score": 0.0},
            **{reason: {"score": 1.0} for reason in reasons},
        },
    }


@pytest.fixture
def server(http, monkeypatch):
    monkeypatch.setenv("YENTE_URL", SERVER + "/")

    def answer(*candidates, total=None, used=None, url=SERVER):
        query = {"properties": used if used is not None else {"name": [NAME]}}
        total = {"value": len(candidates) if total is None else total}
        q = {"status": 200, "results": candidates, "total": total, "query": query}
        http.reply(url, json={"responses": {"q": q}})
        return http

    return answer


@pytest.fixture
def people(make_enricher):
    return lambda secrets=None, **params: make_enricher(
        IndividualToOpenSanctions, secrets, params
    )


def sent(http):
    return json.loads(http.requests[-1].body)["queries"]["q"]


@pytest.mark.asyncio
async def test_a_record_is_a_separate_node(server, people, graph):
    server(candidate(country=["ru"], sourceUrl=["https://example.com/1"]))

    [record] = await run_pipeline(people(), Individual(full_name=NAME))

    assert (
        record.model_dump(exclude_none=True).items()
        >= {
            "record_key": "opensanctions:inv-1",
            "source_name": "inv_sanctions",
            "category": ["Санкции"],
            "matched_by": ["имя"],
            "name_match_only": True,
            "fields": [f"Имена: {NAME}", "Страна: ru"],
            "source_urls": ["https://example.com/1"],
            "last_change": "2026-06-01T00:00:00",
        }.items()
    )
    assert graph.edges == [(NAME, "POSSIBLE_MATCH", NAME)]
    person, _ = graph.nodes
    # Nothing of the record is written to the person
    assert not hasattr(person, "category")


@pytest.mark.asyncio
async def test_what_is_sent_about_a_person(server, people):
    http = server()
    person = Individual(
        last_name="Выдуманный",
        first_name="Пётр",
        birth_date="02.01.1970",
        tax_id="500100732259",
        passport_number="0000 000000",
        aliases=["Петя"],
    )

    await run_pipeline(people(dataset="sanctions"), person)

    assert http.requests[-1].url.startswith(f"{SERVER}/match/sanctions?")
    assert sent(http) == {
        "schema": "Person",
        "properties": {
            "name": ["Выдуманный Пётр"],
            "alias": ["Петя"],
            "birthDate": ["1970-01-02"],
            "innCode": ["500100732259"],
        },
    }


@pytest.mark.asyncio
async def test_what_is_sent_about_a_company(server, make_enricher):
    http = server()
    company = Organization(name="ООО «Выдумка»", inn="7700000009")

    await run_pipeline(make_enricher(OrganizationToOpenSanctions), company)

    assert sent(http) == {
        "schema": "Company",
        "properties": {"name": ["ООО «Выдумка»"], "innCode": ["7700000009"]},
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "born, record, matched",
    [
        ("1970-01-02", ["1970-01-02"], ["имя", "дата рождения"]),
        ("1970-01-02", ["1970"], ["имя", "год рождения"]),
        ("1970", ["1970-01-02"], ["имя", "год рождения"]),
        ("1971", ["1970"], ["имя"]),
    ],
)
async def test_what_has_matched(server, people, born, record, matched):
    server(candidate(birthDate=record))

    person = Individual(full_name=NAME, birth_date=born)
    [found] = await run_pipeline(people(), person)

    assert found.matched_by == matched
    assert found.name_match_only == (matched == ["имя"])


@pytest.mark.asyncio
async def test_a_number_without_the_name(server, people):
    server(candidate(reasons=["inn_code_match"]))

    [found] = await run_pipeline(people(), Individual(full_name="Другой Человек"))

    assert (found.matched_by, found.name_match_only) == (["ИНН"], False)


@pytest.mark.asyncio
async def test_kinds_of_records_are_not_mixed(server, people):
    server(candidate(1, topics=["role.pep"]), candidate(2, topics=["new.topic"]))

    first, second = await run_pipeline(people(), Individual(full_name=NAME))

    assert first.category == ["Публичное должностное лицо"]
    assert second.category == ["new.topic"]


@pytest.mark.asyncio
async def test_ignored_number_is_reported_without_its_value(
    server, people, log_records
):
    server(used={"name": [NAME]})

    await run_pipeline(people(), Individual(full_name=NAME, tax_id="111111111111"))

    log = str(log_records)
    assert "the value looks wrong: ИНН" in log
    assert "111111111111" not in log


@pytest.mark.asyncio
async def test_more_matches_than_shown(server, people, log_records):
    server(candidate(), total=12)

    await run_pipeline(people(), Individual(full_name=NAME))

    assert "12 matches, only the first 1" in str(log_records)


@pytest.mark.asyncio
async def test_no_matches_is_a_success(server, people, graph):
    server()
    enricher = people()

    assert await enricher.execute([{"full_name": NAME}]) == []
    assert enricher.outcome == EventLevel.COMPLETED
    assert graph.nodes == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status, reason",
    [
        (404, "no dataset 'default'"),
        (401, "refused the key"),
        (429, "HTTP 429"),
        (500, "HTTP 500"),
        (302, "HTTP 302"),
    ],
)
async def test_errors_fail_the_scan(http, monkeypatch, people, status, reason):
    monkeypatch.setenv("YENTE_URL", SERVER)
    http.reply(SERVER, status=status)
    enricher = people()

    await enricher.execute([{"full_name": NAME}])

    assert enricher.outcome == EventLevel.FAILED
    assert reason in enricher.errors[0]
    assert NAME not in enricher.errors[0]


@pytest.mark.asyncio
async def test_server_that_does_not_answer(http, monkeypatch, people):
    monkeypatch.setenv("YENTE_URL", SERVER)
    http.fail(SERVER, requests.ReadTimeout)
    enricher = people()

    await enricher.execute([{"full_name": NAME}])

    assert enricher.outcome == EventLevel.FAILED


@pytest.mark.asyncio
async def test_public_service_needs_a_key(server, people, monkeypatch):
    monkeypatch.delenv("YENTE_URL", raising=False)
    enricher = people()
    await enricher.execute([{"full_name": NAME}])
    assert "set YENTE_URL" in enricher.errors[0]

    http = server(url=PUBLIC_API)
    monkeypatch.delenv("YENTE_URL", raising=False)
    await run_pipeline(
        people({"OPENSANCTIONS_API_KEY": KEY}), Individual(full_name=NAME)
    )
    assert http.requests[-1].headers["Authorization"] == f"ApiKey {KEY}"


@pytest.mark.asyncio
async def test_key_is_not_sent_to_another_server(server, people):
    http = server()

    await run_pipeline(
        people({"OPENSANCTIONS_API_KEY": KEY}), Individual(full_name=NAME)
    )

    assert "Authorization" not in http.requests[-1].headers


@pytest.mark.asyncio
async def test_dataset_is_a_name(server, people):
    enricher = people(dataset="../healthz")

    await enricher.execute([{"full_name": NAME}])

    assert "dataset must be a name" in enricher.errors[0]


def test_dates():
    assert [iso_date(v) for v in ("02.01.1970", " 1970 ", "", None)] == [
        "1970-01-02",
        "1970",
        None,
        None,
    ]
