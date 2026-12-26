import pytest

from flowsint_enrichers.individual.to_org import IndividualToOrgEnricher
from flowsint_types.individual import Individual
from tests.fakes import failures, run_pipeline

API = "https://recherche-entreprises.api.gouv.fr/search"


def company(name, *directors):
    """`directors` are pairs of first names and a last name."""
    return {
        "nom_complet": name,
        "siren": "1",
        "dirigeants": [
            {"type_dirigeant": "personne physique", "prenoms": first, "nom": last}
            for first, last in directors
        ],
    }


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
    found = company("EXEMPLE SAS", ("JEANNE", "EXEMPLE"))
    http.reply(API, json={"results": [found]})

    [org] = await run_pipeline(enricher, value)

    assert (org.name, org.siren) == ("EXEMPLE SAS", "1")
    assert graph.edges == [("Jeanne Exemple", "WORKS_FOR", "EXEMPLE SAS")]


@pytest.mark.asyncio
async def test_single_word_is_not_searched(enricher, http, log_records):
    assert await run_pipeline(enricher, "Jeanne") == []
    assert http.requests == []
    assert failures(log_records)


@pytest.mark.asyncio
async def test_no_match_is_an_empty_result(enricher, http, graph, log_records):
    http.reply(API, json={"results": []})

    assert await run_pipeline(enricher, "Jeanne Exemple") == []
    assert graph.edges == []
    assert not failures(log_records)


@pytest.mark.asyncio
async def test_api_failure_is_logged(enricher, http, log_records):
    http.reply(API, status=503)

    assert await run_pipeline(enricher, "Jeanne Exemple") == []
    assert failures(log_records)


@pytest.mark.asyncio
async def test_each_person_is_linked_only_to_their_own_company(
    enricher, graph, monkeypatch
):
    class Sirene:
        def launch(self, query, limit):
            return [company(f"{query} SARL", query.split())]

    monkeypatch.setattr("flowsint_enrichers.individual.to_org.SireneTool", Sirene)

    await run_pipeline(enricher, person("Jeanne", "Un"), person("Paul", "Deux"))

    assert graph.edges == [
        ("Jeanne Un", "WORKS_FOR", "Jeanne Un SARL"),
        ("Paul Deux", "WORKS_FOR", "Paul Deux SARL"),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "value, first, last",
    [
        ("Jeanne Exemple", "MARIE JEANNE", "EXEMPLE"),
        ("Exemple Jeanne", "JEANNE", "EXEMPLE"),
        ("Jeanne Exemple", "JEANNE", "MARTIN (EXEMPLE)"),
        ("Jeanne Martin", "JEANNE", "MARTIN (EXEMPLE)"),
        ("Hélène d'Exemple", "HELENE", "D'EXEMPLE"),
        ("Anne Marie Exemple", "ANNE-MARIE", "EXEMPLE"),
        ("Martin Martin", "MARTIN", "MARTIN"),
    ],
)
async def test_director_is_recognised(enricher, http, graph, value, first, last):
    http.reply(API, json={"results": [company("SAS", (first, last))]})

    await run_pipeline(enricher, value)

    assert [label for _, label, _ in graph.edges] == ["WORKS_FOR"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "directors",
    [
        [],
        [("PAUL", "EXEMPLE")],
        [("JEANNE", "AUTRE")],
        [("JEANNE", "AUTRE"), ("PAUL", "EXEMPLE")],
        [("JEANNE", "EXEMPLE AUTRE")],
        [("", "JEANNE EXEMPLE")],
        [("JEANNE EXEMPLE", "")],
    ],
)
async def test_company_of_other_people_is_kept_without_a_link(
    enricher, http, graph, directors
):
    http.reply(API, json={"results": [company("JEANNE EXEMPLE SAS", *directors)]})

    [org] = await run_pipeline(enricher, "Jeanne Exemple")

    assert org.name == "JEANNE EXEMPLE SAS"
    assert "JEANNE EXEMPLE SAS" in [node.nodeLabel for node in graph.nodes]
    assert graph.edges == []


@pytest.mark.asyncio
async def test_company_as_a_director_is_not_a_person(enricher, http, graph):
    found = company("EXEMPLE SAS")
    found["dirigeants"] = [
        {"type_dirigeant": "personne morale", "denomination": "JEANNE EXEMPLE"}
    ]
    http.reply(API, json={"results": [found]})

    await run_pipeline(enricher, "Jeanne Exemple")

    assert graph.edges == []


@pytest.mark.asyncio
async def test_company_without_a_name_is_not_a_failure(enricher, http, log_records):
    http.reply(API, json={"results": [{"siren": "1"}]})

    assert await run_pipeline(enricher, "Jeanne Exemple") == []
    assert not failures(log_records)


@pytest.mark.asyncio
async def test_director_that_is_a_company_is_not_a_person(enricher, http):
    found = company("EXEMPLE SAS", ("JEANNE", "EXEMPLE"))
    found["dirigeants"].append(
        {"denomination": "AUDIT EXEMPLE", "type_dirigeant": "personne morale"}
    )
    http.reply(API, json={"results": [found]})

    [org] = await run_pipeline(enricher, "Jeanne Exemple")

    assert [person.full_name for person in org.dirigeants] == ["JEANNE EXEMPLE"]
