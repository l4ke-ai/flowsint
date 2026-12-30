"""What the enrichers based on the Etherscan API V2 have in common."""

from typing import Any, Dict, List

from flowsint_core.core.url_safety import safe_get

API_URL = "https://api.etherscan.io/v2/api"

# docs.etherscan.io/supported-chains
CHAIN_PARAM: Dict[str, Any] = {
    "name": "chain_id",
    "type": "select",
    "description": "The blockchain to search. Etherscan serves the chains marked "
    "as paid only on a paid plan.",
    "required": False,
    "default": "1",
    "options": [
        {"label": "Ethereum", "value": "1"},
        {"label": "Polygon", "value": "137"},
        {"label": "Arbitrum One", "value": "42161"},
        {"label": "Linea", "value": "59144"},
        {"label": "BNB Smart Chain (paid)", "value": "56"},
        {"label": "Base (paid)", "value": "8453"},
        {"label": "Optimism (paid)", "value": "10"},
        {"label": "Avalanche (paid)", "value": "43114"},
    ],
}


def fetch(api_url: str, params: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Records of the account module. Raises ValueError if there is no answer."""
    try:
        response = safe_get(api_url, params={"module": "account", **params}, timeout=30)
        response.raise_for_status()
        data = response.json()
    except Exception as e:
        raise ValueError(f"An error occurred fetching {api_url}: {e}") from e

    records = data.get("result")
    if isinstance(records, list):  # empty with status 0 if nothing is found
        return records
    # The reason of a refusal is in place of the records
    raise ValueError(f"{api_url} refused: {data.get('message')} - {records}")


def same_address(address: str, wallet: str) -> str:
    """The wallet as the user wrote it if the address is the same one.

    The API answers in lower case, and a user may have copied the mixed case
    form. Two spellings would be two nodes.
    """
    return wallet if address.lower() == wallet.lower() else address
