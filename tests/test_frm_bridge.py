"""Offline HTTP server unit tests for FrmLiveGameBridge telemetry parsing and session guard."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest

from satisfactory_ai.bridge.frm_bridge import FrmLiveGameBridge
from satisfactory_ai.domain.entities import NodePurity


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
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, port


def test_frm_bridge_parses_world_snapshot_in_meters() -> None:
    routes: dict[str, Any] = {
        "getModList": [{"Name": "Ficsit Remote Monitoring", "Version": "1.5.6"}],
        "getSessionInfo": {"SessionName": "SatisfactoryAI_Sandbox"},
        "getPlayer": [
            {
                "ID": "Char_Player_C_1",
                "Online": True,
                "PlayerHP": 95.0,
                "location": {"x": -25000.0, "y": 15000.0, "z": 400.0, "rotation": 90.0},
                "Inventory": [
                    {"Name": "Iron Plate", "ClassName": "Desc_IronPlate_C", "Amount": 42},
                    {"Name": "Iron Ore", "ClassName": "Desc_OreIron_C", "Amount": 10},
                ],
            }
        ],
        "getResourceNode": [
            {
                "ID": "BP_ResourceNode101",
                "Name": "Iron Ore",
                "ClassName": "Desc_OreIron_C",
                "Purity": "Pure",
                "EnumPurity": "RP_Pure",
                "Exploited": False,
                "location": {"x": -20000.0, "y": 15000.0, "z": 350.0, "rotation": 0.0},
            },
            {
                "ID": "BP_ResourceNode102",
                "Name": "Copper Ore",
                "ClassName": "Desc_OreCopper_C",
                "Purity": "Impure",
                "EnumPurity": "RP_Impure",
                "Exploited": True,
                "location": {"x": 10000.0, "y": 0.0, "z": 200.0, "rotation": 0.0},
            },
        ],
        "getFactory": [
            {
                "ID": "Build_SmelterMk1_C_1",
                "ClassName": "Build_SmelterMk1_C",
                "ManuSpeed": 100.0,
                "IsProducing": True,
                "location": {"x": -22000.0, "y": 14000.0, "z": 400.0, "rotation": 180.0},
            }
        ],
        "getExtractor": [],
        "getGenerators": [],
        "getPower": [
            {
                "CircuitID": 0,
                "PowerCapacity": 60.0,
                "PowerConsumed": 12.5,
                "PowerMaxConsumed": 24.0,
                "FuseTriggered": False,
            }
        ],
        "getSchematics": [
            {"Name": "Tier 1 - Logistics", "Purchased": True},
        ],
    }

    server, thread, port = _start_mock_frm_server(routes)
    try:
        bridge = FrmLiveGameBridge(host="127.0.0.1", port=port)
        assert bridge.is_online() is True

        snap = bridge.get_world_snapshot()
        assert snap.player.position.x == pytest.approx(-250.0)
        assert snap.player.position.y == pytest.approx(150.0)
        assert snap.player.position.z == pytest.approx(4.0)
        assert snap.player.yaw_deg == pytest.approx(90.0)
        assert snap.player.inventory == {"iron_plate": 42, "iron_ore": 10}

        assert len(snap.resource_nodes) == 2
        assert snap.resource_nodes[0].purity == NodePurity.PURE
        assert snap.resource_nodes[0].occupied_by_building_id is None
        assert snap.resource_nodes[1].purity == NodePurity.IMPURE
        assert snap.resource_nodes[1].occupied_by_building_id == "exploited"

        assert len(snap.buildings) == 1
        assert snap.buildings[0].building_type == "smelter"
        assert snap.buildings[0].is_running is True

        assert snap.power_grid.total_capacity_mw == pytest.approx(60.0)
        assert snap.power_grid.is_tripped is False
        assert "tier1_logistics" in snap.completed_milestones
    finally:
        server.shutdown()
        thread.join(timeout=2.0)


def test_frm_bridge_aborts_if_protected_user_session_active() -> None:
    routes: dict[str, Any] = {
        "getSessionInfo": {"SessionName": "MyMainFactory"},
        "getPlayer": [],
    }
    server, thread, port = _start_mock_frm_server(routes)
    try:
        bridge = FrmLiveGameBridge(
            host="127.0.0.1",
            port=port,
            protected_sessions={"MyMainFactory"},
        )
        with pytest.raises(RuntimeError, match="ABORT"):
            bridge.get_world_snapshot()
    finally:
        server.shutdown()
        thread.join(timeout=2.0)


def test_frm_bridge_disables_os_input_by_default() -> None:
    from satisfactory_ai.domain.spatial import Vec3

    bridge = FrmLiveGameBridge(host="127.0.0.1", port=8080)
    assert bridge.allow_os_input is False
    res = bridge.move_to(Vec3(x=10.0, y=0.0, z=0.0))
    assert res.ok is False
    assert "allow_os_input=False" in res.message
