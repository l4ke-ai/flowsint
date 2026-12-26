# Stable node identity (issue #20)

`nodeLabel` is display text. Node upserts now use `nodeKey` plus type and sketch;
relationships produced by the serializer use endpoint keys. Legacy label-only
relationship calls only connect unambiguous endpoints (one node each).

Adapters should supply a stable `nodeKey` or a platform/source plus external ID.
The built-in policy uses unambiguous identifiers (domain, IP, email, phone,
website URL, registration ID, source record, namespaced account/message IDs).
A name, title, filename or birth date does not prove identity. Objects without
an identifier receive a UUID which is retained when serialized/read back.
Preserve that key when recreating an object. Telegram message IDs additionally
need `chat_id`/`channel_id`; the same ID can occur in multiple chats.

## Before deploying

1. Back up Neo4j and verify restoration in a separate database.
2. Stop API and Celery writers. Keep the database running.
3. Set `NEO4J_URI_BOLT`, `NEO4J_USERNAME`, `NEO4J_PASSWORD` for the target database.
4. From the repository root run:

   ```bash
   uv run python scripts/migrate_graph_identity.py --dry-run
   uv run python scripts/migrate_graph_identity.py --apply
   uv run python scripts/migrate_graph_identity.py --dry-run
   ```

5. Confirm the last run reports zero missing keys and compare node/edge counts
   with the backup. Then deploy/restart the updated API and worker together.

The migration sets one property on existing nodes by element ID. It does not
merge or delete nodes, rename labels or rewire edges. Unique natural keys are
reused; ambiguous legacy records get individual `legacy:<elementId>` keys.
Previously conflated records cannot be reconstructed from a single surviving
node automatically; restore them from original sources after manual review.

Himera entity keys are scoped to report and entity ID for repeatable imports.
Old ambiguous records may remain separate from fresh source imports: the
migration deliberately does not assert identities it cannot establish.
