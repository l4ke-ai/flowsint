"""Graph identities independent of display labels.

Unknown identity is deliberately distinct: a name, title or filename does not
prove two records are the same entity. Adapters can supply a stable nodeKey.
"""

import hashlib
import json
from collections import Counter
from typing import Any
from uuid import uuid4


def natural_node_key(node_type: str, properties: dict[str, Any]) -> str | None:
    p = properties
    fields = {
        "domain": ("domain",),
        "website": ("url",),
        "ip": ("address",),
        "email": ("email",),
        "phone": ("number",),
        "identifier": ("scheme", "country", "value"),
        "username": ("platform", "value"),
        "sourcerecord": ("record_key",),
    }
    values = None
    if node_type == "identifier" and (
        not p.get("scheme") or p.get("scheme") == "other"
    ):
        return None
    if node_type in fields:
        keys = fields[node_type]
        if p.get(keys[-1]):
            values = [p.get(k) for k in keys]
    elif node_type == "socialaccount":
        namespace = p.get("platform") or p.get("source")
        external_id = p.get("vk_id") or p.get("id")
        if namespace and external_id:
            values = [namespace, external_id]
        elif p.get("profile_url"):
            values = [p["profile_url"].rstrip("/")]
    elif node_type == "message":
        namespace = p.get("platform") or p.get("source")
        chat = p.get("chat_id") or p.get("channel_id")
        if (
            namespace
            and p.get("message_id")
            and (str(namespace).lower() != "telegram" or chat)
        ):
            values = [
                namespace,
                p.get("chat_id") or p.get("channel_id"),
                p["message_id"],
            ]
    elif node_type == "file" and p.get("sha256"):
        values = [p["sha256"]]
    elif node_type == "organization":
        for key in ("ogrn", "inn"):
            if p.get(key):
                values = [key, p[key]]
                break
    if values is None:
        return None
    payload = json.dumps(
        [node_type, *values], ensure_ascii=False, sort_keys=True, default=str
    )
    return "v1:" + hashlib.sha256(payload.encode()).hexdigest()


def entity_node_key(entity: Any, node_type: str) -> str:
    existing = (
        entity.get("nodeKey")
        if isinstance(entity, dict)
        else getattr(entity, "nodeKey", None)
    )
    if existing:
        return str(existing)
    props = entity.model_dump(mode="json") if hasattr(entity, "model_dump") else entity
    key = natural_node_key(node_type, props) or "uuid:" + str(uuid4())
    if isinstance(entity, dict):
        entity["nodeKey"] = key
    else:
        entity.nodeKey = key
    return key


def plan_legacy_keys(rows: list[dict]) -> list[dict]:
    """Backfill without merging or deleting existing nodes/relationships."""
    candidates = []
    for row in rows:
        data = row["data"]
        props = {
            k.removeprefix("nodeProperties."): v
            for k, v in data.items()
            if k.startswith("nodeProperties.")
        }
        kind = data.get("nodeType") or data.get("type")
        key = data.get("nodeKey") or natural_node_key(kind, props)
        candidates.append((row, kind, key))
    counts = Counter(
        (r["data"].get("sketch_id"), kind, key) for r, kind, key in candidates if key
    )
    updates = []
    for row, kind, key in candidates:
        if row["data"].get("nodeKey"):
            continue
        scope = (row["data"].get("sketch_id"), kind, key)
        if not key or counts[scope] != 1:
            key = "legacy:" + row["id"]
        updates.append({"id": row["id"], "key": key})
    return updates
