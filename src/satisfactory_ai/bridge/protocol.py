"""Abstract GameBridge contract separating AI decision logic from Unreal/SML runtime."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, Field

from satisfactory_ai.domain.entities import WorldSnapshot
from satisfactory_ai.domain.spatial import Transform, Vec3


class BridgeErrorCode(StrEnum):
    OK = "OK"
    INVALID_TARGET = "INVALID_TARGET"
    OUT_OF_RANGE = "OUT_OF_RANGE"
    COLLISION_DETECTED = "COLLISION_DETECTED"
    INSUFFICIENT_ITEMS = "INSUFFICIENT_ITEMS"
    LOCKED_TECH = "LOCKED_TECH"
    PORT_ALREADY_CONNECTED = "PORT_ALREADY_CONNECTED"
    INVALID_PORT = "INVALID_PORT"
    POWER_CONNECTION_LIMIT = "POWER_CONNECTION_LIMIT"
    INVALID_RECIPE = "INVALID_RECIPE"
    NODE_OCCUPIED = "NODE_OCCUPIED"
    POWER_TRIPPED = "POWER_TRIPPED"
    CONNECTION_ERROR = "CONNECTION_ERROR"


class ActionResult(BaseModel):
    """Standardized response envelope for every GameBridge command."""

    ok: bool
    code: BridgeErrorCode = BridgeErrorCode.OK
    message: str = ""
    entity_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def success(
        cls,
        message: str = "ok",
        entity_id: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> ActionResult:
        return cls(
            ok=True,
            code=BridgeErrorCode.OK,
            message=message,
            entity_id=entity_id,
            payload=payload or {},
        )

    @classmethod
    def failure(
        cls,
        code: BridgeErrorCode,
        message: str,
        payload: dict[str, Any] | None = None,
    ) -> ActionResult:
        return cls(ok=False, code=code, message=message, payload=payload or {})


@runtime_checkable
class GameBridge(Protocol):
    """Unified control & telemetry interface for Satisfactory (Mock or SML C++ Mod)."""

    def get_world_snapshot(self) -> WorldSnapshot: ...

    def move_to(self, target: Vec3, tolerance: float = 2.0) -> ActionResult: ...

    def harvest_node(self, node_id: str, count: int = 10) -> ActionResult: ...

    def gather_foliage(self, radius: float = 25.0, max_items: int = 50) -> ActionResult: ...

    def hand_craft(self, recipe_id: str, count: int = 1) -> ActionResult: ...

    def place_building(
        self,
        building_type: str,
        transform: Transform,
        recipe_id: str | None = None,
        target_node_id: str | None = None,
        clock_speed: float = 1.0,
    ) -> ActionResult: ...

    def set_recipe(self, building_id: str, recipe_id: str) -> ActionResult: ...

    def connect_conveyor(
        self,
        src_building_id: str,
        src_port: int,
        dst_building_id: str,
        dst_port: int,
        belt_type: str = "conveyor_belt_mk1",
    ) -> ActionResult: ...

    def connect_power(self, entity_a_id: str, entity_b_id: str) -> ActionResult: ...

    def reset_power_fuse(self) -> ActionResult: ...

    def transfer_to_building(
        self,
        building_id: str,
        item_id: str,
        count: int,
        buffer_kind: str = "fuel",
    ) -> ActionResult: ...

    def collect_from_building(
        self,
        building_id: str,
        item_id: str | None = None,
        max_count: int = 500,
    ) -> ActionResult: ...

    def dismantle_building(self, building_id: str) -> ActionResult: ...

    def select_milestone(self, milestone_id: str) -> ActionResult: ...

    def submit_milestone_items(self, items: dict[str, int]) -> ActionResult: ...

    def launch_milestone(self) -> ActionResult: ...

    def equip_item(self, item_id: str) -> ActionResult: ...

    def engage_creature(self, creature_id: str) -> ActionResult: ...

    def step_simulation(self, duration_sec: float = 1.0) -> WorldSnapshot: ...
