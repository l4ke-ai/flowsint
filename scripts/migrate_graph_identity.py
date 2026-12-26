"""Backfill node identities without modifying labels, properties or edges.

Run with API/worker stopped and a verified Neo4j backup. --dry-run is the
mandatory first step; --apply must be explicitly selected for writes.
"""

import argparse
import importlib.util
import os
from pathlib import Path

from dotenv import load_dotenv
from neo4j import GraphDatabase

# Load the pure helper without importing application bootstrap (Auth/Redis/SQL).
_identity_path = (
    Path(__file__).resolve().parents[1]
    / "flowsint-core/src/flowsint_core/core/graph/identity.py"
)
_spec = importlib.util.spec_from_file_location(
    "graph_identity_migration", _identity_path
)
_identity = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_identity)
plan_legacy_keys = _identity.plan_legacy_keys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    load_dotenv()
    with GraphDatabase.driver(
        os.environ["NEO4J_URI_BOLT"],
        auth=(os.environ["NEO4J_USERNAME"], os.environ["NEO4J_PASSWORD"]),
    ) as driver:
        with driver.session() as session:
            rows = session.execute_read(
                lambda tx: tx.run(
                    "MATCH (n) WHERE n.sketch_id IS NOT NULL RETURN elementId(n) AS id, properties(n) AS data"
                ).data()
            )
            updates = plan_legacy_keys(rows)
            print(f"Nodes: {len(rows)}; missing keys: {len(updates)}")
            if args.dry_run:
                return

            def apply(tx):
                # Match existing IDs; never CREATE, MERGE or DELETE graph entities.
                return tx.run(
                    "UNWIND $updates AS row MATCH (n) WHERE elementId(n) = row.id AND n.nodeKey IS NULL SET n.nodeKey = row.key RETURN count(n) AS count",
                    updates=updates,
                ).single()["count"]

            changed = session.execute_write(apply)
            print(f"Backfilled: {changed}; relationships unchanged")


if __name__ == "__main__":
    main()
