"""
Graph database repository for Neo4j operations.

This module provides a repository pattern implementation for Neo4j,
handling raw GraphDict object and operations with batching support.
"""

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from .connection import SKETCH_NODE, Neo4jConnection
from .types import NEW_KEY, GraphDict


def _label(name: Any, parameter: str) -> str:
    """How to refer to a node label in a query.

    Neo4j uses no index for a label that comes as a parameter, so each write
    would read all the nodes of the type. A label with anything but letters,
    digits, spaces, "_" and "-" stays a parameter: it could change the query.
    So does the common label: a constraint of one type would apply to all nodes.
    """
    if isinstance(name, str) and re.fullmatch(r"[\w -]+", name) and name != SKETCH_NODE:
        return f"`{name}`"
    return f"$(${parameter})"


# What the user arranges in the graph: set for a new node only, so that writing
# the same entity again does not move or repaint it
LAYOUT = frozenset(
    {
        "x",
        "y",
        "nodeSize",
        "nodeColor",
        "nodeIcon",
        "nodeImage",
        "nodeFlag",
        "nodeShape",
        "nodeMetadata.created_at",
    }
)


class Neo4jGraphRepository:
    """
    Neo4j main implementation of the graph repository.

    This class follows the Repository pattern, providing a clean abstraction
    over Neo4j operations and handling batching for improved performance.

    Implements GraphRepositoryProtocol for dependency injection.
    """

    def __init__(self, neo4j_connection: Optional[Neo4jConnection] = None):
        """
        Initialize the graph repository.

        Args:
            neo4j_connection: Optional Neo4j connection instance.
                             If None, uses the singleton instance.
        """
        self._connection = neo4j_connection or Neo4jConnection.get_instance()
        self._batch_operations: List[Tuple[str, Dict[str, Any]]] = []
        self._batch_size = 100

    def create_node(
        self,
        node_obj: GraphDict,
        sketch_id: str,
    ) -> Optional[str]:
        """
        Create or update a single node in Neo4j.

        Supported signature:
        1. GraphDict object: create_node(obj)

        Args:
            node_obj: a GraphDict object
            sketch_id: str

        Returns:
            Element ID of created/updated node
        """
        if not self._connection:
            return None

        self._index([node_obj])
        query, params = self._build_node_query(node_obj, sketch_id)
        # Repeats the query if it has met another one in a deadlock
        result = self._connection.execute_write(query, params)
        return result[0]["id"] if result else None

    def create_relationship(
        self,
        rel_obj: GraphDict,
        sketch_id: str,
    ) -> None:
        """
        Create a relationship between two nodes.

        Supports one signature:
         - Pydantic objects: create_relationship(relation, sketch_id="...")

        Args:
            rel_obj: the GraphDict object
            sketch_id: Investigation sketch ID (required)
        """
        if not self._connection:
            return

        query, params = self._build_relationship_query(rel_obj, sketch_id)

        self._connection.execute_write(query, params)

    def add_to_batch(self, operation_type: str, **kwargs: Any) -> None:
        """
        Add an operation to the batch queue.

        Args:
            operation_type: Type of operation ("node" or "relationship")
            **kwargs: Operation parameters
        """
        if operation_type == "node":
            self._index([kwargs["node_obj"]])
            query, params = self._build_node_query(**kwargs)
        elif operation_type == "relationship":
            query, params = self._build_relationship_query(**kwargs)
        else:
            raise ValueError(f"Unknown operation type: {operation_type}")

        self._batch_operations.append((query, params))

        # Auto-flush if batch is full
        if len(self._batch_operations) >= self._batch_size:
            self.flush_batch()

    def _index(self, nodes: List[GraphDict]) -> None:
        """Let the queries find nodes of these types by key and by label."""
        if not self._connection:
            return
        for label in {_label(node.get("nodeType"), "") for node in nodes}:
            if label.startswith("`"):
                self._connection.ensure_unique(label, ("sketch_id", "nodeKey"))
                self._connection.ensure_index(label, ("sketch_id", "nodeLabel"))

    def _any_type(self) -> str:
        """The label that lets a query find the nodes of a sketch by an index.

        Nothing if some nodes may lack it: without a label they are all found.
        """
        if self._connection and self._connection.label_sketch_nodes():
            return f":{SKETCH_NODE}"
        return ""

    def _build_node_query(
        self, node_obj: GraphDict, sketch_id: str
    ) -> Tuple[str, Dict[str, Any]]:
        node_key = node_obj["nodeKey"]
        params = {
            # flat with keys containing "."
            "props": {k: v for k, v in node_obj.items() if k not in LAYOUT},
            "layout": {k: v for k, v in node_obj.items() if k in LAYOUT},
            "node_type": node_obj.get("nodeType"),
            "node_label": node_obj.get("nodeLabel"),
            "node_key": node_key,
            "adopt": not node_key.startswith(NEW_KEY),
            "sketch_id": sketch_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

        # A node from before the keys may still have none, see
        # GraphService._add_missing_keys(). It is found by its label once.
        query = """
        OPTIONAL MATCH (keyed:<label> { nodeKey: $node_key, sketch_id: $sketch_id })
        WITH count(keyed) AS keyed
        OPTIONAL MATCH (old:<label> { nodeLabel: $node_label, sketch_id: $sketch_id })
        WHERE keyed = 0 AND $adopt AND old.nodeKey IS NULL
        WITH old LIMIT 1
        FOREACH (node IN CASE WHEN old IS NULL THEN [] ELSE [old] END |
            SET node.nodeKey = $node_key)
        MERGE (n:<label> { nodeKey: $node_key, sketch_id: $sketch_id })
        ON CREATE SET n.created_at = $created_at, n.nodeLabel = $node_key,
            n.deleted_at = $created_at
        SET n += CASE WHEN n.deleted_at IS NULL THEN {} ELSE $layout END
        SET n += $props, n.sketch_id = $sketch_id
        SET n.deleted_at = null
        SET n:<any>
        RETURN elementId(n) AS id
        """.replace("<label>", _label(node_obj.get("nodeType"), "node_type")).replace(
            "<any>", SKETCH_NODE
        )

        return query, params

    def _build_relationship_query(
        self,
        rel_obj: GraphDict,
        sketch_id: str,
    ) -> Tuple[str, Dict[str, Any]]:
        from_type = rel_obj["from_type"]
        from_key = rel_obj["from_key"]
        to_type = rel_obj["to_type"]
        to_key = rel_obj["to_key"]
        rel_label = rel_obj["rel_label"]

        params = {
            "from_type": from_type,
            "to_type": to_type,
            "rel_label": rel_label,
            "from_key": from_key,
            "to_key": to_key,
            "sketch_id": sketch_id,
            "props": rel_obj,
        }

        query = """
        MATCH (from:<from> {nodeKey: $from_key, sketch_id: $sketch_id})
        WHERE from.deleted_at IS NULL
        MATCH (to:<to> {nodeKey: $to_key, sketch_id: $sketch_id})
        WHERE to.deleted_at IS NULL
        MERGE (from)-[r:$($rel_label) {sketch_id: $sketch_id}]->(to)
        SET r += $props, r.sketch_id = $sketch_id
        SET r.deleted_at = null
        """.replace("<from>", _label(from_type, "from_type")).replace(
            "<to>", _label(to_type, "to_type")
        )

        return query, params

    def flush_batch(self) -> None:
        """Execute all batched operations in a single transaction."""
        if not self._batch_operations:
            return

        if not self._connection:
            self._batch_operations.clear()
            return

        try:
            self._connection.execute_batch(self._batch_operations)
        finally:
            self._batch_operations.clear()

    def clear_batch(self) -> None:
        """Clear the batch without executing."""
        self._batch_operations.clear()

    def set_batch_size(self, size: int) -> None:
        """
        Set the batch size for auto-flushing.

        Args:
            size: Number of operations to batch before auto-flush
        """
        if size < 1:
            raise ValueError("Batch size must be at least 1")
        self._batch_size = size

    def batch_create_nodes(
        self,
        nodes: List[GraphDict],
        sketch_id: str,
    ) -> Dict[str, Any]:
        """
        Create multiple nodes in a single batch transaction.

        Args:
            nodes: List of GraphDict model instances to insert
            sketch_id: investigation sketch id

        Returns:
            Dictionary with:
                - nodes_created: Number of successfully created nodes
                - node_ids: List of created node element IDs
                - errors: List of error messages for failed nodes
        """
        if not self._connection:
            return {
                "nodes_created": 0,
                "node_ids": [],
                "errors": ["No database connection"],
            }

        if not nodes:
            return {"nodes_created": 0, "node_ids": [], "errors": []}

        self._index(nodes)

        # Build all queries
        batch_operations = []
        errors = []

        for idx, node_obj in enumerate(nodes):
            try:
                query, params = self._build_node_query(
                    node_obj=node_obj, sketch_id=sketch_id
                )
                batch_operations.append((query, params))
            except Exception as e:
                errors.append(f"Node {idx}: {str(e)}")

        # Execute batch
        if not batch_operations:
            return {"nodes_created": 0, "node_ids": [], "errors": errors}

        try:
            # Execute all operations in a single transaction
            results = self._connection.execute_batch(batch_operations)

            # Extract node IDs from results
            node_ids = []
            if results:
                for result in results:
                    if result and len(result) > 0 and "id" in result[0]:
                        node_ids.append(result[0]["id"])

            return {
                "nodes_created": len(node_ids),
                "node_ids": node_ids,
                "errors": errors,
            }
        except Exception as e:
            errors.append(f"Batch execution failed: {str(e)}")
            return {"nodes_created": 0, "node_ids": [], "errors": errors}

    def batch_create_edges_by_element_id(
        self,
        edges: List[GraphDict],
        sketch_id: str,
    ) -> GraphDict:
        """
        Create multiple relationships between known nodes in a single transaction.

        A relationship with the same ends, type and properties is not repeated.

        Args:
            edges: List of edge dictionaries, each with:
                - from_element_id: Source node element ID
                - to_element_id: Target node element ID
                - rel_label: Relationship type/label
                - any other names: Properties of the relationship
            sketch_id: Investigation sketch ID

        Returns:
            Dictionary with:
                - edges_created: Number of new relationships
                - edges_existing: Number of those that were there already
                - errors: List of error messages for failed edges
        """
        summary: GraphDict = {"edges_created": 0, "edges_existing": 0, "errors": []}
        errors = summary["errors"]
        if not self._connection:
            errors.append("No database connection")
            return summary

        # The names of the properties may come from a file, so they are a
        # parameter as well: in the text of the query they could change it
        query = """
        MATCH (from) WHERE elementId(from) = $from_id
            AND from.sketch_id = $sketch_id AND from.deleted_at IS NULL
        MATCH (to) WHERE elementId(to) = $to_id
            AND to.sketch_id = $sketch_id AND to.deleted_at IS NULL
        OPTIONAL MATCH (from)-[same:$($rel_type)]->(to)
        WHERE all(name IN keys($props) WHERE same[name] = $props[name])
        WITH from, to, same ORDER BY same.deleted_at IS NOT NULL LIMIT 1
        WITH from, to, same, same IS NULL OR same.deleted_at IS NOT NULL AS created
        FOREACH (_ IN CASE WHEN same IS NULL THEN [1] ELSE [] END |
            CREATE (from)-[new:$($rel_type)]->(to) SET new = $props)
        FOREACH (old IN CASE WHEN same IS NULL THEN [] ELSE [same] END |
            SET old.deleted_at = null)
        RETURN created
        """
        batch_operations = []
        numbers = []
        for idx, edge in enumerate(edges):
            props = {name: value for name, value in edge.items() if value is not None}
            from_id = props.pop("from_element_id", None)
            to_id = props.pop("to_element_id", None)
            rel_type = props.pop("rel_label", None) or "RELATED_TO"
            if not from_id or not to_id:
                errors.append(
                    f"Edge {idx}: Missing required fields (from_element_id or to_element_id)"
                )
                continue
            params = {
                "from_id": from_id,
                "to_id": to_id,
                "rel_type": rel_type,
                "sketch_id": sketch_id,
                "props": {**props, "sketch_id": sketch_id},
            }
            batch_operations.append((query, params))
            numbers.append(idx)

        if not batch_operations:
            return summary
        try:
            results = self._connection.execute_batch(batch_operations)
        except Exception as e:
            errors.append(f"Batch execution failed: {str(e)}")
            return summary
        for idx, rows in zip(numbers, results):
            if not rows:
                errors.append(f"Edge {idx}: a node of it is not in the sketch")
            elif rows[0]["created"]:
                summary["edges_created"] += 1
            else:
                summary["edges_existing"] += 1
        return summary

    def get_nodes_without_key(self, sketch_id: str) -> List[Dict[str, Any]]:
        """Nodes written before nodes had keys, the deleted ones last."""
        if not self._connection:
            return []
        query = f"""
        MATCH (n{self._any_type()})
        WHERE n.sketch_id = $sketch_id AND n.nodeKey IS NULL AND n.nodeType IS NOT NULL
        RETURN elementId(n) AS id, properties(n) AS data
        ORDER BY n.deleted_at IS NOT NULL, n.created_at
        """
        return self._connection.query(query, {"sketch_id": sketch_id})

    def set_node_keys(self, keys: Dict[str, str], sketch_id: str) -> None:
        """Set keys by element ID.

        If another node of the type has the key, the node gets a key of its own:
        two nodes with one key would both receive every later write.
        """
        if not self._connection or not keys:
            return
        taken = {
            (row["type"], row["key"])
            for row in self._connection.query(
                f"""
                MATCH (n{self._any_type()})
                WHERE n.sketch_id = $sketch_id AND n.nodeKey IS NOT NULL
                RETURN n.nodeType AS type, n.nodeKey AS key
                """,
                {"sketch_id": sketch_id},
            )
        }
        types = self._connection.query(
            """
            UNWIND $ids AS id
            MATCH (n) WHERE elementId(n) = id AND n.sketch_id = $sketch_id
            RETURN id, n.nodeType AS type
            """,
            {"ids": list(keys), "sketch_id": sketch_id},
        )
        rows = []
        for node in types:
            id, key = node["id"], keys[node["id"]]
            if (node["type"], key) in taken:
                key = f"{key}#{id}"
            taken.add((node["type"], key))
            rows.append({"id": id, "key": key})
        self._connection.execute_write(
            """
            UNWIND $rows AS row
            MATCH (n) WHERE elementId(n) = row.id
            SET n.nodeKey = row.key
            """,
            {"rows": rows},
        )

    def update_node(
        self, element_id: str, updates: GraphDict, sketch_id: str
    ) -> Optional[str]:
        if not self._connection:
            return None

        query = """
        MATCH (n)
        WHERE elementId(n) = $element_id AND n.sketch_id = $sketch_id AND n.deleted_at IS NULL
        SET n += $props, n.sketch_id = $sketch_id
        RETURN elementId(n) AS id
        """

        params = {
            "element_id": element_id,
            "sketch_id": sketch_id,
            "props": updates,
        }

        result = self._connection.query(query, params)
        return result[0]["id"] if result else None

    def delete_nodes(self, node_ids: List[str], sketch_id: str) -> int:
        """
        Soft delete nodes by their element IDs.

        Args:
            node_ids: List of Neo4j element IDs
            sketch_id: Investigation sketch ID (for safety)

        Returns:
            Number of nodes soft-deleted
        """
        if not self._connection or not node_ids:
            return 0

        query = """
        UNWIND $node_ids AS node_id
        MATCH (n)
        WHERE elementId(n) = node_id AND n.sketch_id = $sketch_id AND n.deleted_at IS NULL
        OPTIONAL MATCH (n)-[r]-()
        WHERE r.sketch_id = $sketch_id AND r.deleted_at IS NULL
        SET n.deleted_at = $deleted_at
        SET r.deleted_at = $deleted_at
        RETURN count(DISTINCT n) as deleted_count
        """

        result = self._connection.query(
            query,
            {
                "node_ids": node_ids,
                "sketch_id": sketch_id,
                "deleted_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        return result[0]["deleted_count"] if result else 0

    def delete_relationships(self, relationship_ids: List[str], sketch_id: str) -> int:
        """
        Soft delete relationships by their element IDs.

        Args:
            relationship_ids: List of Neo4j element IDs
            sketch_id: Investigation sketch ID (for safety)

        Returns:
            Number of relationships soft-deleted
        """
        if not self._connection or not relationship_ids:
            return 0

        query = """
        UNWIND $relationship_ids AS rel_id
        MATCH ()-[r]->()
        WHERE elementId(r) = rel_id AND r.sketch_id = $sketch_id AND r.deleted_at IS NULL
        SET r.deleted_at = $deleted_at
        RETURN count(r) as deleted_count
        """

        result = self._connection.query(
            query,
            {
                "relationship_ids": relationship_ids,
                "sketch_id": sketch_id,
                "deleted_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        return result[0]["deleted_count"] if result else 0

    def delete_all_sketch_nodes(self, sketch_id: str) -> int:
        """
        Soft delete all nodes and relationships for a sketch.

        Args:
            sketch_id: Investigation sketch ID

        Returns:
            Number of nodes soft-deleted
        """
        if not self._connection:
            return 0

        query = f"""
        OPTIONAL MATCH (n{self._any_type()})
        WHERE n.sketch_id = $sketch_id AND n.deleted_at IS NULL
        OPTIONAL MATCH (n)-[r]-()
        WHERE r.sketch_id = $sketch_id AND r.deleted_at IS NULL
        SET n.deleted_at = $deleted_at
        SET r.deleted_at = $deleted_at
        RETURN count(DISTINCT n) as deleted_count
        """

        result = self._connection.query(
            query,
            {
                "sketch_id": sketch_id,
                "deleted_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        return result[0]["deleted_count"] if result else 0

    def get_sketch_graph(
        self, sketch_id: str, limit: Optional[int] = 100000
    ) -> Dict[str, List[Dict[str, Any]]]:
        """
        Get all nodes and edges for a sketch.

        Args:
            sketch_id: Investigation sketch ID
            limit: Maximum number of nodes to return, None for all of them

        Returns:
            Dictionary with 'nodes' and 'edges' lists
        """
        if not self._connection:
            return {"nodes": [], "edges": []}

        # Get all nodes for the sketch
        # Use OPTIONAL MATCH to avoid Neo4j warning when sketch_id property doesn't exist yet
        nodes_query = f"""
        OPTIONAL MATCH (n{self._any_type()})
        WHERE n.sketch_id = $sketch_id AND n.deleted_at IS NULL
        WITH n
        WHERE n IS NOT NULL
        RETURN elementId(n) as id,
               [label IN labels(n) WHERE label <> '{SKETCH_NODE}'] as labels,
               properties(n) as data
        """
        params: Dict[str, Any] = {"sketch_id": sketch_id}
        if limit is not None:
            nodes_query += "LIMIT $limit"
            params["limit"] = limit
        nodes_result = self._connection.query(nodes_query, params)

        if not nodes_result:
            return {"nodes": [], "edges": []}

        node_ids = [record["id"] for record in nodes_result]
        # Get all edges of these nodes. The other end is checked below: Neo4j
        # would look through the whole list of nodes for every edge.
        rels_query = """
        UNWIND $node_ids AS nid
        MATCH (a) WHERE elementId(a) = nid
        MATCH (a)-[r]->(b)
        WHERE r.deleted_at IS NULL AND b.deleted_at IS NULL
        RETURN elementId(r) as id, type(r) as type, elementId(a) as source,
               elementId(b) as target, properties(r) as data
        """
        rels_result = self._connection.query(rels_query, {"node_ids": node_ids})
        found = set(node_ids)
        edges = [edge for edge in rels_result or [] if edge["target"] in found]
        return {"nodes": nodes_result, "edges": edges}

    def update_relationship(
        self, element_id: str, rel_obj: GraphDict, sketch_id: str
    ) -> Optional[Dict[str, Any]]:
        if not self._connection:
            return None

        new_label = rel_obj.pop("label", None)

        if new_label:
            # Neo4j relationship types are immutable, so we need to
            # delete the old relationship and create a new one with the new type.
            query = """
            MATCH (a)-[r]->(b)
            WHERE elementId(r) = $element_id AND r.sketch_id = $sketch_id AND r.deleted_at IS NULL
            WITH a, b, r, properties(r) AS old_props
            DELETE r
            CREATE (a)-[r2:$($new_label)]->(b)
            SET r2 = old_props
            SET r2 += $props, r2.sketch_id = $sketch_id
            SET r2.deleted_at = null
            RETURN
                elementId(r2) AS id,
                type(r2) AS type,
                properties(r2) AS data
            """
        else:
            query = """
            MATCH ()-[r]->()
            WHERE elementId(r) = $element_id AND r.sketch_id = $sketch_id AND r.deleted_at IS NULL
            SET r += $props, r.sketch_id = $sketch_id
            RETURN
                elementId(r) AS id,
                type(r) AS type,
                properties(r) AS data
            """

        params = {
            "element_id": element_id,
            "sketch_id": sketch_id,
            "new_label": new_label,
            "props": rel_obj,
        }

        result = self._connection.query(query, params)
        return result[0] if result else None

    def create_relationship_by_element_id(
        self,
        from_element_id: str,
        to_element_id: str,
        rel_label: str,
        sketch_id: str,
    ) -> Optional[Dict[str, Any]]:
        """
        Create a relationship between two nodes using their element IDs.

        Args:
            from_element_id: Source node element ID
            to_element_id: Target node element ID
            rel_label: Relationship type
            sketch_id: Investigation sketch ID

        Returns:
            Created relationship properties or None
        """
        if not self._connection:
            return None
        serialized_props = {}
        serialized_props["sketch_id"] = sketch_id

        props_str = ", ".join([f"{k}: ${k}" for k in serialized_props.keys()])
        rel_props = f"{{{props_str}}}"

        query = f"""
        MATCH (a) WHERE elementId(a) = $from_id AND a.sketch_id = $sketch_id AND a.deleted_at IS NULL
        MATCH (b) WHERE elementId(b) = $to_id AND b.sketch_id = $sketch_id AND b.deleted_at IS NULL
        MERGE (a)-[r:$($rel_label) {rel_props}]->(b)
        SET r.deleted_at = null
        RETURN properties(r) as rel
        """

        params = {
            "from_id": from_element_id,
            "to_id": to_element_id,
            "rel_label": rel_label,
            "sketch_id": sketch_id,
        }

        result = self._connection.query(query, params)
        return result[0]["rel"] if result else None

    def query(
        self, cypher: str, parameters: Dict[str, Any] = {}
    ) -> List[Dict[str, Any]]:
        """
        Execute a custom Cypher query.

        Args:
            cypher: Cypher query string
            parameters: Query parameters

        Returns:
            List of result records
        """
        if not self._connection:
            return []

        return self._connection.query(cypher, parameters)

    def update_nodes_positions(
        self, positions: List[Dict[str, Any]], sketch_id: str
    ) -> int:
        """
        Update positions (x, y) for multiple nodes in batch.

        Args:
            positions: List of dicts with keys 'nodeId', 'x', 'y'
            sketch_id: Investigation sketch ID (for safety)

        Returns:
            Number of nodes updated
        """
        if not self._connection or not positions:
            return 0

        query = """
        UNWIND $positions AS pos
        MATCH (n)
        WHERE elementId(n) = pos.nodeId AND n.sketch_id = $sketch_id AND n.deleted_at IS NULL
        SET n.x = pos.x, n.y = pos.y
        RETURN count(n) as updated_count
        """

        params = {"positions": positions, "sketch_id": sketch_id}

        result = self._connection.query(query, params)
        return result[0]["updated_count"] if result else 0

    def get_nodes_by_ids(
        self, node_ids: List[str], sketch_id: str
    ) -> List[Dict[str, Any]]:
        """
        Get nodes by their element IDs.

        Args:
            node_ids: List of Neo4j element IDs
            sketch_id: Investigation sketch ID (for safety)

        Returns:
            List of node properties dictionaries
        """
        if not self._connection or not node_ids:
            return []

        query = """
        UNWIND $node_ids AS node_id
        MATCH (n)
        WHERE elementId(n) = node_id AND n.sketch_id = $sketch_id AND n.deleted_at IS NULL
        RETURN elementId(n) AS id, properties(n) AS data
        """

        result = self._connection.query(
            query, {"node_ids": node_ids, "sketch_id": sketch_id}
        )

        return result

    def merge_nodes(
        self,
        merged_ids: List[str],
        target_id: str,
        properties: Dict[str, Any],
        sketch_id: str,
        key: Optional[str] = None,
    ) -> Optional[str]:
        """
        Move the relationships of nodes to another node and delete the nodes.

        All or nothing: the queries run in one transaction. A relationship that
        the target already has is not repeated, unless it cites a report: each
        report is evidence of its own. Relationships between the merged nodes are
        not moved.

        Args:
            merged_ids: Element IDs of the nodes that disappear
            target_id: Element ID of the node that stays
            properties: Properties to set on the target, None removes one
            sketch_id: Investigation sketch ID (for safety)
            key: New key of the target, made unique if another node has it

        Returns:
            Element ID of the target, None if it is not in the sketch
        """
        if not self._connection or not merged_ids:
            return None

        params = {
            "merged_ids": merged_ids,
            "target_id": target_id,
            "sketch_id": sketch_id,
        }
        move = """
        MATCH (target) WHERE elementId(target) = $target_id
            AND target.sketch_id = $sketch_id AND target.deleted_at IS NULL
        MATCH {old}
        WHERE elementId(old) IN $merged_ids AND old.sketch_id = $sketch_id
            AND r.sketch_id = $sketch_id AND r.deleted_at IS NULL
            AND other.deleted_at IS NULL AND other <> target
            AND NOT elementId(other) IN $merged_ids
            AND r.himera_report IS {reported}
        """
        repeat = """
        CREATE {new}
        SET moved = properties(r)
        """
        join = """
        MERGE {new}
        ON CREATE SET moved = properties(r)
        ON MATCH SET moved = CASE
            WHEN moved.deleted_at IS NULL THEN properties(moved)
            ELSE properties(r) END
        SET moved.deleted_at = null
        """
        edge = "[moved:$(type(r)) {sketch_id: $sketch_id}]"
        moves = [
            (
                (move + write).format(old=old, new=new, reported=reported),
                params,
            )
            for old, new in (
                ("(old)-[r]->(other)", f"(target)-{edge}->(other)"),
                ("(other)-[r]->(old)", f"(other)-{edge}->(target)"),
            )
            for write, reported in ((join, "NULL"), (repeat, "NOT NULL"))
        ]
        [_, updated, *_] = self._connection.execute_batch(
            [
                (
                    # Lock the target first: nobody can delete it from here on
                    """
                    MATCH (n) WHERE elementId(n) = $target_id
                        AND n.sketch_id = $sketch_id
                    SET n.sketch_id = $sketch_id
                    """,
                    params,
                ),
                (
                    """
                    MATCH (n) WHERE elementId(n) = $target_id
                        AND n.sketch_id = $sketch_id AND n.deleted_at IS NULL
                    SET n += $properties
                    RETURN elementId(n) AS id
                    """,
                    {**params, "properties": properties},
                ),
                *moves,
                (
                    # Without the old key nothing written later brings the node back
                    """
                    MATCH (target) WHERE elementId(target) = $target_id
                        AND target.sketch_id = $sketch_id
                        AND target.deleted_at IS NULL
                    MATCH (old)
                    WHERE elementId(old) IN $merged_ids AND old.sketch_id = $sketch_id
                        AND old.deleted_at IS NULL
                    SET old.deleted_at = $deleted_at,
                        old.nodeKey = 'merged:' + elementId(old)
                    WITH old
                    MATCH (old)-[r]-()
                    WHERE r.sketch_id = $sketch_id AND r.deleted_at IS NULL
                    SET r.deleted_at = $deleted_at
                    """,
                    {**params, "deleted_at": datetime.now(timezone.utc).isoformat()},
                ),
                (
                    # Last, when the merged nodes have given up their keys
                    """
                    MATCH (target) WHERE elementId(target) = $target_id
                        AND target.sketch_id = $sketch_id
                        AND target.deleted_at IS NULL AND $key IS NOT NULL
                    OPTIONAL MATCH (other<any> {sketch_id: $sketch_id, nodeKey: $key})
                    WHERE other <> target AND other.nodeType = target.nodeType
                    WITH target, count(other) AS others
                    SET target.nodeKey = CASE WHEN others = 0 THEN $key
                        ELSE $key + '#' + elementId(target) END
                    """.replace("<any>", self._any_type()),
                    {**params, "key": key},
                ),
            ]
        )
        return updated[0]["id"] if updated else None

    def get_neighbors(self, node_id: str, sketch_id: str) -> Dict[str, Any]:
        """
        Get a node and all its direct relationships and connected nodes
        within the same sketch.

        Returns:
            {
                "nodes": [ { "id", "data" } ],
                "edges": [ { "id", "source", "target", "type", "data" } ]
            }
        """

        if not self._connection:
            return {"nodes": [], "edges": []}

        query = """
        MATCH (n)
                WHERE elementId(n) = $node_id AND n.sketch_id = $sketch_id AND n.deleted_at IS NULL

        OPTIONAL MATCH (n)-[r]-(other)
                WHERE other.sketch_id = $sketch_id
                    AND other <> n
                    AND other.deleted_at IS NULL
                    AND r.deleted_at IS NULL

        RETURN
            elementId(n)     AS center_id,
            properties(n)    AS center_data,

            elementId(r)     AS rel_id,
            type(r)          AS rel_type,
            properties(r)    AS rel_data,

            elementId(other) AS other_id,
            properties(other) AS other_data,

            CASE
                WHEN r IS NULL THEN NULL
                WHEN startNode(r) = n THEN 'outgoing'
                ELSE 'incoming'
            END AS direction
        """

        result = self._connection.query(
            query,
            {"node_id": node_id, "sketch_id": sketch_id},
        )

        if not result:
            return {"nodes": [], "edges": []}

        first = result[0]
        center_node = {
            "id": first["center_id"],
            "data": first["center_data"],
        }

        nodes = {center_node["id"]: center_node}
        edges = {}

        for record in result:
            if not record["rel_id"]:
                continue

            other_id = record["other_id"]

            # nodes
            if other_id not in nodes:
                nodes[other_id] = {
                    "id": other_id,
                    "data": record["other_data"],
                }

            # edges
            if record["rel_id"] not in edges:
                if record["direction"] == "outgoing":
                    source, target = center_node["id"], other_id
                else:
                    source, target = other_id, center_node["id"]

                edges[record["rel_id"]] = {
                    "id": record["rel_id"],
                    "source": source,
                    "target": target,
                    "type": record["rel_type"],
                    "data": record["rel_data"],
                }

        return {
            "nodes": list(nodes.values()),
            "edges": list(edges.values()),
        }

    def count_nodes_by_sketch(self, sketch_id: str) -> int:
        """
        Count total number of nodes for a given sketch.

        Args:
            sketch_id: The sketch ID to count nodes for

        Returns:
            int: Total number of nodes
        """
        query = """
        OPTIONAL MATCH (n)
        WHERE n.sketch_id = $sketch_id AND n.deleted_at IS NULL AND n IS NOT NULL
        RETURN count(n) as total
        """

        with self._connection.get_driver().session() as session:
            result = session.run(query, sketch_id=sketch_id)
            record = result.single()
            return record["total"] if record else 0

    def count_edges_by_sketch(self, sketch_id: str) -> int:
        """
        Count total number of relationships/edges for a given sketch.

        Args:
            sketch_id: The sketch ID to count edges for

        Returns:
            int: Total number of relationships
        """
        query = """
        OPTIONAL MATCH (n)-[r]->(m)
                WHERE n.sketch_id = $sketch_id
                    AND m.sketch_id = $sketch_id
                    AND n.deleted_at IS NULL
                    AND m.deleted_at IS NULL
                    AND r.deleted_at IS NULL
        RETURN count(r) as total
        """

        with self._connection.get_driver().session() as session:
            result = session.run(query, sketch_id=sketch_id)
            record = result.single()
            return record["total"] if record else 0

    def __enter__(self) -> "Neo4jGraphRepository":
        """Context manager entry."""
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """Context manager exit - auto-flush batch."""
        if exc_type is None:
            self.flush_batch()
        else:
            self.clear_batch()
