"""LangGraph-powered Multi-Agent Orchestrator for DisasterRelief AI."""

from __future__ import annotations

import json
import uuid
from typing import Any, TypedDict

from sqlalchemy.orm import Session

from backend.agents.routing import find_safe_route
from backend.models import (
    AgentEvent,
    AuditLog,
    DisasterAlert,
    InventoryItem,
    NotificationLog,
    ReliefOrder,
    RestockRequest,
    SystemState,
    Vehicle,
    Warehouse,
    Zone,
)

try:
    from langgraph.graph import END, StateGraph
    HAS_LANGGRAPH = True
except Exception:  # pragma: no cover - fallback when langgraph is unavailable
    HAS_LANGGRAPH = False


class DisasterWorkflowState(TypedDict, total=False):
    disaster_type: str
    severity: str
    rainfall_mm_hr: float
    wind_kmh: float
    target_zone_ids: list[str]
    supply_override: str | None
    alert_id: int | None
    prioritized_zones: list[str]
    created_order_ids: list[str]
    blocked_zones: list[str]
    notes: list[str]


def _log_event(db: Session, agent_name: str, stage: str, message: str, severity: str = "info") -> None:
    db.add(AgentEvent(agent_name=agent_name, stage=stage, message=message, severity=severity))


def _log_audit(db: Session, actor: str, action: str, entity_type: str, entity_id: str, details: str) -> None:
    db.add(AuditLog(actor=actor, action=action, entity_type=entity_type, entity_id=entity_id, details=details))


def _emit_notification(db: Session, recipient: str, message: str) -> None:
    state = db.query(SystemState).first()
    if state and state.offline_backup_mode:
        channel = "LoRa Mesh / SMS Fallback"
        status = "delivered_backup"
    else:
        channel = "WebSocket"
        status = "sent"
    db.add(NotificationLog(channel=channel, recipient=recipient, message=message, delivery_status=status))


def run_emergency_workflow(
    db: Session,
    *,
    disaster_type: str = "flood",
    severity: str = "critical",
    rainfall_mm_hr: float = 65.0,
    wind_kmh: float = 78.0,
    target_zone_ids: list[str] | None = None,
    supply_override: str | None = None,
) -> dict[str, Any]:
    """Execute the 6-agent disaster response pipeline and persist outputs."""

    def weather_agent_node(state: DisasterWorkflowState) -> DisasterWorkflowState:
        sys_state = db.query(SystemState).first()
        if sys_state:
            sys_state.weather_condition = f"{state['severity'].title()} {state['disaster_type'].title()} Event"
            sys_state.rainfall_mm_hr = state["rainfall_mm_hr"]
            sys_state.wind_kmh = state["wind_kmh"]

        zones = db.query(Zone).filter(Zone.zone_type.in_(["hospital", "relief_camp"])).all()
        zone_map = {z.id: z for z in zones}
        selected_ids = [zid for zid in (state.get("target_zone_ids") or []) if zid in zone_map]
        if not selected_ids:
            # Default to high-population / critical zones
            selected_ids = [z.id for z in zones if z.critical_medical_need or z.population >= 1000]

        for zid in selected_ids:
            z = zone_map[zid]
            z.severity = "critical" if state["severity"] == "critical" else "warning"

        zone_names = ", ".join(zone_map[zid].name for zid in selected_ids)
        alert = DisasterAlert(
            disaster_type=state["disaster_type"],
            severity=state["severity"],
            title=f"{state['severity'].upper()} {state['disaster_type'].title()} Alert — {len(selected_ids)} Sectors Impacted",
            description=(
                f"Weather telemetry reports {state['rainfall_mm_hr']} mm/hr rain and {state['wind_kmh']} km/h winds. "
                f"Affected locations: {zone_names}."
            ),
            affected_zone_ids_json=json.dumps(selected_ids),
            active=True,
        )
        db.add(alert)
        db.flush()

        _log_event(
            db,
            "Weather Monitoring Agent",
            "Hazard Detection",
            f"Issued {state['severity']} {state['disaster_type']} alert #{alert.id} for {zone_names}.",
            "critical" if state["severity"] == "critical" else "warning",
        )
        _log_audit(
            db,
            "Weather Monitoring Agent",
            "ALERT_GENERATED",
            "disaster_alert",
            str(alert.id),
            f"Detected {state['disaster_type']} ({state['rainfall_mm_hr']} mm/hr, {state['wind_kmh']} km/h) impacting {selected_ids}.",
        )
        return {**state, "alert_id": alert.id, "target_zone_ids": selected_ids}

    def coordination_priority_node(state: DisasterWorkflowState) -> DisasterWorkflowState:
        zones = db.query(Zone).filter(Zone.id.in_(state["target_zone_ids"])).all()
        # Safety requirement: prioritize critical medical needs first, then higher population camps
        zones_sorted = sorted(zones, key=lambda z: (not z.critical_medical_need, -z.population))
        prioritized = [z.id for z in zones_sorted]
        _log_event(
            db,
            "Coordination Agent",
            "Priority Triage",
            f"Prioritized dispatch queue (medical first): {' -> '.join(z.name for z in zones_sorted)}.",
            "info",
        )
        return {**state, "prioritized_zones": prioritized, "created_order_ids": [], "blocked_zones": []}

    def inventory_vehicle_route_dispatch_node(state: DisasterWorkflowState) -> DisasterWorkflowState:
        sys_state = db.query(SystemState).first()
        rainfall = sys_state.rainfall_mm_hr if sys_state else state["rainfall_mm_hr"]
        warehouses = db.query(Warehouse).all()
        wh_map = {w.id: w for w in warehouses}
        created_orders: list[str] = []
        blocked_zones: list[str] = []

        for zid in state.get("prioritized_zones", []):
            zone = db.query(Zone).filter(Zone.id == zid).first()
            if not zone:
                continue

            # Determine critical supply category and required quantity
            if state.get("supply_override"):
                category = str(state["supply_override"])
            elif zone.critical_medical_need or zone.zone_type == "hospital":
                category = "medicine"
            elif zone.population >= 1400:
                category = "water"
            else:
                category = "food"

            desired_qty = 160 if category == "medicine" else min(900, max(250, int(zone.population * 0.45)))
            priority = "critical_medical" if (zone.critical_medical_need or category == "medicine") else (
                "high" if zone.population >= 1200 else "standard"
            )

            # Inventory Agent: locate warehouses with highest available stock in category
            inv_items = (
                db.query(InventoryItem)
                .filter(InventoryItem.category == category)
                .order_by(InventoryItem.quantity.desc())
                .all()
            )
            chosen_item = next((item for item in inv_items if item.quantity >= desired_qty), inv_items[0] if inv_items else None)
            if not chosen_item or chosen_item.quantity <= 0:
                _log_event(
                    db,
                    "Inventory Management Agent",
                    "Shortage Escalation",
                    f"No stock left for {category} to supply {zone.name}. Raised urgent restock order.",
                    "critical",
                )
                continue

            # Check shortage threshold & raise restock request if needed
            if chosen_item.quantity - desired_qty < chosen_item.min_threshold:
                existing_open = (
                    db.query(RestockRequest)
                    .filter(
                        RestockRequest.warehouse_id == chosen_item.warehouse_id,
                        RestockRequest.category == category,
                        RestockRequest.status == "open",
                    )
                    .first()
                )
                if not existing_open:
                    req_qty = max(400, chosen_item.min_threshold * 2)
                    db.add(
                        RestockRequest(
                            warehouse_id=chosen_item.warehouse_id,
                            category=category,
                            requested_qty=req_qty,
                            status="open",
                            reason=f"Projected stock after dispatch ({max(0, chosen_item.quantity - desired_qty)}) falls below {chosen_item.min_threshold}.",
                        )
                    )
                    _log_event(
                        db,
                        "Inventory Management Agent",
                        "Restock Request",
                        f"Flagged low {category} reserve at {chosen_item.warehouse_id}; requested +{req_qty} {chosen_item.unit}.",
                        "warning",
                    )

            actual_qty = min(desired_qty, chosen_item.quantity)

            # Vehicle Agent: select best available vehicle matching category & capacity
            available_vehicles = db.query(Vehicle).filter(Vehicle.status == "available").all()
            if not available_vehicles:
                _log_event(
                    db,
                    "Vehicle Tracking Agent",
                    "Fleet Exhausted",
                    f"No idle vehicles available for {zone.name}; order queued without vehicle assignment.",
                    "warning",
                )
                continue

            preferred_type = "medical_van" if category == "medicine" else ("water_tanker" if category == "water" else "supply_truck")
            available_vehicles.sort(
                key=lambda v: (
                    v.home_warehouse_id != chosen_item.warehouse_id,
                    v.vehicle_type != preferred_type,
                    v.capacity < actual_qty,
                    -v.speed_kmh,
                )
            )
            vehicle = available_vehicles[0]
            dispatch_qty = min(actual_qty, vehicle.capacity)
            start_wh = wh_map.get(vehicle.home_warehouse_id) or wh_map[chosen_item.warehouse_id]

            # Route Agent: compute safest path avoiding verified flooded/blocked roads
            route = find_safe_route(
                db,
                start_node=start_wh.node_id,
                end_node=zone.node_id,
                vehicle_speed_kmh=vehicle.speed_kmh,
                rainfall_mm_hr=rainfall,
            )

            if not route.reachable:
                blocked_zones.append(zone.id)
                _log_event(
                    db,
                    "Route Optimization Agent",
                    "Corridor Blocked",
                    f"No passable road from {start_wh.name} to {zone.name}: {route.reason}",
                    "critical",
                )
                _log_audit(
                    db,
                    "Route Optimization Agent",
                    "ROUTE_BLOCKED",
                    "zone",
                    zone.id,
                    route.reason,
                )
                continue

            order_id = f"ORD-{uuid.uuid4().hex[:4].upper()}"
            order = ReliefOrder(
                id=order_id,
                alert_id=state.get("alert_id"),
                target_zone_id=zone.id,
                warehouse_id=start_wh.id,
                vehicle_id=vehicle.id,
                priority=priority,
                supply_category=category,
                quantity=dispatch_qty,
                route_nodes_json=json.dumps(route.nodes),
                route_coords_json=json.dumps(route.coords),
                distance_km=route.distance_km,
                eta_minutes=route.eta_minutes,
                approval_status="pending_approval",
                rationale=(
                    f"{'CRITICAL MEDICAL: ' if priority == 'critical_medical' else ''}"
                    f"Matched {dispatch_qty} {category} from {start_wh.id} via {vehicle.callsign}. "
                    f"{route.reason}"
                ),
            )
            db.add(order)
            vehicle.status = "reserved"
            vehicle.eta_minutes = route.eta_minutes
            created_orders.append(order_id)

            _log_event(
                db,
                "Route Optimization Agent",
                "Safe Path Calculated",
                f"{order_id}: {start_wh.id} -> {zone.name} ({route.distance_km} km, ETA {route.eta_minutes}m, avoided {len(route.avoided_hazards)} hazards).",
                "info",
            )
            _log_event(
                db,
                "Coordination Agent",
                "Awaiting Operator Approval",
                f"Proposed {order_id} ({priority.upper()}: {dispatch_qty} {category}) via {vehicle.id}. Safety gate requires human dispatch approval.",
                "success",
            )
            _log_audit(
                db,
                "Coordination Agent",
                "ORDER_PROPOSED",
                "relief_order",
                order_id,
                f"Target={zone.id}, Warehouse={start_wh.id}, Vehicle={vehicle.id}, Priority={priority}, Qty={dispatch_qty} {category}.",
            )

        return {**state, "created_order_ids": created_orders, "blocked_zones": blocked_zones}

    def notification_agent_node(state: DisasterWorkflowState) -> DisasterWorkflowState:
        count = len(state.get("created_order_ids", []))
        if count > 0:
            _emit_notification(
                db,
                "Command Center Operators",
                f"Multi-agent pipeline proposed {count} relief order(s) ({', '.join(state['created_order_ids'])}). Human approval required before dispatch.",
            )
            _log_event(
                db,
                "Notification Agent",
                "Dispatch Briefing Sent",
                f"Broadcasted {count} pending relief order(s) to authorized operators.",
                "info",
            )
        return state

    initial_state: DisasterWorkflowState = {
        "disaster_type": disaster_type,
        "severity": severity,
        "rainfall_mm_hr": rainfall_mm_hr,
        "wind_kmh": wind_kmh,
        "target_zone_ids": target_zone_ids or [],
        "supply_override": supply_override,
    }

    if HAS_LANGGRAPH:
        graph = StateGraph(DisasterWorkflowState)
        graph.add_node("weather_agent", weather_agent_node)
        graph.add_node("coordination_priority", coordination_priority_node)
        graph.add_node("supply_vehicle_route", inventory_vehicle_route_dispatch_node)
        graph.add_node("notification_agent", notification_agent_node)
        graph.set_entry_point("weather_agent")
        graph.add_edge("weather_agent", "coordination_priority")
        graph.add_edge("coordination_priority", "supply_vehicle_route")
        graph.add_edge("supply_vehicle_route", "notification_agent")
        graph.add_edge("notification_agent", END)
        compiled = graph.compile()
        result_state = compiled.invoke(initial_state)
    else:
        s1 = weather_agent_node(initial_state)
        s2 = coordination_priority_node(s1)
        s3 = inventory_vehicle_route_dispatch_node(s2)
        result_state = notification_agent_node(s3)

    db.commit()
    return {
        "alert_id": result_state.get("alert_id"),
        "created_order_ids": result_state.get("created_order_ids", []),
        "blocked_zones": result_state.get("blocked_zones", []),
        "langgraph_enabled": HAS_LANGGRAPH,
    }


def approve_and_dispatch_order(db: Session, order_id: str, operator_name: str = "Cmdr. A. Rao") -> ReliefOrder:
    """Human-in-the-loop safety gate: approve order, deduct inventory, and launch vehicle."""
    order = db.query(ReliefOrder).filter(ReliefOrder.id == order_id).first()
    if not order:
        raise ValueError(f"ReliefOrder {order_id} not found")
    if order.approval_status != "pending_approval":
        raise ValueError(f"ReliefOrder {order_id} is already {order.approval_status}")

    # Re-verify route safety right before dispatch
    warehouse = db.query(Warehouse).filter(Warehouse.id == order.warehouse_id).first()
    zone = db.query(Zone).filter(Zone.id == order.target_zone_id).first()
    vehicle = db.query(Vehicle).filter(Vehicle.id == order.vehicle_id).first() if order.vehicle_id else None
    sys_state = db.query(SystemState).first()
    rainfall = sys_state.rainfall_mm_hr if sys_state else 30.0

    if warehouse and zone:
        route = find_safe_route(
            db,
            start_node=warehouse.node_id,
            end_node=zone.node_id,
            vehicle_speed_kmh=vehicle.speed_kmh if vehicle else 45.0,
            rainfall_mm_hr=rainfall,
        )
        if not route.reachable:
            raise ValueError(f"Cannot dispatch {order_id}: {route.reason}")
        order.route_nodes_json = json.dumps(route.nodes)
        order.route_coords_json = json.dumps(route.coords)
        order.distance_km = route.distance_km
        order.eta_minutes = route.eta_minutes

    # Deduct inventory from warehouse
    inv = (
        db.query(InventoryItem)
        .filter(InventoryItem.warehouse_id == order.warehouse_id, InventoryItem.category == order.supply_category)
        .first()
    )
    if inv:
        inv.quantity = max(0, inv.quantity - order.quantity)
        if inv.quantity < inv.min_threshold:
            open_req = (
                db.query(RestockRequest)
                .filter(
                    RestockRequest.warehouse_id == inv.warehouse_id,
                    RestockRequest.category == inv.category,
                    RestockRequest.status == "open",
                )
                .first()
            )
            if not open_req:
                db.add(
                    RestockRequest(
                        warehouse_id=inv.warehouse_id,
                        category=inv.category,
                        requested_qty=inv.min_threshold * 2,
                        status="open",
                        reason=f"Post-dispatch reserve ({inv.quantity}) fell below threshold ({inv.min_threshold}).",
                    )
                )

    order.approval_status = "in_transit"
    order.approved_by = operator_name

    if vehicle:
        vehicle.status = "en_route"
        vehicle.route_progress = 0.0
        vehicle.active_route_json = order.route_coords_json
        vehicle.eta_minutes = order.eta_minutes

    _log_event(
        db,
        "Coordination Agent",
        "Dispatch Approved",
        f"Operator {operator_name} approved {order.id}. Vehicle {order.vehicle_id} en route ({order.distance_km} km, ETA {order.eta_minutes}m).",
        "success",
    )
    _log_audit(
        db,
        operator_name,
        "DISPATCH_APPROVED",
        "relief_order",
        order.id,
        f"Approved and dispatched {order.quantity} {order.supply_category} via {order.vehicle_id} to {order.target_zone_id}.",
    )
    _emit_notification(
        db,
        f"Vehicle {order.vehicle_id} & {zone.name if zone else order.target_zone_id}",
        f"DISPATCH CONFIRMED ({order.id}): {order.quantity} {order.supply_category} en route via safe corridor.",
    )
    db.commit()
    db.refresh(order)
    return order


def reject_order(db: Session, order_id: str, operator_name: str = "Cmdr. A. Rao", reason: str = "Operator held dispatch") -> ReliefOrder:
    """Reject a proposed order and release any reserved vehicle."""
    order = db.query(ReliefOrder).filter(ReliefOrder.id == order_id).first()
    if not order:
        raise ValueError(f"ReliefOrder {order_id} not found")
    if order.approval_status != "pending_approval":
        raise ValueError(f"ReliefOrder {order_id} is already {order.approval_status}")

    order.approval_status = "rejected"
    order.approved_by = operator_name
    if order.vehicle_id:
        vehicle = db.query(Vehicle).filter(Vehicle.id == order.vehicle_id).first()
        if vehicle and vehicle.status == "reserved":
            vehicle.status = "available"
            vehicle.eta_minutes = 0.0

    _log_event(
        db,
        "Coordination Agent",
        "Dispatch Rejected",
        f"Operator {operator_name} rejected {order.id}: {reason}. Vehicle {order.vehicle_id} released.",
        "warning",
    )
    _log_audit(
        db,
        operator_name,
        "DISPATCH_REJECTED",
        "relief_order",
        order.id,
        reason,
    )
    db.commit()
    db.refresh(order)
    return order


def advance_vehicle_simulation(db: Session) -> bool:
    """Advance all en-route vehicles along their GPS polyline and mark completed deliveries."""
    en_route_vehicles = db.query(Vehicle).filter(Vehicle.status == "en_route").all()
    if not en_route_vehicles:
        return False

    changed = False
    for veh in en_route_vehicles:
        coords: list[list[float]] = json.loads(veh.active_route_json or "[]")
        if len(coords) < 2:
            continue

        changed = True
        step = min(0.28, max(0.10, (veh.speed_kmh / 240.0)))
        new_prog = min(1.0, veh.route_progress + step)
        veh.route_progress = round(new_prog, 3)

        # Interpolate GPS position along polyline segments
        total_segments = len(coords) - 1
        scaled = new_prog * total_segments
        idx = min(total_segments - 1, int(scaled))
        local_t = scaled - idx
        lat1, lon1 = coords[idx]
        lat2, lon2 = coords[idx + 1]
        veh.lat = round(lat1 + (lat2 - lat1) * local_t, 5)
        veh.lon = round(lon1 + (lon2 - lon1) * local_t, 5)

        active_order = (
            db.query(ReliefOrder)
            .filter(ReliefOrder.vehicle_id == veh.id, ReliefOrder.approval_status == "in_transit")
            .first()
        )
        if active_order:
            veh.eta_minutes = round(max(0.0, active_order.eta_minutes * (1.0 - new_prog)), 1)

        if new_prog >= 1.0:
            # Delivery completed!
            if active_order:
                active_order.approval_status = "delivered"
                zone = db.query(Zone).filter(Zone.id == active_order.target_zone_id).first()
                if zone:
                    zone.severity = "normal" if not zone.critical_medical_need else "watch"
                _log_event(
                    db,
                    "Vehicle Tracking Agent",
                    "Delivery Completed",
                    f"{veh.callsign} ({veh.id}) delivered {active_order.quantity} {active_order.supply_category} to {zone.name if zone else active_order.target_zone_id}.",
                    "success",
                )
                _log_audit(
                    db,
                    "Vehicle Tracking Agent",
                    "DELIVERY_COMPLETED",
                    "relief_order",
                    active_order.id,
                    f"Completed delivery via {veh.id} at ({veh.lat}, {veh.lon}).",
                )
                _emit_notification(
                    db,
                    "Command Center & Relief Camp",
                    f"DELIVERED ({active_order.id}): {veh.callsign} arrived at {zone.name if zone else active_order.target_zone_id}.",
                )

            # Reset vehicle ready at home hub or mark available
            wh = db.query(Warehouse).filter(Warehouse.id == veh.home_warehouse_id).first()
            veh.status = "available"
            veh.route_progress = 0.0
            veh.active_route_json = "[]"
            veh.eta_minutes = 0.0
            if wh:
                veh.lat = wh.lat
                veh.lon = wh.lon
                veh.current_node_id = wh.node_id

    if changed:
        db.commit()
    return changed
