"""TCP JSON-RPC 2.0 client for the Phase 2 Satisfactory SML C++ Bridge Mod.

Implements the exact same `GameBridge` interface as `MockSatisfactoryBridge` so
the AI agent and planners run unchanged against the real Unreal Engine game.
"""

from __future__ import annotations

import json
import socket
from typing import Any

from satisfactory_ai.bridge.protocol import ActionResult, BridgeErrorCode
from satisfactory_ai.domain.entities import WorldSnapshot
from satisfactory_ai.domain.spatial import Transform, Vec3


class SmlSocketBridgeClient:
    """Newline-delimited JSON-RPC 2.0 TCP client targeting the SML C++ mod server."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 15777,
        timeout_sec: float = 5.0,
    ) -> None:
        self.host = host
        self.port = port
        self.timeout_sec = timeout_sec
        self._req_id = 0
        self._sock: socket.socket | None = None
        self._reader: Any = None

    def connect(self) -> None:
        if self._sock is not None:
            return
        self._sock = socket.create_connection((self.host, self.port), timeout=self.timeout_sec)
        self._reader = self._sock.makefile("r", encoding="utf-8")

    def close(self) -> None:
        if self._reader is not None:
            self._reader.close()
            self._reader = None
        if self._sock is not None:
            self._sock.close()
            self._sock = None

    def _rpc(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self.connect()
        assert self._sock is not None and self._reader is not None
        self._req_id += 1
        envelope = {
            "jsonrpc": "2.0",
            "id": self._req_id,
            "method": method,
            "params": params or {},
        }
        wire = (json.dumps(envelope) + "\n").encode("utf-8")
        self._sock.sendall(wire)
        line = self._reader.readline()
        if not line:
            self.close()
            raise ConnectionError("SML Bridge closed TCP connection unexpectedly")
        resp = json.loads(line)
        if "error" in resp and resp["error"]:
            err = resp["error"]
            raise RuntimeError(f"SML RPC Error [{err.get('code')}]: {err.get('message')}")
        return resp.get("result", {})

    def _call_action(self, method: str, params: dict[str, Any] | None = None) -> ActionResult:
        try:
            raw = self._rpc(method, params)
            return ActionResult.model_validate(raw)
        except Exception as exc:
            return ActionResult.failure(BridgeErrorCode.CONNECTION_ERROR, str(exc))

    def get_world_snapshot(self) -> WorldSnapshot:
        raw = self._rpc("world.get_snapshot")
        return WorldSnapshot.model_validate(raw)

    def move_to(self, target: Vec3, tolerance: float = 2.0) -> ActionResult:
        return self._call_action(
            "player.move_to", {"target": target.model_dump(), "tolerance": tolerance}
        )

    def harvest_node(self, node_id: str, count: int = 10) -> ActionResult:
        return self._call_action("player.harvest_node", {"node_id": node_id, "count": count})

    def gather_foliage(self, radius: float = 25.0, max_items: int = 50) -> ActionResult:
        return self._call_action(
            "player.gather_foliage", {"radius": radius, "max_items": max_items}
        )

    def hand_craft(self, recipe_id: str, count: int = 1) -> ActionResult:
        return self._call_action("player.hand_craft", {"recipe_id": recipe_id, "count": count})

    def place_building(
        self,
        building_type: str,
        transform: Transform,
        recipe_id: str | None = None,
        target_node_id: str | None = None,
        clock_speed: float = 1.0,
    ) -> ActionResult:
        return self._call_action(
            "factory.place_building",
            {
                "building_type": building_type,
                "transform": transform.model_dump(),
                "recipe_id": recipe_id,
                "target_node_id": target_node_id,
                "clock_speed": clock_speed,
            },
        )

    def set_recipe(self, building_id: str, recipe_id: str) -> ActionResult:
        return self._call_action(
            "factory.set_recipe", {"building_id": building_id, "recipe_id": recipe_id}
        )

    def connect_conveyor(
        self,
        src_building_id: str,
        src_port: int,
        dst_building_id: str,
        dst_port: int,
        belt_type: str = "conveyor_belt_mk1",
    ) -> ActionResult:
        return self._call_action(
            "factory.connect_conveyor",
            {
                "src_building_id": src_building_id,
                "src_port": src_port,
                "dst_building_id": dst_building_id,
                "dst_port": dst_port,
                "belt_type": belt_type,
            },
        )

    def connect_power(self, entity_a_id: str, entity_b_id: str) -> ActionResult:
        return self._call_action(
            "factory.connect_power",
            {"entity_a_id": entity_a_id, "entity_b_id": entity_b_id},
        )

    def reset_power_fuse(self) -> ActionResult:
        return self._call_action("power.reset_fuse")

    def transfer_to_building(
        self,
        building_id: str,
        item_id: str,
        count: int,
        buffer_kind: str = "fuel",
    ) -> ActionResult:
        return self._call_action(
            "inventory.transfer_to_building",
            {
                "building_id": building_id,
                "item_id": item_id,
                "count": count,
                "buffer_kind": buffer_kind,
            },
        )

    def collect_from_building(
        self,
        building_id: str,
        item_id: str | None = None,
        max_count: int = 500,
    ) -> ActionResult:
        return self._call_action(
            "inventory.collect_from_building",
            {"building_id": building_id, "item_id": item_id, "max_count": max_count},
        )

    def dismantle_building(self, building_id: str) -> ActionResult:
        return self._call_action("factory.dismantle", {"building_id": building_id})

    def select_milestone(self, milestone_id: str) -> ActionResult:
        return self._call_action("hub.select_milestone", {"milestone_id": milestone_id})

    def submit_milestone_items(self, items: dict[str, int]) -> ActionResult:
        return self._call_action("hub.submit_items", {"items": items})

    def launch_milestone(self) -> ActionResult:
        return self._call_action("hub.launch_pod")

    def equip_item(self, item_id: str) -> ActionResult:
        return self._call_action("player.equip_item", {"item_id": item_id})

    def engage_creature(self, creature_id: str) -> ActionResult:
        return self._call_action("combat.engage_creature", {"creature_id": creature_id})

    def step_simulation(self, duration_sec: float = 1.0) -> WorldSnapshot:
        raw = self._rpc("world.wait_and_snapshot", {"duration_sec": duration_sec})
        return WorldSnapshot.model_validate(raw)
