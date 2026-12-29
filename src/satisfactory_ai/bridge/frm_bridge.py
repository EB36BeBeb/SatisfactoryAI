"""Live Satisfactory 1.2+ GameBridge backed by FicsitRemoteMonitoring (FRM) HTTP API + Win32 input."""

from __future__ import annotations

import json
import math
import time
import urllib.error
import urllib.request
from typing import Any

from satisfactory_ai.bridge import win32_input
from satisfactory_ai.bridge.protocol import ActionResult, BridgeErrorCode
from satisfactory_ai.bridge.save_guard import SaveFileGuard
from satisfactory_ai.domain.entities import (
    CreatureState,
    NodePurity,
    PlacedBuildingState,
    PlayerState,
    PowerGridSummary,
    ResourceNodeState,
    WorldSnapshot,
)
from satisfactory_ai.domain.spatial import Transform, Vec3

ITEM_CLASS_MAP: dict[str, str] = {
    "Desc_OreIron_C": "iron_ore",
    "Desc_OreCopper_C": "copper_ore",
    "Desc_Stone_C": "limestone",
    "Desc_Coal_C": "coal",
    "Desc_Leaves_C": "leaves",
    "Desc_Wood_C": "wood",
    "Desc_GenericBiomass_C": "biomass",
    "Desc_IronIngot_C": "iron_ingot",
    "Desc_CopperIngot_C": "copper_ingot",
    "Desc_IronPlate_C": "iron_plate",
    "Desc_IronRod_C": "iron_rod",
    "Desc_IronScrew_C": "screw",
    "Desc_Wire_C": "wire",
    "Desc_Cable_C": "cable",
    "Desc_Cement_C": "concrete",
    "BP_ItemDescriptorPortableMiner_C": "portable_miner",
    "Desc_IronPlateReinforced_C": "reinforced_iron_plate",
    "Desc_Rotor_C": "rotor",
    "Desc_ModularFrame_C": "modular_frame",
    "Desc_SpaceElevatorPart_1_C": "smart_plating",
    "BP_EquipmentDescriptorShockShank_C": "xeno_zapper",
    "Equip_ShockShank_C": "xeno_zapper",
    "Desc_HUBParts_C": "hub_parts",
}

ITEM_NAME_FALLBACK: dict[str, str] = {
    "iron ore": "iron_ore",
    "copper ore": "copper_ore",
    "limestone": "limestone",
    "coal": "coal",
    "leaves": "leaves",
    "wood": "wood",
    "biomass": "biomass",
}

BUILDING_CLASS_MAP: dict[str, str] = {
    "Build_TradingPost_C": "hub",
    "Build_SpaceElevator_C": "space_elevator",
    "Build_MinerMk1_C": "miner_mk1",
    "Build_SmelterMk1_C": "smelter",
    "Build_ConstructorMk1_C": "constructor",
    "Build_AssemblerMk1_C": "assembler",
    "Build_GeneratorBiomass_C": "biomass_burner",
    "Build_GeneratorIntegratedBiomass_C": "biomass_burner",
    "Build_StorageContainerMk1_C": "storage_container",
    "Build_ConveyorAttachmentSplitter_C": "splitter",
    "Build_ConveyorAttachmentMerger_C": "merger",
    "Build_PowerPoleMk1_C": "power_pole_mk1",
}

MILESTONE_NAME_MAP: dict[str, str] = {
    "base building": "tier1_base_building",
    "tier 1 - base building": "tier1_base_building",
    "logistics": "tier1_logistics",
    "tier 1 - logistics": "tier1_logistics",
    "field research": "tier1_field_research",
    "tier 1 - field research": "tier1_field_research",
    "part assembly": "tier2_part_assembly",
    "tier 2 - part assembly": "tier2_part_assembly",
    "logistics mk.2": "tier2_logistics_mk2",
    "tier 2 - logistics mk.2": "tier2_logistics_mk2",
}


def _classify_creature(class_name: str) -> tuple[str, bool]:
    low = class_name.lower()
    if "hog" in low:
        return "hog", True
    if "spitter" in low:
        return "spitter", True
    if "hatcher" in low or "crab" in low:
        return "hatcher", True
    if "stinger" in low:
        return "stinger", True
    if any(k in low for k in ("giraffe", "bird", "rabbit", "doggo", "manta")):
        return "passive", False
    return "unknown", False


def map_item_class(class_name: str, display_name: str = "") -> str:
    """Translate Unreal/FRM item ClassName into SatisfactoryAI catalog item_id."""
    if class_name in ITEM_CLASS_MAP:
        return ITEM_CLASS_MAP[class_name]
    lower_disp = display_name.strip().lower()
    if lower_disp in ITEM_NAME_FALLBACK:
        return ITEM_NAME_FALLBACK[lower_disp]
    cleaned = class_name.strip()
    for prefix in ("Desc_", "BP_ItemDescriptor", "BP_"):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix) :]
            break
    if cleaned.endswith("_C"):
        cleaned = cleaned[:-2]
    return cleaned.lower()


def map_building_class(class_name: str) -> str | None:
    """Translate Unreal/FRM building ClassName into known catalog building_id."""
    if class_name in BUILDING_CLASS_MAP:
        return BUILDING_CLASS_MAP[class_name]
    for key, mapped in BUILDING_CLASS_MAP.items():
        if key in class_name:
            return mapped
    return None


def _parse_purity(raw_purity: str, raw_enum: str = "") -> NodePurity:
    combined = f"{raw_purity} {raw_enum}".lower()
    if "impure" in combined:
        return NodePurity.IMPURE
    if "pure" in combined:
        return NodePurity.PURE
    return NodePurity.NORMAL


def _wrap_angle_deg(angle: float) -> float:
    return ((angle + 180.0) % 360.0) - 180.0


def _extract_session_name(session_payload: Any) -> str:
    if isinstance(session_payload, dict):
        for key in ("SessionName", "sessionName", "Name", "name"):
            val = session_payload.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    elif isinstance(session_payload, list) and session_payload:
        return _extract_session_name(session_payload[0])
    return ""


class FrmLiveGameBridge:
    """Hybrid GameBridge reading live SML/FRM HTTP telemetry and driving closed-loop Win32 input."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 8080,
        timeout_sec: float = 3.0,
        allow_os_input: bool = False,
        protected_sessions: set[str] | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.timeout_sec = timeout_sec
        self.allow_os_input = allow_os_input
        discovered = (
            set(protected_sessions)
            if protected_sessions is not None
            else SaveFileGuard().discover_protected_sessions()
        )
        self.protected_sessions: set[str] = {s.strip() for s in discovered if s and s.strip()}
        self._tick = 0
        self._started_at = time.monotonic()

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def get_json(self, endpoint: str, timeout_sec: float | None = None) -> Any:
        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        req = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout_sec or self.timeout_sec) as resp:
                raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw.strip() else []
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return []
            raise

    def is_online(self) -> bool:
        for ep in ("getModList", "getPower", "getPlayer"):
            try:
                data = self.get_json(ep, timeout_sec=1.5)
                if isinstance(data, (list, dict)):
                    return True
            except Exception:
                continue
        return False

    def get_mod_list(self) -> list[dict[str, Any]]:
        data = self.get_json("getModList")
        return data if isinstance(data, list) else []

    def get_session_info(self) -> Any:
        try:
            return self.get_json("getSessionInfo")
        except Exception:
            return {}

    def _assert_not_protected_session(self, session_payload: Any) -> str:
        session_name = _extract_session_name(session_payload)
        low_name = session_name.lower()
        for protected in sorted(self.protected_sessions):
            if protected.lower() in low_name:
                raise RuntimeError(
                    f"ABORT: Active session {session_name!r} matches protected user save "
                    f"{protected!r}!"
                )
        return session_name

    def _fetch_primary_player(self) -> PlayerState:
        players = self.get_json("getPlayer")
        if not isinstance(players, list) or not players:
            return PlayerState()
        chosen = next((p for p in players if p.get("Online")), players[0])
        loc = chosen.get("location") or {}
        pos = Vec3.from_ue_cm(
            float(loc.get("x", 0.0)),
            float(loc.get("y", 0.0)),
            float(loc.get("z", 0.0)),
        )
        yaw = float(loc.get("rotation", 0.0)) % 360.0
        hp = float(chosen.get("PlayerHP", 100.0))
        inv: dict[str, int] = {}
        for slot in chosen.get("Inventory") or []:
            amt = int(slot.get("Amount", 0))
            if amt <= 0:
                continue
            item_id = map_item_class(str(slot.get("ClassName", "")), str(slot.get("Name", "")))
            inv[item_id] = inv.get(item_id, 0) + amt
        return PlayerState(position=pos, yaw_deg=yaw, health=hp, inventory=inv)

    def get_world_snapshot(self) -> WorldSnapshot:
        session_payload = self.get_session_info()
        self._assert_not_protected_session(session_payload)

        self._tick += 1
        player = self._fetch_primary_player()

        # Resource nodes
        nodes: list[ResourceNodeState] = []
        raw_nodes = self.get_json("getResourceNode")
        if isinstance(raw_nodes, list):
            for idx, entry in enumerate(raw_nodes):
                item_id = map_item_class(
                    str(entry.get("ClassName", "")), str(entry.get("Name", ""))
                )
                if item_id not in ("iron_ore", "copper_ore", "limestone", "coal"):
                    continue
                loc = entry.get("location") or {}
                pos = Vec3.from_ue_cm(
                    float(loc.get("x", 0.0)),
                    float(loc.get("y", 0.0)),
                    float(loc.get("z", 0.0)),
                )
                node_id = str(entry.get("ID") or f"frm_node_{idx}")
                purity = _parse_purity(
                    str(entry.get("Purity", "")), str(entry.get("EnumPurity", ""))
                )
                nodes.append(
                    ResourceNodeState(
                        node_id=node_id,
                        resource_item_id=item_id,
                        purity=purity,
                        position=pos,
                        occupied_by_building_id="exploited" if entry.get("Exploited") else None,
                    )
                )

        # Placed buildings across factory / extractor / generator endpoints
        buildings_by_id: dict[str, PlacedBuildingState] = {}
        for endpoint in ("getFactory", "getExtractor", "getGenerators"):
            try:
                entries = self.get_json(endpoint)
            except Exception:
                entries = []
            if not isinstance(entries, list):
                continue
            for idx, entry in enumerate(entries):
                b_type = map_building_class(str(entry.get("ClassName", "")))
                if b_type is None:
                    continue
                bld_id = str(entry.get("ID") or f"frm_{b_type}_{idx}")
                if bld_id in buildings_by_id:
                    continue
                loc = entry.get("location") or {}
                pos = Vec3.from_ue_cm(
                    float(loc.get("x", 0.0)),
                    float(loc.get("y", 0.0)),
                    float(loc.get("z", 0.0)),
                )
                yaw = float(loc.get("rotation", 0.0)) % 360.0
                is_prod = bool(entry.get("IsProducing", False))
                buildings_by_id[bld_id] = PlacedBuildingState(
                    building_id=bld_id,
                    building_type=b_type,
                    transform=Transform(position=pos, yaw_deg=yaw),
                    clock_speed=float(entry.get("ManuSpeed", 100.0)) / 100.0,
                    is_running=is_prod,
                    status_reason="producing" if is_prod else "idle",
                )

        # Storage inventories (populates real conveyor output buffers on Storage Containers)
        try:
            storages = self.get_json("getStorageInv")
        except Exception:
            storages = []
        if isinstance(storages, list):
            for idx, entry in enumerate(storages):
                b_type = map_building_class(str(entry.get("ClassName", ""))) or "storage_container"
                bld_id = str(entry.get("ID") or f"frm_{b_type}_{idx}")
                stored: dict[str, int] = {}
                for inv in entry.get("inventories") or []:
                    for item in inv.get("Items") or inv.get("Inventory") or []:
                        amt = int(item.get("Amount", 0))
                        if amt <= 0:
                            continue
                        iid = map_item_class(
                            str(item.get("ClassName", "")), str(item.get("Name", ""))
                        )
                        stored[iid] = stored.get(iid, 0) + amt
                if bld_id in buildings_by_id:
                    buildings_by_id[bld_id].output_buffer = stored
                else:
                    loc = entry.get("location") or {}
                    pos = Vec3.from_ue_cm(
                        float(loc.get("x", 0.0)),
                        float(loc.get("y", 0.0)),
                        float(loc.get("z", 0.0)),
                    )
                    buildings_by_id[bld_id] = PlacedBuildingState(
                        building_id=bld_id,
                        building_type=b_type,
                        transform=Transform(
                            position=pos, yaw_deg=float(loc.get("rotation", 0.0)) % 360.0
                        ),
                        output_buffer=stored,
                        status_reason="storage",
                    )

        # Live wildlife & hostile creatures
        creatures: list[CreatureState] = []
        try:
            raw_creatures = self.get_json("getCreatures")
        except Exception:
            raw_creatures = []
        if isinstance(raw_creatures, list):
            for idx, entry in enumerate(raw_creatures):
                cls_name = str(entry.get("ClassName", ""))
                species, is_hostile = _classify_creature(cls_name)
                loc = entry.get("location") or {}
                pos = Vec3.from_ue_cm(
                    float(loc.get("x", 0.0)),
                    float(loc.get("y", 0.0)),
                    float(loc.get("z", 0.0)),
                )
                creatures.append(
                    CreatureState(
                        creature_id=str(entry.get("ID") or f"frm_creature_{idx}"),
                        species=species,
                        class_name=cls_name,
                        state=str(entry.get("State", "CS_Default")),
                        is_hostile=is_hostile,
                        health=float(entry.get("Health", 20.0)),
                        max_health=float(entry.get("MaxHealth", 20.0)),
                        position=pos,
                    )
                )

        # Power circuits
        total_cap = 0.0
        total_cons = 0.0
        max_demand = 0.0
        tripped = False
        circuits = self.get_json("getPower")
        if isinstance(circuits, list):
            for c in circuits:
                total_cap += float(c.get("PowerCapacity", 0.0))
                total_cons += float(c.get("PowerConsumed", 0.0))
                max_demand += float(c.get("PowerMaxConsumed", 0.0))
                if c.get("FuseTriggered"):
                    tripped = True

        # Schematics / unlocked milestones
        completed: list[str] = []
        try:
            schematics = self.get_json("getSchematics")
        except Exception:
            schematics = []
        if isinstance(schematics, list):
            for sch in schematics:
                if not (sch.get("Purchased") or sch.get("Unlocked")):
                    continue
                name = str(sch.get("Name", "")).strip().lower()
                mapped_ms = MILESTONE_NAME_MAP.get(name)
                if mapped_ms and mapped_ms not in completed:
                    completed.append(mapped_ms)

        return WorldSnapshot(
            tick=self._tick,
            elapsed_sec=round(time.monotonic() - self._started_at, 3),
            player=player,
            resource_nodes=nodes,
            buildings=list(buildings_by_id.values()),
            power_grid=PowerGridSummary(
                total_capacity_mw=round(total_cap, 2),
                total_consumption_mw=round(total_cons, 2),
                max_demand_mw=round(max_demand, 2),
                is_tripped=tripped,
            ),
            creatures=creatures,
            completed_milestones=completed,
        )

    def move_to(self, target: Vec3, tolerance: float = 3.0) -> ActionResult:
        """Closed-loop proportional steering + forward walk (disabled unless allow_os_input=True)."""
        if not self.allow_os_input:
            return ActionResult.failure(
                BridgeErrorCode.CONNECTION_ERROR,
                "OS keyboard/mouse input is disabled (allow_os_input=False) to avoid hijacking user input",
            )
        hwnd = win32_input.find_satisfactory_hwnd()
        if hwnd is None:
            return ActionResult.failure(
                BridgeErrorCode.CONNECTION_ERROR, "Satisfactory window not found"
            )
        win32_input.focus_window(hwnd)

        p0 = self._fetch_primary_player()
        start_pos = p0.position
        if start_pos.distance_2d(target) <= tolerance:
            return ActionResult.success(
                message="Already within target tolerance",
                payload={
                    "start": start_pos.model_dump(),
                    "end": start_pos.model_dump(),
                    "traveled_m": 0.0,
                },
            )

        # Auto-calibrate yaw sign so mouse dx always reduces angular error
        yaw_sign = 1.0
        yaw0 = p0.yaw_deg
        win32_input.move_mouse_relative(120, 0)
        time.sleep(0.14)
        yaw1 = self._fetch_primary_player().yaw_deg
        delta_yaw = _wrap_angle_deg(yaw1 - yaw0)
        if abs(delta_yaw) > 0.2:
            yaw_sign = 1.0 if delta_yaw > 0 else -1.0

        deadline = time.monotonic() + 10.0
        last_check_time = time.monotonic()
        last_check_pos = start_pos
        cur_pos = start_pos

        try:
            win32_input.set_key_state("w", down=True)
            while time.monotonic() < deadline:
                state = self._fetch_primary_player()
                cur_pos = state.position
                dist = cur_pos.distance_2d(target)
                if dist <= tolerance:
                    break

                desired_yaw = (
                    math.degrees(math.atan2(target.y - cur_pos.y, target.x - cur_pos.x)) % 360.0
                )
                err = _wrap_angle_deg(desired_yaw - state.yaw_deg)
                if abs(err) > 4.0:
                    dx = int(max(-240.0, min(240.0, err * 4.5 * yaw_sign)))
                    win32_input.move_mouse_relative(dx, 0)

                now = time.monotonic()
                if now - last_check_time >= 1.0:
                    if cur_pos.distance_2d(last_check_pos) < 0.4:
                        win32_input.tap_key("space", hold_sec=0.08)
                    last_check_time = now
                    last_check_pos = cur_pos

                time.sleep(0.12)
        finally:
            win32_input.release_all_keys()

        end_pos = self._fetch_primary_player().position
        traveled = round(start_pos.distance_2d(end_pos), 2)
        dist_before = start_pos.distance_2d(target)
        dist_after = end_pos.distance_2d(target)
        ok = dist_after <= tolerance or traveled >= 1.5
        return ActionResult(
            ok=ok,
            code=BridgeErrorCode.OK if ok else BridgeErrorCode.OUT_OF_RANGE,
            message=(
                f"Moved {traveled:.2f}m (dist to target: {dist_before:.1f}m -> {dist_after:.1f}m)"
            ),
            payload={
                "start": start_pos.model_dump(),
                "end": end_pos.model_dump(),
                "traveled_m": traveled,
                "dist_before_m": round(dist_before, 2),
                "dist_after_m": round(dist_after, 2),
            },
        )

    def harvest_node(self, node_id: str, count: int = 10) -> ActionResult:
        if not self.allow_os_input:
            return ActionResult.failure(
                BridgeErrorCode.CONNECTION_ERROR,
                "OS keyboard/mouse input is disabled (allow_os_input=False) to avoid hijacking user input",
            )
        snap = self.get_world_snapshot()
        node = next((n for n in snap.resource_nodes if n.node_id == node_id), None)
        if node is None:
            return ActionResult.failure(
                BridgeErrorCode.INVALID_TARGET, f"Unknown resource node: {node_id}"
            )
        if snap.player.position.distance_2d(node.position) > 6.0:
            self.move_to(node.position, tolerance=4.0)
        before = self._fetch_primary_player().inventory
        hwnd = win32_input.find_satisfactory_hwnd()
        if hwnd is not None:
            win32_input.focus_window(hwnd)
            win32_input.tap_key("e", hold_sec=min(4.0, max(1.0, count * 0.25)))
        after = self._fetch_primary_player().inventory
        gained = {
            k: after.get(k, 0) - before.get(k, 0)
            for k in after
            if after.get(k, 0) > before.get(k, 0)
        }
        return ActionResult.success(
            message=f"Harvest attempt on {node_id}; gained={gained}",
            payload={"gained": gained},
        )

    def gather_foliage(self, radius: float = 25.0, max_items: int = 50) -> ActionResult:
        if not self.allow_os_input:
            return ActionResult.failure(
                BridgeErrorCode.CONNECTION_ERROR,
                "OS keyboard/mouse input is disabled (allow_os_input=False) to avoid hijacking user input",
            )
        before = self._fetch_primary_player().inventory
        hwnd = win32_input.find_satisfactory_hwnd()
        if hwnd is not None:
            win32_input.focus_window(hwnd)
            for _ in range(5):
                win32_input.tap_key("e", hold_sec=0.1)
                time.sleep(0.15)
        after = self._fetch_primary_player().inventory
        gained = {
            k: after.get(k, 0) - before.get(k, 0)
            for k in after
            if after.get(k, 0) > before.get(k, 0)
        }
        return ActionResult.success(
            message=f"Gather foliage attempt (radius={radius}, max={max_items}); gained={gained}",
            payload={"gained": gained},
        )

    def _unsupported(self, action_name: str) -> ActionResult:
        return ActionResult.failure(
            BridgeErrorCode.CONNECTION_ERROR,
            f"Direct build RPC ({action_name}) requires Phase 2b SML C++ write plugin; "
            "telemetry + movement active via FRM",
        )

    def hand_craft(self, recipe_id: str, count: int = 1) -> ActionResult:
        return self._unsupported("hand_craft")

    def place_building(
        self,
        building_type: str,
        transform: Transform,
        recipe_id: str | None = None,
        target_node_id: str | None = None,
        clock_speed: float = 1.0,
    ) -> ActionResult:
        return self._unsupported("place_building")

    def set_recipe(self, building_id: str, recipe_id: str) -> ActionResult:
        return self._unsupported("set_recipe")

    def connect_conveyor(
        self,
        src_building_id: str,
        src_port: int,
        dst_building_id: str,
        dst_port: int,
        belt_type: str = "conveyor_belt_mk1",
    ) -> ActionResult:
        return self._unsupported("connect_conveyor")

    def connect_power(self, entity_a_id: str, entity_b_id: str) -> ActionResult:
        return self._unsupported("connect_power")

    def reset_power_fuse(self) -> ActionResult:
        return self._unsupported("reset_power_fuse")

    def transfer_to_building(
        self,
        building_id: str,
        item_id: str,
        count: int,
        buffer_kind: str = "fuel",
    ) -> ActionResult:
        return self._unsupported("transfer_to_building")

    def collect_from_building(
        self,
        building_id: str,
        item_id: str | None = None,
        max_count: int = 500,
    ) -> ActionResult:
        return self._unsupported("collect_from_building")

    def dismantle_building(self, building_id: str) -> ActionResult:
        return self._unsupported("dismantle_building")

    def select_milestone(self, milestone_id: str) -> ActionResult:
        return self._unsupported("select_milestone")

    def submit_milestone_items(self, items: dict[str, int]) -> ActionResult:
        return self._unsupported("submit_milestone_items")

    def launch_milestone(self) -> ActionResult:
        return self._unsupported("launch_milestone")

    def equip_item(self, item_id: str) -> ActionResult:
        return self._unsupported("equip_item")

    def engage_creature(self, creature_id: str) -> ActionResult:
        return self._unsupported("engage_creature")

    def step_simulation(self, duration_sec: float = 1.0) -> WorldSnapshot:
        time.sleep(min(max(0.0, duration_sec), 10.0))
        return self.get_world_snapshot()
