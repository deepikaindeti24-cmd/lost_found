"""Database initialization and realistic coastal flood scenario seed data."""

from __future__ import annotations

import json
import math
from sqlalchemy.orm import Session

from backend.models import (
    AgentEvent,
    AuditLog,
    DisasterAlert,
    InventoryItem,
    NotificationLog,
    ReliefOrder,
    RestockRequest,
    RoadSegment,
    SystemState,
    Vehicle,
    Warehouse,
    Zone,
)


NODES: dict[str, tuple[str, str, float, float, int, str, bool]] = {
    # node_id: (zone_id, name, lat, lon, population, severity, critical_medical_need)
    "N-WH-CENTRAL": ("ZONE-WH-CENTRAL", "Central Metro Logistics Hub", 13.0827, 80.2200, 0, "normal", False),
    "N-WH-NORTH": ("ZONE-WH-NORTH", "North Port Medical Depot", 13.1180, 80.2650, 0, "normal", False),
    "N-WH-WEST": ("ZONE-WH-WEST", "West Highland Supply Base", 13.0580, 80.1750, 0, "normal", False),
    "N-HOSP-1": ("ZONE-HOSP-1", "Apollo Coastal Trauma Hospital", 13.0630, 80.2580, 620, "critical", True),
    "N-HOSP-2": ("ZONE-HOSP-2", "Riverbank General Hospital", 13.0890, 80.2450, 480, "warning", True),
    "N-CAMP-1": ("ZONE-CAMP-1", "Marina Flood Relief Camp", 13.0500, 80.2820, 1450, "critical", False),
    "N-CAMP-2": ("ZONE-CAMP-2", "Adyar South Shelter Camp", 13.0120, 80.2560, 980, "warning", False),
    "N-CAMP-3": ("ZONE-CAMP-3", "Velachery Lakefront Camp", 12.9815, 80.2180, 1850, "critical", False),
    "N-J1": ("JUNC-1", "Perambur Bypass Junction", 13.0980, 80.2320, 0, "normal", False),
    "N-J2": ("JUNC-2", "Egmore Arterial Hub", 13.0760, 80.2380, 0, "normal", False),
    "N-J3": ("JUNC-3", "T-Nagar Elevated Flyover", 13.0460, 80.2360, 0, "normal", False),
    "N-J4": ("JUNC-4", "Mylapore Coastal Corridor", 13.0350, 80.2640, 0, "normal", False),
    "N-J5": ("JUNC-5", "Guindy Industrial Interchange", 13.0220, 80.2120, 0, "normal", False),
    "N-J6": ("JUNC-6", "Koyambedu Ring Junction", 13.0680, 80.1980, 0, "normal", False),
}


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * r * math.asin(math.sqrt(a)), 2)


ROAD_SPECS: list[tuple[str, str, str, str, str, bool, str]] = [
    ("RD-01", "Inner Ring North", "N-WH-CENTRAL", "N-J1", "open", False, ""),
    ("RD-02", "North Port Express", "N-J1", "N-WH-NORTH", "open", False, ""),
    ("RD-03", "Basin Bridge Causeway", "N-WH-NORTH", "N-HOSP-2", "flooded", True, "Cooum overflow +0.8m waterlogging"),
    ("RD-04", "Kilpauk Medical Ave", "N-WH-CENTRAL", "N-HOSP-2", "open", False, ""),
    ("RD-05", "Perambur-Riverbank Link", "N-J1", "N-HOSP-2", "open", False, ""),
    ("RD-06", "Poonamallee High Rd", "N-WH-CENTRAL", "N-J2", "open", False, ""),
    ("RD-07", "Egmore Trauma Corridor", "N-J2", "N-HOSP-2", "open", False, ""),
    ("RD-08", "Greams Medical Rd", "N-J2", "N-HOSP-1", "open", False, ""),
    ("RD-09", "Marina Beach Highway", "N-HOSP-1", "N-CAMP-1", "flooded", True, "Coastal storm surge inundation"),
    ("RD-10", "Anna Salai Elevated", "N-J2", "N-J3", "open", False, ""),
    ("RD-11", "Nungambakkam Link", "N-J3", "N-HOSP-1", "open", False, ""),
    ("RD-12", "Luz-Santhome Rd", "N-HOSP-1", "N-J4", "open", False, ""),
    ("RD-13", "Santhome Coastal Link", "N-J4", "N-CAMP-1", "open", False, ""),
    ("RD-14", "Sardar Patel Rd", "N-J3", "N-J4", "open", False, ""),
    ("RD-15", "Adyar River Bridge", "N-J4", "N-CAMP-2", "blocked", True, "Bridge debris & safety closure"),
    ("RD-16", "Kotturpuram Bypass", "N-J3", "N-CAMP-2", "open", False, ""),
    ("RD-17", "Guindy-Adyar Link", "N-J5", "N-CAMP-2", "open", False, ""),
    ("RD-18", "Mount Road South", "N-J3", "N-J5", "open", False, ""),
    ("RD-19", "Velachery Main Rd", "N-J5", "N-CAMP-3", "open", False, ""),
    ("RD-20", "Taramani Link Rd", "N-CAMP-2", "N-CAMP-3", "open", False, ""),
    ("RD-21", "West Bypass North", "N-WH-WEST", "N-J6", "open", False, ""),
    ("RD-22", "Koyambedu-Central", "N-J6", "N-WH-CENTRAL", "open", False, ""),
    ("RD-23", "100ft Ring Rd South", "N-J6", "N-J5", "open", False, ""),
    ("RD-24", "West Highland Arterial", "N-WH-WEST", "N-J5", "open", False, ""),
]


def seed_database(db: Session, force_reset: bool = False) -> None:
    """Populate initial disaster scenario if database is empty (or on explicit reset)."""
    if not force_reset and db.query(Warehouse).count() > 0:
        return

    if force_reset:
        for model in (
            NotificationLog,
            AuditLog,
            AgentEvent,
            ReliefOrder,
            DisasterAlert,
            RestockRequest,
            InventoryItem,
            Vehicle,
            RoadSegment,
            Warehouse,
            Zone,
            SystemState,
        ):
            db.query(model).delete()
        db.commit()

    db.add(
        SystemState(
            id=1,
            offline_backup_mode=False,
            active_channel="Primary Fiber / WebSocket",
            weather_condition="Severe Coastal Flood Watch",
            rainfall_mm_hr=48.5,
            wind_kmh=64.0,
        )
    )

    for node_id, (zone_id, name, lat, lon, pop, sev, med) in NODES.items():
        if node_id.startswith("N-WH"):
            z_type = "warehouse"
        elif node_id.startswith("N-HOSP"):
            z_type = "hospital"
        elif node_id.startswith("N-CAMP"):
            z_type = "relief_camp"
        else:
            z_type = "junction"
        db.add(
            Zone(
                id=zone_id,
                name=name,
                zone_type=z_type,
                node_id=node_id,
                lat=lat,
                lon=lon,
                population=pop,
                severity=sev,
                critical_medical_need=med,
            )
        )

    warehouses = [
        Warehouse(id="WH-CENTRAL", name="Central Metro Logistics Hub", node_id="N-WH-CENTRAL", lat=13.0827, lon=80.2200),
        Warehouse(id="WH-NORTH", name="North Port Medical Depot", node_id="N-WH-NORTH", lat=13.1180, lon=80.2650),
        Warehouse(id="WH-WEST", name="West Highland Supply Base", node_id="N-WH-WEST", lat=13.0580, lon=80.1750),
    ]
    db.add_all(warehouses)

    inventory = [
        InventoryItem(warehouse_id="WH-CENTRAL", category="medicine", item_name="Trauma & IV Medical Kits", quantity=420, min_threshold=150, unit="kits"),
        InventoryItem(warehouse_id="WH-CENTRAL", category="water", item_name="Potable Water Jerrycans (20L)", quantity=1400, min_threshold=400, unit="cans"),
        InventoryItem(warehouse_id="WH-CENTRAL", category="food", item_name="Ready-to-Eat Meal Packs", quantity=2100, min_threshold=500, unit="packs"),
        InventoryItem(warehouse_id="WH-NORTH", category="medicine", item_name="Critical Insulin & Antibiotics", quantity=520, min_threshold=180, unit="kits"),
        InventoryItem(warehouse_id="WH-NORTH", category="water", item_name="Purification Tablets & Water", quantity=650, min_threshold=300, unit="cans"),
        InventoryItem(warehouse_id="WH-NORTH", category="food", item_name="High-Energy Ration Kits", quantity=320, min_threshold=350, unit="packs"),
        InventoryItem(warehouse_id="WH-WEST", category="medicine", item_name="Emergency First-Aid Packs", quantity=240, min_threshold=120, unit="kits"),
        InventoryItem(warehouse_id="WH-WEST", category="water", item_name="Potable Water Jerrycans (20L)", quantity=1800, min_threshold=450, unit="cans"),
        InventoryItem(warehouse_id="WH-WEST", category="food", item_name="Family Dry Ration Boxes", quantity=2400, min_threshold=500, unit="packs"),
    ]
    db.add_all(inventory)

    db.add(
        RestockRequest(
            warehouse_id="WH-NORTH",
            category="food",
            requested_qty=600,
            status="open",
            reason="High-Energy Ration Kits (320) below safety threshold (350) during flood surge.",
        )
    )

    vehicles = [
        Vehicle(
            id="VEH-MED-01",
            callsign="MedEvac Sprinter 01",
            vehicle_type="medical_van",
            capacity=350,
            speed_kmh=58.0,
            lat=13.0827,
            lon=80.2200,
            home_warehouse_id="WH-CENTRAL",
            current_node_id="N-WH-CENTRAL",
            status="reserved",
        ),
        Vehicle(
            id="VEH-MED-02",
            callsign="Cold-Chain Trauma 02",
            vehicle_type="medical_van",
            capacity=400,
            speed_kmh=55.0,
            lat=13.1180,
            lon=80.2650,
            home_warehouse_id="WH-NORTH",
            current_node_id="N-WH-NORTH",
            status="available",
        ),
        Vehicle(
            id="VEH-TRK-01",
            callsign="Relief Convoy Heavy 01",
            vehicle_type="supply_truck",
            capacity=1200,
            speed_kmh=44.0,
            lat=13.0827,
            lon=80.2200,
            home_warehouse_id="WH-CENTRAL",
            current_node_id="N-WH-CENTRAL",
            status="available",
        ),
        Vehicle(
            id="VEH-TRK-02",
            callsign="Highland 4x4 Carrier 02",
            vehicle_type="utility_4x4",
            capacity=950,
            speed_kmh=48.0,
            lat=13.0580,
            lon=80.1750,
            home_warehouse_id="WH-WEST",
            current_node_id="N-WH-WEST",
            status="reserved",
        ),
        Vehicle(
            id="VEH-TRK-03",
            callsign="Aqua Tanker 03",
            vehicle_type="water_tanker",
            capacity=1500,
            speed_kmh=40.0,
            lat=13.0580,
            lon=80.1750,
            home_warehouse_id="WH-WEST",
            current_node_id="N-WH-WEST",
            status="available",
        ),
        Vehicle(
            id="VEH-VAN-01",
            callsign="Rapid Response Utility 04",
            vehicle_type="utility_4x4",
            capacity=550,
            speed_kmh=52.0,
            lat=13.1180,
            lon=80.2650,
            home_warehouse_id="WH-NORTH",
            current_node_id="N-WH-NORTH",
            status="available",
        ),
    ]
    db.add_all(vehicles)

    for rd_id, name, u, v, status, hazard, note in ROAD_SPECS:
        u_lat, u_lon = NODES[u][2], NODES[u][3]
        v_lat, v_lon = NODES[v][2], NODES[v][3]
        db.add(
            RoadSegment(
                id=rd_id,
                name=name,
                from_node=u,
                to_node=v,
                from_lat=u_lat,
                from_lon=u_lon,
                to_lat=v_lat,
                to_lon=v_lon,
                distance_km=_haversine_km(u_lat, u_lon, v_lat, v_lon),
                status=status,
                verified_hazard=hazard,
                hazard_note=note,
            )
        )

    alert = DisasterAlert(
        disaster_type="flood",
        severity="critical",
        title="Flash Flood & Storm Surge Warning — Coastal & Lakefront Sectors",
        description="Sustained 48.5 mm/hr rainfall with river overflow along Cooum & Adyar basins. Apollo Trauma Hospital & Marina/Velachery camps prioritized.",
        affected_zone_ids_json=json.dumps(["ZONE-HOSP-1", "ZONE-CAMP-1", "ZONE-CAMP-3"]),
        active=True,
    )
    db.add(alert)
    db.flush()

    route1_nodes = ["N-WH-CENTRAL", "N-J2", "N-HOSP-1"]
    route1_coords = [[NODES[n][2], NODES[n][3]] for n in route1_nodes]
    route2_nodes = ["N-WH-WEST", "N-J5", "N-CAMP-3"]
    route2_coords = [[NODES[n][2], NODES[n][3]] for n in route2_nodes]

    db.add_all(
        [
            ReliefOrder(
                id="ORD-1001",
                alert_id=alert.id,
                target_zone_id="ZONE-HOSP-1",
                warehouse_id="WH-CENTRAL",
                vehicle_id="VEH-MED-01",
                priority="critical_medical",
                supply_category="medicine",
                quantity=180,
                route_nodes_json=json.dumps(route1_nodes),
                route_coords_json=json.dumps(route1_coords),
                distance_km=4.8,
                eta_minutes=6.2,
                approval_status="pending_approval",
                rationale="Critical medical priority: Apollo Trauma Hospital trauma/IV kits required. Avoided flooded Basin Bridge & Marina Beach Highway.",
            ),
            ReliefOrder(
                id="ORD-1002",
                alert_id=alert.id,
                target_zone_id="ZONE-CAMP-3",
                warehouse_id="WH-WEST",
                vehicle_id="VEH-TRK-02",
                priority="high",
                supply_category="water",
                quantity=750,
                route_nodes_json=json.dumps(route2_nodes),
                route_coords_json=json.dumps(route2_coords),
                distance_km=10.3,
                eta_minutes=14.4,
                approval_status="pending_approval",
                rationale="High-population shelter (1,850 displaced). Routed from WH-WEST via Guindy Interchange avoiding Adyar bridge closure.",
            ),
        ]
    )

    db.add_all(
        [
            AgentEvent(
                agent_name="Weather Monitoring Agent",
                stage="Alert Detection",
                message="Detected 48.5 mm/hr coastal rainfall surge; flagged Apollo Hospital, Marina Camp, and Velachery Camp.",
                severity="critical",
            ),
            AgentEvent(
                agent_name="Inventory Management Agent",
                stage="Stock Audit",
                message="Verified sufficient trauma kits at WH-CENTRAL (420) and water at WH-WEST (1,800). Raised restock alert for WH-NORTH rations.",
                severity="warning",
            ),
            AgentEvent(
                agent_name="Route Optimization Agent",
                stage="Hazard Avoidance",
                message="Excluded verified flooded/blocked roads (Basin Bridge RD-03, Marina Beach Hwy RD-09, Adyar Bridge RD-15) from active routing graph.",
                severity="info",
            ),
            AgentEvent(
                agent_name="Coordination Agent",
                stage="Dispatch Proposal",
                message="Created ORD-1001 (Critical Medical -> Apollo Hospital) & ORD-1002 (Water -> Velachery Camp). Awaiting human operator approval.",
                severity="success",
            ),
        ]
    )

    db.add_all(
        [
            AuditLog(
                actor="Weather Monitoring Agent",
                action="ALERT_GENERATED",
                entity_type="disaster_alert",
                entity_id=str(alert.id),
                details="Generated critical flash flood warning covering ZONE-HOSP-1, ZONE-CAMP-1, ZONE-CAMP-3.",
            ),
            AuditLog(
                actor="Coordination Agent",
                action="ORDER_PROPOSED",
                entity_type="relief_order",
                entity_id="ORD-1001",
                details="Proposed dispatch of 180 medicine kits via VEH-MED-01 (priority: critical_medical). Pending operator approval.",
            ),
            AuditLog(
                actor="Coordination Agent",
                action="ORDER_PROPOSED",
                entity_type="relief_order",
                entity_id="ORD-1002",
                details="Proposed dispatch of 750 water units via VEH-TRK-02 (priority: high). Pending operator approval.",
            ),
        ]
    )

    db.add(
        NotificationLog(
            channel="WebSocket",
            recipient="Command Center Operators",
            message="2 relief orders (ORD-1001, ORD-1002) ready for human dispatch verification.",
            delivery_status="sent",
        )
    )

    db.commit()
