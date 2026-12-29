"""Pure-API GameBridge powered by SatisfactoryMCP (http://127.0.0.1:8898/mcp JSON-RPC).

Enables 100% background character teleportation, hologram building construction,
recipe configuration, conveyor belt routing, power wiring, and dismantling
without touching OS keyboard, mouse, or foreground window focus.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from satisfactory_ai.bridge.frm_bridge import FrmLiveGameBridge
from satisfactory_ai.bridge.protocol import ActionResult, BridgeErrorCode
from satisfactory_ai.bridge.save_guard import SaveFileGuard
from satisfactory_ai.deploy import detect_satisfactory_install
from satisfactory_ai.domain.entities import PlayerState, WorldSnapshot
from satisfactory_ai.domain.spatial import Transform, Vec3

DEFAULT_GAME_DIR = Path(r"C:\Program Files (x86)\Steam\steamapps\common\Satisfactory")

BUILDING_QUERY_CANDIDATES: dict[str, list[str]] = {
    "hub": ["Desc_TradingPost_C", "Build_TradingPost_C", "The HUB", "HUB"],
    "miner_mk1": ["Desc_MinerMk1_C", "채굴기 Mk.1", "Miner Mk.1"],
    "smelter": ["Desc_SmelterMk1_C", "제련기", "Smelter"],
    "constructor": ["Desc_ConstructorMk1_C", "제작기", "Constructor"],
    "assembler": ["Desc_AssemblerMk1_C", "조립기", "Assembler"],
    "biomass_burner": ["Desc_GeneratorBiomass_Automated_C", "바이오매스 연소기", "Biomass Burner"],
    "storage_container": ["Desc_StorageContainerMk1_C", "저장 컨테이너", "Storage Container"],
    "splitter": ["Desc_ConveyorAttachmentSplitter_C", "컨베이어 분배기", "Conveyor Splitter"],
    "merger": ["Desc_ConveyorAttachmentMerger_C", "컨베이어 병합기", "Conveyor Merger"],
    "power_pole_mk1": ["Desc_PowerPoleMk1_C", "전신주 Mk.1", "Power Pole Mk.1"],
    "conveyor_belt_mk1": [
        "Desc_ConveyorBeltMk1_C",
        "コンベア・ベルト Mk.1",
        "컨베이어 벨트 Mk.1",
        "Conveyor Belt Mk1",
    ],
    "conveyor_belt_mk2": [
        "Desc_ConveyorBeltMk2_C",
        "コンベア・ベルト Mk.2",
        "컨베이어 벨트 Mk.2",
        "Conveyor Belt Mk2",
    ],
    "foundation_8x4": ["Desc_Foundation_8x4_01_C", "토대 4m", "Foundation 8m x 4m"],
}

ITEM_CLASS_QUERY_MAP: dict[str, str] = {
    "iron_ore": "Desc_OreIron_C",
    "copper_ore": "Desc_OreCopper_C",
    "limestone": "Desc_Stone_C",
    "coal": "Desc_Coal_C",
    "biomass": "Desc_GenericBiomass_C",
    "iron_ingot": "Desc_IronIngot_C",
    "copper_ingot": "Desc_CopperIngot_C",
    "iron_plate": "Desc_IronPlate_C",
    "iron_rod": "Desc_IronRod_C",
    "screw": "Desc_IronScrew_C",
    "wire": "Desc_Wire_C",
    "cable": "Desc_Cable_C",
    "concrete": "Desc_Cement_C",
    "portable_miner": "BP_ItemDescriptorPortableMiner_C",
    "reinforced_iron_plate": "Desc_IronPlateReinforced_C",
    "rotor": "Desc_Rotor_C",
    "modular_frame": "Desc_ModularFrame_C",
    "smart_plating": "Desc_SpaceElevatorPart_1_C",
    "xeno_zapper": "BP_EquipmentDescriptorShockShank_C",
    "hub_parts": "Desc_HUBParts_C",
}

ITEM_DISPLAY_CANDIDATES: dict[str, list[str]] = {
    "iron_ingot": ["鉄のインゴット", "Iron Ingot", "철 주괴"],
    "copper_ingot": ["銅のインゴット", "Copper Ingot", "구리 주괴"],
    "iron_plate": ["鉄板", "Iron Plate", "철판"],
    "iron_rod": ["鉄のロッド", "Iron Rod", "철봉"],
    "screw": ["ネジ", "Screw", "나사"],
    "wire": ["ワイヤー", "Wire", "전선"],
    "cable": ["ケーブル", "Cable", "케이블"],
    "concrete": ["コンクリート", "Concrete", "콘크리트"],
    "reinforced_iron_plate": ["強化鉄板", "Reinforced Iron Plate", "보강된 철판"],
    "rotor": ["ローター", "Rotor", "회전자"],
    "smart_plating": ["スマート・プレート", "Smart Plating", "스마트 도금"],
}


def _resolve_game_dir(game_dir: Path | None) -> Path:
    if game_dir is not None:
        return game_dir
    try:
        return detect_satisfactory_install().game_dir
    except FileNotFoundError:
        return DEFAULT_GAME_DIR


def discover_mcp_token(game_dir: Path | None = None) -> str | None:
    """Locate auto-generated `mcp_token.txt` inside Satisfactory's Mods folder."""
    resolved = _resolve_game_dir(game_dir)
    mods_dir = resolved / "FactoryGame" / "Mods"
    if not mods_dir.is_dir():
        return None
    for candidate in mods_dir.rglob("mcp_token.txt"):
        if candidate.is_file():
            tok = candidate.read_text(encoding="utf-8", errors="ignore").strip()
            if tok:
                return tok
    return None


def _unwrap_mcp_tool_result(rpc_result: Any) -> tuple[Any, bool]:
    """Parse MCP `tools/call` response envelope into `(payload, is_error)`."""
    if not isinstance(rpc_result, dict):
        return rpc_result, False
    is_err = bool(rpc_result.get("isError", False))
    content = rpc_result.get("content")
    if isinstance(content, list) and content:
        first = content[0]
        if isinstance(first, dict) and isinstance(first.get("text"), str):
            text = first["text"].strip()
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict) and "error" in parsed:
                    is_err = True
                return parsed, is_err
            except json.JSONDecodeError:
                return {"text": text}, is_err
    if "error" in rpc_result:
        is_err = True
    return rpc_result, is_err


class McpLiveGameBridge:
    """GameBridge implementation driving Satisfactory 1.2+ purely through SatisfactoryMCP HTTP JSON-RPC."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 8898,
        token: str | None = None,
        game_dir: Path | None = None,
        frm_bridge: FrmLiveGameBridge | None = None,
        timeout_sec: float = 8.0,
        protected_sessions: set[str] | None = None,
        allow_cheats: bool = False,
    ) -> None:
        self.host = host
        self.port = port
        self._token = token
        self.game_dir = _resolve_game_dir(game_dir)
        self.frm_bridge = frm_bridge
        self.timeout_sec = timeout_sec
        self.allow_cheats = allow_cheats
        discovered = (
            set(protected_sessions)
            if protected_sessions is not None
            else SaveFileGuard().discover_protected_sessions()
        )
        self.protected_sessions: set[str] = {s.strip() for s in discovered if s and s.strip()}
        self._req_id = 0
        self._session_id: str | None = None
        self._initialized = False
        self._entity_seq = 0
        self._entity_positions: dict[str, Vec3] = {}
        self.last_latency_ms: float = 0.0

    @property
    def endpoint_url(self) -> str:
        return f"http://{self.host}:{self.port}/mcp"

    def _get_token(self) -> str:
        if not self._token:
            self._token = discover_mcp_token(self.game_dir)
        if not self._token:
            raise ConnectionError(
                f"SatisfactoryMCP token file (mcp_token.txt) not found under {self.game_dir}"
            )
        return self._token

    def rpc(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        timeout_sec: float | None = None,
    ) -> tuple[Any, float]:
        token = self._get_token()
        self._req_id += 1
        body = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": self._req_id,
                "method": method,
                "params": params if params is not None else {},
            }
        ).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": f"Bearer {token}",
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id

        req = urllib.request.Request(self.endpoint_url, data=body, headers=headers, method="POST")
        t0 = time.perf_counter()
        with urllib.request.urlopen(req, timeout=timeout_sec or self.timeout_sec) as resp:
            sid = resp.headers.get("Mcp-Session-Id")
            if sid:
                self._session_id = sid
            raw = resp.read().decode("utf-8")
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        self.last_latency_ms = latency_ms

        parsed = json.loads(raw) if raw.strip() else {}
        if isinstance(parsed, dict) and parsed.get("error"):
            err = parsed["error"]
            raise RuntimeError(f"MCP RPC error [{err.get('code')}]: {err.get('message')}")
        return parsed.get("result", parsed), latency_ms

    def _ensure_initialized(self) -> None:
        if self._initialized:
            return
        try:
            self.rpc(
                "initialize",
                {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "satisfactory-ai", "version": "0.1.0"},
                },
                timeout_sec=3.0,
            )
        except Exception:
            pass
        self._initialized = True

    def list_tools(self, timeout_sec: float | None = None) -> tuple[list[dict[str, Any]], float]:
        self._ensure_initialized()
        res, latency_ms = self.rpc("tools/list", {}, timeout_sec=timeout_sec)
        tools = res.get("tools", []) if isinstance(res, dict) else []
        return tools, latency_ms

    def call_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
        timeout_sec: float | None = None,
    ) -> tuple[Any, bool, float]:
        if not self.allow_cheats and name in ("give_item", "set_phase", "teleport_player"):
            return (
                {"error": f"Cheat/teleport RPC '{name}' is disabled (allow_cheats=False)"},
                True,
                0.0,
            )
        self._ensure_initialized()
        rpc_res, latency_ms = self.rpc(
            "tools/call",
            {"name": name, "arguments": arguments or {}},
            timeout_sec=timeout_sec,
        )
        payload, is_err = _unwrap_mcp_tool_result(rpc_res)
        return payload, is_err, latency_ms

    def get_player_inventory_raw(self) -> tuple[Any, bool, float]:
        """Fetch detailed live player inventory slots via SatisfactoryMCP `get_player_inventory`."""
        return self.call_tool("get_player_inventory", {})

    def is_online(self) -> bool:
        try:
            if not self._token:
                self._token = discover_mcp_token(self.game_dir)
            if not self._token:
                return False
            tools, _ = self.list_tools(timeout_sec=1.5)
            return len(tools) > 0
        except Exception:
            return False

    def get_ground_z(self, x_m: float, y_m: float) -> tuple[float, float]:
        payload, is_err, latency_ms = self.call_tool("get_ground_z", {"x": x_m, "y": y_m})
        if is_err or not isinstance(payload, dict):
            raise RuntimeError(f"get_ground_z failed at ({x_m:.1f}, {y_m:.1f}): {payload}")
        for key in ("groundZ_m", "z", "ground_z", "groundZ", "hit_z"):
            if key in payload and payload[key] is not None:
                return float(payload[key]), latency_ms
        raise RuntimeError(f"Unexpected get_ground_z payload: {payload}")

    def get_player_state(self) -> tuple[PlayerState, float]:
        payload, is_err, latency_ms = self.call_tool("get_player_state", {})
        if is_err or not isinstance(payload, dict):
            raise RuntimeError(f"get_player_state failed: {payload}")
        loc = (
            payload.get("positionMeters")
            if isinstance(payload.get("positionMeters"), dict)
            else payload.get("location")
            if isinstance(payload.get("location"), dict)
            else payload
        )
        pos = Vec3(
            x=float(loc.get("x", 0.0)),
            y=float(loc.get("y", 0.0)),
            z=float(loc.get("z", 0.0)),
        )
        yaw = float(payload.get("yawDegrees", payload.get("yaw", loc.get("yaw", 0.0)))) % 360.0
        hp_raw = payload.get("health", payload.get("hp", 100.0))
        hp = float(hp_raw) if hp_raw is not None else 100.0
        return PlayerState(position=pos, yaw_deg=yaw, health=hp), latency_ms

    def _find_machine_sockets(self, pos: Vec3) -> dict[str, Vec3]:
        """Query `get_machine_status` near `pos` to resolve exact power & conveyor socket coordinates."""
        sockets: dict[str, Vec3] = {}
        try:
            payload, is_err, _ = self.call_tool(
                "get_machine_status",
                {
                    "near_x": pos.x,
                    "near_y": pos.y,
                    "near_z": pos.z,
                    "radius_m": 8.0,
                    "limit": 5,
                },
            )
            if is_err or not isinstance(payload, dict):
                return sockets
            machines = payload.get("machines")
            if not isinstance(machines, list) or not machines:
                return sockets
            m = machines[0]
            p_socks = m.get("powerSockets")
            if isinstance(p_socks, list) and p_socks and isinstance(p_socks[0], dict):
                ps = p_socks[0]
                if "px" in ps and "py" in ps and "pz" in ps:
                    sockets["power"] = Vec3(x=float(ps["px"]), y=float(ps["py"]), z=float(ps["pz"]))
            conns = m.get("connections")
            if isinstance(conns, list):
                for c in conns:
                    if not isinstance(c, dict):
                        continue
                    direction = str(c.get("dir", "")).lower()
                    if direction in ("in", "out") and direction not in sockets:
                        if "cx" in c and "cy" in c and "cz" in c:
                            sockets[direction] = Vec3(
                                x=float(c["cx"]), y=float(c["cy"]), z=float(c["cz"])
                            )
        except Exception:
            return sockets
        return sockets

    def give_items(self, item_id_or_name: str, count: int) -> ActionResult:
        if not self.allow_cheats:
            return ActionResult.failure(
                BridgeErrorCode.INVALID_TARGET,
                "Cheat RPC 'give_item' is disabled (allow_cheats=False)",
            )
        candidates: list[str] = []
        if item_id_or_name in ITEM_CLASS_QUERY_MAP:
            candidates.append(ITEM_CLASS_QUERY_MAP[item_id_or_name])
        candidates.extend(ITEM_DISPLAY_CANDIDATES.get(item_id_or_name, []))
        if item_id_or_name not in candidates:
            candidates.append(item_id_or_name)

        last_payload: Any = None
        last_latency = 0.0
        for query in candidates:
            try:
                payload, is_err, latency_ms = self.call_tool(
                    "give_item", {"item": query, "count": int(count)}
                )
                last_payload, last_latency = payload, latency_ms
                if not is_err:
                    return ActionResult.success(
                        message=f"Granted {count}x {query}",
                        payload={"raw": payload, "latency_ms": latency_ms},
                    )
            except Exception as exc:
                return ActionResult.failure(BridgeErrorCode.CONNECTION_ERROR, str(exc))

        return ActionResult.failure(
            BridgeErrorCode.INVALID_TARGET,
            f"give_item({item_id_or_name}, {count}) failed across {candidates}: {last_payload}",
            payload={"raw": last_payload, "latency_ms": last_latency},
        )

    # ------------------------------------------------------------------
    # GameBridge Protocol Implementation
    # ------------------------------------------------------------------

    def get_world_snapshot(self) -> WorldSnapshot:
        info, _, _ = self.call_tool("get_game_info", {})
        info_text = json.dumps(info, ensure_ascii=False).lower()
        for protected in sorted(self.protected_sessions):
            if protected.lower() in info_text:
                raise RuntimeError(
                    f"ABORT: Protected session {protected!r} detected in get_game_info!"
                )
        if self.frm_bridge is not None and self.frm_bridge.is_online():
            return self.frm_bridge.get_world_snapshot()
        player, _ = self.get_player_state()
        return WorldSnapshot(tick=self._req_id, player=player)

    def move_to(self, target: Vec3, tolerance: float = 2.0) -> ActionResult:
        if not self.allow_cheats:
            return ActionResult.failure(
                BridgeErrorCode.CONNECTION_ERROR,
                "Teleport RPC 'teleport_player' is disabled in no-cheat mode (allow_cheats=False); "
                "SatisfactoryMCP v1.2.0 exposes no physical walking RPC",
            )
        try:
            safe_z = target.z
            try:
                gz, _ = self.get_ground_z(target.x, target.y)
                safe_z = max(target.z, gz + 1.2)
            except Exception:
                safe_z = target.z + 1.5

            payload, is_err, latency_ms = self.call_tool(
                "teleport_player", {"x": target.x, "y": target.y, "z": safe_z}
            )
            if is_err:
                return ActionResult.failure(
                    BridgeErrorCode.INVALID_TARGET,
                    f"teleport_player failed: {payload}",
                    payload={"raw": payload, "latency_ms": latency_ms},
                )
            verified_player, _ = self.get_player_state()
            return ActionResult.success(
                message=(
                    f"Teleported player via MCP API to ({verified_player.position.x:.1f}, "
                    f"{verified_player.position.y:.1f}, {verified_player.position.z:.1f}) m "
                    f"in {latency_ms:.1f} ms"
                ),
                payload={
                    "latency_ms": latency_ms,
                    "requested": Vec3(x=target.x, y=target.y, z=safe_z).model_dump(),
                    "verified_position": verified_player.position.model_dump(),
                    "raw": payload,
                },
            )
        except Exception as exc:
            return ActionResult.failure(BridgeErrorCode.CONNECTION_ERROR, str(exc))

    def place_building(
        self,
        building_type: str,
        transform: Transform,
        recipe_id: str | None = None,
        target_node_id: str | None = None,
        clock_speed: float = 1.0,
        dry_run: bool = False,
        grid: int | None = None,
        flat_z: float | None = None,
    ) -> ActionResult:
        candidates = BUILDING_QUERY_CANDIDATES.get(building_type, [building_type])
        payload: Any = None
        is_err = True
        latency_ms = 0.0
        used_query = candidates[0]

        for query in candidates:
            used_query = query
            args: dict[str, Any] = {
                "query": query,
                "x": transform.position.x,
                "y": transform.position.y,
                "z": transform.position.z,
                "yaw": transform.yaw_deg,
            }
            if dry_run:
                args["dry_run"] = True
            if grid is not None:
                args["grid"] = grid
            if flat_z is not None:
                args["flat_z"] = flat_z
            try:
                payload, is_err, latency_ms = self.call_tool("build", args)
            except Exception as exc:
                return ActionResult.failure(BridgeErrorCode.CONNECTION_ERROR, str(exc))

            if is_err and "no buildable recipe matched" in str(payload).lower():
                continue
            break

        if is_err or (isinstance(payload, dict) and payload.get("valid") is False):
            code = (
                BridgeErrorCode.COLLISION_DETECTED
                if "clear" in str(payload).lower() or "overlap" in str(payload).lower()
                else BridgeErrorCode.INVALID_TARGET
            )
            return ActionResult.failure(
                code,
                f"MCP build({used_query}) rejected: {payload}",
                payload={"raw": payload, "latency_ms": latency_ms},
            )

        if dry_run:
            return ActionResult.success(
                message=f"Dry-run valid for {used_query}",
                payload={"raw": payload, "latency_ms": latency_ms},
            )

        if (
            not isinstance(payload, dict)
            or payload.get("dryRun") is True
            or "built" not in payload
            or (building_type == "smelter" and "foundry" in str(payload.get("built", "")).lower())
        ):
            return ActionResult.failure(
                BridgeErrorCode.INVALID_TARGET,
                f"MCP build({used_query}) did not construct expected actor: {payload}",
                payload={"raw": payload, "latency_ms": latency_ms},
            )

        self._entity_seq += 1
        entity_id = f"mcp_{building_type}_{self._entity_seq}"
        placed_pos = transform.position
        at = payload.get("at") or payload.get("location")
        if isinstance(at, dict) and "x" in at and "y" in at:
            placed_pos = Vec3(
                x=float(at["x"]),
                y=float(at["y"]),
                z=float(at.get("z", transform.position.z)),
            )
        self._entity_positions[entity_id] = placed_pos

        recipe_payload: dict[str, Any] | None = None
        if recipe_id is not None:
            rec_res = self.set_recipe(entity_id, recipe_id)
            recipe_payload = rec_res.model_dump()

        node_claim_payload: Any = None
        if building_type == "miner_mk1":
            try:
                claim_res, claim_err, claim_ms = self.call_tool(
                    "resource_node",
                    {
                        "x": placed_pos.x,
                        "y": placed_pos.y,
                        "radius_m": 25.0,
                        "fix_miner": True,
                    },
                )
                node_claim_payload = {
                    "ok": not claim_err,
                    "latency_ms": claim_ms,
                    "raw": claim_res,
                }
            except Exception as exc:
                node_claim_payload = {"ok": False, "error": str(exc)}

        return ActionResult.success(
            message=(
                f"Built {payload.get('built', used_query)} ({entity_id}) "
                f"via MCP API in {latency_ms:.1f} ms"
            ),
            entity_id=entity_id,
            payload={
                "latency_ms": latency_ms,
                "position": placed_pos.model_dump(),
                "raw": payload,
                "recipe_result": recipe_payload,
                "resource_node_claim": node_claim_payload,
            },
        )

    def set_recipe(self, building_id: str, recipe_id: str) -> ActionResult:
        pos = self._entity_positions.get(building_id)
        if pos is None:
            return ActionResult.failure(
                BridgeErrorCode.INVALID_TARGET, f"Unknown MCP building_id: {building_id}"
            )
        candidates = list(ITEM_DISPLAY_CANDIDATES.get(recipe_id, [recipe_id]))
        if recipe_id in ITEM_CLASS_QUERY_MAP:
            candidates.append(ITEM_CLASS_QUERY_MAP[recipe_id])

        last_payload: Any = None
        last_latency = 0.0
        for product_name in candidates:
            try:
                payload, is_err, latency_ms = self.call_tool(
                    "set_recipe",
                    {
                        "x": pos.x,
                        "y": pos.y,
                        "z": pos.z,
                        "product": product_name,
                        "radius_m": 18.0,
                    },
                )
                last_payload, last_latency = payload, latency_ms
                if not is_err:
                    return ActionResult.success(
                        message=f"Set recipe '{product_name}' on {building_id} in {latency_ms:.1f} ms",
                        entity_id=building_id,
                        payload={"latency_ms": latency_ms, "raw": payload},
                    )
            except Exception as exc:
                return ActionResult.failure(BridgeErrorCode.CONNECTION_ERROR, str(exc))

        return ActionResult.failure(
            BridgeErrorCode.INVALID_RECIPE,
            f"set_recipe({recipe_id}) failed across {candidates}: {last_payload}",
            payload={"raw": last_payload, "latency_ms": last_latency},
        )

    def connect_conveyor(
        self,
        src_building_id: str,
        src_port: int,
        dst_building_id: str,
        dst_port: int,
        belt_type: str = "conveyor_belt_mk1",
    ) -> ActionResult:
        src_pos = self._entity_positions.get(src_building_id)
        dst_pos = self._entity_positions.get(dst_building_id)
        if src_pos is None or dst_pos is None:
            return ActionResult.failure(
                BridgeErrorCode.INVALID_TARGET,
                f"Unknown building_id for belt: {src_building_id} -> {dst_building_id}",
            )
        src_sockets = self._find_machine_sockets(src_pos)
        dst_sockets = self._find_machine_sockets(dst_pos)
        from_pt = src_sockets.get("out", Vec3(x=src_pos.x, y=src_pos.y, z=src_pos.z + 1.5))
        to_pt = dst_sockets.get("in", Vec3(x=dst_pos.x, y=dst_pos.y, z=dst_pos.z + 1.5))
        candidates = BUILDING_QUERY_CANDIDATES.get(belt_type, ["Conveyor Belt Mk1"])
        payload: Any = None
        is_err = True
        latency_ms = 0.0
        used_query = candidates[0]
        for query in candidates:
            used_query = query
            try:
                payload, is_err, latency_ms = self.call_tool(
                    "build_belt",
                    {
                        "from_x": from_pt.x,
                        "from_y": from_pt.y,
                        "from_z": from_pt.z,
                        "to_x": to_pt.x,
                        "to_y": to_pt.y,
                        "to_z": to_pt.z,
                        "radius_m": 12.0,
                        "query": query,
                        "mode": "curve",
                    },
                )
            except Exception as exc:
                return ActionResult.failure(BridgeErrorCode.CONNECTION_ERROR, str(exc))
            if is_err and "no belt recipe matched" in str(payload).lower():
                continue
            break

        if is_err:
            return ActionResult.failure(
                BridgeErrorCode.INVALID_PORT,
                f"build_belt({used_query}) failed: {payload}",
                payload={"raw": payload, "latency_ms": latency_ms},
            )
        self._entity_seq += 1
        belt_id = f"mcp_belt_{self._entity_seq}"
        return ActionResult.success(
            message=f"Built {used_query} ({src_building_id} -> {dst_building_id}) in {latency_ms:.1f} ms",
            entity_id=belt_id,
            payload={"latency_ms": latency_ms, "raw": payload},
        )

    def connect_power(self, entity_a_id: str, entity_b_id: str) -> ActionResult:
        pos_a = self._entity_positions.get(entity_a_id)
        pos_b = self._entity_positions.get(entity_b_id)
        if pos_a is None or pos_b is None:
            return ActionResult.failure(
                BridgeErrorCode.INVALID_TARGET,
                f"Unknown building_id for wire: {entity_a_id} <-> {entity_b_id}",
            )
        sock_a = self._find_machine_sockets(pos_a).get(
            "power", Vec3(x=pos_a.x, y=pos_a.y, z=pos_a.z + 5.0)
        )
        sock_b = self._find_machine_sockets(pos_b).get(
            "power", Vec3(x=pos_b.x, y=pos_b.y, z=pos_b.z + 5.0)
        )
        try:
            payload, is_err, latency_ms = self.call_tool(
                "wire",
                {
                    "x1": sock_a.x,
                    "y1": sock_a.y,
                    "z1": sock_a.z,
                    "x2": sock_b.x,
                    "y2": sock_b.y,
                    "z2": sock_b.z,
                    "r1": 15.0,
                    "r2": 15.0,
                },
            )
            if is_err:
                return ActionResult.failure(
                    BridgeErrorCode.POWER_CONNECTION_LIMIT,
                    f"wire failed: {payload}",
                    payload={"raw": payload, "latency_ms": latency_ms},
                )
            self._entity_seq += 1
            wire_id = f"mcp_wire_{self._entity_seq}"
            return ActionResult.success(
                message=f"Connected power line {entity_a_id} <-> {entity_b_id} in {latency_ms:.1f} ms",
                entity_id=wire_id,
                payload={"latency_ms": latency_ms, "raw": payload},
            )
        except Exception as exc:
            return ActionResult.failure(BridgeErrorCode.CONNECTION_ERROR, str(exc))

    def dismantle_building(self, building_id: str) -> ActionResult:
        pos = self._entity_positions.get(building_id)
        if pos is None:
            return ActionResult.failure(
                BridgeErrorCode.INVALID_TARGET, f"Unknown MCP building_id: {building_id}"
            )
        try:
            payload, is_err, latency_ms = self.call_tool(
                "dismantle",
                {
                    "x": pos.x,
                    "y": pos.y,
                    "z": pos.z,
                    "radius_m": 8.0,
                    "apply": True,
                },
            )
            if is_err:
                return ActionResult.failure(
                    BridgeErrorCode.INVALID_TARGET,
                    f"dismantle failed: {payload}",
                    payload={"raw": payload, "latency_ms": latency_ms},
                )
            self._entity_positions.pop(building_id, None)
            return ActionResult.success(
                message=f"Dismantled {building_id} in {latency_ms:.1f} ms",
                entity_id=building_id,
                payload={"latency_ms": latency_ms, "raw": payload},
            )
        except Exception as exc:
            return ActionResult.failure(BridgeErrorCode.CONNECTION_ERROR, str(exc))

    def _not_supported(self, action: str) -> ActionResult:
        return ActionResult.failure(
            BridgeErrorCode.CONNECTION_ERROR,
            f"Action {action!r} is not exposed by SatisfactoryMCP v1.2.0 (requires Phase 2b SML C++ RPC)",
        )

    def harvest_node(self, node_id: str, count: int = 10) -> ActionResult:
        return self._not_supported("harvest_node")

    def gather_foliage(self, radius: float = 25.0, max_items: int = 50) -> ActionResult:
        return self._not_supported("gather_foliage")

    def hand_craft(self, recipe_id: str, count: int = 1) -> ActionResult:
        return self._not_supported("hand_craft")

    def reset_power_fuse(self) -> ActionResult:
        return self._not_supported("reset_power_fuse")

    def transfer_to_building(
        self,
        building_id: str,
        item_id: str,
        count: int,
        buffer_kind: str = "fuel",
    ) -> ActionResult:
        return self._not_supported("transfer_to_building")

    def collect_from_building(
        self,
        building_id: str,
        item_id: str | None = None,
        max_count: int = 500,
    ) -> ActionResult:
        return self._not_supported("collect_from_building")

    def select_milestone(self, milestone_id: str) -> ActionResult:
        return self._not_supported("select_milestone")

    def submit_milestone_items(self, items: dict[str, int]) -> ActionResult:
        return self._not_supported("submit_milestone_items")

    def launch_milestone(self) -> ActionResult:
        return self._not_supported("launch_milestone")

    def equip_item(self, item_id: str) -> ActionResult:
        return self._not_supported("equip_item")

    def engage_creature(self, creature_id: str) -> ActionResult:
        return self._not_supported("engage_creature")

    def step_simulation(self, duration_sec: float = 1.0) -> WorldSnapshot:
        time.sleep(min(max(0.0, duration_sec), 10.0))
        return self.get_world_snapshot()
