import pytest

from flowsint_enrichers.individual.to_org import IndividualToOrgEnricher
from flowsint_types.individual import Individual
from tests.fakes import failures, run_pipeline

API = "https://recherche-entreprises.api.gouv.fr/search"


def person(first, last):
    return Individual(first_name=first, last_name=last, full_name=f"{first} {last}")


@pytest.fixture
def enricher(make_enricher):
    return make_enricher(IndividualToOrgEnricher)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "value",
    [
        "Jeanne Exemple",
        {"first_name": "Jeanne", "last_name": "Exemple", "full_name": "Jeanne Exemple"},
        person("Jeanne", "Exemple"),
    ],
    ids=["string", "dict", "object"],
)
async def test_found_company_is_linked_to_the_person(enricher, http, graph, value):
    http.reply(API, json={"results": [{"nom_complet": "EXEMPLE SAS", "siren": "1"}]})

    [org] = await run_pipeline(enricher, value)

    assert (org.name, org.siren) == ("EXEMPLE SAS", "1")
    assert graph.edges == [("Jeanne Exemple", "WORKS_FOR", "EXEMPLE SAS")]


@pytest.mark.asyncio
async def test_single_word_is_not_searched(enricher, http, log_records):
    assert await run_pipeline(enricher, "Jeanne") == []
    assert http.requests == []
    assert failures(log_records)


@pytest.mark.asyncio
async def test_no_match_is_an_empty_result(enricher, http, graph):
    http.reply(API, json={"results": []})

    assert await run_pipeline(enricher, "Jeanne Exemple") == []
    assert graph.edges == []


@pytest.mark.asyncio
async def test_api_failure_is_logged(enricher, http, log_records):
    http.reply(API, status=503)

    assert await run_pipeline(enricher, "Jeanne Exemple") == []
    assert failures(log_records)


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="#30: every input is linked to every result")
async def test_each_person_is_linked_only_to_their_own_company(
    enricher, graph, monkeypatch
):
    class Sirene:
        def launch(self, query, limit):
            return [{"nom_complet": f"{query} SARL"}]

    monkeypatch.setattr("flowsint_enrichers.individual.to_org.SireneTool", Sirene)

    await run_pipeline(enricher, person("Jeanne", "Un"), person("Paul", "Deux"))

    assert graph.edges == [
        ("Jeanne Un", "WORKS_FOR", "Jeanne Un SARL"),
        ("Paul Deux", "WORKS_FOR", "Paul Deux SARL"),
    ]
