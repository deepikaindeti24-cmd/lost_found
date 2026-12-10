"""SQLAlchemy ORM models for DisasterRelief AI."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class SystemState(Base):
    """Global operational flags such as offline backup communication mode."""

    __tablename__ = "system_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    offline_backup_mode: Mapped[bool] = mapped_column(Boolean, default=False)
    active_channel: Mapped[str] = mapped_column(String(64), default="Primary Fiber / WebSocket")
    weather_condition: Mapped[str] = mapped_column(String(64), default="Heavy Monsoon Squall")
    rainfall_mm_hr: Mapped[float] = mapped_column(Float, default=28.0)
    wind_kmh: Mapped[float] = mapped_column(Float, default=42.0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Zone(Base):
    """Affected relief camps, hospitals, and road network anchor nodes."""

    __tablename__ = "zones"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    zone_type: Mapped[str] = mapped_column(String(32), nullable=False)  # hospital | relief_camp | junction | warehouse
    node_id: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lon: Mapped[float] = mapped_column(Float, nullable=False)
    population: Mapped[int] = mapped_column(Integer, default=0)
    severity: Mapped[str] = mapped_column(String(24), default="normal")  # normal | watch | warning | critical
    critical_medical_need: Mapped[bool] = mapped_column(Boolean, default=False)


class Warehouse(Base):
    """Supply depot with GPS node and inventory items."""

    __tablename__ = "warehouses"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    node_id: Mapped[str] = mapped_column(String(32), nullable=False)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lon: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="operational")

    items: Mapped[list["InventoryItem"]] = relationship(back_populates="warehouse", cascade="all, delete-orphan")


class InventoryItem(Base):
    """Tracked essential supply category per warehouse."""

    __tablename__ = "inventory_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    warehouse_id: Mapped[str] = mapped_column(ForeignKey("warehouses.id"), nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False)  # medicine | water | food | power_kit
    item_name: Mapped[str] = mapped_column(String(100), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    min_threshold: Mapped[int] = mapped_column(Integer, nullable=False, default=150)
    unit: Mapped[str] = mapped_column(String(24), default="units")

    warehouse: Mapped["Warehouse"] = relationship(back_populates="items")


class RestockRequest(Base):
    """Automated shortage alert and restock request raised by Inventory Agent."""

    __tablename__ = "restock_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    warehouse_id: Mapped[str] = mapped_column(ForeignKey("warehouses.id"), nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    requested_qty: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="open")  # open | fulfilled
    reason: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Vehicle(Base):
    """Emergency vehicle tracked in real time with GPS coordinates and active route."""

    __tablename__ = "vehicles"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    callsign: Mapped[str] = mapped_column(String(80), nullable=False)
    vehicle_type: Mapped[str] = mapped_column(String(40), nullable=False)  # medical_van | supply_truck | water_tanker | utility_4x4
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    speed_kmh: Mapped[float] = mapped_column(Float, default=45.0)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lon: Mapped[float] = mapped_column(Float, nullable=False)
    home_warehouse_id: Mapped[str] = mapped_column(ForeignKey("warehouses.id"), nullable=False)
    current_node_id: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="available")  # available | reserved | en_route | delivering | returning
    eta_minutes: Mapped[float] = mapped_column(Float, default=0.0)
    route_progress: Mapped[float] = mapped_column(Float, default=0.0)  # 0..1 along active polyline
    active_route_json: Mapped[str] = mapped_column(Text, default="[]")


class RoadSegment(Base):
    """Graph edge connecting two road network nodes with hazard verification status."""

    __tablename__ = "road_segments"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    from_node: Mapped[str] = mapped_column(String(32), nullable=False)
    to_node: Mapped[str] = mapped_column(String(32), nullable=False)
    from_lat: Mapped[float] = mapped_column(Float, nullable=False)
    from_lon: Mapped[float] = mapped_column(Float, nullable=False)
    to_lat: Mapped[float] = mapped_column(Float, nullable=False)
    to_lon: Mapped[float] = mapped_column(Float, nullable=False)
    distance_km: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="open")  # open | flooded | blocked
    verified_hazard: Mapped[bool] = mapped_column(Boolean, default=False)
    hazard_note: Mapped[str] = mapped_column(String(255), default="")


class DisasterAlert(Base):
    """Weather & hazard alert generated by Weather Monitoring Agent."""

    __tablename__ = "disaster_alerts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    disaster_type: Mapped[str] = mapped_column(String(40), nullable=False)  # flood | cyclone | storm
    severity: Mapped[str] = mapped_column(String(24), nullable=False)  # moderate | severe | critical
    title: Mapped[str] = mapped_column(String(140), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    affected_zone_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ReliefOrder(Base):
    """Relief order created by Coordination Agent requiring human operator approval before dispatch."""

    __tablename__ = "relief_orders"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    alert_id: Mapped[int | None] = mapped_column(ForeignKey("disaster_alerts.id"), nullable=True)
    target_zone_id: Mapped[str] = mapped_column(ForeignKey("zones.id"), nullable=False)
    warehouse_id: Mapped[str] = mapped_column(ForeignKey("warehouses.id"), nullable=False)
    vehicle_id: Mapped[str | None] = mapped_column(ForeignKey("vehicles.id"), nullable=True)
    priority: Mapped[str] = mapped_column(String(24), nullable=False)  # critical_medical | high | standard
    supply_category: Mapped[str] = mapped_column(String(40), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    route_nodes_json: Mapped[str] = mapped_column(Text, default="[]")
    route_coords_json: Mapped[str] = mapped_column(Text, default="[]")
    distance_km: Mapped[float] = mapped_column(Float, default=0.0)
    eta_minutes: Mapped[float] = mapped_column(Float, default=0.0)
    approval_status: Mapped[str] = mapped_column(String(24), default="pending_approval")  # pending_approval | approved | rejected | in_transit | delivered
    approved_by: Mapped[str | None] = mapped_column(String(80), nullable=True)
    rationale: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AgentEvent(Base):
    """Live agent-to-agent coordination activity log."""

    __tablename__ = "agent_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    agent_name: Mapped[str] = mapped_column(String(48), nullable=False)
    stage: Mapped[str] = mapped_column(String(48), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(String(24), default="info")  # info | warning | critical | success
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditLog(Base):
    """Immutable audit trail for every AI recommendation and human operator action."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(40), nullable=False)
    details: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class NotificationLog(Base):
    """Outbound alert & backup-channel delivery log managed by Notification Agent."""

    __tablename__ = "notification_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    channel: Mapped[str] = mapped_column(String(48), nullable=False)  # WebSocket | SMS Gateway | LoRa Mesh | Satellite Fallback
    recipient: Mapped[str] = mapped_column(String(80), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    delivery_status: Mapped[str] = mapped_column(String(24), default="sent")  # sent | queued_offline | delivered_backup
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
