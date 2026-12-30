"""
In-memory implementation of GraphRepositoryProtocol for testing.

This module provides a lightweight graph repository that stores data in memory,
enabling fast unit tests without requiring a Neo4j database connection.
"""

from datetime import datetime, timezone
from threading import RLock
from typing import Any, Dict, List, Optional
from uuid import uuid4

from flowsint_core.core.graph.repository import LAYOUT


class InMemoryGraphRepository:
    """
    In-memory implementation of GraphRepositoryProtocol for testing.

    Stores nodes and edges in dictionaries, no Neo4j required.
    All operations are synchronous and data is lost when the instance is destroyed.
    """

    def __init__(self):
        self._nodes: Dict[str, Dict[str, Any]] = {}  # element_id -> node_data
        self._edges: Dict[str, Dict[str, Any]] = {}  # element_id -> edge_data
        self._batch_operations: List[tuple] = []
        self._batch_size = 100
        # Repositories of several threads may share the nodes, see the API stand
        self._write_lock = RLock()

    def _generate_element_id(self, prefix: str = "mem") -> str:
        """Generate a unique element ID."""
        return f"{prefix}:{uuid4()}"

    # -------------------------------------------------------------------------
    # Core node operations
    # -------------------------------------------------------------------------

    def create_node(self, node_obj: Dict[str, Any], sketch_id: str) -> Optional[str]:
        """Create or update a single node. Returns element ID."""
        node_key = node_obj.get("nodeKey")
        node_type = node_obj.get("nodeType")

        # Check if node already exists (MERGE behavior)
        for element_id, data in self._nodes.items():
            if (
                data.get("nodeKey") == node_key
                and data.get("nodeType") == node_type
                and data.get("sketch_id") == sketch_id
            ):
                # Update existing node, a deleted one is written anew
                self._nodes[element_id].update(
                    {
                        name: value
                        for name, value in node_obj.items()
                        if data.get("deleted_at") or name not in LAYOUT
                    }
                )
                self._nodes[element_id]["deleted_at"] = None
                return element_id

        # Create new node
        element_id = self._generate_element_id("node")
        self._nodes[element_id] = {
            **node_obj,
            "sketch_id": sketch_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "deleted_at": None,
            "_labels": [node_type] if node_type else ["Node"],
        }
        return element_id

    def get_nodes_without_key(self, sketch_id: str) -> List[Dict[str, Any]]:
        """Nodes written before nodes had keys."""
        return [
            {"id": id, "data": node}
            for id, node in self._nodes.items()
            if node.get("sketch_id") == sketch_id and not node.get("nodeKey")
        ]

    def set_node_keys(self, keys: Dict[str, str], sketch_id: str) -> None:
        """Set keys by element ID; a taken key is made unique."""
        for id, key in keys.items():
            kind = self._nodes[id].get("nodeType")
            taken = any(
                other_id != id
                and other.get("nodeKey") == key
                and other.get("nodeType") == kind
                and other.get("sketch_id") == sketch_id
                for other_id, other in self._nodes.items()
            )
            self._nodes[id]["nodeKey"] = f"{key}#{id}" if taken else key

    def update_node(
        self, element_id: str, updates: Dict[str, Any], sketch_id: str
    ) -> Optional[str]:
        """Update a node by its element ID. Returns element ID."""
        if element_id not in self._nodes:
            return None
        if self._nodes[element_id].get("sketch_id") != sketch_id:
            return None
        if self._nodes[element_id].get("deleted_at") is not None:
            return None
        self._nodes[element_id].update(updates)
        return element_id

    def delete_nodes(self, node_ids: List[str], sketch_id: str) -> int:
        """Soft delete nodes by their element IDs. Returns count soft-deleted."""
        deleted = 0
        deleted_at = datetime.now(timezone.utc).isoformat()
        for node_id in node_ids:
            if node_id in self._nodes:
                if self._nodes[node_id].get("sketch_id") == sketch_id:
                    if self._nodes[node_id].get("deleted_at") is not None:
                        continue

                    # Also soft delete related edges
                    for edge in self._edges.values():
                        if (
                            edge.get("source") == node_id
                            or edge.get("target") == node_id
                        ):
                            if (
                                edge.get("sketch_id") == sketch_id
                                and edge.get("deleted_at") is None
                            ):
                                edge["deleted_at"] = deleted_at

                    self._nodes[node_id]["deleted_at"] = deleted_at
                    deleted += 1
        return deleted

    def delete_all_sketch_nodes(self, sketch_id: str) -> int:
        """Soft delete all nodes for a sketch. Returns count soft-deleted."""
        deleted_at = datetime.now(timezone.utc).isoformat()
        deleted_count = 0

        for data in self._nodes.values():
            if data.get("sketch_id") == sketch_id and data.get("deleted_at") is None:
                data["deleted_at"] = deleted_at
                deleted_count += 1

        for data in self._edges.values():
            if data.get("sketch_id") == sketch_id and data.get("deleted_at") is None:
                data["deleted_at"] = deleted_at

        return deleted_count

    def get_nodes_by_ids(
        self, node_ids: List[str], sketch_id: str
    ) -> List[Dict[str, Any]]:
        """Get nodes by their element IDs."""
        result = []
        for node_id in node_ids:
            if node_id in self._nodes:
                node = self._nodes[node_id]
                if (
                    node.get("sketch_id") == sketch_id
                    and node.get("deleted_at") is None
                ):
                    result.append({"id": node_id, "data": node})
        return result

    def update_nodes_positions(
        self, positions: List[Dict[str, Any]], sketch_id: str
    ) -> int:
        """Update positions for multiple nodes. Returns count updated."""
        updated = 0
        for pos in positions:
            node_id = pos.get("nodeId")
            if node_id in self._nodes:
                if self._nodes[node_id].get("sketch_id") == sketch_id:
                    if self._nodes[node_id].get("deleted_at") is not None:
                        continue
                    self._nodes[node_id]["x"] = pos.get("x")
                    self._nodes[node_id]["y"] = pos.get("y")
                    updated += 1
        return updated

    # -------------------------------------------------------------------------
    # Core relationship operations
    # -------------------------------------------------------------------------

    def create_relationship(self, rel_obj: Dict[str, Any], sketch_id: str) -> None:
        """Create a relationship between two nodes."""
        rel_obj.get("from_type")
        from_key = rel_obj.get("from_key")
        rel_obj.get("to_type")
        to_key = rel_obj.get("to_key")
        rel_label = rel_obj.get("rel_label", "RELATED_TO")

        # Find source and target nodes
        source_id = None
        target_id = None

        for eid, node in self._nodes.items():
            if node.get("sketch_id") != sketch_id:
                continue
            if node.get("deleted_at") is not None:
                continue
            if node.get("nodeKey") == from_key:
                source_id = eid
            if node.get("nodeKey") == to_key:
                target_id = eid

        if source_id and target_id:
            # MERGE behavior: one relationship of a type between two nodes
            element_id = self._find_edge(
                source_id, target_id, rel_label
            ) or self._generate_element_id("rel")
            self._edges[element_id] = {
                **rel_obj,
                "source": source_id,
                "target": target_id,
                "type": rel_label,
                "sketch_id": sketch_id,
                "deleted_at": None,
            }

    def _find_edge(
        self,
        source: str,
        target: str,
        type_: str,
        properties: Optional[Dict[str, Any]] = None,
    ) -> Optional[str]:
        for id, edge in self._edges.items():
            if (edge["source"], edge["target"], edge["type"]) == (
                source,
                target,
                type_,
            ) and (properties is None or edge.get("properties") == properties):
                return id
        return None

    def create_relationship_by_element_id(
        self,
        from_element_id: str,
        to_element_id: str,
        rel_label: str,
        sketch_id: str,
    ) -> Optional[Dict[str, Any]]:
        """Create a relationship using element IDs."""
        if from_element_id not in self._nodes or to_element_id not in self._nodes:
            return None
        if self._nodes[from_element_id].get("deleted_at") is not None:
            return None
        if self._nodes[to_element_id].get("deleted_at") is not None:
            return None

        element_id = self._generate_element_id("rel")
        edge_data = {
            "source": from_element_id,
            "target": to_element_id,
            "type": rel_label,
            "sketch_id": sketch_id,
            "deleted_at": None,
        }
        self._edges[element_id] = edge_data
        return {"sketch_id": sketch_id}

    def update_relationship(
        self, element_id: str, rel_obj: Dict[str, Any], sketch_id: str
    ) -> Optional[Dict[str, Any]]:
        """Update a relationship by its element ID."""
        if element_id not in self._edges:
            return None
        if self._edges[element_id].get("sketch_id") != sketch_id:
            return None
        if self._edges[element_id].get("deleted_at") is not None:
            return None
        self._edges[element_id].update(rel_obj)
        return {
            "id": element_id,
            "type": self._edges[element_id].get("type"),
            "data": self._edges[element_id],
        }

    def delete_relationships(self, relationship_ids: List[str], sketch_id: str) -> int:
        """Soft delete relationships by their element IDs. Returns count soft-deleted."""
        deleted = 0
        deleted_at = datetime.now(timezone.utc).isoformat()
        for rel_id in relationship_ids:
            if rel_id in self._edges:
                if self._edges[rel_id].get("sketch_id") == sketch_id:
                    if self._edges[rel_id].get("deleted_at") is not None:
                        continue
                    self._edges[rel_id]["deleted_at"] = deleted_at
                    deleted += 1
        return deleted

    # -------------------------------------------------------------------------
    # Graph queries
    # -------------------------------------------------------------------------

    def get_sketch_graph(
        self, sketch_id: str, limit: Optional[int] = 100000
    ) -> Dict[str, List[Dict[str, Any]]]:
        """Get all nodes and edges for a sketch."""
        nodes = []
        node_ids = set()

        for eid, data in self._nodes.items():
            if data.get("sketch_id") == sketch_id and data.get("deleted_at") is None:
                nodes.append(
                    {
                        "id": eid,
                        "labels": data.get("_labels", ["Node"]),
                        "data": data,
                    }
                )
                node_ids.add(eid)
                if limit is not None and len(nodes) >= limit:
                    break

        edges = []
        for eid, data in self._edges.items():
            if data.get("sketch_id") == sketch_id and data.get("deleted_at") is None:
                if data.get("source") in node_ids and data.get("target") in node_ids:
                    edges.append(
                        {
                            "id": eid,
                            "type": data.get("type", "RELATED_TO"),
                            "source": data.get("source"),
                            "target": data.get("target"),
                            "data": {**data, **data.get("properties", {})},
                        }
                    )

        return {"nodes": nodes, "edges": edges}

    def get_neighbors(self, node_id: str, sketch_id: str) -> Dict[str, Any]:
        """Get a node and all its direct relationships."""
        if node_id not in self._nodes:
            return {"nodes": [], "edges": []}

        center = self._nodes[node_id]
        if center.get("sketch_id") != sketch_id:
            return {"nodes": [], "edges": []}
        if center.get("deleted_at") is not None:
            return {"nodes": [], "edges": []}

        nodes = {node_id: {"id": node_id, "data": center}}
        edges = {}

        for eid, edge in self._edges.items():
            if edge.get("sketch_id") != sketch_id:
                continue
            if edge.get("deleted_at") is not None:
                continue

            source = edge.get("source")
            target = edge.get("target")

            if source == node_id:
                # Outgoing edge
                if target in self._nodes:
                    if self._nodes[target].get("deleted_at") is not None:
                        continue
                    nodes[target] = {"id": target, "data": self._nodes[target]}
                    edges[eid] = {
                        "id": eid,
                        "source": source,
                        "target": target,
                        "type": edge.get("type"),
                        "data": {**edge, **edge.get("properties", {})},
                    }
            elif target == node_id:
                # Incoming edge
                if source in self._nodes:
                    if self._nodes[source].get("deleted_at") is not None:
                        continue
                    nodes[source] = {"id": source, "data": self._nodes[source]}
                    edges[eid] = {
                        "id": eid,
                        "source": source,
                        "target": target,
                        "type": edge.get("type"),
                        "data": {**edge, **edge.get("properties", {})},
                    }

        return {"nodes": list(nodes.values()), "edges": list(edges.values())}

    # -------------------------------------------------------------------------
    # Merge operations
    # -------------------------------------------------------------------------

    def merge_nodes(
        self,
        merged_ids: List[str],
        target_id: str,
        properties: Dict[str, Any],
        sketch_id: str,
        key: Optional[str] = None,
    ) -> Optional[str]:
        """Set the properties and delete the nodes; the relationships are only
        moved by Neo4j, see test_merge_nodes_neo4j.py."""
        self._nodes[target_id].update(properties)
        for id in merged_ids:
            self._nodes[id].update(deleted_at="now", nodeKey=f"merged:{id}")
        if key:
            self.set_node_keys({target_id: key}, sketch_id)
        return target_id

    # -------------------------------------------------------------------------
    # Batch operations
    # -------------------------------------------------------------------------

    def batch_create_nodes(
        self, nodes: List[Dict[str, Any]], sketch_id: str
    ) -> Dict[str, Any]:
        """Create multiple nodes in a single batch."""
        node_ids = []
        errors = []

        for idx, node_obj in enumerate(nodes):
            try:
                element_id = self.create_node(node_obj, sketch_id)
                if element_id:
                    node_ids.append(element_id)
            except Exception as e:
                errors.append(f"Node {idx}: {str(e)}")

        return {
            "nodes_created": len(node_ids),
            "node_ids": node_ids,
            "errors": errors,
        }

    def batch_create_edges_by_element_id(
        self, edges: List[Dict[str, Any]], sketch_id: str
    ) -> Dict[str, Any]:
        """Create multiple edges using element IDs in a single batch."""
        created = existing = 0
        errors = []

        for idx, edge in enumerate(edges):
            try:
                from_id = edge.get("from_element_id")
                to_id = edge.get("to_element_id")
                rel_label = edge.get("rel_label", "RELATED_TO")

                if not from_id or not to_id:
                    errors.append(
                        f"Edge {idx}: Missing required fields (from_element_id or to_element_id)"
                    )
                    continue

                properties = {
                    name: value
                    for name, value in edge.items()
                    if name not in ("from_element_id", "to_element_id", "rel_label")
                }
                if self._find_edge(from_id, to_id, rel_label, properties):
                    existing += 1
                    continue
                result = self.create_relationship_by_element_id(
                    from_id, to_id, rel_label, sketch_id
                )
                if result:
                    # Apart: "source" is the evidence there and a node here
                    self._edges[list(self._edges)[-1]]["properties"] = properties
                    created += 1
            except Exception as e:
                errors.append(f"Edge {idx}: {str(e)}")

        return {"edges_created": created, "edges_existing": existing, "errors": errors}

    def add_to_batch(self, operation_type: str, **kwargs: Any) -> None:
        """Add an operation to the batch queue."""
        if operation_type not in ("node", "relationship"):
            raise ValueError(f"Unknown operation type: {operation_type}")

        self._batch_operations.append((operation_type, kwargs))

        if len(self._batch_operations) >= self._batch_size:
            self.flush_batch()

    def flush_batch(self) -> None:
        """Execute all batched operations."""
        with self._write_lock:
            for op_type, kwargs in self._batch_operations:
                if op_type == "node":
                    self.create_node(kwargs["node_obj"], kwargs["sketch_id"])
                elif op_type == "relationship":
                    self.create_relationship(kwargs["rel_obj"], kwargs["sketch_id"])
        self._batch_operations.clear()

    def clear_batch(self) -> None:
        """Clear the batch without executing."""
        self._batch_operations.clear()

    def set_batch_size(self, size: int) -> None:
        """Set the batch size for auto-flushing."""
        if size < 1:
            raise ValueError("Batch size must be at least 1")
        self._batch_size = size

    # -------------------------------------------------------------------------
    # Custom queries
    # -------------------------------------------------------------------------

    def query(
        self, cypher: str, parameters: Dict[str, Any] = {}
    ) -> List[Dict[str, Any]]:
        """
        Execute a custom Cypher query.

        Note: In-memory implementation doesn't support Cypher.
        Override this method or mock it for specific test cases.
        """
        return []

    # -------------------------------------------------------------------------
    # Context manager
    # -------------------------------------------------------------------------

    def __enter__(self):
        """Context manager entry."""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit - auto-flush batch on success."""
        if exc_type is None:
            self.flush_batch()
        else:
            self.clear_batch()

    # -------------------------------------------------------------------------
    # Test helpers
    # -------------------------------------------------------------------------

    def get_node_count(self, sketch_id: Optional[str] = None) -> int:
        """Get total node count, optionally filtered by sketch_id."""
        if sketch_id:
            return sum(
                1
                for n in self._nodes.values()
                if n.get("sketch_id") == sketch_id and n.get("deleted_at") is None
            )
        return sum(1 for n in self._nodes.values() if n.get("deleted_at") is None)

    def get_edge_count(self, sketch_id: Optional[str] = None) -> int:
        """Get total edge count, optionally filtered by sketch_id."""
        if sketch_id:
            return sum(
                1
                for e in self._edges.values()
                if e.get("sketch_id") == sketch_id and e.get("deleted_at") is None
            )
        return sum(1 for e in self._edges.values() if e.get("deleted_at") is None)

    def clear(self) -> None:
        """Clear all data (useful between tests)."""
        self._nodes.clear()
        self._edges.clear()
        self._batch_operations.clear()
