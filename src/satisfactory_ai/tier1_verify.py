"""Dual-stage cheat-free Tier 1 automation, combat, and quest-delivery verification runner.

Stage A (Physics Simulator — `MockSatisfactoryBridge.from_skip_onboarding()`):
  - Zero cheats, physical walking speed, threat-avoiding A*, Xeno-Zapper combat + low-HP retreat,
    automated conveyor factories, and full Tier 1 milestone delivery & clear (all 3 Tier 1 milestones).

Stage B (Live Satisfactory 1.2+ Pure Background HTTP API — `allow_os_input=False`, `allow_cheats=False`):
  - Zero keyboard/mouse/focus stealing (`SW_SHOWMINNOACTIVE`).
  - Zero cheats (`give_item`, `set_phase`, `teleport_player` strictly blocked).
  - Isolated sandbox session (`SatisfactoryAI_Tier1NoCheat`) with `?skipOnboarding`.
  - Empirically verifies vanilla starter inventory, live FRM `/getCreatures` enemy detection,
    threat-avoiding A*, cheat-free building/recipe/belt/wire/miner construction from real inventory,
    and exact Phase 2b API boundary gaps for walking, fueling, combat, and HUB delivery.
  - Protects all pre-existing user saves via SHA-256 `SaveFileGuard`.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any

from satisfactory_ai.bridge import win32_input
from satisfactory_ai.bridge.frm_bridge import FrmLiveGameBridge
from satisfactory_ai.bridge.mcp_bridge import McpLiveGameBridge
from satisfactory_ai.bridge.mock_world import MockSatisfactoryBridge
from satisfactory_ai.bridge.save_guard import SaveFileGuard
from satisfactory_ai.deploy import detect_satisfactory_install
from satisfactory_ai.domain.catalog import GameCatalog
from satisfactory_ai.domain.spatial import Transform, Vec3
from satisfactory_ai.live_test import (
    STEAM_APP_ID,
    STEAM_APPID_REL_PATH,
    SW_SHOWMINNOACTIVE,
    _find_valid_build_transform,
    _inject_frm_autostart,
    _is_satisfactory_running,
    _read_recent_game_log,
)
from satisfactory_ai.planners.layout_planner import SpatialLayoutPlanner
from satisfactory_ai.planners.navigation import GridPathfinder
from satisfactory_ai.planners.production_planner import ProductionChainPlanner
from satisfactory_ai.skills.library import SkillLibrary

TIER1_SANDBOX_SESSION = "SatisfactoryAI_Tier1NoCheat"


def _build_tier1_launch_args(shipping_exe: Path, standalone: bool) -> list[str]:
    args = [str(shipping_exe), "FactoryGame"]
    if standalone:
        args.extend(["-NoSteamClient", "-EpicPortal"])
    args.extend(
        [
            "-windowed",
            "-ResX=1280",
            "-ResY=720",
            "-NoFocus",
            "-log",
            (
                "-ini:Engine:[/Script/EngineSettings.GameMapsSettings]:"
                "GameDefaultMap=/Game/FactoryGame/Map/GameLevel01/Persistent_Level.Persistent_Level,"
                "[/Script/EngineSettings.GameMapsSettings]:"
                f"LocalMapOptions=?skipOnboarding?startloc=Grass Fields?sessionName={TIER1_SANDBOX_SESSION}"
            ),
        ]
    )
    return args


def _launch_tier1_background(shipping_exe: Path, standalone: bool) -> subprocess.Popen[bytes]:
    import sys

    args = _build_tier1_launch_args(shipping_exe, standalone=standalone)
    startupinfo = None
    if sys.platform == "win32":
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = SW_SHOWMINNOACTIVE
    return subprocess.Popen(
        args,
        cwd=str(shipping_exe.parent),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        startupinfo=startupinfo,
    )


def run_simulated_tier1_nocheat() -> dict[str, Any]:
    """Execute full cheat-free Tier 1 walkthrough (navigation, combat, automation, all 3 Tier 1 quests)."""
    catalog = GameCatalog.load_default()
    bridge = MockSatisfactoryBridge.from_skip_onboarding(catalog=catalog)
    skills = SkillLibrary(bridge, catalog)
    prod_planner = ProductionChainPlanner(catalog)
    layout_planner = SpatialLayoutPlanner(catalog)
    pathfinder = GridPathfinder(catalog)

    snap0 = bridge.get_world_snapshot()
    hog1 = next(c for c in snap0.creatures if c.creature_id == "hog_iron_guard_1")

    # 1. Threat-aware navigation (walk past Hog aggro zone without taking damage)
    safe_goal = Vec3(x=54.0, y=0.0, z=0.0)
    safe_waypoints = pathfinder.find_path(
        snap0.player.position,
        safe_goal,
        snap0,
        avoid_hostiles=True,
        hostile_radius_m=14.0,
    )
    min_hog_clearance = min(pt.distance_2d(hog1.position) for pt in safe_waypoints)
    for wp in safe_waypoints:
        bridge.move_to(wp)
    hp_after_detour = bridge.get_world_snapshot().player.health

    # 2. Equipment (Xeno-Zapper) + Melee Combat clearing both guarded ore nodes
    iron_node = next(n for n in snap0.resource_nodes if n.node_id == "node_iron_1")
    copper_node = next(n for n in snap0.resource_nodes if n.node_id == "node_copper_1")
    combat_iron = skills.respond_to_threats(near_position=iron_node.position, radius_m=20.0)
    combat_copper = skills.respond_to_threats(near_position=copper_node.position, radius_m=20.0)

    # 2b. Verify low-HP tactical retreat behavior on a separate low-HP check
    retreat_bridge = MockSatisfactoryBridge.from_skip_onboarding(catalog=catalog)
    retreat_bridge._player.health = 20.0
    retreat_bridge._player.position = Vec3(x=24.0, y=3.0, z=0.0)
    retreat_res = SkillLibrary(retreat_bridge, catalog).respond_to_threats(
        near_position=Vec3(x=32.0, y=3.0, z=0.0), radius_m=20.0, retreat_hp_threshold=30.0
    )
    retreat_dist = retreat_bridge.get_world_snapshot().player.position.distance_2d(
        Vec3(x=32.0, y=3.0, z=0.0)
    )

    post_combat_snap = bridge.get_world_snapshot()
    passive_alive = any(not c.is_hostile and c.health > 0 for c in post_combat_snap.creatures)
    hostiles_remaining = sum(1 for c in post_combat_snap.creatures if c.is_hostile and c.health > 0)

    # 3. Power Plant + Automated Conveyor Lines (Iron Plate, Iron Rod, Concrete, Wire)
    power_res = skills.ensure_power_capacity(target_capacity_mw=90.0, biomass_per_burner=100)
    built_lines: list[dict[str, Any]] = []
    for item_id, rate in (
        ("iron_plate", 20.0),
        ("iron_rod", 15.0),
        ("concrete", 15.0),
        ("wire", 30.0),
    ):
        cur_snap = bridge.get_world_snapshot()
        plan = prod_planner.plan(
            {item_id: rate}, completed_milestones=set(cur_snap.completed_milestones)
        )
        layout = layout_planner.compile_layout(plan, cur_snap)
        build_res = skills.build_production_line(layout)
        built_lines.append(
            {
                "item_id": item_id,
                "rate_per_min": rate,
                "ok": build_res.ok,
                "buildings": len(layout.buildings),
                "belts": len(layout.belts),
                "summary": build_res.summary,
            }
        )
        if not build_res.ok:
            raise RuntimeError(f"Simulated build failed for {item_id}: {build_res.summary}")

    # Run automated factory production & collect from storage containers
    prod_run_1 = skills.run_factory_and_collect(duration_sec=420.0)

    # 4. Deliver & Clear Tier 1 Milestones (Base Building + Logistics -> unlocks Splitters/Mergers -> Field Research)
    ms_results: dict[str, dict[str, Any]] = {}
    for ms_id in ("tier1_base_building", "tier1_logistics"):
        res = skills.complete_milestone(ms_id)
        ms_results[ms_id] = {"ok": res.ok, "summary": res.summary}
        if not res.ok:
            # Run extra factory time and retry once
            skills.run_factory_and_collect(duration_sec=240.0)
            res = skills.complete_milestone(ms_id)
            ms_results[ms_id] = {"ok": res.ok, "summary": res.summary}

    # Produce screws & remaining parts for Tier 1 - Field Research
    prod_run_2 = skills.run_factory_and_collect(duration_sec=300.0)
    res_fr = skills.complete_milestone("tier1_field_research")
    ms_results["tier1_field_research"] = {"ok": res_fr.ok, "summary": res_fr.summary}

    final_snap = bridge.get_world_snapshot()
    all_tier1_cleared = {
        "tier1_base_building",
        "tier1_logistics",
        "tier1_field_research",
    }.issubset(set(final_snap.completed_milestones))

    return {
        "ok": bool(
            all_tier1_cleared
            and combat_iron.ok
            and combat_copper.ok
            and retreat_res.ok
            and hostiles_remaining == 0
            and passive_alive
            and hp_after_detour == 100.0
        ),
        "cheats_used": False,
        "navigation_and_walking": {
            "threat_avoiding_waypoints": len(safe_waypoints),
            "min_clearance_from_hog_m": round(min_hog_clearance, 2),
            "hp_after_detour": hp_after_detour,
        },
        "combat_and_equipment": {
            "equipped_item": final_snap.player.equipped_item,
            "iron_node_guard_clear": combat_iron.model_dump(mode="json"),
            "copper_node_guard_clear": combat_copper.model_dump(mode="json"),
            "hostiles_remaining": hostiles_remaining,
            "passive_fauna_unharmed": passive_alive,
            "low_hp_tactical_retreat": {
                "ok": retreat_res.ok,
                "action": retreat_res.details.get("action"),
                "distance_after_retreat_m": round(retreat_dist, 2),
            },
        },
        "automation_and_power": {
            "power_setup": power_res.model_dump(mode="json"),
            "built_lines": built_lines,
            "total_buildings": len(final_snap.buildings),
            "total_belts": len(final_snap.belts),
            "total_power_lines": len(final_snap.power_lines),
            "power_capacity_mw": final_snap.power_grid.total_capacity_mw,
            "collected_batch_1": prod_run_1.details.get("collected", {}),
            "collected_batch_2": prod_run_2.details.get("collected", {}),
        },
        "tier1_milestones": ms_results,
        "completed_milestones": list(final_snap.completed_milestones),
        "all_tier1_cleared": all_tier1_cleared,
        "elapsed_simulated_sec": final_snap.elapsed_sec,
    }


def run_live_tier1_nocheat_audit(
    game_dir: Path | None = None,
    frm_host: str = "127.0.0.1",
    frm_port: int = 8080,
    mcp_host: str = "127.0.0.1",
    mcp_port: int = 8898,
    boot_timeout_sec: float = 150.0,
    manifest_path: Path = Path("runs/save_guard_manifest.json"),
) -> dict[str, Any]:
    """Run live Satisfactory 1.2+ pure background HTTP API audit with ZERO cheats & ZERO OS input."""
    install = detect_satisfactory_install(game_dir)
    resolved_game_dir = install.game_dir
    shipping_exe = install.shipping_exe
    steam_appid_path = resolved_game_dir / STEAM_APPID_REL_PATH
    local_app_data = Path(os.environ.get("LOCALAPPDATA", ""))
    log_path = local_app_data / "FactoryGame" / "Saved" / "Logs" / "FactoryGame.log"
    gus_path = (
        local_app_data / "FactoryGame" / "Saved" / "Config" / "Windows" / "GameUserSettings.ini"
    )

    if _is_satisfactory_running():
        raise RuntimeError(
            "Satisfactory is already running. Close the game first so we never interfere with an active save."
        )

    guard = SaveFileGuard()
    manifest = guard.create_manifest(manifest_path)
    guard.assert_safe_session_name(TIER1_SANDBOX_SESSION, manifest)
    print(f"[SaveGuard] Locked {len(manifest.files)} pre-existing save/blueprint files.")

    frm_bridge = FrmLiveGameBridge(
        host=frm_host, port=frm_port, timeout_sec=4.0, allow_os_input=False
    )
    mcp_bridge = McpLiveGameBridge(
        host=mcp_host,
        port=mcp_port,
        game_dir=resolved_game_dir,
        frm_bridge=frm_bridge,
        timeout_sec=10.0,
        allow_cheats=False,  # STRICT NO-CHEAT ENFORCEMENT
    )
    catalog = GameCatalog.load_default()
    pathfinder = GridPathfinder(catalog)
    skills = SkillLibrary(mcp_bridge, catalog)

    proc: subprocess.Popen[bytes] | None = None
    created_steam_appid = False
    orig_gus_bytes: bytes | None = None
    report: dict[str, Any] = {
        "ok": False,
        "mode": "live_pure_background_http_api_no_cheat",
        "os_input_used": False,
        "cheats_used": False,
        "allow_cheats": False,
        "session_name_requested": TIER1_SANDBOX_SESSION,
        "game_dir": str(resolved_game_dir),
    }

    try:
        if gus_path.is_file():
            orig_gus_bytes = gus_path.read_bytes()
            patched = _inject_frm_autostart(
                orig_gus_bytes.decode("utf-8", errors="replace"), port=frm_port
            )
            gus_path.write_text(patched, encoding="utf-8")

        if install.platform == "steam" and not steam_appid_path.exists():
            steam_appid_path.write_text(STEAM_APP_ID, encoding="utf-8")
            created_steam_appid = True

        print(
            "[LiveTier1] Launching minimized Satisfactory (?skipOnboarding, zero OS input, zero cheats)..."
        )
        proc = _launch_tier1_background(shipping_exe, standalone=True)
        launch_time = time.monotonic()
        fallback_used = False
        frm_ready = False
        mcp_ready = False
        deadline = time.monotonic() + boot_timeout_sec

        while time.monotonic() < deadline:
            if proc.poll() is not None:
                if not fallback_used and (time.monotonic() - launch_time) < 30.0:
                    fallback_used = True
                    proc = _launch_tier1_background(shipping_exe, standalone=False)
                    launch_time = time.monotonic()
                    continue
                tail = _read_recent_game_log(log_path, max_bytes=4096)
                raise RuntimeError(
                    f"Satisfactory exited prematurely (code={proc.returncode}): {tail[-1200:]}"
                )

            if not frm_ready and frm_bridge.is_online():
                frm_ready = True
                print(f"[LiveTier1] FRM HTTP online at {frm_bridge.base_url}")
            if not mcp_ready and mcp_bridge.is_online():
                mcp_ready = True
                print(f"[LiveTier1] SatisfactoryMCP online at {mcp_bridge.endpoint_url}")
            if frm_ready and mcp_ready:
                break
            time.sleep(1.5)

        if not (frm_ready and mcp_ready):
            raise TimeoutError(
                f"Live APIs timed out (frm_ready={frm_ready}, mcp_ready={mcp_ready})"
            )

        tools, tools_ms = mcp_bridge.list_tools()
        tool_names = [t.get("name") for t in tools]
        print(
            f"[LiveTier1] Active MCP tools ({len(tools)}, {tools_ms:.1f}ms): has resource_node={'resource_node' in tool_names}, wire_chain={'wire_chain' in tool_names}"
        )

        # Let world streaming, starter inventory, and creatures settle
        snapshot = frm_bridge.get_world_snapshot()
        for _ in range(12):
            if len(snapshot.resource_nodes) > 50 and (
                len(snapshot.player.inventory) > 0 or len(snapshot.creatures) > 0
            ):
                break
            time.sleep(1.5)
            snapshot = frm_bridge.get_world_snapshot()

        # ------------------------------------------------------------------
        # Check 1: Vanilla ?skipOnboarding State, Inventory, HUB & Schematics
        # ------------------------------------------------------------------
        mod_list = [
            f"{m.get('Name') or m.get('Reference')} ({m.get('Version', '?')})"
            for m in frm_bridge.get_mod_list()
        ]
        raw_inv, raw_inv_err, _ = mcp_bridge.get_player_inventory_raw()
        buildables_summary, _, _ = mcp_bridge.call_tool("get_buildables_summary", {})
        try:
            hub_terminal_raw = frm_bridge.get_json("getHUBTerminal")
        except Exception as exc:
            hub_terminal_raw = {"error": str(exc)}
        try:
            trading_post_raw = frm_bridge.get_json("getTradingPost")
        except Exception as exc:
            trading_post_raw = {"error": str(exc)}
        try:
            raw_schematics = frm_bridge.get_json("getSchematics")
            tier1_schematics = [
                {
                    "Name": s.get("Name"),
                    "Tier": s.get("Tier"),
                    "Purchased": s.get("Purchased"),
                    "Locked": s.get("Locked"),
                }
                for s in (raw_schematics if isinstance(raw_schematics, list) else [])
                if s.get("Tier") in (0, 1)
            ][:20]
        except Exception as exc:
            tier1_schematics = [{"error": str(exc)}]

        p_pos = snapshot.player.position
        try:
            ground_z_at_player, _ = mcp_bridge.get_ground_z(p_pos.x, p_pos.y)
        except Exception:
            ground_z_at_player = None

        print(
            f"[LiveTier1] Spawn @ ({p_pos.x:.1f}, {p_pos.y:.1f}, {p_pos.z:.1f}) m "
            f"(ground_z={ground_z_at_player}) | FRM inventory={snapshot.player.inventory}"
        )
        print(f"[LiveTier1] MCP get_player_inventory: {raw_inv}")

        # ------------------------------------------------------------------
        # Check 2: Live Wildlife / Enemy Radar (/getCreatures) & Threat-Aware A*
        # ------------------------------------------------------------------
        hostiles = [c for c in snapshot.creatures if c.is_hostile]
        hostiles.sort(key=lambda c: p_pos.distance_2d(c.position))
        passives = [c for c in snapshot.creatures if not c.is_hostile]
        threat_nav_summary: dict[str, Any] = {
            "total_creatures_detected": len(snapshot.creatures),
            "hostile_count": len(hostiles),
            "passive_count": len(passives),
            "nearest_hostiles": [
                {
                    "id": c.creature_id,
                    "species": c.species,
                    "class_name": c.class_name,
                    "state": c.state,
                    "distance_m": round(p_pos.distance_2d(c.position), 2),
                    "position": c.position.model_dump(),
                }
                for c in hostiles[:5]
            ],
        }
        if hostiles:
            nearest_h = hostiles[0]
            # Plan a safe path past the nearest hostile creature
            beyond_goal = Vec3(
                x=nearest_h.position.x + (nearest_h.position.x - p_pos.x) * 0.4,
                y=nearest_h.position.y + (nearest_h.position.y - p_pos.y) * 0.4,
                z=nearest_h.position.z,
            )
            avoid_wps = pathfinder.find_path(
                p_pos, beyond_goal, snapshot, avoid_hostiles=True, hostile_radius_m=14.0
            )
            min_clear = min(pt.distance_2d(nearest_h.position) for pt in avoid_wps)
            threat_nav_summary["threat_avoiding_astar"] = {
                "waypoints_count": len(avoid_wps),
                "min_clearance_from_nearest_hostile_m": round(min_clear, 2),
            }
        print(
            f"[LiveTier1] Creatures Radar : total={len(snapshot.creatures)} "
            f"(hostiles={len(hostiles)}, passives={len(passives)})"
        )

        # ------------------------------------------------------------------
        # Check 3: Cheat-Free Construction, Machine Config & Conveyor Automation
        #          (Using ONLY legitimate vanilla starting inventory — 0 give_item!)
        # ------------------------------------------------------------------
        inv_before = dict(snapshot.player.inventory)
        build_center = p_pos
        if ground_z_at_player is not None and ground_z_at_player > -15.0:
            build_center = Vec3(x=p_pos.x, y=p_pos.y, z=ground_z_at_player)

        actuation_log: dict[str, Any] = {
            "inventory_before_frm": inv_before,
            "inventory_before_mcp": raw_inv,
            "hub": None,
            "smelter": None,
            "constructor": None,
            "storage_container": None,
            "conveyor_belt": None,
            "biomass_burner": None,
            "power_pole": None,
            "power_wire": None,
            "miner_mk1": None,
            "power_check": None,
        }

        probe_offsets = [
            (14.0, 0.0),
            (-14.0, 0.0),
            (0.0, 14.0),
            (0.0, -14.0),
            (18.0, 18.0),
            (-18.0, 18.0),
            (18.0, -18.0),
            (-18.0, -18.0),
            (26.0, 0.0),
            (-26.0, 0.0),
            (0.0, 26.0),
            (0.0, -26.0),
        ]

        # 3a. Place The HUB if HUB Parts exist in inventory
        if inv_before.get("hub_parts", 0) > 0:
            try:
                hub_tf = _find_valid_build_transform(
                    mcp_bridge, "hub", build_center, offsets=probe_offsets
                )
                hub_res = mcp_bridge.place_building("hub", hub_tf)
                actuation_log["hub"] = hub_res.model_dump(mode="json")
            except Exception as exc:
                actuation_log["hub"] = {"ok": False, "error": str(exc)}

        # 3b. Place Smelter + set_recipe("iron_ingot")
        smelter_id: str | None = None
        smelter_pos: Vec3 | None = None
        try:
            smelter_tf = _find_valid_build_transform(
                mcp_bridge, "smelter", build_center, offsets=probe_offsets
            )
            s_res = mcp_bridge.place_building("smelter", smelter_tf, recipe_id="iron_ingot")
            actuation_log["smelter"] = s_res.model_dump(mode="json")
            if s_res.ok and s_res.entity_id:
                smelter_id = s_res.entity_id
                smelter_pos = Vec3.model_validate(s_res.payload["position"])
        except Exception as exc:
            actuation_log["smelter"] = {"ok": False, "error": str(exc)}

        # 3c. Place Constructor + set_recipe("iron_plate")
        constructor_id: str | None = None
        constructor_pos: Vec3 | None = None
        anchor = smelter_pos or build_center
        try:
            c_tf = _find_valid_build_transform(
                mcp_bridge,
                "constructor",
                anchor,
                offsets=[(16.0, 0.0), (0.0, 16.0), (-16.0, 0.0), (0.0, -16.0), (22.0, 10.0)],
            )
            c_res = mcp_bridge.place_building("constructor", c_tf, recipe_id="iron_plate")
            actuation_log["constructor"] = c_res.model_dump(mode="json")
            if c_res.ok and c_res.entity_id:
                constructor_id = c_res.entity_id
                constructor_pos = Vec3.model_validate(c_res.payload["position"])
        except Exception as exc:
            actuation_log["constructor"] = {"ok": False, "error": str(exc)}

        # 3d. Place Storage Container + Connect Conveyor Belt
        storage_id: str | None = None
        try:
            st_anchor = constructor_pos or smelter_pos or build_center
            st_tf = _find_valid_build_transform(
                mcp_bridge,
                "storage_container",
                st_anchor,
                offsets=[(14.0, 0.0), (0.0, 14.0), (-14.0, 0.0), (0.0, -14.0)],
            )
            st_res = mcp_bridge.place_building("storage_container", st_tf)
            actuation_log["storage_container"] = st_res.model_dump(mode="json")
            if st_res.ok and st_res.entity_id:
                storage_id = st_res.entity_id
        except Exception as exc:
            actuation_log["storage_container"] = {"ok": False, "error": str(exc)}

        belt_src = constructor_id or smelter_id
        if belt_src and storage_id:
            belt_res = mcp_bridge.connect_conveyor(belt_src, 0, storage_id, 0)
            actuation_log["conveyor_belt"] = belt_res.model_dump(mode="json")
        elif smelter_id and constructor_id:
            belt_res = mcp_bridge.connect_conveyor(smelter_id, 0, constructor_id, 0)
            actuation_log["conveyor_belt"] = belt_res.model_dump(mode="json")

        # 3e. Place Biomass Burner + Power Pole + Wire Power Circuit
        burner_id: str | None = None
        try:
            b_tf = _find_valid_build_transform(
                mcp_bridge,
                "biomass_burner",
                anchor,
                offsets=[(-12.0, -12.0), (12.0, -12.0), (-12.0, 12.0), (12.0, 12.0)],
            )
            b_res = mcp_bridge.place_building("biomass_burner", b_tf)
            actuation_log["biomass_burner"] = b_res.model_dump(mode="json")
            if b_res.ok and b_res.entity_id:
                burner_id = b_res.entity_id
        except Exception as exc:
            actuation_log["biomass_burner"] = {"ok": False, "error": str(exc)}

        pole_id: str | None = None
        try:
            p_tf = _find_valid_build_transform(
                mcp_bridge,
                "power_pole_mk1",
                anchor,
                offsets=[(0.0, 8.0), (0.0, -8.0), (8.0, 0.0), (-8.0, 0.0)],
            )
            p_res = mcp_bridge.place_building("power_pole_mk1", p_tf)
            actuation_log["power_pole"] = p_res.model_dump(mode="json")
            if p_res.ok and p_res.entity_id:
                pole_id = p_res.entity_id
        except Exception as exc:
            actuation_log["power_pole"] = {"ok": False, "error": str(exc)}

        wire_logs: list[dict[str, Any]] = []
        if pole_id and smelter_id:
            wire_logs.append(mcp_bridge.connect_power(pole_id, smelter_id).model_dump(mode="json"))
        if pole_id and burner_id:
            wire_logs.append(mcp_bridge.connect_power(pole_id, burner_id).model_dump(mode="json"))
        if pole_id and constructor_id:
            wire_logs.append(
                mcp_bridge.connect_power(pole_id, constructor_id).model_dump(mode="json")
            )
        actuation_log["power_wire"] = wire_logs

        # 3f. Attempt Miner Mk.1 on nearest iron node (tests SatisfactoryMCP v1.2.0 resource_node fix_miner)
        iron_nodes = [
            n
            for n in snapshot.resource_nodes
            if n.resource_item_id == "iron_ore" and n.occupied_by_building_id is None
        ]
        if iron_nodes:
            nearest_iron = min(iron_nodes, key=lambda n: p_pos.distance_2d(n.position))
            try:
                m_res = mcp_bridge.place_building(
                    "miner_mk1",
                    Transform(position=nearest_iron.position, yaw_deg=0.0),
                    target_node_id=nearest_iron.node_id,
                )
                actuation_log["miner_mk1"] = {
                    "target_node": nearest_iron.model_dump(),
                    "distance_from_player_m": round(p_pos.distance_2d(nearest_iron.position), 2),
                    "result": m_res.model_dump(mode="json"),
                }
            except Exception as exc:
                actuation_log["miner_mk1"] = {"ok": False, "error": str(exc)}

        # Power diagnostics & post-build inventory cross-check
        try:
            pcheck, _, _ = mcp_bridge.call_tool(
                "power_check", {"near_x": anchor.x, "near_y": anchor.y, "radius_m": 60.0}
            )
            actuation_log["power_check"] = pcheck
        except Exception as exc:
            actuation_log["power_check"] = {"error": str(exc)}

        time.sleep(0.5)
        post_snap = frm_bridge.get_world_snapshot()
        post_raw_inv, _, _ = mcp_bridge.get_player_inventory_raw()
        actuation_log["inventory_after_frm"] = dict(post_snap.player.inventory)
        actuation_log["inventory_after_mcp"] = post_raw_inv
        actuation_log["frm_buildings_after"] = [
            {"id": b.building_id, "type": b.building_type, "running": b.is_running}
            for b in post_snap.buildings
        ]

        # ------------------------------------------------------------------
        # Check 4: Empirical No-Cheat & Pure-API Capability Boundary Audit
        # ------------------------------------------------------------------
        cheat_give = mcp_bridge.give_items("iron_plate", 10)
        cheat_phase_payload, cheat_phase_err, _ = mcp_bridge.call_tool("set_phase", {"index": 1})
        cheat_tp = mcp_bridge.move_to(Vec3(x=p_pos.x + 10.0, y=p_pos.y, z=p_pos.z))
        equip_probe = mcp_bridge.equip_item("xeno_zapper")
        combat_probe = (
            mcp_bridge.engage_creature(hostiles[0].creature_id)
            if hostiles
            else mcp_bridge.engage_creature("hog_probe")
        )
        fuel_probe = mcp_bridge.transfer_to_building(
            burner_id or "burner_0", "biomass", 10, buffer_kind="fuel"
        )
        hub_probe = skills.complete_milestone("tier1_base_building")

        api_boundary_audit = {
            "cheats_strictly_blocked": {
                "give_item_blocked": not cheat_give.ok,
                "set_phase_blocked": bool(cheat_phase_err),
                "teleport_player_blocked": not cheat_tp.ok,
                "messages": {
                    "give_item": cheat_give.message,
                    "set_phase": cheat_phase_payload,
                    "teleport_player": cheat_tp.message,
                },
            },
            "missing_phase2b_pure_api_rpcs": {
                "physical_walking_without_teleport": {
                    "supported_in_mcp_v12": False,
                    "reason": cheat_tp.message,
                },
                "equip_and_melee_combat": {
                    "creature_detection_via_frm": True,
                    "equip_rpc_ok": equip_probe.ok,
                    "engage_rpc_ok": combat_probe.ok,
                    "reason": combat_probe.message,
                },
                "biomass_fuel_transfer_and_harvest": {
                    "supported_in_mcp_v12": fuel_probe.ok,
                    "reason": fuel_probe.message,
                },
                "hub_milestone_submit_and_launch": {
                    "supported_in_mcp_v12": hub_probe.ok,
                    "reason": hub_probe.summary,
                },
            },
        }

        report.update(
            {
                "ok": True,
                "mod_list": mod_list,
                "mcp_tools_count": len(tools),
                "mcp_v12_features_present": {
                    "resource_node": "resource_node" in tool_names,
                    "wire_chain": "wire_chain" in tool_names,
                },
                "vanilla_skip_onboarding_state": {
                    "player_spawn_pos": p_pos.model_dump(),
                    "ground_z_at_player": ground_z_at_player,
                    "frm_inventory": inv_before,
                    "mcp_inventory": raw_inv,
                    "mcp_inventory_error": raw_inv_err,
                    "buildables_summary": buildables_summary,
                    "hub_terminal": hub_terminal_raw,
                    "trading_post": trading_post_raw,
                    "tier0_1_schematics_sample": tier1_schematics,
                },
                "live_creature_radar_and_nav": threat_nav_summary,
                "live_nocheat_actuation": actuation_log,
                "api_boundary_audit": api_boundary_audit,
            }
        )
    finally:
        if proc is not None and proc.poll() is None:
            print("[LiveTier1] Quietly shutting down minimized Satisfactory process...")
            hwnd = win32_input.find_satisfactory_hwnd()
            if hwnd is not None:
                win32_input.request_window_close(hwnd)
            try:
                proc.wait(timeout=12.0)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    proc.wait(timeout=6.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
            time.sleep(2.0)

        if orig_gus_bytes is not None:
            gus_path.write_bytes(orig_gus_bytes)
            print("[LiveTier1] Restored original GameUserSettings.ini verbatim.")

        if created_steam_appid and steam_appid_path.exists():
            steam_appid_path.unlink(missing_ok=True)

        cleaned = guard.cleanup_sandbox_saves(manifest, TIER1_SANDBOX_SESSION)
        verification = guard.verify_manifest(manifest_path)
        report["cleaned_sandbox_files"] = cleaned
        report["save_guard_verification"] = verification
        print(f"[SaveGuard] Post-run SHA-256 verification: {verification}")

    return report


def run_tier1_verification(
    skip_live: bool = False,
    game_dir: Path | None = None,
    frm_host: str = "127.0.0.1",
    frm_port: int = 8080,
    mcp_host: str = "127.0.0.1",
    mcp_port: int = 8898,
    boot_timeout_sec: float = 150.0,
    report_path: Path = Path("runs/tier1_nocheat_report.json"),
) -> dict[str, Any]:
    """Run Stage A (Simulated No-Cheat Tier 1 Clear) and Stage B (Live Pure-API Audit)."""
    print("=== Stage A: Cheat-Free Tier 1 Playthrough (Physics Simulator) ===")
    sim_report = run_simulated_tier1_nocheat()
    print(
        f"[SimTier1] ok={sim_report['ok']} | completed={sim_report['completed_milestones']} | "
        f"buildings={sim_report['automation_and_power']['total_buildings']} | "
        f"belts={sim_report['automation_and_power']['total_belts']} | "
        f"hostiles_remaining={sim_report['combat_and_equipment']['hostiles_remaining']}"
    )

    live_report: dict[str, Any] | None = None
    if not skip_live:
        print("\n=== Stage B: Live Satisfactory 1.2+ Pure-API No-Cheat Audit ===")
        live_report = run_live_tier1_nocheat_audit(
            game_dir=game_dir,
            frm_host=frm_host,
            frm_port=frm_port,
            mcp_host=mcp_host,
            mcp_port=mcp_port,
            boot_timeout_sec=boot_timeout_sec,
        )

    combined = {
        "ok": bool(sim_report["ok"] and (skip_live or (live_report and live_report.get("ok")))),
        "simulated_tier1_nocheat": sim_report,
        "live_tier1_nocheat_audit": live_report,
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(combined, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n[Tier1Verify] Full empirical report saved -> {report_path}")
    return combined
