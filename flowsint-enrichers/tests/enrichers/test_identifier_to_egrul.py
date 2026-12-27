"""All companies, people and numbers here are invented."""

from datetime import date, timedelta
from typing import Any

import pytest

from flowsint_core.core.enums import EventLevel
from flowsint_core.core.mcp_client import (
    McpBadResponseError,
    McpNotConfiguredError,
    McpUnavailableError,
)
from flowsint_enrichers.identifier.to_egrul import EgrulError, IdentifierToEgrul
from flowsint_types.identifier import Identifier
from tests.fakes import failures, run_pipeline

INN, OGRN = "7700000001", "1027700000001"
PERSON_INN, OGRNIP = "770000000002", "304770000000002"
TODAY = date.today().isoformat()

COMPANY: dict[str, Any] = {
    "inn": INN,
    "ogrn": OGRN,
    "kpp": "770001001",
    "name_short": 'ООО "ВЫДУМКА"',
    "name_full": 'ОБЩЕСТВО "ВЫДУМКА"',
    "status": "active",
    "registered_at": "2002-08-16",
    "liquidated_at": None,
    "address_legal": "г. Москва, ул. Несуществующая, д. 1",
    "okved_main": {"code": "62.01", "description": "Разработка ПО"},
    "director": {"fio": "ВЫДУМАННЫЙ ДИРЕКТОР", "position": "Директор"},
    "founders": [],
    "authorized_capital": 10000.0,
    "source": "opendata",
    "source_date": TODAY,
    "fetched_at": "2026-12-01T00:00:00Z",
}
TRADER: dict[str, Any] = {
    "inn": PERSON_INN,
    "ogrnip": OGRNIP,
    "fio": "ВЫДУМАННЫЙ ПЕТР",
    "status": "closed",
    "registered_at": "2004-01-01",
    "closed_at": "2020-02-03",
    "okved_main": None,
    "source": "opendata",
    "source_date": TODAY,
    "fetched_at": "2026-12-01T00:00:00Z",
}


def error(code):
    return {"error": True, "code": code, "message": f"сообщение про {INN}"}


def ping(companies=1, traders=1, hosted=False):
    counts = {"companies": companies, "individual_entrepreneurs": traders}
    return {"ok": True, "hosted_mode": hosted, "counts": counts}


@pytest.fixture
def egrul(mcp, monkeypatch):
    monkeypatch.setenv("MCP_SERVERS", f"egrul={mcp.url}")
    return mcp


@pytest.mark.asyncio
async def test_a_company_with_its_numbers(egrul, graph, make_enricher):
    egrul.reply("search_by_inn", "inn", COMPANY)
    source = Identifier(value=INN, scheme="inn")
    [org] = await run_pipeline(make_enricher(IdentifierToEgrul), source)

    assert egrul.calls == [("search_by_inn", {"inn": INN})]
    assert org.nodeLabel == 'ООО "ВЫДУМКА"'
    assert org.compute_key() == f"ogrn:{OGRN}"
    stored = org.model_dump(exclude_none=True)
    assert (
        stored.items()
        >= {
            "inn": INN,
            "ogrn": OGRN,
            "kpp": "770001001",
            "full_name": 'ОБЩЕСТВО "ВЫДУМКА"',
            "status": "active",
            "registered_at": "2002-08-16",
            "legal_address": "г. Москва, ул. Несуществующая, д. 1",
            "main_activity": "62.01 Разработка ПО",
            "authorized_capital": 10000.0,
            "registry": "ЕГРЮЛ",
            "data_source": "opendata",
            "source_date": TODAY,
        }.items()
    )
    assert "closed_at" not in stored
    assert {type(node).__name__ for node in graph.nodes} == {
        "Organization",
        "Identifier",
        "Individual",
    }
    assert set(graph.edges) == {
        (org.nodeLabel, "ORGANIZATION_HAS_IDENTIFIER", f"INN {INN}"),
        (org.nodeLabel, "ORGANIZATION_HAS_IDENTIFIER", f"OGRN {OGRN}"),
        (org.nodeLabel, "HAS_LEADER", "ВЫДУМАННЫЙ ДИРЕКТОР"),
    }


@pytest.mark.parametrize("scheme", ["ogrn", "OGRNIP", "other", None])
@pytest.mark.asyncio
async def test_a_sole_trader_by_ogrnip(egrul, graph, make_enricher, scheme):
    egrul.reply("search_by_ogrn", "ogrn", TRADER)
    source = Identifier(value="304 770000000002", scheme=scheme)
    [org] = await run_pipeline(make_enricher(IdentifierToEgrul), source)

    assert egrul.calls == [("search_by_ogrn", {"ogrn": OGRNIP})]
    assert org.name == "ИП ВЫДУМАННЫЙ ПЕТР"
    assert org.registry == "ЕГРИП"
    assert org.closed_at == "2020-02-03"
    assert org.compute_key() == f"ogrn:{OGRNIP}"
    # The number searched for is not added a second time
    assert [to for _, _, to in graph.edges] == [source.nodeLabel, f"INN {PERSON_INN}"]


@pytest.mark.asyncio
async def test_a_second_run_gives_the_same_nodes(egrul, graph, make_enricher):
    egrul.reply("search_by_inn", "inn", COMPANY)
    for _ in range(2):
        source = Identifier(value=INN, scheme="inn")
        await run_pipeline(make_enricher(IdentifierToEgrul), source)
    keys = [
        (type(node).__name__, node.nodeKey or node.compute_key())
        for node in graph.nodes
    ]
    assert len(keys) == 8
    assert len(set(keys)) == 4


@pytest.mark.asyncio
async def test_a_number_that_is_not_in_the_extract(
    egrul, graph, make_enricher, log_records
):
    egrul.reply("search_by_inn", "inn", error("not_found"))
    egrul.reply("ping", "", ping())
    enricher = make_enricher(IdentifierToEgrul)
    assert await enricher.execute([Identifier(value=INN, scheme="inn")]) == []
    assert enricher.outcome == EventLevel.COMPLETED
    assert any("not in the extract" in message for _, message in log_records)
    assert graph.nodes == []


@pytest.mark.asyncio
async def test_an_empty_registry_is_not_a_missing_company(egrul, make_enricher):
    egrul.reply("search_by_inn", "inn", error("not_found"))
    egrul.reply("ping", "", ping(companies=1, traders=0))
    enricher = make_enricher(IdentifierToEgrul)
    with pytest.raises(EgrulError, match="has no data"):
        await run_pipeline(enricher, Identifier(value=PERSON_INN, scheme="inn"))


@pytest.mark.asyncio
async def test_a_hosted_server_has_no_extract_of_its_own(egrul, make_enricher):
    egrul.reply("search_by_inn", "inn", error("not_found"))
    egrul.reply("ping", "", ping(0, 0, hosted=True))
    source = Identifier(value=INN, scheme="inn")
    assert await run_pipeline(make_enricher(IdentifierToEgrul), source) == []


@pytest.mark.parametrize("code", ["invalid_input", "rate_limit", "auth_required"])
@pytest.mark.asyncio
async def test_an_error_of_the_registry_fails_the_run(
    egrul, make_enricher, log_records, code
):
    egrul.reply("search_by_inn", "inn", error(code))
    enricher = make_enricher(IdentifierToEgrul)
    await enricher.execute([Identifier(value=INN, scheme="inn")])
    assert enricher.outcome == EventLevel.FAILED
    assert any(code in message for message in failures(log_records))


@pytest.mark.asyncio
async def test_an_incomplete_card_fails_the_run(egrul, make_enricher):
    egrul.reply("search_by_inn", "inn", {**COMPANY, "ogrn": ""})
    source = Identifier(value=INN, scheme="inn")
    with pytest.raises(McpBadResponseError):
        await run_pipeline(make_enricher(IdentifierToEgrul), source)


@pytest.mark.parametrize(
    ("value", "scheme"),
    [
        ("77000000012", "snils"),
        (INN, "bank_card"),
        ("12345", "inn"),
        ("77000А0001", None),
    ],
)
@pytest.mark.asyncio
async def test_other_numbers_are_not_sent(egrul, make_enricher, value, scheme):
    with pytest.raises(EgrulError, match="only INN"):
        await run_pipeline(
            make_enricher(IdentifierToEgrul), Identifier(value=value, scheme=scheme)
        )
    assert egrul.calls == []


@pytest.mark.parametrize(("age", "warned"), [(90, False), (91, True)])
@pytest.mark.asyncio
async def test_an_old_extract_is_pointed_out(
    egrul, make_enricher, log_records, age, warned
):
    day = (date.today() - timedelta(days=age)).isoformat()
    egrul.reply("search_by_inn", "inn", {**COMPANY, "source_date": day})
    source = Identifier(value=INN, scheme="inn")
    [org] = await run_pipeline(make_enricher(IdentifierToEgrul), source)
    assert org.source_date == day
    assert any("extract is old" in message for _, message in log_records) == warned


@pytest.mark.asyncio
async def test_no_server(monkeypatch, make_enricher):
    source = Identifier(value=INN, scheme="inn")
    monkeypatch.setenv("MCP_SERVERS", "")
    with pytest.raises(McpNotConfiguredError):
        await run_pipeline(make_enricher(IdentifierToEgrul), source)
    monkeypatch.setenv("MCP_SERVERS", "egrul=http://127.0.0.1:9/mcp")
    with pytest.raises(McpUnavailableError):
        await run_pipeline(make_enricher(IdentifierToEgrul), source)


FOUNDER_INN, PARENT_INN = "770000000099", "7700000088"
WITH_PEOPLE: dict[str, Any] = {
    **COMPANY,
    "director": {
        "fio": "ВЫДУМАННЫЙ ПЕТР",
        "position": "Директор",
        "inn": FOUNDER_INN,
    },
    "founders": [
        {
            "type": "person",
            "name": "ВЫДУМАННЫЙ ПЕТР",
            "inn": FOUNDER_INN,
            "share_percent": 33.5,
        },
        {"type": "person", "name": "НИКТО АННА", "inn": None, "share_percent": 0},
        {
            "type": "legal",
            "name": "АО ПРИДУМКА",
            "inn": PARENT_INN,
            "share_percent": 50,
        },
        {
            "type": "legal",
            "name": "FICTION LTD",
            "inn": None,
            "share_percent": 16.5,
        },
    ],
}


@pytest.mark.asyncio
async def test_the_director_and_the_founders(egrul, graph, make_enricher):
    egrul.reply("search_by_inn", "inn", WITH_PEOPLE)
    source = Identifier(value=INN, scheme="inn")
    [org] = await run_pipeline(make_enricher(IdentifierToEgrul), source)

    assert org.director == "ВЫДУМАННЫЙ ПЕТР, Директор"
    # The server gives 0 for a share it does not know: it is not shown as 0%
    assert org.founders == [
        "ВЫДУМАННЫЙ ПЕТР, 33.5%",
        "НИКТО АННА",
        "АО ПРИДУМКА, 50%",
        "FICTION LTD, 16.5%",
    ]
    name = org.nodeLabel
    edges = [edge for edge in graph.edges if edge[2] != f"OGRN {OGRN}"]
    assert set(edges) == {
        (name, "ORGANIZATION_HAS_IDENTIFIER", f"INN {INN}"),
        (name, "HAS_LEADER", "ВЫДУМАННЫЙ ПЕТР"),
        (name, "HAS_FOUNDER", "ВЫДУМАННЫЙ ПЕТР"),
        ("ВЫДУМАННЫЙ ПЕТР", "HAS_IDENTIFIER", f"INN {FOUNDER_INN}"),
        (name, "HAS_FOUNDER", "НИКТО АННА"),
        (name, "HAS_FOUNDER", "АО ПРИДУМКА"),
        ("АО ПРИДУМКА", "ORGANIZATION_HAS_IDENTIFIER", f"INN {PARENT_INN}"),
        (name, "HAS_FOUNDER", "FICTION LTD"),
    }
    keys = {n.nodeKey for n in graph.nodes if n.nodeLabel == "ВЫДУМАННЫЙ ПЕТР"}
    assert keys == {f"inn:{FOUNDER_INN}"}


@pytest.mark.asyncio
async def test_the_same_name_does_not_make_one_founder(egrul, graph, make_enricher):
    person = {"type": "person", "name": "НИКТО АННА", "share_percent": 50}
    company = {"type": "legal", "name": "FICTION LTD", "share_percent": 50}
    director = {"fio": "НИКТО АННА", "position": "Директор"}
    card = {**COMPANY, "director": director, "founders": [person, company]}
    other = {**card, "inn": "7700000003", "ogrn": "1027700000003"}
    egrul.reply("search_by_inn", "inn", card)
    egrul.reply("search_by_ogrn", "ogrn", other)
    for number in (INN, "1027700000003", INN):
        await run_pipeline(make_enricher(IdentifierToEgrul), Identifier(value=number))
    keys = [n.nodeKey for n in graph.nodes if n.nodeLabel == "НИКТО АННА"]
    # Two roles in two companies, and nothing new on the third run
    assert len(keys) == 6
    assert len(set(keys)) == 4
    companies = {n.nodeKey for n in graph.nodes if n.nodeLabel == "FICTION LTD"}
    assert len(companies) == 2
