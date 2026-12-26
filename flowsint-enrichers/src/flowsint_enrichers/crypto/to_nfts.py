import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

from flowsint_core.core.enricher_base import Enricher
from flowsint_core.core.logger import Logger
from flowsint_core.core.vault import VaultProtocol
from flowsint_enrichers.crypto.etherscan import (
    API_URL,
    CHAIN_PARAM,
    fetch,
    same_address,
)
from flowsint_enrichers.registry import flowsint_enricher
from flowsint_types.wallet import CryptoNFT, CryptoWallet

load_dotenv()

# In one reply of the API
MAX_TRANSFERS = 10000


@flowsint_enricher
class CryptoWalletAddressToNFTs(Enricher):
    """[ETHERSCAN] Resolve NFTs (ERC-721) for a wallet address."""

    # Define types as class attributes - base class handles schema generation automatically
    InputType = CryptoWallet
    OutputType = CryptoNFT

    def __init__(
        self,
        sketch_id: Optional[str] = None,
        scan_id: Optional[str] = None,
        vault: Optional[VaultProtocol] = None,
        params: Optional[Dict[str, Any]] = None,
    ):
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
                "description": "The Etherscan API key to use for the NFT lookup.",
                "required": True,
            },
            {
                "name": "ETHERSCAN_API_URL",
                "type": "url",
                "description": "The Etherscan API URL to use for the NFT lookup.",
                "required": False,
                "default": API_URL,
            },
            CHAIN_PARAM,
        ]

    @classmethod
    def name(cls) -> str:
        return "cryptowallet_to_nfts"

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
                nfts = self._get_nfts(d.address, api_key, api_url)
                if nfts:
                    results.append(nfts)
            except Exception as e:
                Logger.error(
                    self.sketch_id,
                    {"message": f"Error resolving nfts for {d.address}: {e}"},
                )
        return results

    def _get_nfts(
        self, address: str, api_key: Optional[str], api_url: str
    ) -> List[CryptoNFT]:
        """The tokens a wallet has received or sent, with their last transfer."""
        transfers = fetch(
            api_url,
            {
                "chainid": self.get_params().get("chain_id") or "1",
                "action": "tokennfttx",
                "address": address,
                "page": 1,
                "offset": MAX_TRANSFERS,
                "sort": "desc",
                "apikey": api_key,
            },
        )
        if len(transfers) >= MAX_TRANSFERS:
            Logger.warn(
                self.sketch_id,
                {
                    "message": f"Only the last {MAX_TRANSFERS} NFT transfers of "
                    f"{address} were read."
                },
            )
        nfts: Dict[tuple, CryptoNFT] = {}
        for tx in transfers:
            token = (tx["contractAddress"].lower(), tx["tokenID"])
            if token in nfts:
                continue  # an older transfer
            nfts[token] = CryptoNFT(
                wallet=CryptoWallet(address=address),
                contract_address=tx["contractAddress"],
                token_id=tx["tokenID"],
                collection_name=tx.get("tokenName") or None,
                owner_address=same_address(tx["to"], address),
                last_transfer_date=datetime.fromtimestamp(
                    int(tx["timeStamp"]), timezone.utc
                ).isoformat(),
            )
        return list(nfts.values())

    def postprocess(
        self, results: List[Any], original_input: List[InputType]
    ) -> List[OutputType]:
        if not self._graph_service:
            return results

        for nfts in results:
            for nft in nfts:
                owns = nft.owner_address == nft.wallet.address
                self.create_node(nft.wallet)
                self.create_node(nft)
                self.create_relationship(
                    nft.wallet, nft, "OWNS" if owns else "PREVIOUSLY_OWNED"
                )
                self.log_graph_message(
                    f"{nft.wallet.address} {'owns' if owns else 'owned'} "
                    f"{nft.nodeLabel} ({nft.contract_address})"
                )

        return results


# Make types available at module level for easy access
InputType = CryptoWalletAddressToNFTs.InputType
OutputType = CryptoWalletAddressToNFTs.OutputType
