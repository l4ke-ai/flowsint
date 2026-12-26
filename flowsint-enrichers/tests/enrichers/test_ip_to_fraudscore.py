import pytest

from flowsint_enrichers.ip.to_fraudscore import IpToFraudScore
from tests.fakes import failures, run_pipeline

API = "https://api12.scamalytics.com/v3/user/"
KEY = "scamalytics-secret"


def reply(score, risk, **proxy):
    return {
        "scamalytics": {
            "status": "ok",
            "scamalytics_score": score,
            "scamalytics_risk": risk,
            "scamalytics_proxy": proxy,
        }
    }


@pytest.fixture
def enricher(make_enricher, monkeypatch):
    monkeypatch.delenv("SCAMLYTICS_API_HOST", raising=False)
    return make_enricher(
        IpToFraudScore, {"SCAMLYTICS_USERNAME": "user", "SCAMLYTICS_API_KEY": KEY}
    )


@pytest.mark.asyncio
async def test_each_address_gets_its_own_risk_profile(enricher, http, graph):
    http.reply(f"{API}?key={KEY}&ip=192.0.2.1", status=500)
    http.reply(
        f"{API}?key={KEY}&ip=192.0.2.2",
        json=reply(80, "high", is_vpn=True, is_datacenter=True, is_google=False),
    )

    [profile] = await run_pipeline(enricher, "192.0.2.1", "192.0.2.2")

    assert (profile.entity_id, profile.source) == ("192.0.2.2", "Scamalytics")
    assert (profile.overall_risk_score, profile.risk_level) == (80, "high")
    assert profile.risk_factors == ["Datacenter", "VPN"]
    assert graph.edges == [("192.0.2.2", "HAS_RISK_PROFILE", "192.0.2.2 - Risk: high")]


@pytest.mark.asyncio
async def test_account_host_can_be_changed(enricher, http, monkeypatch):
    monkeypatch.setenv("SCAMLYTICS_API_HOST", "api11")
    http.reply("https://api11.scamalytics.com/v3/user/", json=reply(0, "low"))

    [profile] = await run_pipeline(enricher, "192.0.2.1")

    assert profile.risk_level == "low"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "answer",
    [
        {"status": 429, "json": reply(1, "low")},
        {"text": "<html>"},
        {"json": {"scamalytics": {"status": "error"}}},
    ],
    ids=["HTTP error", "not JSON", "refused by the API"],
)
async def test_failure_is_logged(enricher, http, graph, log_records, answer):
    http.reply(API, **answer)

    assert await run_pipeline(enricher, "192.0.2.1") == []
    assert graph.nodes == []
    assert failures(log_records)


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="#28: the key is in the URL quoted by the error")
async def test_connection_error_does_not_log_the_key(enricher, http, log_records):
    http.fail(API)

    await run_pipeline(enricher, "192.0.2.1")

    assert KEY not in str(log_records)
