"""Unit tests for cross-PC deployment helpers, dynamic SaveFileGuard, create_bridge, and SatisfactoryToolkit."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from satisfactory_ai import SatisfactoryToolkit, create_bridge
from satisfactory_ai.bridge import (
    FrmLiveGameBridge,
    McpLiveGameBridge,
    MockSatisfactoryBridge,
    SmlSocketBridgeClient,
)
from satisfactory_ai.bridge.save_guard import SaveFileGuard
from satisfactory_ai.cli import main as cli_main
from satisfactory_ai.config import AppConfig
from satisfactory_ai.deploy import detect_satisfactory_install


def test_detect_satisfactory_install_steam_and_egs(tmp_path: Path) -> None:
    steam_dir = tmp_path / "CustomSteam" / "Satisfactory"
    steam_exe = steam_dir / "Engine" / "Binaries" / "Win64" / "FactoryGameSteam-Win64-Shipping.exe"
    steam_exe.parent.mkdir(parents=True)
    steam_exe.write_bytes(b"stub")

    info = detect_satisfactory_install(explicit_dir=steam_dir)
    assert info.platform == "steam"
    assert info.game_dir == steam_dir
    assert info.shipping_exe == steam_exe

    egs_dir = tmp_path / "EpicGames" / "Satisfactory"
    egs_exe = egs_dir / "Engine" / "Binaries" / "Win64" / "FactoryGameEGS-Win64-Shipping.exe"
    egs_exe.parent.mkdir(parents=True)
    egs_exe.write_bytes(b"stub")

    egs_info = detect_satisfactory_install(explicit_dir=egs_dir)
    assert egs_info.platform == "egs"
    assert egs_info.game_dir == egs_dir
    assert egs_info.shipping_exe == egs_exe


def test_dynamic_save_guard_discovers_arbitrary_user_sessions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    save_root = tmp_path / "SaveGames"
    (save_root / "76561198000000000").mkdir(parents=True)
    (save_root / "76561198000000000" / "AliceFactory_autosave_0.sav").write_bytes(b"sav1")
    (save_root / "76561198000000000" / "BobWorld_010126-120000.sav").write_bytes(b"sav2")
    (save_root / "blueprints" / "CharlieMegaBase").mkdir(parents=True)
    (save_root / "blueprints" / "CharlieMegaBase" / "hub.sbp").write_bytes(b"bp1")
    monkeypatch.setenv("SATISFACTORY_PROTECTED_SESSIONS", "CustomCoop")

    guard = SaveFileGuard(save_root=save_root)
    discovered = guard.discover_protected_sessions()

    assert "AliceFactory" in discovered
    assert "BobWorld" in discovered
    assert "CharlieMegaBase" in discovered
    assert "CustomCoop" in discovered

    manifest = guard.create_manifest(tmp_path / "manifest.json")
    assert len(manifest.files) == 3

    # Must block any discovered user session, even if prefixed with SatisfactoryAI_
    with pytest.raises(ValueError, match="AliceFactory"):
        guard.assert_safe_session_name("SatisfactoryAI_alicefactory", manifest)
    with pytest.raises(ValueError, match="CustomCoop"):
        guard.assert_safe_session_name("SatisfactoryAI_CustomCoop", manifest)

    # Isolated sandbox session must pass
    guard.assert_safe_session_name("SatisfactoryAI_Sandbox", manifest)

    # FrmLiveGameBridge session check also enforces dynamic protected sets
    frm = FrmLiveGameBridge(protected_sessions=discovered)
    with pytest.raises(RuntimeError, match="AliceFactory"):
        frm._assert_not_protected_session({"SessionName": "AliceFactory"})
    assert frm._assert_not_protected_session({"SessionName": "SatisfactoryAI_Sandbox"}) == (
        "SatisfactoryAI_Sandbox"
    )


def test_create_bridge_modes(tmp_path: Path) -> None:
    cfg = AppConfig(
        bridge_mode="mock",
        mcp_token="test-token-123",
        game_dir=str(tmp_path),
    )
    assert isinstance(create_bridge("mock", config=cfg), MockSatisfactoryBridge)
    assert isinstance(create_bridge("frm", config=cfg), FrmLiveGameBridge)
    assert isinstance(create_bridge("sml", config=cfg), SmlSocketBridgeClient)

    mcp = create_bridge("mcp", config=cfg)
    assert isinstance(mcp, McpLiveGameBridge)
    assert mcp._token == "test-token-123"
    assert mcp.game_dir == tmp_path

    with pytest.raises(ValueError, match="Unsupported bridge mode"):
        create_bridge("invalid_mode", config=cfg)


def test_satisfactory_toolkit_schemas_callables_and_dispatch() -> None:
    kit = SatisfactoryToolkit.from_mode("mock")

    openai_schemas = kit.openai_tool_schemas()
    anthropic_schemas = kit.anthropic_tool_schemas()
    callables = kit.callable_tools()

    assert len(openai_schemas) == 12
    assert len(anthropic_schemas) == 12
    assert len(callables) == 12

    openai_names = [s["function"]["name"] for s in openai_schemas]
    anthropic_names = [s["name"] for s in anthropic_schemas]
    callable_names = [fn.__name__ for fn in callables]
    assert openai_names == anthropic_names == callable_names
    for s in openai_schemas:
        assert s["type"] == "function"
        assert "parameters" in s["function"]
    for s in anthropic_schemas:
        assert "input_schema" in s

    # Observe & plan via invoke_tool (both dict and JSON string args)
    summary = kit.invoke_tool("get_world_summary", {"max_nearest_nodes": 3})
    assert summary["ok"] is True
    assert len(summary["nearest_unoccupied_nodes"]) == 3

    plan_res = kit.invoke_tool(
        "plan_production_chain",
        json.dumps({"item_id": "iron_plate", "rate_per_min": 20.0}),
    )
    assert plan_res["ok"] is True
    assert plan_res["production_plan"]["total_max_power_mw"] > 0

    layout_res = kit.invoke_tool(
        "compile_factory_layout",
        {"item_id": "iron_plate", "rate_per_min": 20.0, "unlocked_all": True},
    )
    assert layout_res["ok"] is True
    assert len(layout_res["layout_plan"]["buildings"]) > 0

    # Actuation tools (power + factory + navigation + single building + dismantle)
    pwr = kit.invoke_tool("ensure_power_capacity", {"target_capacity_mw": 30.0})
    assert pwr["ok"] is True

    built = kit.invoke_tool(
        "build_planned_factory", {"item_id": "iron_plate", "rate_per_min": 20.0}
    )
    assert built["ok"] is True
    assert built["production_plan_summary"]["building_count"] >= 3

    nav = kit.invoke_tool("plan_navigation_path", {"target_x": 30.0, "target_y": 20.0})
    assert nav["ok"] is True
    assert nav["waypoint_count"] >= 1

    mv = kit.invoke_tool("move_player", {"x": 30.0, "y": 20.0, "z": 0.0})
    assert mv["ok"] is True

    # Single-entity place -> set_recipe -> power pole -> connect -> dismantle
    # Ensure materials for manual placement
    kit.skills.ensure_inventory_items({"iron_rod": 20, "wire": 30, "cable": 10, "concrete": 10})
    p1 = kit.invoke_tool(
        "place_building",
        {"building_type": "smelter", "x": 120.0, "y": -80.0, "z": 0.0, "yaw_deg": 0.0},
    )
    assert p1["ok"] is True
    smelter_id = p1["entity_id"]

    rec = kit.invoke_tool("set_recipe", {"building_id": smelter_id, "recipe_id": "iron_ingot"})
    assert rec["ok"] is True

    p2 = kit.invoke_tool(
        "place_building",
        {"building_type": "power_pole_mk1", "x": 120.0, "y": -90.0, "z": 0.0},
    )
    assert p2["ok"] is True
    wire = kit.invoke_tool(
        "connect_power", {"entity_a_id": smelter_id, "entity_b_id": p2["entity_id"]}
    )
    assert wire["ok"] is True

    dism = kit.invoke_tool("dismantle_building", {"building_id": smelter_id})
    assert dism["ok"] is True

    # Safe error handling (never raises uncaught exceptions to an LLM loop)
    err_unknown = kit.invoke_tool("nonexistent_tool", {})
    assert err_unknown["ok"] is False and "Unknown tool" in err_unknown["error"]

    err_json = kit.invoke_tool("get_world_summary", "{bad json")
    assert err_json["ok"] is False and "Invalid JSON" in err_json["error"]

    err_missing = kit.invoke_tool("plan_production_chain", {})
    assert err_missing["ok"] is False and "Missing required argument" in err_missing["error"]

    err_item = kit.invoke_tool("plan_production_chain", {"item_id": "unobtainium_999"})
    assert err_item["ok"] is False and "error" in err_item

    # Callable tool directly works too
    fn_summary = callables[0](max_nearest_nodes=2)
    assert fn_summary["ok"] is True
    assert len(fn_summary["nearest_unoccupied_nodes"]) == 2


def test_cli_plan_json_output(capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli_main(["plan", "--item", "smart_plating", "--rate", "2.0", "--json"])
    assert rc == 0
    captured = capsys.readouterr()
    parsed = json.loads(captured.out)
    assert "production_plan" in parsed
    assert "layout_plan" in parsed
    assert parsed["production_plan"]["targets"] == {"smart_plating": 2.0}
    assert len(parsed["layout_plan"]["buildings"]) > 0
