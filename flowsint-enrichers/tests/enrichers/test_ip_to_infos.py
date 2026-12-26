import pytest

from flowsint_enrichers.ip.to_infos import IpToInfosEnricher
from tests.fakes import failures, run_pipeline

API = "http://ip-api.com/json/"


@pytest.fixture
def enricher(make_enricher):
    return make_enricher(IpToInfosEnricher)


@pytest.mark.asyncio
async def test_location_is_written_to_the_address_node(enricher, http, graph):
    http.reply(
        API + "192.0.2.1",
        json={
            "status": "success",
            "lat": 43.25,
            "lon": 76.95,
            "country": "Kazakhstan",
            "city": "Almaty",
            "isp": "Example ISP",
        },
    )

    [ip] = await run_pipeline(enricher, "192.0.2.1")

    assert (ip.latitude, ip.longitude) == (43.25, 76.95)
    assert (ip.country, ip.city, ip.isp) == ("Kazakhstan", "Almaty", "Example ISP")
    assert graph.nodes == [ip]


@pytest.mark.asyncio
async def test_one_failure_does_not_stop_the_batch(enricher, http):
    http.reply(API + "192.0.2.1", status=429)
    http.reply(API + "192.0.2.2", json={"status": "success", "city": "Almaty"})

    results = await run_pipeline(enricher, "192.0.2.1", "192.0.2.2")

    assert [ip.city for ip in results if ip.address == "192.0.2.2"] == ["Almaty"]


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="#19: the failure is not reported")
@pytest.mark.parametrize(
    "reply",
    [{"status": 429}, {"json": {"status": "fail", "message": "reserved range"}}],
    ids=["HTTP error", "refused by the API"],
)
async def test_failure_is_reported(enricher, http, log_records, reply):
    http.reply(API, **reply)

    await run_pipeline(enricher, "192.0.2.1")

    assert failures(log_records)
