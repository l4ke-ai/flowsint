import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

from flowsint_core.core.enricher_base import Enricher
from flowsint_core.core.graph.serializer import GraphSerializer
from flowsint_core.core.logger import Logger
from flowsint_core.core.vault import VaultProtocol
from flowsint_enrichers.crypto.etherscan import (
    API_URL,
    CHAIN_PARAM,
    fetch,
    same_address,
)
from flowsint_enrichers.registry import flowsint_enricher
from flowsint_types.wallet import CryptoWallet, CryptoWalletTransaction

load_dotenv()

MAX_TRANSACTIONS = 100


def wei_to_eth(wei_str: str) -> float:
    return int(wei_str) / 10**18


@flowsint_enricher
class CryptoWalletAddressToTransactions(Enricher):
    """[ETHERSCAN] Resolve transactions for a wallet address (ETH)."""

    # Define types as class attributes - base class handles schema generation automatically
    InputType = CryptoWallet
    OutputType = CryptoWalletTransaction

    def __init__(
        self,
        sketch_id: Optional[str] = None,
        scan_id: Optional[str] = None,
        vault: Optional[VaultProtocol] = None,
        params: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(
            sketch_id=sketch_id,
            scan_id=scan_id,
            params_schema=self.get_params_schema(),
            vault=vault,
            params=params,
        )

    @classmethod
    def required_params(cls) -> bool:
        return True

    @classmethod
    def icon(cls) -> str | None:
        return "cryptowallet"

    @classmethod
    def get_params_schema(cls) -> List[Dict[str, Any]]:
        """Declare required parameters for this enricher"""
        return [
            {
                "name": "ETHERSCAN_API_KEY",
                "type": "vaultSecret",
                "description": "The Etherscan API key to use for the transaction lookup.",
                "required": True,
            },
            {
                "name": "ETHERSCAN_API_URL",
                "type": "url",
                "description": "The Etherscan API URL to use for the transaction lookup.",
                "required": False,
                "default": API_URL,
            },
            CHAIN_PARAM,
        ]

    @classmethod
    def name(cls) -> str:
        return "cryptowallet_to_transactions"

    @classmethod
    def category(cls) -> str:
        return "CryptoWallet"

    @classmethod
    def key(cls) -> str:
        return "address"

    async def scan(self, data: List[InputType]) -> List[OutputType]:
        results: List[OutputType] = []
        api_key = self.get_secret("ETHERSCAN_API_KEY", os.getenv("ETHERSCAN_API_KEY"))
        api_url = self.get_params().get("ETHERSCAN_API_URL") or API_URL
        for d in data:
            try:
                transactions = self._get_transactions(d.address, api_key, api_url)
                if transactions:
                    results.append(transactions)
            except Exception as e:
                Logger.error(
                    self.sketch_id,
                    {"message": f"Error resolving transactions for {d.address}: {e}"},
                )
        return results

    def _get_transactions(
        self, address: str, api_key: Optional[str], api_url: str
    ) -> List[CryptoWalletTransaction]:
        """The first transactions of a wallet address."""
        found = fetch(
            api_url,
            {
                "chainid": self.get_params().get("chain_id") or "1",
                "action": "txlist",
                "address": address,
                "page": 1,
                "offset": MAX_TRANSACTIONS,
                "sort": "asc",
                "apikey": api_key,
            },
        )
        if len(found) >= MAX_TRANSACTIONS:
            Logger.warn(
                self.sketch_id,
                {
                    "message": f"Only the first {MAX_TRANSACTIONS} transactions of "
                    f"{address} were read."
                },
            )
        return [
            CryptoWalletTransaction(
                source=CryptoWallet(address=same_address(tx["from"], address)),
                # No recipient: the transaction creates a contract
                target=CryptoWallet(
                    address=same_address(
                        tx["to"] or tx["contractAddress"] or address, address
                    )
                ),
                hash=tx["hash"],
                value=wei_to_eth(tx["value"]),
                timestamp=tx["timeStamp"],
                block_number=tx["blockNumber"],
                block_hash=tx["blockHash"],
                nonce=tx["nonce"],
                transaction_index=tx["transactionIndex"],
                gas=tx["gas"],
                gas_price=tx["gasPrice"],
                gas_used=tx["gasUsed"],
                cumulative_gas_used=tx["cumulativeGasUsed"],
                input=tx["input"],
                contract_address=tx["contractAddress"] or None,
                is_error=tx.get("isError") == "1",
            )
            for tx in found
        ]

    def postprocess(
        self, results: List[Any], original_input: List[InputType]
    ) -> List[OutputType]:
        if not self._graph_service:
            return results

        for transactions in results:
            for tx in transactions:
                self.create_node(tx.source)
                self.create_node(tx.target)
            # The query below must find the nodes
            self._graph_service.flush()
            # Two wallets may have many transactions, an edge for each
            self._graph_service.query(
                """
                UNWIND $transactions AS tx
                MATCH (source:cryptowallet {nodeKey: tx.source, sketch_id: $sketch_id})
                MATCH (target:cryptowallet {nodeKey: tx.target, sketch_id: $sketch_id})
                MERGE (source)-[r:TRANSACTION {hash: tx.properties.hash, sketch_id: $sketch_id}]->(target)
                SET r += tx.properties, r.deleted_at = null
                """,
                {
                    "sketch_id": self.sketch_id,
                    "transactions": [
                        {
                            "source": GraphSerializer.node_key(tx.source),
                            "target": GraphSerializer.node_key(tx.target),
                            "properties": {
                                **tx.model_dump(
                                    exclude={
                                        "source",
                                        "target",
                                        "nodeLabel",
                                        "nodeKey",
                                    },
                                    exclude_none=True,
                                ),
                                "chain_id": self.get_params().get("chain_id") or "1",
                            },
                        }
                        for tx in transactions
                    ],
                },
            )
            for tx in transactions:
                when = datetime.fromtimestamp(int(tx.timestamp), timezone.utc)
                self.log_graph_message(
                    f"Transaction on {when:%Y-%m-%d %H:%M:%S}: "
                    f"{tx.source.address} -> {tx.target.address}"
                )

        return results


# Make types available at module level for easy access
InputType = CryptoWalletAddressToTransactions.InputType
OutputType = CryptoWalletAddressToTransactions.OutputType
