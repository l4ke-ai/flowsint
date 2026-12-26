import pytest

from flowsint_enrichers.crypto.to_nfts import CryptoWalletAddressToNFTs
from tests.fakes import failures, run_pipeline

API = "https://api.etherscan.io/v2/api"
KEY = "etherscan-secret"
WALLET = "0x" + "1" * 40
CONTRACT = "0x" + "2" * 40
OTHER = "0x" + "4" * 40
# Fields of docs.etherscan.io/api-reference/endpoint/tokennfttx (2026-12-26).
TRANSFER = {
    "contractAddress": CONTRACT,
    "tokenID": "7",
    "tokenName": "Example",
    "tokenSymbol": "EX",
    "from": "0x" + "3" * 40,
    "to": WALLET,
    "timeStamp": "1512907118",
}


def replies(http, *transfers):
    http.reply(API, json={"status": "1", "message": "OK", "result": list(transfers)})


@pytest.fixture
def enricher(make_enricher):
    return make_enricher(CryptoWalletAddressToNFTs, {"ETHERSCAN_API_KEY": KEY})


@pytest.mark.asyncio
async def test_token_is_linked_to_the_wallet(enricher, http, graph):
    replies(http, TRANSFER)

    [[nft]] = await run_pipeline(enricher, WALLET)

    assert (nft.contract_address, nft.token_id) == (CONTRACT, "7")
    assert (nft.owner_address, nft.last_transfer_date[:10]) == (WALLET, "2017-12-10")
    assert graph.edges == [(WALLET, "OWNS", "Example #7")]


@pytest.mark.asyncio
async def test_last_transfer_tells_whether_the_wallet_still_owns_it(
    enricher, http, graph
):
    # The latest transfer comes first
    sold = {**TRANSFER, "from": WALLET, "to": OTHER}
    kept = {**TRANSFER, "tokenID": "8"}
    replies(http, sold, kept, TRANSFER)

    await run_pipeline(enricher, WALLET)

    assert "sort=desc" in http.requests[0].url
    assert graph.edges == [
        (WALLET, "PREVIOUSLY_OWNED", "Example #7"),
        (WALLET, "OWNS", "Example #8"),
    ]


@pytest.mark.asyncio
async def test_address_in_mixed_case_is_the_same_wallet(enricher, http, graph):
    written = "0x" + "aB" * 20
    replies(http, {**TRANSFER, "to": written.lower()})

    await run_pipeline(enricher, written)

    assert graph.edges == [(written, "OWNS", "Example #7")]


@pytest.mark.asyncio
async def test_no_tokens_writes_nothing(enricher, http, graph, log_records):
    http.reply(
        API, json={"status": "0", "message": "No transactions found", "result": []}
    )

    assert await run_pipeline(enricher, WALLET) == []

    assert graph.nodes == []
    assert not failures(log_records)


@pytest.mark.asyncio
@pytest.mark.parametrize("params, chain", [({}, "1"), ({"chain_id": "137"}, "137")])
async def test_chain_is_sent(make_enricher, http, params, chain):
    enricher = make_enricher(
        CryptoWalletAddressToNFTs, {"ETHERSCAN_API_KEY": KEY}, params
    )
    replies(http)

    await run_pipeline(enricher, WALLET)

    assert f"chainid={chain}&" in http.requests[0].url


@pytest.mark.asyncio
async def test_incomplete_list_is_reported(enricher, http, log_records, monkeypatch):
    monkeypatch.setattr("flowsint_enrichers.crypto.to_nfts.MAX_TRANSFERS", 1)
    replies(http, TRANSFER)

    await run_pipeline(enricher, WALLET)

    assert "Only the last 1 NFT transfers" in str(log_records)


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
