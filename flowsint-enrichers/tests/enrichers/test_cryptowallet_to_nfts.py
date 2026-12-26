import pytest

from flowsint_enrichers.crypto.to_nfts import CryptoWalletAddressToNFTs
from tests.fakes import failures, run_pipeline

API = "https://api.etherscan.io/v2/api"
KEY = "etherscan-secret"
WALLET = "0x" + "1" * 40
CONTRACT = "0x" + "2" * 40
# Fields the enricher expects.
TOKEN = {
    "contractAddress": CONTRACT,
    "tokenID": "7",
    "collectionName": "Example",
    "metadataURL": "https://example.com/7.json",
    "imageURL": "https://example.com/7.png",
    "name": "Example #7",
}
# Fields of docs.etherscan.io/api-reference/endpoint/tokennfttx (2026-12-26).
TRANSFER = {
    "contractAddress": CONTRACT,
    "tokenID": "7",
    "tokenName": "Example",
    "tokenSymbol": "EX",
    "from": "0x" + "3" * 40,
    "to": WALLET,
}


@pytest.fixture
def enricher(make_enricher):
    return make_enricher(CryptoWalletAddressToNFTs, {"ETHERSCAN_API_KEY": KEY})


@pytest.mark.asyncio
async def test_token_is_linked_to_the_wallet(enricher, http, graph):
    http.reply(API, json={"status": "1", "result": [TOKEN]})

    [[nft]] = await run_pipeline(enricher, WALLET)

    assert (nft.contract_address, nft.token_id) == (CONTRACT, "7")
    assert graph.edges == [(WALLET, "OWNS", "Example #7")]


@pytest.mark.asyncio
async def test_no_tokens_writes_nothing(enricher, http, graph):
    http.reply(API, json={"status": "0", "result": []})

    await run_pipeline(enricher, WALLET)

    assert graph.nodes == []


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="#33: expects fields the API does not have")
async def test_documented_reply_is_understood(enricher, http, graph):
    http.reply(API, json={"status": "1", "result": [TRANSFER]})

    await run_pipeline(enricher, WALLET)

    assert [(start, label) for start, label, _ in graph.edges] == [(WALLET, "OWNS")]


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="#33: V2 of the API requires chainid")
async def test_chain_is_sent(enricher, http):
    http.reply(API, json={"status": "1", "result": []})

    await run_pipeline(enricher, WALLET)

    assert "chainid=" in http.requests[0].url


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "answer",
    [{"status": 503}, {"json": {"status": "0", "result": "Invalid API Key"}}],
    ids=["HTTP error", "refused by the API"],
)
async def test_failure_is_reported(enricher, http, log_records, answer):
    http.reply(API, **answer)

    await run_pipeline(enricher, WALLET)

    assert failures(log_records)


@pytest.mark.asyncio
async def test_connection_error_does_not_log_the_key(enricher, http, log_records):
    http.fail(API)

    await run_pipeline(enricher, WALLET)

    assert failures(log_records)
    assert KEY not in str(log_records)
