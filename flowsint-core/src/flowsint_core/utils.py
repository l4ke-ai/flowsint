import inspect
import ipaddress
import json
import re
from typing import Any, Dict, List, Optional, Type
from urllib.parse import urlparse

import phonenumbers
from phonenumbers import NumberParseException
from pydantic import BaseModel, TypeAdapter

from .core.graph.types import GraphEdge, GraphNode


def is_valid_ip(address: str) -> bool:
    try:
        ipaddress.ip_address(address)
        return True
    except ValueError:
        return False


def is_valid_username(username: str) -> bool:
    if not re.match(r"^[a-zA-Z0-9_-]{3,30}$", username):
        return False
    return True


def is_valid_email(email: str) -> bool:
    if not re.match(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$", email):
        return False
    return True


def is_valid_domain(url_or_domain: str) -> bool:
    try:
        parsed = urlparse(
            url_or_domain if "://" in url_or_domain else "http://" + url_or_domain
        )
        hostname = parsed.hostname or url_or_domain

        if not hostname or "." not in hostname:
            return False

        if not re.match(r"^[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$", hostname):
            return False

        return True
    except Exception:
        return False


def is_valid_number(phone: str, region: str = "FR") -> bool:
    """
    Validates a phone number. Raises InvalidPhoneNumberError if invalid.
    - `region` should be ISO 3166-1 alpha-2 country code (e.g., 'FR' for France)
    """
    try:
        parsed = phonenumbers.parse(phone, region)
        if not phonenumbers.is_valid_number(parsed):
            return False
    except NumberParseException:
        return False

    return True


def parse_asn(asn: str) -> int:
    if not is_valid_asn(asn):
        raise ValueError(f"Invalid ASN format: {asn}")
    return int(re.sub(r"(?i)^AS", "", asn))


def is_valid_asn(asn: str) -> bool:
    if not re.fullmatch(r"(AS)?\d+", asn, re.IGNORECASE):
        return False
    asn_num = int(re.sub(r"(?i)^AS", "", asn))
    return 0 <= asn_num <= 4294967295


def resolve_type(details: dict, schema_context: Optional[dict] = None) -> str:
    if "anyOf" in details:
        types = []
        for option in details["anyOf"]:
            if "$ref" in option:
                ref = option["$ref"].split("/")[-1]
                types.append(ref)
            elif option.get("type") == "array":
                # Handle array types within anyOf
                item_type = resolve_type(option.get("items", {}), schema_context)
                types.append(f"{item_type}[]")
            else:
                types.append(option.get("type", "unknown"))
        return " | ".join(types)

    if "type" in details:
        if details["type"] == "array":
            item_type = resolve_type(details.get("items", {}), schema_context)
            return f"{item_type}[]"
        return str(details["type"])

    # Handle $ref in array items or other contexts
    if "$ref" in details and schema_context:
        ref_path = str(details["$ref"])
        if ref_path.startswith("#/$defs/"):
            ref_name = ref_path.split("/")[-1]
            return ref_name

    return "any"


def extract_input_schema_flow(model: Type[BaseModel]) -> Dict[str, Any]:
    adapter = TypeAdapter(model)
    schema = adapter.json_schema()

    # Use the main schema properties, not the $defs
    type_name = model.__name__
    details = schema

    return {
        "class_name": model.__name__,
        "name": model.__name__,
        "module": model.__module__,
        "description": inspect.cleandoc(model.__doc__ or ""),
        "outputs": {
            "type": type_name,
            "properties": [
                {"name": prop, "type": resolve_type(info, schema)}
                for prop, info in details.get("properties", {}).items()
            ],
        },
        "inputs": {"type": "", "properties": []},
        "type": "type",
        "category": model.__name__,
    }


def extract_enricher(enricher: Dict[str, Any]) -> Dict[str, Any]:
    nodes = enricher["nodes"]
    edges = enricher["edges"]

    input_node = next((node for node in nodes if node["data"]["type"] == "type"), None)
    if not input_node:
        raise ValueError("No input node found.")
    input_output = input_node["data"]["outputs"]
    node_lookup = {node["id"]: node for node in nodes}

    enrichers = []
    for edge in edges:
        target_id = edge["target"]
        source_handle = edge["sourceHandle"]
        target_handle = edge["targetHandle"]

        enricher_node = node_lookup.get(target_id)
        if enricher_node and enricher_node["data"]["type"] == "enricher":
            enrichers.append(
                {
                    "enricher_name": enricher_node["data"]["name"],
                    "module": enricher_node["data"]["module"],
                    "input": source_handle,
                    "output": target_handle,
                }
            )

    return {
        "input": {
            "name": input_node["data"]["name"],
            "outputs": input_output,
        },
        "enrichers": enrichers,
        "enricher_names": [enricher["enricher_name"] for enricher in enrichers],
    }


def get_label_color(label: str) -> str:
    color_map = {"subdomain": "#A5ABB6", "domain": "#68BDF6", "default": "#A5ABB6"}

    return color_map.get(label, color_map["default"])


Primitive = (str, int, float, bool)


# Marks a list item that Neo4j cannot store: its lists hold only simple values
_JSON = "json:"


def _to_text(item: Any) -> str:
    if isinstance(item, str) and item == from_text(item):
        return item
    if isinstance(item, dict):
        item = {key: value for key, value in item.items() if value is not None}
    return _JSON + json.dumps(item, ensure_ascii=False, sort_keys=True)


def from_text(item: Any) -> Any:
    """The list item that flatten() was given."""
    if not isinstance(item, str) or not item.startswith(_JSON):
        return item
    try:
        return json.loads(item[len(_JSON) :])
    except ValueError:  # a text of the user that only looks like ours
        return item


def flatten(
    data: Any, prefix: str = "", *, remove_empty: bool = False, separator: str = "."
) -> Dict[str, Any]:
    flattened: Dict[str, Any] = {}

    if isinstance(data, dict):
        for key, value in data.items():
            new_key = f"{prefix}{key}" if prefix == "" else f"{prefix}{separator}{key}"

            # Handle None values
            if value is None:
                if not remove_empty:
                    flattened[new_key] = None
                continue

            # Ignore empty strings if option enabled
            if remove_empty and value == "":
                continue

            if isinstance(value, Primitive):
                flattened[new_key] = value

            elif isinstance(value, list):
                if all(
                    isinstance(item, Primitive) and item == from_text(item)
                    for item in value
                ):
                    if remove_empty:
                        value = [item for item in value if item != ""]
                        if not value:
                            continue
                    flattened[new_key] = value
                else:
                    flattened[new_key] = [
                        _to_text(item) for item in value if item is not None
                    ]

            elif isinstance(value, dict):
                flattened.update(
                    flatten(
                        value, new_key, remove_empty=remove_empty, separator=separator
                    )
                )

    return flattened


def unflatten(data: Dict[str, Any], *, separator: str = ".") -> Dict[str, Any]:
    result: Dict[str, Any] = {}

    for flat_key, value in data.items():
        parts = flat_key.split(separator)
        current = result

        for part in parts[:-1]:
            if part not in current or not isinstance(current[part], dict):
                current[part] = {}
            current = current[part]

        if isinstance(value, list):
            value = [from_text(item) for item in value]
        current[parts[-1]] = value

    return result


def get_inline_relationships(
    nodes: List[GraphNode], edges: List[GraphEdge]
) -> List[Dict[str, Any]]:
    """
    Get the inline relationships for a list of nodes and edges.
    """
    relationships: List[Dict[str, Any]] = []
    for edge in edges:
        source = next((node for node in nodes if node.id == edge.source), None)
        target = next((node for node in nodes if node.id == edge.target), None)
        if source and target:
            relationships.append({"source": source, "edge": edge, "target": target})
    return relationships


def to_json_serializable(obj: Any) -> Any:
    """Convert any object to a JSON-serializable format."""
    from pydantic import BaseModel

    try:
        # Test if already JSON serializable
        json.dumps(obj)
        return obj
    except (TypeError, ValueError):
        # Handle common cases
        if isinstance(obj, BaseModel):
            # Use mode='json' to ensure all Pydantic types are properly serialized
            return (
                obj.model_dump(mode="json")
                if hasattr(obj, "model_dump")
                else obj.dict()
            )
        elif isinstance(obj, (list, tuple)):
            return [to_json_serializable(item) for item in obj]
        elif isinstance(obj, dict):
            return {key: to_json_serializable(value) for key, value in obj.items()}
        else:
            # Convert anything else to string
            return str(obj)
