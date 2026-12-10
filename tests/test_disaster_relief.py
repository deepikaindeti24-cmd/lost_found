"""End-to-end tests for DisasterRelief AI multi-agent workflow, routing, and safety gates."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.main import app


@pytest.fixture()
def client():
    with TestClient(app) as c:
        c.post("/api/simulation/reset")
        yield c
        c.post("/api/simulation/reset")


def test_health_and_seeded_dashboard(client: TestClient):
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.json()["warehouses"] == 3

    dash = client.get("/api/dashboard")
    assert dash.status_code == 200
    payload = dash.json()
    assert len(payload["warehouses"]) == 3
    assert len(payload["vehicles"]) == 6
    assert len(payload["roads"]) == 24
    assert payload["analytics"]["pending_approval"] == 2


def test_multi_agent_workflow_prioritizes_medical_and_requires_approval(client: TestClient):
    res = client.post(
        "/api/workflows/trigger",
        json={
            "disaster_type": "cyclone",
            "severity": "critical",
            "rainfall_mm_hr": 92.0,
            "wind_kmh": 125.0,
            "target_zone_ids": ["ZONE-CAMP-2", "ZONE-HOSP-2"],
        },
    )
    assert res.status_code == 200
    body = res.json()
    created_ids = body["result"]["created_order_ids"]
    assert len(created_ids) == 2

    orders_by_id = {o["id"]: o for o in body["dashboard"]["orders"]}
    first_order = orders_by_id[created_ids[0]]
    assert first_order["target_zone_id"] == "ZONE-HOSP-2"
    assert first_order["priority"] == "critical_medical"
    assert first_order["approval_status"] == "pending_approval"


def test_road_hazard_avoidance_and_human_dispatch_lifecycle(client: TestClient):
    # Flood Velachery Main Rd (RD-19) -> ORD-1002 should still have a safe detour or recalculate
    road_res = client.patch(
        "/api/roads/RD-19",
        json={"status": "flooded", "verified_hazard": True, "hazard_note": "Submerged underpass"},
    )
    assert road_res.status_code == 200
    orders = {o["id"]: o for o in road_res.json()["dashboard"]["orders"]}
    assert "N-CAMP-2" in orders["ORD-1002"]["route_nodes"]  # Detoured safely through Adyar South Shelter

    # Approve critical medical order ORD-1001
    approve_res = client.post(
        "/api/orders/ORD-1001/approve",
        json={"operator_name": "Cmdr. K. Nair"},
    )
    assert approve_res.status_code == 200
    dash = approve_res.json()["dashboard"]
    ord_1001 = next(o for o in dash["orders"] if o["id"] == "ORD-1001")
    assert ord_1001["approval_status"] == "in_transit"
    assert ord_1001["approved_by"] == "Cmdr. K. Nair"

    # Step simulation until ORD-1001 completes delivery
    for _ in range(12):
        tick = client.post("/api/simulation/tick").json()
        ord_state = next(o for o in tick["dashboard"]["orders"] if o["id"] == "ORD-1001")
        if ord_state["approval_status"] == "delivered":
            break
    assert ord_state["approval_status"] == "delivered"

    # Reject ORD-1002 and confirm vehicle release
    rej_res = client.post(
        "/api/orders/ORD-1002/reject",
        json={"operator_name": "Cmdr. K. Nair", "reason": "Holding convoy for daylight"},
    )
    assert rej_res.status_code == 200
    rej_dash = rej_res.json()["dashboard"]
    ord_1002 = next(o for o in rej_dash["orders"] if o["id"] == "ORD-1002")
    assert ord_1002["approval_status"] == "rejected"
    veh_2 = next(v for v in rej_dash["vehicles"] if v["id"] == "VEH-TRK-02")
    assert veh_2["status"] == "available"


def test_offline_backup_comms_and_restock_fulfillment(client: TestClient):
    toggle = client.post("/api/system/offline-mode", json={"offline_backup_mode": True})
    assert toggle.status_code == 200
    assert toggle.json()["offline_backup_mode"] is True

    # Trigger workflow while offline -> notifications should record backup delivery
    trig = client.post(
        "/api/workflows/trigger",
        json={"disaster_type": "flood", "severity": "severe", "target_zone_ids": ["ZONE-CAMP-2"]},
    )
    assert trig.status_code == 200
    notifs = trig.json()["dashboard"]["notifications"]
    assert any(n["delivery_status"] == "delivered_backup" for n in notifs)

    # Fulfill open restock request
    restocks = [r for r in trig.json()["dashboard"]["restock_requests"] if r["status"] == "open"]
    assert len(restocks) >= 1
    fulfill = client.post(f"/api/inventory/restock/{restocks[0]['id']}/fulfill")
    assert fulfill.status_code == 200
    assert any(a["action"] == "RESTOCK_FULFILLED" for a in fulfill.json()["dashboard"]["audit_logs"])
