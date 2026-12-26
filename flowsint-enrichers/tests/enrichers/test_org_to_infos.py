import pytest

from flowsint_enrichers.organization.to_infos import OrgToInfosEnricher
from flowsint_types.individual import Individual
from tests.fakes import failures, run_pipeline

API = "https://recherche-entreprises.api.gouv.fr/search"
SIEGE = {
    "adresse": "1 RUE EXEMPLE",
    "libelle_commune": "PARIS",
    "code_postal": "75001",
    "siret": "00000000000001",
}
COMPANY = {
    "siren": "000000000",
    "nom_complet": "EXEMPLE SAS",
    "nom_raison_sociale": "EXEMPLE SAS",
    "siege": {**SIEGE, "latitude": "48.86", "longitude": "2.34"},
    "dirigeants": [{"prenoms": "JEANNE", "nom": "EXEMPLE"}],
}


@pytest.fixture
def enricher(make_enricher):
    return make_enricher(OrgToInfosEnricher)


@pytest.mark.asyncio
async def test_company_is_linked_to_its_leader_and_address(enricher, http, graph):
    http.reply(API, json={"results": [COMPANY]})

    [org] = await run_pipeline(enricher, "Exemple")

    assert (org.name, org.siren) == ("EXEMPLE SAS", "000000000")
    assert org.siege_siret == "00000000000001"
    assert graph.edges == [
        ("EXEMPLE SAS", "HAS_LEADER", "JEANNE EXEMPLE"),
        ("EXEMPLE SAS", "HAS_ADDRESS", "1 RUE EXEMPLE, PARIS, FR"),
    ]


@pytest.mark.asyncio
async def test_company_without_details_or_name(enricher, http, graph, log_records):
    http.reply(API, json={"results": [{"siren": "1"}, {"nom_complet": "MINIMALE"}]})

    results = await run_pipeline(enricher, "Exemple")

    assert [org.name for org in results] == ["MINIMALE"]
    assert graph.edges == []
    assert not failures(log_records)


@pytest.mark.asyncio
async def test_no_match_is_an_empty_result(enricher, http, graph, log_records):
    http.reply(API, json={"results": []})

    assert await run_pipeline(enricher, "Exemple") == []
    assert graph.nodes == []
    assert not failures(log_records)


@pytest.mark.asyncio
@pytest.mark.parametrize("reply", [{"status": 429}, {"text": "<html>"}])
async def test_api_failure_is_logged(enricher, http, log_records, reply):
    http.reply(API, **reply)

    assert await run_pipeline(enricher, "Exemple") == []
    assert failures(log_records)


@pytest.mark.asyncio
async def test_director_that_is_a_company_is_not_a_nameless_person(
    enricher, http, graph
):
    auditor = {"denomination": "AUDIT EXEMPLE", "type_dirigeant": "personne morale"}
    company = {**COMPANY, "dirigeants": [auditor, *COMPANY["dirigeants"]]}
    http.reply(API, json={"results": [company]})

    await run_pipeline(enricher, "Exemple")

    people = [node.nodeLabel for node in graph.nodes if isinstance(node, Individual)]
    assert people == ["JEANNE EXEMPLE"]
