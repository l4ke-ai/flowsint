"""The name of a flow reaches the scan, where the user sees what was launched."""

import uuid
from unittest.mock import MagicMock

from app.api.routes import flows as flows_route
from flowsint_core.core.celery import celery
from flowsint_core.core.models import Flow, Scan
from flowsint_core.core.types import Role
from tests.test_enrichers import _seed_user


def test_launch_sends_the_name_of_the_flow(client, db_session, monkeypatch):
    headers, sketch_id = _seed_user(db_session, (Role.OWNER,))
    [owner_id] = db_session.query(flows_route.Profile.id).one()
    flow = Flow(
        id=uuid.uuid4(),
        name="My flow",
        owner_id=owner_id,
        flow_schema={"nodes": [], "edges": []},
    )
    db_session.add(flow)
    db_session.commit()
    monkeypatch.setattr(flows_route, "create_graph_service", MagicMock())
    monkeypatch.setattr(flows_route, "create_type_registry_service", MagicMock())
    send_task = MagicMock()
    monkeypatch.setattr(celery, "send_task", send_task)

    response = client.post(
        f"/api/flows/{flow.id}/launch",
        json={"node_ids": ["4:abc:1"], "sketch_id": sketch_id},
        headers=headers,
    )

    scan = db_session.query(Scan).one()
    assert (scan.name, str(scan.sketch_id)) == ("My flow", sketch_id)
    assert response.json() == {"id": str(scan.id)}
    assert send_task.call_args.kwargs["task_id"] == str(scan.id)
    assert send_task.call_args.kwargs["args"][2:] == [
        sketch_id,
        str(owner_id),
        "My flow",
    ]
    assert send_task.call_args.kwargs["kwargs"] == {
        "node_ids": ["4:abc:1"],
        "scan_saved": True,
    }
