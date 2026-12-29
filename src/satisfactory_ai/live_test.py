"""Automated background live connection & pure-API actuation test against Satisfactory 1.2+.

Safety guarantees:
- NEVER touches keyboard, mouse, or foreground window focus (launches minimized SW_SHOWMINNOACTIVE).
- NEVER loads existing user saves; boots directly into isolated `SatisfactoryAI_Sandbox` map session.
- Backs up and restores `GameUserSettings.ini` verbatim after auto-starting FRM HTTP server.
- Verifies SHA-256 integrity of every pre-existing save and blueprint file before and after the run.
"""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from satisfactory_ai.bridge import win32_input
from satisfactory_ai.bridge.frm_bridge import FrmLiveGameBridge
from satisfactory_ai.bridge.mcp_bridge import McpLiveGameBridge
from satisfactory_ai.bridge.save_guard import SaveFileGuard
from satisfactory_ai.deploy import detect_satisfactory_install
from satisfactory_ai.domain.catalog import GameCatalog
from satisfactory_ai.domain.spatial import Transform, Vec3
from satisfactory_ai.planners.layout_planner import SpatialLayoutPlanner
from satisfactory_ai.planners.navigation import GridPathfinder
from satisfactory_ai.planners.production_planner import ProductionChainPlanner

DEFAULT_GAME_DIR = Path(r"C:\Program Files (x86)\Steam\steamapps\common\Satisfactory")
SHIPPING_REL_PATH = Path(r"Engine\Binaries\Win64\FactoryGameSteam-Win64-Shipping.exe")
STEAM_APPID_REL_PATH = Path(r"Engine\Binaries\Win64\steam_appid.txt")
SANDBOX_SESSION_NAME = "SatisfactoryAI_Sandbox"
STEAM_APP_ID = "526870"
SW_SHOWMINNOACTIVE = 7


def _is_satisfactory_running() -> bool:
    for image_name in (
        "FactoryGameSteam-Win64-Shipping.exe",
        "FactoryGameEGS-Win64-Shipping.exe",
        "FactoryGame-Win64-Shipping.exe",
    ):
        try:
            out = subprocess.check_output(
                ["tasklist", "/FI", f"IMAGENAME eq {image_name}"],
                text=True,
                stderr=subprocess.DEVNULL,
            )
            if image_name in out:
                return True
        except Exception:
            continue
    return False


def _read_recent_game_log(log_path: Path, max_bytes: int = 32768) -> str:
    if not log_path.is_file():
        return ""
    try:
        size = log_path.stat().st_size
        with log_path.open("rb") as fh:
            if size > max_bytes:
                fh.seek(size - max_bytes)
            return fh.read().decode("utf-8", errors="ignore")
    except Exception:
        return ""


def _inject_frm_autostart(ini_text: str, port: int = 8080) -> str:
    """Temporarily enable FRM uWS.Autostart inside FGGameUserSettings mIntValues."""
    entries_to_set = {
        "FicsitRemoteMonitoring.uWS.Autostart": 1,
        "FicsitRemoteMonitoring.uWS.Port": port,
    }
    lines = ini_text.splitlines()
    in_fg_section = False
    found_mint = False
    out_lines: list[str] = []

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if in_fg_section and not found_mint:
                pairs = ",".join(f'("{k}", {v})' for k, v in entries_to_set.items())
                out_lines.append(f"mIntValues=({pairs})")
                found_mint = True
            in_fg_section = stripped == "[/Script/FactoryGame.FGGameUserSettings]"
            out_lines.append(line)
            continue

        if in_fg_section and stripped.startswith("mIntValues=(") and stripped.endswith(")"):
            found_mint = True
            inner = stripped[len("mIntValues=(") : -1]
            for key, val in entries_to_set.items():
                pat = re.compile(rf'\("{re.escape(key)}",\s*-?\d+\)')
                repl = f'("{key}", {val})'
                if pat.search(inner):
                    inner = pat.sub(repl, inner)
                else:
                    inner = f"{inner},{repl}" if inner else repl
            out_lines.append(f"mIntValues=({inner})")
            continue

        out_lines.append(line)

    if in_fg_section and not found_mint:
        pairs = ",".join(f'("{k}", {v})' for k, v in entries_to_set.items())
        out_lines.append(f"mIntValues=({pairs})")

    return "\r\n".join(out_lines) + "\r\n"


def _build_launch_args(shipping_exe: Path, standalone: bool) -> list[str]:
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
                f"LocalMapOptions=?startloc=Grass Fields?sessionName={SANDBOX_SESSION_NAME}?skipOnboarding"
            ),
        ]
    )
    return args


def _launch_game_background(shipping_exe: Path, standalone: bool) -> subprocess.Popen[bytes]:
    args = _build_launch_args(shipping_exe, standalone=standalone)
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


def _pick_safe_move_target(
    mcp: McpLiveGameBridge,
    start: Vec3,
    preferred_target: Vec3,
    distance_m: float = 40.0,
) -> Vec3:
    """Pick a 40m destination on solid ground (`gz > -15.0m`), landing cleanly from sky spawn."""
    base_angle = math.atan2(preferred_target.y - start.y, preferred_target.x - start.x)
    angle_offsets_deg = [0.0, 45.0, -45.0, 90.0, -90.0, 135.0, -135.0, 180.0]
    for deg in angle_offsets_deg:
        ang = base_angle + math.radians(deg)
        tx = start.x + math.cos(ang) * distance_m
        ty = start.y + math.sin(ang) * distance_m
        try:
            gz, _ = mcp.get_ground_z(tx, ty)
        except Exception:
            continue
        if gz > -15.0:
            return Vec3(x=tx, y=ty, z=gz + 1.5)
    return Vec3(x=start.x + distance_m, y=start.y, z=max(preferred_target.z + 2.0, 10.0))


def _find_valid_build_transform(
    mcp: McpLiveGameBridge,
    building_type: str,
    center: Vec3,
    offsets: list[tuple[float, float]],
    yaw_deg: float = 0.0,
) -> Transform:
    """Probe nearby terrain offsets via `get_ground_z` + `build(dry_run=True)` above KillZ."""
    last_err = ""
    for dx, dy in offsets:
        tx = center.x + dx
        ty = center.y + dy
        try:
            gz, _ = mcp.get_ground_z(tx, ty)
        except Exception as exc:
            last_err = f"get_ground_z failed: {exc}"
            continue
        if gz <= -15.0:
            last_err = f"rejected void/below-KillZ gz={gz:.1f}m"
            continue

        tf = Transform(position=Vec3(x=tx, y=ty, z=gz), yaw_deg=yaw_deg)
        probe = mcp.place_building(building_type, tf, dry_run=True)
        if not probe.ok:
            last_err = probe.message
            continue
        raw_at = (probe.payload.get("raw") or {}).get("at")
        if isinstance(raw_at, dict) and "z" in raw_at:
            at_z = float(raw_at["z"])
            if at_z <= -15.0 or abs(at_z - gz) > 5.0:
                last_err = f"rejected dry_run hologram z={at_z:.1f}m vs gz={gz:.1f}m"
                continue
        return tf
    raise RuntimeError(
        f"No valid flat hologram spot found for {building_type} around {center}: {last_err}"
    )


def run_live_connection_test(
    game_dir: Path | None = None,
    frm_host: str = "127.0.0.1",
    frm_port: int = 8080,
    mcp_host: str = "127.0.0.1",
    mcp_port: int = 8898,
    boot_timeout_sec: float = 120.0,
    report_path: Path = Path("runs/live_connection_report.json"),
    manifest_path: Path = Path("runs/save_guard_manifest.json"),
) -> dict[str, Any]:
    """Launch minimized sandbox, verify FRM telemetry + MCP API character/factory actuation + save guard."""
    install = detect_satisfactory_install(game_dir)
    resolved_game_dir = install.game_dir
    shipping_exe = install.shipping_exe
    steam_appid_path = resolved_game_dir / STEAM_APPID_REL_PATH
    local_app_data = Path(os.environ.get("LOCALAPPDATA", ""))
    log_path = local_app_data / "FactoryGame" / "Saved" / "Logs" / "FactoryGame.log"
    gus_path = (
        local_app_data / "FactoryGame" / "Saved" / "Config" / "Windows" / "GameUserSettings.ini"
    )

    if not shipping_exe.is_file():
        raise FileNotFoundError(f"Satisfactory shipping binary not found at {shipping_exe}")

    if _is_satisfactory_running():
        raise RuntimeError(
            "Satisfactory is already running. Close the existing game session first so we never "
            "interfere with an active user save."
        )

    # 1. Pre-launch cryptographic save manifest
    guard = SaveFileGuard()
    manifest = guard.create_manifest(manifest_path)
    guard.assert_safe_session_name(SANDBOX_SESSION_NAME, manifest)
    print(
        f"[SaveGuard] Locked {len(manifest.files)} existing save/blueprint files -> {manifest_path}"
    )

    frm_bridge = FrmLiveGameBridge(
        host=frm_host, port=frm_port, timeout_sec=3.0, allow_os_input=False
    )
    mcp_bridge = McpLiveGameBridge(
        host=mcp_host,
        port=mcp_port,
        game_dir=resolved_game_dir,
        frm_bridge=frm_bridge,
        timeout_sec=8.0,
        allow_cheats=True,
    )
    catalog = GameCatalog.load_default()
    proc: subprocess.Popen[bytes] | None = None
    created_steam_appid = False
    orig_gus_bytes: bytes | None = None
    report: dict[str, Any] = {
        "ok": False,
        "mode": "background_frm_and_mcp_api",
        "os_input_used": False,
        "game_dir": str(resolved_game_dir),
        "platform": install.platform,
        "session_name_requested": SANDBOX_SESSION_NAME,
        "launch_mode": "standalone",
        "protected_files_before": len(manifest.files),
    }

    try:
        if gus_path.is_file():
            orig_gus_bytes = gus_path.read_bytes()
            patched = _inject_frm_autostart(
                orig_gus_bytes.decode("utf-8", errors="replace"), port=frm_port
            )
            gus_path.write_text(patched, encoding="utf-8")
            print("[LiveTest] Temporarily enabled FRM uWS.Autostart=1 (will restore original ini)")

        if install.platform == "steam" and not steam_appid_path.exists():
            steam_appid_path.write_text(STEAM_APP_ID, encoding="utf-8")
            created_steam_appid = True

        print(
            "[LiveTest] Launching minimized Satisfactory sandbox world (zero keyboard/mouse/focus)..."
        )
        proc = _launch_game_background(shipping_exe, standalone=True)
        launch_time = time.monotonic()

        fallback_used = False
        frm_ready = False
        mcp_ready = False
        deadline = time.monotonic() + boot_timeout_sec
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                if not fallback_used and (time.monotonic() - launch_time) < 30.0:
                    print(
                        "[LiveTest] Standalone launch exited early; retrying Steam-linked "
                        "background launch into isolated sandbox session..."
                    )
                    fallback_used = True
                    report["launch_mode"] = "steam_linked"
                    proc = _launch_game_background(shipping_exe, standalone=False)
                    launch_time = time.monotonic()
                    continue
                tail = _read_recent_game_log(log_path, max_bytes=4096)
                raise RuntimeError(
                    f"Satisfactory exited prematurely (code={proc.returncode}). "
                    f"Recent log tail:\n{tail[-1500:]}"
                )

            if not frm_ready and frm_bridge.is_online():
                frm_ready = True
                print(f"[LiveTest] FRM HTTP API online at {frm_bridge.base_url}")
            if not mcp_ready and mcp_bridge.is_online():
                mcp_ready = True
                print(f"[LiveTest] SatisfactoryMCP JSON-RPC online at {mcp_bridge.endpoint_url}")

            if frm_ready and mcp_ready:
                break
            time.sleep(1.5)

        if not (frm_ready and mcp_ready):
            tail = _read_recent_game_log(log_path, max_bytes=8192)
            raise TimeoutError(
                f"Timed out waiting for live APIs (frm_ready={frm_ready}, mcp_ready={mcp_ready}). "
                f"Recent FactoryGame.log tail:\n{tail[-2500:]}"
            )

        # Save live MCP tool schemas
        tools, tools_latency_ms = mcp_bridge.list_tools()
        schema_path = Path("runs/mcp_tools_schema.json")
        schema_path.parent.mkdir(parents=True, exist_ok=True)
        schema_path.write_text(json.dumps(tools, indent=2, ensure_ascii=False), encoding="utf-8")
        print(
            f"[LiveTest] MCP tools/list   : {len(tools)} tools ({tools_latency_ms:.1f} ms) -> {schema_path}"
        )

        # Wait briefly for FRM world nodes to finish streaming in
        snapshot = frm_bridge.get_world_snapshot()
        for _ in range(10):
            if len(snapshot.resource_nodes) > 50:
                break
            time.sleep(1.5)
            snapshot = frm_bridge.get_world_snapshot()

        mod_list = frm_bridge.get_mod_list()
        session_info = frm_bridge.get_session_info()
        mod_names = [
            f"{m.get('Name') or m.get('Reference')} ({m.get('Version', '?')})" for m in mod_list
        ]
        print(f"[LiveTest] Active Mods      : {mod_names}")
        print(f"[LiveTest] Resource Nodes   : {len(snapshot.resource_nodes)} mapped nodes")

        iron_nodes = [
            n
            for n in snapshot.resource_nodes
            if n.resource_item_id == "iron_ore" and n.occupied_by_building_id is None
        ]
        safe_iron_nodes = [n for n in iron_nodes if n.position.z > 0.0] or iron_nodes
        nearest_iron = min(
            safe_iron_nodes, key=lambda n: snapshot.player.position.distance_2d(n.position)
        )
        p_start = snapshot.player.position
        iron_dist = round(p_start.distance_2d(nearest_iron.position), 2)
        print(
            f"[LiveTest] Player Start Pos : ({p_start.x:.2f}, {p_start.y:.2f}, {p_start.z:.2f}) m"
        )
        print(
            f"[LiveTest] Nearest Iron Node: {nearest_iron.node_id} ({nearest_iron.purity.value}) "
            f"@ ({nearest_iron.position.x:.1f}, {nearest_iron.position.y:.1f}, "
            f"{nearest_iron.position.z:.1f}) m (dist={iron_dist:.1f}m)"
        )

        # Compile live 3D factory blueprint & A* path
        prod_plan = ProductionChainPlanner(catalog).plan(
            {"iron_plate": 20.0}, completed_milestones=set(snapshot.completed_milestones)
        )
        layout = SpatialLayoutPlanner(catalog).compile_layout(prod_plan, snapshot)
        waypoints = GridPathfinder(catalog).find_path(p_start, nearest_iron.position, snapshot)

        # ------------------------------------------------------------------
        # Actuation Test 1: Pure-API Character Movement (teleport_player)
        # ------------------------------------------------------------------
        move_target = _pick_safe_move_target(mcp_bridge, p_start, nearest_iron.position, 40.0)
        move_res = mcp_bridge.move_to(move_target)
        if not move_res.ok:
            raise RuntimeError(f"MCP move_to failed: {move_res.message}")
        time.sleep(0.35)
        after_move_snap = frm_bridge.get_world_snapshot()
        p_after_move = after_move_snap.player.position
        moved_distance_m = round(p_start.distance_2d(p_after_move), 2)
        move_latency_ms = move_res.payload.get("latency_ms", 0.0)
        print(
            f"[Actuation 1] API Character Move : {moved_distance_m:.2f} m verified by FRM "
            f"({move_latency_ms:.1f} ms) -> ({p_after_move.x:.1f}, {p_after_move.y:.1f}, {p_after_move.z:.1f}) m"
        )
        if moved_distance_m < 25.0:
            raise RuntimeError(
                f"Expected >= 25.0m character displacement, got {moved_distance_m:.2f}m"
            )

        # ------------------------------------------------------------------
        # Actuation Test 2: Pure-API Construction, Recipe, Power Wire, Belt, & Dismantle
        # ------------------------------------------------------------------
        mcp_bridge.call_tool("set_phase", {"index": 1})
        for item_id in ("iron_plate", "iron_rod", "wire", "cable", "concrete"):
            grant_res = mcp_bridge.give_items(item_id, 100)
            if not grant_res.ok:
                raise RuntimeError(f"Failed granting sandbox item {item_id}: {grant_res.message}")

        build_offsets = [
            (14.0, 0.0),
            (-14.0, 0.0),
            (0.0, 14.0),
            (0.0, -14.0),
            (16.0, 16.0),
            (-16.0, 16.0),
            (16.0, -16.0),
            (-16.0, -16.0),
            (24.0, 0.0),
            (-24.0, 0.0),
            (0.0, 24.0),
            (0.0, -24.0),
        ]
        try:
            smelter_tf = _find_valid_build_transform(
                mcp_bridge, "smelter", p_after_move, offsets=build_offsets, yaw_deg=0.0
            )
        except RuntimeError:
            # Move next to the nearest sculpted iron ore plateau if spawn area was steep
            mcp_bridge.move_to(
                Vec3(
                    x=nearest_iron.position.x + 18.0,
                    y=nearest_iron.position.y,
                    z=nearest_iron.position.z + 2.0,
                )
            )
            time.sleep(0.3)
            smelter_tf = _find_valid_build_transform(
                mcp_bridge, "smelter", nearest_iron.position, offsets=build_offsets, yaw_deg=0.0
            )
        smelter_res = mcp_bridge.place_building("smelter", smelter_tf, recipe_id="iron_ingot")
        if not smelter_res.ok or not smelter_res.entity_id:
            raise RuntimeError(f"MCP Smelter placement failed: {smelter_res.message}")
        smelter_id = smelter_res.entity_id
        smelter_pos = Vec3.model_validate(smelter_res.payload["position"])
        build_smelter_ms = smelter_res.payload.get("latency_ms", 0.0)
        recipe_res_data = smelter_res.payload.get("recipe_result") or {}
        set_recipe_ms = (recipe_res_data.get("payload") or {}).get("latency_ms", 0.0)
        print(
            f"[Actuation 2] Built Smelter      : {smelter_id} @ ({smelter_pos.x:.1f}, "
            f"{smelter_pos.y:.1f}, {smelter_pos.z:.1f}) m ({build_smelter_ms:.1f} ms) | "
            f"recipe=Iron Ingot (ok={recipe_res_data.get('ok')}, {set_recipe_ms:.1f} ms)"
        )
        if not recipe_res_data.get("ok"):
            raise RuntimeError(
                f"MCP set_recipe failed on {smelter_id}: {recipe_res_data.get('message')}"
            )

        pole_tf = _find_valid_build_transform(
            mcp_bridge,
            "power_pole_mk1",
            smelter_pos,
            offsets=[
                (0.0, 8.0),
                (0.0, -8.0),
                (8.0, 8.0),
                (-8.0, 8.0),
                (10.0, 0.0),
                (-10.0, 0.0),
            ],
            yaw_deg=0.0,
        )
        pole_res = mcp_bridge.place_building("power_pole_mk1", pole_tf)
        if not pole_res.ok or not pole_res.entity_id:
            raise RuntimeError(f"MCP Power Pole placement failed: {pole_res.message}")
        pole_id = pole_res.entity_id
        build_pole_ms = pole_res.payload.get("latency_ms", 0.0)
        print(f"[Actuation 3] Built Power Pole   : {pole_id} ({build_pole_ms:.1f} ms)")

        wire_res = mcp_bridge.connect_power(smelter_id, pole_id)
        if not wire_res.ok:
            raise RuntimeError(f"MCP Power Wire failed: {wire_res.message}")
        wire_ms = wire_res.payload.get("latency_ms", 0.0)
        print(f"[Actuation 4] Wired Power Line   : {wire_res.message}")

        # Optional conveyor belt test to a nearby Storage Container
        belt_summary: dict[str, Any] = {"attempted": True, "ok": False}
        try:
            storage_tf = _find_valid_build_transform(
                mcp_bridge,
                "storage_container",
                smelter_pos,
                offsets=[
                    (14.0, 0.0),
                    (-14.0, 0.0),
                    (0.0, -14.0),
                    (0.0, 14.0),
                ],
                yaw_deg=0.0,
            )
            storage_res = mcp_bridge.place_building("storage_container", storage_tf)
            if storage_res.ok and storage_res.entity_id:
                belt_res = mcp_bridge.connect_conveyor(smelter_id, 0, storage_res.entity_id, 0)
                belt_summary = {
                    "attempted": True,
                    "ok": belt_res.ok,
                    "message": belt_res.message,
                    "latency_ms": belt_res.payload.get("latency_ms", 0.0),
                }
                print(f"[Actuation 5] Conveyor Belt      : ok={belt_res.ok} | {belt_res.message}")
        except Exception as exc:
            belt_summary = {"attempted": True, "ok": False, "error": str(exc)}
            print(f"[Actuation 5] Conveyor Belt      : skipped ({exc})")

        # Cross-verify live buildings in both MCP get_machine_status and FRM /getFactory
        time.sleep(0.4)
        machine_status, _, status_ms = mcp_bridge.call_tool(
            "get_machine_status",
            {
                "near_x": smelter_pos.x,
                "near_y": smelter_pos.y,
                "near_z": smelter_pos.z,
                "radius_m": 25.0,
            },
        )
        post_build_snap = frm_bridge.get_world_snapshot()
        frm_smelters = [b for b in post_build_snap.buildings if b.building_type == "smelter"]
        print(
            f"[CrossVerify] FRM /getFactory    : {len(frm_smelters)} live Smelter(s) detected | "
            f"MCP get_machine_status ({status_ms:.1f} ms)"
        )
        if not frm_smelters:
            raise RuntimeError("Cross-verification failed: FRM /getFactory saw 0 smelters!")

        # Dismantle the test Power Pole via API
        dismantle_res = mcp_bridge.dismantle_building(pole_id)
        if not dismantle_res.ok:
            raise RuntimeError(f"MCP dismantle failed: {dismantle_res.message}")
        dismantle_ms = dismantle_res.payload.get("latency_ms", 0.0)
        print(f"[Actuation 6] Dismantled Pole    : {dismantle_res.message}")

        report.update(
            {
                "ok": True,
                "mod_list": mod_names,
                "session_info": session_info,
                "mcp_tools_count": len(tools),
                "discovered_resource_nodes_count": len(snapshot.resource_nodes),
                "nearest_iron_node": nearest_iron.model_dump(),
                "compiled_blueprint_buildings": len(layout.buildings),
                "compiled_blueprint_belts": len(layout.belts),
                "astar_waypoints_count": len(waypoints),
                "actuation": {
                    "player_start_pos": p_start.model_dump(),
                    "player_after_move_pos": p_after_move.model_dump(),
                    "moved_distance_m": moved_distance_m,
                    "smelter_built": {
                        "entity_id": smelter_id,
                        "position": smelter_pos.model_dump(),
                        "recipe_ok": bool(recipe_res_data.get("ok")),
                        "frm_verified_smelters": len(frm_smelters),
                    },
                    "power_wire_ok": wire_res.ok,
                    "conveyor_belt": belt_summary,
                    "dismantle_ok": dismantle_res.ok,
                    "machine_status_sample": machine_status,
                },
                "latencies_ms": {
                    "tools_list": tools_latency_ms,
                    "teleport_player": move_latency_ms,
                    "build_smelter": build_smelter_ms,
                    "set_recipe": set_recipe_ms,
                    "build_power_pole": build_pole_ms,
                    "wire_power": wire_ms,
                    "get_machine_status": status_ms,
                    "dismantle": dismantle_ms,
                },
            }
        )
    finally:
        if proc is not None and proc.poll() is None:
            print("[LiveTest] Quietly shutting down background Satisfactory process...")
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
            print("[LiveTest] Restored original GameUserSettings.ini verbatim")

        if created_steam_appid and steam_appid_path.exists():
            steam_appid_path.unlink(missing_ok=True)

        cleaned = guard.cleanup_sandbox_saves(manifest, SANDBOX_SESSION_NAME)
        verification = guard.verify_manifest(manifest_path)
        report["cleaned_sandbox_files"] = cleaned
        report["save_guard_verification"] = verification

        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"[SaveGuard] Cleaned temporary sandbox saves: {cleaned}")
        print(f"[SaveGuard] Post-test SHA-256 verification : {verification}")

    return report
