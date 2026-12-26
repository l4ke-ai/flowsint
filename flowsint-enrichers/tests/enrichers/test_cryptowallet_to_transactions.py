import pytest
import requests

from flowsint_enrichers.crypto.to_transactions import CryptoWalletAddressToTransactions
from flowsint_types.wallet import CryptoWallet
from tests.fakes import failures, run_pipeline

API = "https://api.etherscan.io/v2/api"
KEY = "etherscan-secret"
WALLET, OTHER, CONTRACT = ("0x" + digit * 40 for digit in "123")


def transaction(**fields):
    return {
        "from": WALLET,
        "to": OTHER,
        "hash": "0xabc",
        "value": "1500000000000000000",
        "timeStamp": "1700000000",
        "blockNumber": "1",
        "blockHash": "0xdef",
        "nonce": "0",
        "transactionIndex": "0",
        "gas": "21000",
        "gasPrice": "1",
        "gasUsed": "21000",
        "cumulativeGasUsed": "21000",
        "input": "0x",
        "contractAddress": "",
        **fields,
    }


@pytest.fixture
def enricher(make_enricher):
    return make_enricher(CryptoWalletAddressToTransactions, {"ETHERSCAN_API_KEY": KEY})


async def scan(enricher):
    await enricher.async_init()
    return await enricher.scan([CryptoWallet(address=WALLET)])


@pytest.mark.asyncio
async def test_transaction_is_parsed(enricher, http):
    http.reply(API, json={"status": "1", "result": [transaction()]})

    [[tx]] = await scan(enricher)

    assert (tx.source.address, tx.target.address) == (WALLET, OTHER)
    assert (tx.hash, tx.value, tx.gas_used) == ("0xabc", 1.5, 21000)


@pytest.mark.asyncio
@pytest.mark.parametrize("recipient", ["", None])
async def test_contract_creation_points_to_the_contract(enricher, http, recipient):
    created = transaction(to=recipient, contractAddress=CONTRACT)
    http.reply(API, json={"status": "1", "result": [created]})

    [[tx]] = await scan(enricher)

    assert tx.target.address == CONTRACT


@pytest.fixture
def queries(graph):
    """What reaches Neo4j, with the number of nodes written before it."""
    sent = []
    graph.flush = lambda: sent.append("flush")
    graph.query = lambda cypher, parameters: sent.append(parameters) or []
    return sent


@pytest.mark.asyncio
async def test_both_wallets_are_written(enricher, http, graph, queries):
    http.reply(API, json={"status": "1", "result": [transaction(isError="1")]})

    await run_pipeline(enricher, WALLET)

    assert {node.nodeLabel for node in graph.nodes} == {WALLET, OTHER}
    assert queries[0] == "flush"  # or the query would find no wallets
    [edge] = queries[1]["transactions"]
    assert (edge["source"], edge["target"]) == (WALLET, OTHER)
    assert edge["properties"]["hash"] == "0xabc"
    assert edge["properties"]["is_error"] is True


@pytest.mark.asyncio
async def test_address_in_mixed_case_is_the_same_wallet(enricher, http, graph, queries):
    written = "0x" + "aB" * 20
    http.reply(
        API, json={"status": "1", "result": [transaction(**{"from": written.lower()})]}
    )

    await run_pipeline(enricher, written)

    assert {node.nodeLabel for node in graph.nodes} == {written, OTHER}


@pytest.mark.asyncio
async def test_wallet_without_transactions_is_not_a_failure(
    enricher, http, log_records
):
    http.reply(
        API, json={"status": "0", "message": "No transactions found", "result": []}
    )

    assert await run_pipeline(enricher, WALLET) == []
    assert not failures(log_records)


@pytest.mark.asyncio
@pytest.mark.parametrize("params, chain", [({}, "1"), ({"chain_id": "137"}, "137")])
async def test_chain_is_sent(make_enricher, http, params, chain):
    enricher = make_enricher(
        CryptoWalletAddressToTransactions, {"ETHERSCAN_API_KEY": KEY}, params
    )
    http.reply(API, json={"status": "1", "result": []})

    await run_pipeline(enricher, WALLET)

    assert f"chainid={chain}&" in http.requests[0].url


@pytest.mark.asyncio
async def test_incomplete_list_is_reported(enricher, http, log_records, monkeypatch):
    monkeypatch.setattr("flowsint_enrichers.crypto.to_transactions.MAX_TRANSACTIONS", 1)
    http.reply(API, json={"status": "1", "result": [transaction()]})

    await scan(enricher)

    assert "Only the first 1 transactions" in str(log_records)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "answer",
    [
        {"status": 503},
        {"text": "<html>"},
        {"json": {"status": "0", "message": "NOTOK", "result": "Invalid API Key"}},
    ],
    ids=["HTTP error", "not JSON", "refused by the API"],
)
async def test_failure_is_logged(enricher, http, log_records, answer):
    http.reply(API, **answer)

    assert await run_pipeline(enricher, WALLET) == []
    assert failures(log_records)


@pytest.mark.asyncio
async def test_refusal_is_logged_with_its_reason(enricher, http, log_records):
    http.reply(API, json={"status": "0", "message": "NOTOK", "result": "Bad key"})

    await run_pipeline(enricher, WALLET)

    assert any("Bad key" in message for message in failures(log_records))


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["connection", "HTTP status"])
async def test_failure_does_not_log_the_key(enricher, http, log_records, failure):
    if failure == "connection":
        http.fail(API, requests.ConnectionError)
    else:
        http.reply(API, status=503)

    await run_pipeline(enricher, WALLET)

    assert KEY not in str(log_records)
