"""All companies, people and numbers here are invented."""

import pytest

from flowsint_core.core.enums import EventLevel
from flowsint_enrichers.identifier.to_egrul import EgrulError
from flowsint_enrichers.organization.to_egrul import (
    MAX_CANDIDATES,
    OrganizationToEgrul,
)
from flowsint_types.organization import Organization
from tests.enrichers.test_identifier_to_egrul import (
    COMPANY,
    INN,
    OGRN,
    egrul,
    error,
    ping,
)
from tests.fakes import run_pipeline

__all__ = ["egrul"]


def hits(count):
    found = [
        {
            "kind": "company",
            "inn": f"77000001{i:02}",
            "ogrn": f"10277000001{i:02}",
            "name": 'ООО "ВЫДУМКА"',
            "status": "active",
            "address_legal": f"г. Москва, д. {i}",
            "relevance_score": 1.0,
        }
        for i in range(count)
    ]
    return {"hits": found, "count": count}


@pytest.mark.asyncio
async def test_namesakes_stay_separate_candidates(egrul, graph, make_enricher):
    egrul.reply("search_by_name", "query limit", hits(2))
    source = Organization(name='ООО "ВЫДУМКА"')
    found = await run_pipeline(make_enricher(OrganizationToEgrul), source)

    assert [org.legal_address for org in found] == [
        "г. Москва, д. 0",
        "г. Москва, д. 1",
    ]
    # Neither of them is taken for the organization of the graph
    assert len({org.compute_key() for org in [source, *found]}) == 3
    assert graph.edges == [
        (source.nodeLabel, "POSSIBLE_MATCH", f'ООО "ВЫДУМКА", ИНН {inn}')
        for inn in ("7700000100", "7700000101")
    ]
    assert [node.ogrn for node in graph.nodes] == ["1027700000100", "1027700000101"]


@pytest.mark.asyncio
async def test_a_single_company_is_a_candidate_too(egrul, graph, make_enricher):
    egrul.reply("search_by_name", "query limit", hits(1))
    source = Organization(name='ООО "ВЫДУМКА"')
    await run_pipeline(make_enricher(OrganizationToEgrul), source)
    assert [edge[1] for edge in graph.edges] == ["POSSIBLE_MATCH"]
    assert len(egrul.calls) == 1


@pytest.mark.asyncio
async def test_punctuation_separates_the_words_of_a_name(egrul, make_enricher):
    egrul.reply("search_by_name", "query limit", hits(1))
    source = Organization(name='ООО "ВЫДУМКА-ПЛЮС"')
    await run_pipeline(make_enricher(OrganizationToEgrul), source)
    assert egrul.calls == [
        ("search_by_name", {"query": "ООО ВЫДУМКА ПЛЮС", "limit": MAX_CANDIDATES})
    ]


@pytest.mark.parametrize(("count", "warned"), [(19, False), (20, True)])
@pytest.mark.asyncio
async def test_a_cut_list_is_pointed_out(
    egrul, make_enricher, log_records, count, warned
):
    egrul.reply("search_by_name", "query limit", hits(count))
    source = Organization(name="ВЫДУМКА")
    assert len(await run_pipeline(make_enricher(OrganizationToEgrul), source)) == count
    assert any("Only the first" in message for _, message in log_records) == warned


@pytest.mark.parametrize(
    ("numbers", "tool", "sent"),
    [
        ({"ogrn": OGRN, "inn": INN}, "search_by_ogrn", {"ogrn": OGRN}),
        ({"inn": INN}, "search_by_inn", {"inn": INN}),
    ],
)
@pytest.mark.asyncio
async def test_a_number_gives_the_card_of_the_same_node(
    egrul, graph, make_enricher, numbers, tool, sent
):
    egrul.reply(tool, " ".join(sent), COMPANY)
    source = Organization(name="Как её назвал пользователь", **numbers)
    [org] = await run_pipeline(make_enricher(OrganizationToEgrul), source)

    assert egrul.calls == [(tool, sent)]
    assert org.nodeKey == source.compute_key()
    assert org.nodeLabel == "Как её назвал пользователь"
    assert org.full_name == 'ОБЩЕСТВО "ВЫДУМКА"'
    assert {edge[1:] for edge in graph.edges} == {
        ("ORGANIZATION_HAS_IDENTIFIER", f"INN {INN}"),
        ("ORGANIZATION_HAS_IDENTIFIER", f"OGRN {OGRN}"),
        ("HAS_LEADER", "ВЫДУМАННЫЙ ДИРЕКТОР"),
    }


@pytest.mark.asyncio
async def test_no_such_name(egrul, graph, make_enricher, log_records):
    egrul.reply("search_by_name", "query limit", hits(0))
    egrul.reply("ping", "", ping())
    enricher = make_enricher(OrganizationToEgrul)
    assert await enricher.execute([Organization(name="НЕТ ТАКОЙ")]) == []
    assert enricher.outcome == EventLevel.COMPLETED
    assert any("not in the extract" in message for _, message in log_records)
    assert graph.nodes == []


@pytest.mark.asyncio
async def test_a_number_that_is_not_in_the_extract(egrul, graph, make_enricher):
    egrul.reply("search_by_inn", "inn", error("not_found"))
    egrul.reply("ping", "", ping())
    source = Organization(name="ВЫДУМКА", inn=INN)
    # The name is not tried instead: it would offer other companies
    assert await run_pipeline(make_enricher(OrganizationToEgrul), source) == []
    assert [tool for tool, _ in egrul.calls] == ["search_by_inn", "ping"]
    assert graph.nodes == []


@pytest.mark.asyncio
async def test_an_empty_registry_is_not_a_missing_name(egrul, make_enricher):
    egrul.reply("search_by_name", "query limit", hits(0))
    egrul.reply("ping", "", ping(companies=0))
    with pytest.raises(EgrulError, match="has no data"):
        await run_pipeline(
            make_enricher(OrganizationToEgrul), Organization(name="ВЫДУМКА")
        )


@pytest.mark.asyncio
async def test_an_error_of_the_search_fails_the_run(egrul, make_enricher):
    egrul.reply("search_by_name", "query limit", error("invalid_input"))
    with pytest.raises(EgrulError, match="invalid_input"):
        await run_pipeline(make_enricher(OrganizationToEgrul), Organization(name="В"))


@pytest.mark.asyncio
async def test_a_wrong_number_is_not_sent(egrul, make_enricher):
    source = Organization(name="ВЫДУМКА", ogrn="12345")
    with pytest.raises(EgrulError, match="wrong OGRN"):
        await run_pipeline(make_enricher(OrganizationToEgrul), source)
    assert egrul.calls == []
