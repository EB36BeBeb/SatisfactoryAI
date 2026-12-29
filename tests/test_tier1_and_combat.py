"""Unit tests for Tier 1 no-cheat automation, creature/combat handling, and SatisfactoryMCP v1.2.0 guards."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest

from satisfactory_ai.bridge.frm_bridge import FrmLiveGameBridge
from satisfactory_ai.bridge.mcp_bridge import McpLiveGameBridge
from satisfactory_ai.bridge.mock_world import MockSatisfactoryBridge
from satisfactory_ai.domain.catalog import GameCatalog
from satisfactory_ai.domain.spatial import Transform, Vec3
from satisfactory_ai.planners.navigation import GridPathfinder
from satisfactory_ai.skills.library import SkillLibrary
from satisfactory_ai.tier1_verify import run_simulated_tier1_nocheat


def _start_mock_frm_server(routes: dict[str, Any]) -> tuple[HTTPServer, threading.Thread, int]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            key = self.path.lstrip("/")
            if key not in routes:
                self.send_response(404)
                self.end_headers()
                return
            body = json.dumps(routes[key]).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, server.server_address[1]


def _start_mock_mcp_server() -> tuple[
    HTTPServer, threading.Thread, int, list[tuple[str, dict[str, Any]]]
]:
    calls: list[tuple[str, dict[str, Any]]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            req_id = body.get("id", 1)
            method = body.get("method")
            params = body.get("params") or {}
            if method == "initialize":
                res: Any = {"protocolVersion": "2024-11-05", "capabilities": {}}
            elif method == "tools/call":
                name = params["name"]
                args = params.get("arguments") or {}
                calls.append((name, args))
                if name == "build":
                    payload: Any = {
                        "built": args["query"],
                        "valid": True,
                        "at": {"x": args["x"], "y": args["y"], "z": args["z"]},
                    }
                else:
                    payload = {"ok": True}
                res = {"content": [{"type": "text", "text": json.dumps(payload)}]}
            else:
                res = {}
            raw = json.dumps({"jsonrpc": "2.0", "id": req_id, "result": res}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, format: str, *args: object) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, server.server_address[1], calls


def test_frm_bridge_parses_creatures_and_storage_inventories() -> None:
    routes = {
        "getSessionInfo": {"SessionName": "SatisfactoryAI_Tier1NoCheat"},
        "getPlayer": [
            {
                "ID": "Char_Player_C_1",
                "Online": True,
                "PlayerHP": 100.0,
                "location": {"x": 0.0, "y": 0.0, "z": 0.0, "rotation": 0.0},
                "Inventory": [],
            }
        ],
        "getResourceNode": [],
        "getFactory": [],
        "getExtractor": [],
        "getGenerators": [],
        "getPower": [],
        "getSchematics": [
            {"Name": "Tier 1 - Base Building", "Purchased": True},
        ],
        "getStorageInv": [
            {
                "ID": "Build_StorageContainerMk1_C_1",
                "ClassName": "Build_StorageContainerMk1_C",
                "location": {"x": 1500.0, "y": 2000.0, "z": 0.0, "rotation": 0.0},
                "inventories": [
                    {
                        "Name": "Storage",
                        "Items": [
                            {"Name": "Iron Plate", "ClassName": "Desc_IronPlate_C", "Amount": 85}
                        ],
                    }
                ],
            }
        ],
        "getCreatures": [
            {
                "ID": "Char_Hog_C_1",
                "ClassName": "Char_Hog_C",
                "State": "CS_Roam",
                "location": {"x": 3200.0, "y": 300.0, "z": 0.0, "rotation": 90.0},
            },
            {
                "ID": "Char_SpaceGiraffe_C_2",
                "ClassName": "Char_SpaceGiraffe_C",
                "State": "CS_Roam",
                "location": {"x": -1000.0, "y": 2500.0, "z": 0.0, "rotation": 0.0},
            },
        ],
    }
    server, thread, port = _start_mock_frm_server(routes)
    try:
        bridge = FrmLiveGameBridge(host="127.0.0.1", port=port, protected_sessions=set())
        snap = bridge.get_world_snapshot()

        assert "tier1_base_building" in snap.completed_milestones
        assert len(snap.creatures) == 2
        hog = next(c for c in snap.creatures if c.creature_id == "Char_Hog_C_1")
        assert hog.species == "hog"
        assert hog.is_hostile is True
        assert hog.position.x == pytest.approx(32.0)

        giraffe = next(c for c in snap.creatures if c.creature_id == "Char_SpaceGiraffe_C_2")
        assert giraffe.is_hostile is False

        storage = next(
            b for b in snap.buildings if b.building_id == "Build_StorageContainerMk1_C_1"
        )
        assert storage.output_buffer == {"iron_plate": 85}
    finally:
        server.shutdown()
        thread.join(timeout=2.0)


def test_mcp_bridge_blocks_cheats_by_default_and_claims_miner_node() -> None:
    server, thread, port, calls = _start_mock_mcp_server()
    try:
        bridge = McpLiveGameBridge(
            host="127.0.0.1", port=port, token="test-secret", protected_sessions=set()
        )
        assert bridge.allow_cheats is False

        assert bridge.give_items("iron_plate", 50).ok is False
        assert bridge.move_to(Vec3(x=10.0, y=10.0, z=0.0)).ok is False
        payload, is_err, _ = bridge.call_tool("set_phase", {"index": 1})
        assert is_err is True and "disabled" in str(payload)

        # Zero cheat RPCs should have been sent over the wire
        assert calls == []

        # Legitimate Miner Mk.1 build calls native build + v1.2.0 resource_node(fix_miner=True)
        miner_res = bridge.place_building(
            "miner_mk1",
            Transform(position=Vec3(x=50.0, y=60.0, z=10.0), yaw_deg=0.0),
            target_node_id="node_iron_1",
        )
        assert miner_res.ok is True
        called_names = [c[0] for c in calls]
        assert "build" in called_names
        assert "resource_node" in called_names
        rn_args = next(args for name, args in calls if name == "resource_node")
        assert rn_args["fix_miner"] is True
    finally:
        server.shutdown()
        thread.join(timeout=2.0)


def test_pathfinder_avoids_hostile_creatures_and_sim_tier1_clears_all() -> None:
    catalog = GameCatalog.load_default()
    bridge = MockSatisfactoryBridge.from_skip_onboarding(catalog=catalog)
    snap = bridge.get_world_snapshot()
    hog = next(c for c in snap.creatures if c.creature_id == "hog_iron_guard_1")

    pf = GridPathfinder(catalog)
    safe_path = pf.find_path(
        Vec3(x=8.0, y=0.0, z=0.0),
        Vec3(x=54.0, y=0.0, z=0.0),
        snap,
        avoid_hostiles=True,
        hostile_radius_m=14.0,
    )
    assert len(safe_path) > 5
    assert min(pt.distance_2d(hog.position) for pt in safe_path) >= 13.0

    # Unarmed combat must fail cleanly until Xeno-Zapper is equipped
    unarmed = bridge.engage_creature("hog_iron_guard_1")
    assert unarmed.ok is False

    # Low HP triggers tactical retreat instead of suicidal melee
    bridge._player.health = 20.0
    bridge._player.position = Vec3(x=24.0, y=3.0, z=0.0)
    retreat = SkillLibrary(bridge, catalog).respond_to_threats(
        near_position=hog.position, radius_m=20.0
    )
    assert retreat.ok is True
    assert retreat.details["action"] == "tactical_retreat"

    # Full cheat-free Tier 1 walkthrough clears all 3 Tier 1 milestones & all hostile guards
    report = run_simulated_tier1_nocheat()
    assert report["ok"] is True
    assert report["all_tier1_cleared"] is True
    assert report["combat_and_equipment"]["hostiles_remaining"] == 0
    assert report["combat_and_equipment"]["passive_fauna_unharmed"] is True
