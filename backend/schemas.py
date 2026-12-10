"""Pydantic request and response schemas for DisasterRelief AI."""

from __future__ import annotations

from pydantic import BaseModel, Field


class TriggerWorkflowRequest(BaseModel):
    disaster_type: str = Field(default="flood", pattern="^(flood|cyclone|storm)$")
    severity: str = Field(default="critical", pattern="^(moderate|severe|critical)$")
    rainfall_mm_hr: float = Field(default=68.0, ge=0.0, le=300.0)
    wind_kmh: float = Field(default=84.0, ge=0.0, le=300.0)
    target_zone_ids: list[str] = Field(default_factory=list)
    supply_override: str | None = Field(default=None)


class OperatorDecisionRequest(BaseModel):
    operator_name: str = Field(default="Cmdr. A. Rao", min_length=2, max_length=80)
    reason: str = Field(default="Verified safe for dispatch", max_length=255)


class RoadStatusUpdateRequest(BaseModel):
    status: str = Field(pattern="^(open|flooded|blocked)$")
    verified_hazard: bool = True
    hazard_note: str = Field(default="", max_length=255)


class OfflineModeRequest(BaseModel):
    offline_backup_mode: bool
