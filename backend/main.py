"""FastAPI entry point, REST endpoints, WebSocket hub, and simulation loop."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from backend.agents.orchestrator import (
    HAS_LANGGRAPH,
    advance_vehicle_simulation,
    approve_and_dispatch_order,
    reject_order,
    run_emergency_workflow,
)
from backend.agents.routing import find_safe_route
from backend.config import settings
from backend.database import Base, SessionLocal, engine, get_db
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
from backend.schemas import (
    OfflineModeRequest,
    OperatorDecisionRequest,
    RoadStatusUpdateRequest,
    TriggerWorkflowRequest,
)
from backend.seed import seed_database

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


class WebSocketManager:
    """Broadcasts real-time dashboard state to all connected command-center clients."""

    def __init__(self) -> None:
        self.connections: list[WebSocket] = []

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.connections.append(ws)

    def disconnect(self, ws: WebSocket) -> None:
        if ws in self.connections:
            self.connections.remove(ws)

    async def broadcast(self, payload: dict[str, Any]) -> None:
        stale: list[WebSocket] = []
        for ws in list(self.connections):
            try:
                await ws.send_json(payload)
            except Exception:
                stale.append(ws)
        for ws in stale:
            self.disconnect(ws)


ws_manager = WebSocketManager()


def build_dashboard_snapshot(db: Session) -> dict[str, Any]:
    """Assemble full operational state for REST and WebSocket consumers."""
    sys_state = db.query(SystemState).first()
    zones = db.query(Zone).all()
    warehouses = db.query(Warehouse).all()
    vehicles = db.query(Vehicle).all()
    roads = db.query(RoadSegment).all()
    alerts = db.query(DisasterAlert).order_by(DisasterAlert.id.desc()).limit(10).all()
    orders = db.query(ReliefOrder).order_by(ReliefOrder.created_at.desc()).all()
    restocks = db.query(RestockRequest).order_by(RestockRequest.id.desc()).limit(12).all()
    events = db.query(AgentEvent).order_by(AgentEvent.id.desc()).limit(25).all()
    audits = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(30).all()
    notifications = db.query(NotificationLog).order_by(NotificationLog.id.desc()).limit(15).all()

    zone_names = {z.id: z.name for z in zones}

    orders_data = []
    for o in orders:
        orders_data.append(
            {
                "id": o.id,
                "alert_id": o.alert_id,
                "target_zone_id": o.target_zone_id,
                "target_zone_name": zone_names.get(o.target_zone_id, o.target_zone_id),
                "warehouse_id": o.warehouse_id,
                "vehicle_id": o.vehicle_id,
                "priority": o.priority,
                "supply_category": o.supply_category,
                "quantity": o.quantity,
                "route_nodes": json.loads(o.route_nodes_json or "[]"),
                "route_coords": json.loads(o.route_coords_json or "[]"),
                "distance_km": o.distance_km,
                "eta_minutes": o.eta_minutes,
                "approval_status": o.approval_status,
                "approved_by": o.approved_by,
                "rationale": o.rationale,
                "created_at": o.created_at.isoformat() if o.created_at else None,
            }
        )

    pending_count = sum(1 for o in orders if o.approval_status == "pending_approval")
    in_transit_count = sum(1 for o in orders if o.approval_status == "in_transit")
    delivered_count = sum(1 for o in orders if o.approval_status == "delivered")
    critical_orders = sum(1 for o in orders if o.priority == "critical_medical")
    available_vehicles = sum(1 for v in vehicles if v.status == "available")
    hazard_roads = sum(1 for r in roads if r.status in ("flooded", "blocked"))
    open_restocks = sum(1 for r in restocks if r.status == "open")

    return {
        "system": {
            "offline_backup_mode": sys_state.offline_backup_mode if sys_state else False,
            "active_channel": sys_state.active_channel if sys_state else "Primary Fiber / WebSocket",
            "weather_condition": sys_state.weather_condition if sys_state else "Normal",
            "rainfall_mm_hr": sys_state.rainfall_mm_hr if sys_state else 0.0,
            "wind_kmh": sys_state.wind_kmh if sys_state else 0.0,
            "langgraph_enabled": HAS_LANGGRAPH,
        },
        "analytics": {
            "pending_approval": pending_count,
            "in_transit": in_transit_count,
            "delivered": delivered_count,
            "critical_medical_orders": critical_orders,
            "available_vehicles": available_vehicles,
            "total_vehicles": len(vehicles),
            "hazard_roads": hazard_roads,
            "open_restocks": open_restocks,
        },
        "zones": [
            {
                "id": z.id,
                "name": z.name,
                "zone_type": z.zone_type,
                "node_id": z.node_id,
                "lat": z.lat,
                "lon": z.lon,
                "population": z.population,
                "severity": z.severity,
                "critical_medical_need": z.critical_medical_need,
            }
            for z in zones
        ],
        "warehouses": [
            {
                "id": w.id,
                "name": w.name,
                "node_id": w.node_id,
                "lat": w.lat,
                "lon": w.lon,
                "status": w.status,
                "items": [
                    {
                        "id": i.id,
                        "category": i.category,
                        "item_name": i.item_name,
                        "quantity": i.quantity,
                        "min_threshold": i.min_threshold,
                        "unit": i.unit,
                        "low_stock": i.quantity < i.min_threshold,
                    }
                    for i in w.items
                ],
            }
            for w in warehouses
        ],
        "restock_requests": [
            {
                "id": r.id,
                "warehouse_id": r.warehouse_id,
                "category": r.category,
                "requested_qty": r.requested_qty,
                "status": r.status,
                "reason": r.reason,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in restocks
        ],
        "vehicles": [
            {
                "id": v.id,
                "callsign": v.callsign,
                "vehicle_type": v.vehicle_type,
                "capacity": v.capacity,
                "speed_kmh": v.speed_kmh,
                "lat": v.lat,
                "lon": v.lon,
                "home_warehouse_id": v.home_warehouse_id,
                "status": v.status,
                "eta_minutes": v.eta_minutes,
                "route_progress": v.route_progress,
                "active_route": json.loads(v.active_route_json or "[]"),
            }
            for v in vehicles
        ],
        "roads": [
            {
                "id": r.id,
                "name": r.name,
                "from_node": r.from_node,
                "to_node": r.to_node,
                "from_lat": r.from_lat,
                "from_lon": r.from_lon,
                "to_lat": r.to_lat,
                "to_lon": r.to_lon,
                "distance_km": r.distance_km,
                "status": r.status,
                "verified_hazard": r.verified_hazard,
                "hazard_note": r.hazard_note,
            }
            for r in roads
        ],
        "alerts": [
            {
                "id": a.id,
                "disaster_type": a.disaster_type,
                "severity": a.severity,
                "title": a.title,
                "description": a.description,
                "affected_zone_ids": json.loads(a.affected_zone_ids_json or "[]"),
                "active": a.active,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in alerts
        ],
        "orders": orders_data,
        "agent_events": [
            {
                "id": e.id,
                "agent_name": e.agent_name,
                "stage": e.stage,
                "message": e.message,
                "severity": e.severity,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in events
        ],
        "audit_logs": [
            {
                "id": a.id,
                "actor": a.actor,
                "action": a.action,
                "entity_type": a.entity_type,
                "entity_id": a.entity_id,
                "details": a.details,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in audits
        ],
        "notifications": [
            {
                "id": n.id,
                "channel": n.channel,
                "recipient": n.recipient,
                "message": n.message,
                "delivery_status": n.delivery_status,
                "created_at": n.created_at.isoformat() if n.created_at else None,
            }
            for n in notifications
        ],
    }


async def _broadcast_latest(db: Session) -> None:
    if ws_manager.connections:
        await ws_manager.broadcast(build_dashboard_snapshot(db))


async def _simulation_loop() -> None:
    while True:
        await asyncio.sleep(settings.simulation_tick_seconds)
        db = SessionLocal()
        try:
            changed = advance_vehicle_simulation(db)
            if changed and ws_manager.connections:
                await ws_manager.broadcast(build_dashboard_snapshot(db))
        except Exception:
            pass
        finally:
            db.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_database(db)
    finally:
        db.close()

    sim_task = asyncio.create_task(_simulation_loop())
    try:
        yield
    finally:
        sim_task.cancel()


app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
def serve_dashboard():
    index_path = FRONTEND_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Frontend dashboard not found")
    return FileResponse(index_path)


@app.get("/api/health")
def health_check(db: Session = Depends(get_db)):
    return {
        "status": "ok",
        "service": settings.app_name,
        "database_dialect": engine.dialect.name,
        "langgraph_enabled": HAS_LANGGRAPH,
        "warehouses": db.query(Warehouse).count(),
    }


@app.get("/api/dashboard")
def get_dashboard(db: Session = Depends(get_db)):
    return build_dashboard_snapshot(db)


@app.post("/api/workflows/trigger")
async def trigger_workflow(req: TriggerWorkflowRequest, db: Session = Depends(get_db)):
    result = run_emergency_workflow(
        db,
        disaster_type=req.disaster_type,
        severity=req.severity,
        rainfall_mm_hr=req.rainfall_mm_hr,
        wind_kmh=req.wind_kmh,
        target_zone_ids=req.target_zone_ids,
        supply_override=req.supply_override,
    )
    await _broadcast_latest(db)
    return {"status": "completed", "result": result, "dashboard": build_dashboard_snapshot(db)}


@app.post("/api/orders/{order_id}/approve")
async def approve_order_endpoint(order_id: str, body: OperatorDecisionRequest, db: Session = Depends(get_db)):
    try:
        order = approve_and_dispatch_order(db, order_id, operator_name=body.operator_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await _broadcast_latest(db)
    return {"status": "dispatched", "order_id": order.id, "dashboard": build_dashboard_snapshot(db)}


@app.post("/api/orders/{order_id}/reject")
async def reject_order_endpoint(order_id: str, body: OperatorDecisionRequest, db: Session = Depends(get_db)):
    try:
        order = reject_order(db, order_id, operator_name=body.operator_name, reason=body.reason)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await _broadcast_latest(db)
    return {"status": "rejected", "order_id": order.id, "dashboard": build_dashboard_snapshot(db)}


@app.patch("/api/roads/{road_id}")
async def update_road_status(road_id: str, body: RoadStatusUpdateRequest, db: Session = Depends(get_db)):
    road = db.query(RoadSegment).filter(RoadSegment.id == road_id).first()
    if not road:
        raise HTTPException(status_code=404, detail=f"Road {road_id} not found")

    road.status = body.status
    road.verified_hazard = body.verified_hazard if body.status != "open" else False
    road.hazard_note = body.hazard_note or (f"Marked {body.status} by field verification" if body.status != "open" else "")

    db.add(
        AgentEvent(
            agent_name="Route Optimization Agent",
            stage="Road Status Update",
            message=f"{road.name} ({road.id}) marked {road.status.upper()}. Recalculating affected pending routes.",
            severity="warning" if body.status != "open" else "info",
        )
    )
    db.add(
        AuditLog(
            actor="Command Operator",
            action="ROAD_STATUS_UPDATED",
            entity_type="road_segment",
            entity_id=road.id,
            details=f"Set status={body.status}, verified_hazard={road.verified_hazard}, note={road.hazard_note}",
        )
    )
    db.flush()

    # Automatically recalculate pending orders so human operators always approve safe routes
    sys_state = db.query(SystemState).first()
    rainfall = sys_state.rainfall_mm_hr if sys_state else 30.0
    pending_orders = db.query(ReliefOrder).filter(ReliefOrder.approval_status == "pending_approval").all()
    for order in pending_orders:
        wh = db.query(Warehouse).filter(Warehouse.id == order.warehouse_id).first()
        zone = db.query(Zone).filter(Zone.id == order.target_zone_id).first()
        veh = db.query(Vehicle).filter(Vehicle.id == order.vehicle_id).first() if order.vehicle_id else None
        if wh and zone:
            route = find_safe_route(db, wh.node_id, zone.node_id, veh.speed_kmh if veh else 45.0, rainfall)
            if route.reachable:
                order.route_nodes_json = json.dumps(route.nodes)
                order.route_coords_json = json.dumps(route.coords)
                order.distance_km = route.distance_km
                order.eta_minutes = route.eta_minutes

    db.commit()
    await _broadcast_latest(db)
    return {"status": "updated", "road_id": road.id, "dashboard": build_dashboard_snapshot(db)}


@app.post("/api/inventory/restock/{request_id}/fulfill")
async def fulfill_restock(request_id: int, db: Session = Depends(get_db)):
    req = db.query(RestockRequest).filter(RestockRequest.id == request_id).first()
    if not req:
        raise HTTPException(status_code=404, detail="Restock request not found")
    if req.status == "fulfilled":
        raise HTTPException(status_code=400, detail="Restock request already fulfilled")

    item = (
        db.query(InventoryItem)
        .filter(InventoryItem.warehouse_id == req.warehouse_id, InventoryItem.category == req.category)
        .first()
    )
    if item:
        item.quantity += req.requested_qty
    req.status = "fulfilled"

    db.add(
        AgentEvent(
            agent_name="Inventory Management Agent",
            stage="Restock Confirmed",
            message=f"Replenished +{req.requested_qty} {req.category} at {req.warehouse_id}.",
            severity="success",
        )
    )
    db.add(
        AuditLog(
            actor="Inventory Management Agent",
            action="RESTOCK_FULFILLED",
            entity_type="restock_request",
            entity_id=str(req.id),
            details=f"Added {req.requested_qty} {req.category} to {req.warehouse_id}.",
        )
    )
    db.commit()
    await _broadcast_latest(db)
    return {"status": "fulfilled", "dashboard": build_dashboard_snapshot(db)}


@app.post("/api/system/offline-mode")
async def toggle_offline_mode(body: OfflineModeRequest, db: Session = Depends(get_db)):
    sys_state = db.query(SystemState).first()
    if not sys_state:
        raise HTTPException(status_code=404, detail="System state missing")
    sys_state.offline_backup_mode = body.offline_backup_mode
    sys_state.active_channel = "LoRa Mesh + Satellite Fallback" if body.offline_backup_mode else "Primary Fiber / WebSocket"

    db.add(
        AgentEvent(
            agent_name="Notification Agent",
            stage="Comms Failover" if body.offline_backup_mode else "Comms Restored",
            message=(
                "Primary internet disrupted — switched to LoRa Mesh & Satellite SMS backup channel."
                if body.offline_backup_mode
                else "Primary broadband connectivity restored — resumed live WebSocket telemetry."
            ),
            severity="warning" if body.offline_backup_mode else "success",
        )
    )
    db.add(
        AuditLog(
            actor="Notification Agent",
            action="COMMS_FAILOVER_TOGGLED",
            entity_type="system_state",
            entity_id="1",
            details=f"offline_backup_mode={body.offline_backup_mode}, channel={sys_state.active_channel}",
        )
    )
    db.add(
        NotificationLog(
            channel=sys_state.active_channel,
            recipient="All Field Units & Camps",
            message=f"Channel switched to {sys_state.active_channel}.",
            delivery_status="delivered_backup" if body.offline_backup_mode else "sent",
        )
    )
    db.commit()
    await _broadcast_latest(db)
    return {"status": "ok", "offline_backup_mode": sys_state.offline_backup_mode, "dashboard": build_dashboard_snapshot(db)}


@app.post("/api/simulation/tick")
async def manual_simulation_tick(db: Session = Depends(get_db)):
    changed = advance_vehicle_simulation(db)
    if changed:
        await _broadcast_latest(db)
    return {"advanced": changed, "dashboard": build_dashboard_snapshot(db)}


@app.post("/api/simulation/reset")
async def reset_simulation(db: Session = Depends(get_db)):
    seed_database(db, force_reset=True)
    await _broadcast_latest(db)
    return {"status": "reset", "dashboard": build_dashboard_snapshot(db)}


@app.websocket("/ws/live")
async def websocket_live(ws: WebSocket):
    await ws_manager.connect(ws)
    db = SessionLocal()
    try:
        await ws.send_json(build_dashboard_snapshot(db))
        while True:
            # Keep connection alive; ignore client pings
            await ws.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(ws)
    except Exception:
        ws_manager.disconnect(ws)
    finally:
        db.close()
