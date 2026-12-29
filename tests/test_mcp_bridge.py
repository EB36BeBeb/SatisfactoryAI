"""Offline HTTP JSON-RPC unit tests for McpLiveGameBridge."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest

from satisfactory_ai.bridge.mcp_bridge import McpLiveGameBridge
from satisfactory_ai.domain.spatial import Transform, Vec3


def _start_mock_mcp_server(
    expected_token: str = "test-secret",
    session_name: str = "SatisfactoryAI_Sandbox",
) -> tuple[HTTPServer, threading.Thread, int, list[tuple[str, dict[str, Any]]]]:
    calls: list[tuple[str, dict[str, Any]]] = []
    player_pos = {"x": 100.0, "y": 200.0, "z": 10.0}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            if self.headers.get("Authorization") != f"Bearer {expected_token}":
                self.send_response(401)
                self.end_headers()
                return
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            req_id = body.get("id", 1)
            method = body.get("method")
            params = body.get("params") or {}

            if method == "initialize":
                res: Any = {"protocolVersion": "2024-11-05", "capabilities": {}}
            elif method == "tools/list":
                res = {
                    "tools": [
                        {"name": "teleport_player", "inputSchema": {"type": "object"}},
                        {"name": "build", "inputSchema": {"type": "object"}},
                        {"name": "wire", "inputSchema": {"type": "object"}},
                    ]
                }
            elif method == "tools/call":
                name = params["name"]
                args = params.get("arguments") or {}
                calls.append((name, args))

                if name == "get_game_info":
                    payload: Any = {"map": "Persistent_Level", "session": session_name}
                elif name == "get_ground_z":
                    payload = {"z": 12.0}
                elif name == "teleport_player":
                    player_pos.update({"x": args["x"], "y": args["y"], "z": args["z"]})
                    payload = {"ok": True, "at": dict(player_pos)}
                elif name == "get_player_state":
                    payload = {
                        "positionMeters": dict(player_pos),
                        "yawDegrees": 90.0,
                        "health": 100.0,
                    }
                elif name == "build":
                    payload = {
                        "built": args["query"],
                        "valid": True,
                        "at": {"x": args["x"], "y": args["y"], "z": args["z"]},
                    }
                elif name == "set_recipe":
                    payload = {"ok": True, "product": args["product"]}
                elif name == "wire":
                    payload = {"built": "Build_PowerLine", "sameCircuit": True}
                elif name == "dismantle":
                    payload = {"dismantled": "PowerPole", "gone": True}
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
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, port, calls


def test_mcp_bridge_teleport_build_recipe_wire_and_dismantle() -> None:
    server, thread, port, calls = _start_mock_mcp_server()
    try:
        bridge = McpLiveGameBridge(
            host="127.0.0.1", port=port, token="test-secret", allow_cheats=True
        )
        assert bridge.is_online() is True

        move_res = bridge.move_to(Vec3(x=140.0, y=200.0, z=10.0))
        assert move_res.ok is True
        assert move_res.payload["verified_position"]["x"] == pytest.approx(140.0)
        assert move_res.payload["verified_position"]["z"] == pytest.approx(13.2)

        smelter = bridge.place_building(
            "smelter",
            Transform(position=Vec3(x=150.0, y=200.0, z=12.0), yaw_deg=0.0),
            recipe_id="iron_ingot",
        )
        assert smelter.ok and smelter.entity_id

        pole = bridge.place_building(
            "power_pole_mk1",
            Transform(position=Vec3(x=150.0, y=208.0, z=12.0), yaw_deg=0.0),
        )
        assert pole.ok and pole.entity_id

        wire_res = bridge.connect_power(smelter.entity_id, pole.entity_id)
        assert wire_res.ok is True

        dismantle_res = bridge.dismantle_building(pole.entity_id)
        assert dismantle_res.ok is True

        called_names = [c[0] for c in calls]
        assert "teleport_player" in called_names
        assert "build" in called_names
        assert "set_recipe" in called_names
        assert "wire" in called_names
        assert "dismantle" in called_names
    finally:
        server.shutdown()
        thread.join(timeout=2.0)


def test_mcp_bridge_aborts_on_protected_session_name() -> None:
    server, thread, port, _ = _start_mock_mcp_server(session_name="MyMainFactory")
    try:
        bridge = McpLiveGameBridge(
            host="127.0.0.1",
            port=port,
            token="test-secret",
            protected_sessions={"MyMainFactory"},
        )
        with pytest.raises(RuntimeError, match="ABORT"):
            bridge.get_world_snapshot()
    finally:
        server.shutdown()
        thread.join(timeout=2.0)
