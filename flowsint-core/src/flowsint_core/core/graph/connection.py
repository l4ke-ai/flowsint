"""
Neo4j connection management.

This module provides a singleton connection manager for Neo4j with proper
connection pooling and transaction management.
"""

import logging
import os
import re
import time
from threading import Lock
from typing import Any, Dict, List, Optional, Set, Tuple

from dotenv import load_dotenv
from neo4j import Driver, GraphDatabase, ManagedTransaction

load_dotenv()

logger = logging.getLogger(__name__)

# Dynamic labels ($(...)) used by the repository need Neo4j 5.26.
MIN_NEO4J_VERSION = (5, 26)

# Every node of every sketch has this label besides its type: an index needs a
# label, and without one a sketch is found by reading the nodes of all of them.
SKETCH_NODE = "SketchNode"

RETRY_LABELS_AFTER = 60.0  # seconds


class Neo4jConnection:
    """
    Singleton Neo4j connection manager with proper connection pooling.

    This class implements the Singleton pattern to ensure only one Neo4j driver
    instance exists throughout the application lifecycle, providing efficient
    connection pooling and resource management.
    """

    _instance: Optional["Neo4jConnection"] = None
    _lock: Lock = Lock()
    _driver: Optional[Driver] = None
    _server_checked: bool = False
    _indexes: Set[Tuple[str, Tuple[str, ...]]] = set()
    _unique: Set[Tuple[str, Tuple[str, ...]]] = set()
    _unique_lock: Lock = Lock()
    _label_lock: Lock = Lock()
    # Nodes that belong to no sketch, None until they are counted
    _foreign: Optional[int] = None
    _label_retry_at: float = 0.0

    def __new__(
        cls,
        uri: Optional[str] = None,
        user: Optional[str] = None,
        password: Optional[str] = None,
    ) -> "Neo4jConnection":
        """
        Create or return the singleton instance.

        Thread-safe singleton implementation using double-checked locking.
        """
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    instance = super().__new__(cls)
                    cls._instance = instance
        return cls._instance

    def __init__(
        self,
        uri: Optional[str] = None,
        user: Optional[str] = None,
        password: Optional[str] = None,
    ) -> None:
        """
        Initialize the Neo4j connection (only once).

        Args:
            uri: Neo4j connection URI
            user: Neo4j username
            password: Neo4j password
        """
        # Only initialize once
        if self._driver is None:
            resolved_uri = uri or os.getenv("NEO4J_URI_BOLT")
            resolved_user = user or os.getenv("NEO4J_USERNAME")
            resolved_password = password or os.getenv("NEO4J_PASSWORD")

            if not resolved_uri or not resolved_user or not resolved_password:
                raise ValueError("Neo4j connection credentials are required")

            self._uri = resolved_uri
            self._user = resolved_user
            self._password = resolved_password

            self._driver = GraphDatabase.driver(
                self._uri,
                auth=(self._user, self._password),
                max_connection_pool_size=50,
                connection_acquisition_timeout=60.0,
            )

    @classmethod
    def get_instance(cls) -> "Neo4jConnection":
        """
        Get the singleton instance.

        Returns:
            The singleton Neo4jConnection instance
        """
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def get_driver(self) -> Driver:
        """
        Get the Neo4j driver instance.

        Returns:
            Neo4j Driver instance
        """
        if not self._server_checked:
            self._require_supported_server()
        return self._open_driver()

    def _open_driver(self) -> Driver:
        if self._driver is None:
            raise RuntimeError("The Neo4j connection is closed")
        return self._driver

    def _require_supported_server(self) -> None:
        with self._open_driver().session() as session:
            record = session.run(
                "CALL dbms.components() YIELD versions RETURN versions[0] AS version"
            ).single(strict=True)
        version = record["version"]
        if tuple(int(n) for n in re.findall(r"\d+", version)[:2]) < MIN_NEO4J_VERSION:
            raise RuntimeError(
                f"Flowsint needs Neo4j 5.26 or later, but the server runs {version}. "
                "Upgrade Neo4j (with the bundled compose files: docker compose pull)."
            )
        self._server_checked = True

    def query(
        self, query: str, parameters: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        """
        Execute a single query.

        Args:
            query: Cypher query string
            parameters: Query parameters

        Returns:
            List of result records as dictionaries
        """
        with self.get_driver().session() as session:
            cleaned_params = self._clean_parameters(parameters)
            result = session.run(query, cleaned_params)
            return result.data()

    @staticmethod
    def _clean_parameters(parameters: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """Remove None keys from parameters dict to avoid Neo4j errors."""
        if not parameters:
            return {}
        return {k: v for k, v in parameters.items() if k is not None}

    def execute_write(
        self, query: str, parameters: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        """
        Execute a write query within a write transaction.

        Args:
            query: Cypher query string
            parameters: Query parameters

        Returns:
            List of result records as dictionaries
        """

        def _execute(tx: ManagedTransaction) -> List[Dict[str, Any]]:
            cleaned_params = self._clean_parameters(parameters)
            result = tx.run(query, cleaned_params)
            return result.data()

        with self.get_driver().session() as session:
            return session.execute_write(_execute)

    def execute_batch(
        self, queries: List[tuple[str, Dict[str, Any]]]
    ) -> List[List[Dict[str, Any]]]:
        """
        Execute multiple queries in a single transaction.

        Args:
            queries: List of (query, parameters) tuples

        Returns:
            List of results, one for each query
        """

        def _execute_batch(tx: ManagedTransaction) -> List[List[Dict[str, Any]]]:
            results = []
            for query, params in queries:
                cleaned_params = self._clean_parameters(params)
                result = tx.run(query, cleaned_params)
                results.append(result.data())
            return results

        with self.get_driver().session() as session:
            return session.execute_write(_execute_batch)

    def ensure_index(self, label: str, properties: Tuple[str, ...]) -> None:
        """
        Create an index of nodes if the database does not have it.

        Args:
            label: Node label as it is written in a query, already quoted
            properties: Names of the indexed properties
        """
        if (label, properties) in self._indexes:
            return
        self._indexes.add((label, properties))
        fields = ", ".join(f"n.{name}" for name in properties)
        try:
            self.query(f"CREATE INDEX IF NOT EXISTS FOR (n:{label}) ON ({fields})")
        except Exception as e:  # writing works without it, only slower
            logger.warning(f"No index of {label} on {fields}: {e}")

    def ensure_unique(self, label: str, properties: Tuple[str, ...]) -> None:
        """
        Create a constraint: two nodes of the type cannot have equal properties.

        Without it two transactions that MERGE the same node at once may both create
        it. If there are such nodes already, only an index is created: which data
        to keep is up to the user.

        Args:
            label: Node label as it is written in a query, already quoted
            properties: Names of the properties that identify a node
        """
        # The other threads wait: until there is the constraint, they must not write
        with self._unique_lock:
            if (label, properties) not in self._unique:
                self._create_constraint(label, properties)
                self._unique.add((label, properties))

    def _create_constraint(self, label: str, properties: Tuple[str, ...]) -> None:
        fields = ", ".join(f"n.{name}" for name in properties)
        try:
            indexes = [
                row
                for row in self.query(
                    "SHOW INDEXES YIELD name, labelsOrTypes, properties, owningConstraint"
                )
                if row["labelsOrTypes"] == [label.strip("`")]
                and row["properties"] == list(properties)
            ]
            if any(row["owningConstraint"] for row in indexes):
                return
            if repeated := self._count_repeated(label, properties):
                logger.warning(
                    f"{repeated} nodes of {label} are in the graph more than once. "
                    "Merge them in the interface and restart, see docs/duplicate-nodes.md"
                )
            else:
                # Neo4j refuses a constraint on properties that have an index
                for row in indexes:
                    self.query(f"DROP INDEX `{row['name']}` IF EXISTS")
                self.query(
                    f"CREATE CONSTRAINT IF NOT EXISTS FOR (n:{label}) "
                    f"REQUIRE ({fields}) IS UNIQUE"
                )
                return
        except Exception as e:  # writing works without it
            logger.warning(f"No constraint of {label} on {fields}: {e}")
        self.ensure_index(label, properties)

    def _count_repeated(self, label: str, properties: Tuple[str, ...]) -> int:
        """How many entities have several nodes."""
        known = " AND ".join(f"n.{name} IS NOT NULL" for name in properties)
        values = ", ".join(f"n.{name} AS {name}" for name in properties)
        [row] = self.query(
            f"MATCH (n:{label}) WHERE {known} WITH {values}, count(*) AS nodes "
            "WHERE nodes > 1 RETURN count(*) AS repeated"
        )
        return int(row["repeated"])

    def label_sketch_nodes(self) -> bool:
        """
        Make sure that all the nodes of sketches have the common label.

        The nodes written by older versions get it here. The numbers of nodes are
        known to Neo4j without reading them, so it costs little to ask every time.
        That also finds the nodes that a worker of an older version is still adding.

        Returns:
            Whether the label can be used to find nodes. If not, a query without
            it finds the same nodes, only slower.
        """
        # Another thread is at it already: it may take minutes in a large graph
        if not self._label_lock.acquire(blocking=False):
            return False
        try:
            if time.monotonic() < self._label_retry_at:
                return False
            self.ensure_index(SKETCH_NODE, ("sketch_id",))
            unlabelled = self._count_unlabelled()
            if self._foreign is None or unlabelled > self._foreign:
                if unlabelled:
                    self._add_labels()
                    unlabelled = self._count_foreign()
            self._foreign = unlabelled
            return True
        except Exception as e:  # reading works without it
            self._label_retry_at = time.monotonic() + RETRY_LABELS_AFTER
            logger.warning(f"No label {SKETCH_NODE} for the nodes of sketches: {e}")
            return False
        finally:
            self._label_lock.release()

    def _count_unlabelled(self) -> int:
        # All the nodes come first: one added in between must not look unlabelled
        [everything] = self.query("MATCH (n) RETURN count(n) AS nodes")
        [labelled] = self.query(f"MATCH (n:{SKETCH_NODE}) RETURN count(n) AS nodes")
        return max(0, int(everything["nodes"]) - int(labelled["nodes"]))

    def _count_foreign(self) -> int:
        [row] = self.query(
            "MATCH (n) WHERE n.sketch_id IS NULL RETURN count(n) AS nodes"
        )
        return int(row["nodes"])

    def _add_labels(self) -> None:
        self.query(
            f"MATCH (n) WHERE n.sketch_id IS NOT NULL AND NOT n:{SKETCH_NODE} "
            f"CALL (n) {{ SET n:{SKETCH_NODE} }} IN TRANSACTIONS OF 10000 ROWS"
        )

    def close(self) -> None:
        """Close the driver connection."""
        if self._driver:
            self._driver.close()
            self._driver = None

    def verify_connectivity(self) -> bool:
        """
        Verify the connection to Neo4j.

        Returns:
            True if connection is successful, False otherwise
        """
        try:
            with self._open_driver().session() as session:
                result = session.run("RETURN 1")
                return bool(result.single(strict=True)[0] == 1)
        except Exception:
            return False

    @classmethod
    def reset_instance(cls) -> None:
        """
        Reset the singleton instance (mainly for testing).

        WARNING: This should only be used in test scenarios.
        """
        with cls._lock:
            if cls._instance and cls._instance._driver:
                cls._instance._driver.close()
            cls._instance = None
            cls._driver = None


# Create the default singleton instance
try:
    URI = os.getenv("NEO4J_URI_BOLT")
    USERNAME = os.getenv("NEO4J_USERNAME")
    PASSWORD = os.getenv("NEO4J_PASSWORD")

    neo4j_connection: Optional[Neo4jConnection]
    if URI and USERNAME and PASSWORD:
        neo4j_connection = Neo4jConnection(URI, USERNAME, PASSWORD)
    else:
        # Don't create instance if credentials are missing
        neo4j_connection = None
except Exception as e:
    import logging

    logging.getLogger(__name__).warning(f"Failed to initialize Neo4j connection: {e}")
    neo4j_connection = None
