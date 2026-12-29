"""Command-line interface for SatisfactoryAI planning, deployment, and autonomous simulation."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from satisfactory_ai.agent.llm_provider import (
    HeuristicStrategicPlanner,
    OpenAICompatibleStrategicPlanner,
    StrategicPlanner,
)
from satisfactory_ai.agent.orchestrator import SatisfactoryAgent
from satisfactory_ai.bridge import create_bridge
from satisfactory_ai.bridge.mock_world import MockSatisfactoryBridge
from satisfactory_ai.config import AppConfig
from satisfactory_ai.deploy import run_doctor, setup_mods
from satisfactory_ai.domain.catalog import GameCatalog
from satisfactory_ai.live_test import run_live_connection_test
from satisfactory_ai.planners.layout_planner import SpatialLayoutPlanner
from satisfactory_ai.planners.production_planner import ProductionChainPlanner
from satisfactory_ai.tier1_verify import run_tier1_verification


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="satisfactory-ai",
        description="Satisfactory Autonomous AI Planner, Deployment & Agent CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("catalog", help="Display loaded Satisfactory game knowledge summary")

    plan_p = sub.add_parser("plan", help="Compute production DAG, power budget, and 3D layout")
    plan_p.add_argument("--item", required=True, help="Target item_id (e.g. smart_plating)")
    plan_p.add_argument("--rate", type=float, default=2.0, help="Target items/min")
    plan_p.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Emit machine-readable JSON (production_plan + layout_plan) for external agents",
    )

    sim_p = sub.add_parser("simulate", help="Run autonomous hierarchical AI agent episode")
    sim_p.add_argument(
        "--goal",
        default="phase1_project_assembly",
        help="Target milestone ID (default: phase1_project_assembly)",
    )
    sim_p.add_argument("--max-steps", type=int, default=35, help="Maximum strategic steps")

    doc_p = sub.add_parser(
        "doctor",
        help="Check local PC Satisfactory install, required mods, MCP token, and SaveGuard status",
    )
    doc_p.add_argument(
        "--game-dir",
        default=None,
        help="Optional explicit Satisfactory installation directory",
    )

    setup_p = sub.add_parser(
        "setup-mods",
        help="Auto-install SML + FicsitRemoteMonitoring + SatisfactoryMCP via ficsit-cli",
    )
    setup_p.add_argument(
        "--game-dir",
        default=None,
        help="Optional explicit Satisfactory installation directory",
    )

    live_p = sub.add_parser(
        "live-test",
        help="Run zero-touch-save background Satisfactory live API test via FRM + SatisfactoryMCP",
    )
    live_p.add_argument(
        "--timeout",
        type=float,
        default=150.0,
        help="Max seconds to wait for Satisfactory boot + FRM/MCP HTTP servers",
    )
    live_p.add_argument(
        "--game-dir",
        default=None,
        help="Optional explicit Satisfactory installation directory",
    )

    t1_p = sub.add_parser(
        "tier1-verify",
        help="Run zero-cheat Tier 1 automation, combat, and quest-delivery verification (sim + live pure API)",
    )
    t1_p.add_argument(
        "--skip-live",
        action="store_true",
        help="Run only the offline physics simulator Tier 1 playthrough",
    )
    t1_p.add_argument(
        "--timeout",
        type=float,
        default=150.0,
        help="Max seconds to wait for live Satisfactory boot",
    )
    t1_p.add_argument(
        "--game-dir",
        default=None,
        help="Optional explicit Satisfactory installation directory",
    )
    return parser


def _cmd_catalog(catalog: GameCatalog) -> int:
    print("=== SatisfactoryAI Game Catalog ===")
    print(f"Items     : {len(catalog.items)}")
    print(f"Recipes   : {len(catalog.recipes)}")
    print(f"Buildings : {len(catalog.buildings)}")
    print(f"Milestones: {len(catalog.milestones)}")
    print("\nMilestones:")
    for ms in catalog.milestones.values():
        print(f"  - [{ms.id}] (Tier {ms.tier}) {ms.name} | cost={ms.cost}")
    return 0


def _cmd_plan(catalog: GameCatalog, item_id: str, rate: float, as_json: bool = False) -> int:
    all_ms = set(catalog.milestones.keys())
    prod_planner = ProductionChainPlanner(catalog)
    plan = prod_planner.plan({item_id: rate}, completed_milestones=all_ms)

    mock = MockSatisfactoryBridge(catalog=catalog)
    mock._completed_milestones = list(all_ms)
    layout = SpatialLayoutPlanner(catalog).compile_layout(plan, mock.get_world_snapshot())

    if as_json:
        print(
            json.dumps(
                {
                    "production_plan": plan.model_dump(mode="json"),
                    "layout_plan": layout.model_dump(mode="json"),
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0

    print(f"=== Production Plan: {item_id} @ {rate:.2f}/min ===")
    for idx, st in enumerate(plan.stages, start=1):
        label = st.recipe_id or f"extract:{st.item_id}"
        print(
            f"  {idx:02d}. {st.building_type:<15} x{st.machine_count:<2} "
            f"({st.exact_machines:.2f} exact @ {st.recommended_clock_speed * 100:5.1f}%) "
            f"| {label:<22} -> {st.required_rate_per_min:6.2f}/min {st.item_id} "
            f"| {st.max_power_mw:5.1f} MW max"
        )
    print(f"\nRaw Resources/min : {plan.raw_resources_per_min}")
    print(
        f"Power Budget      : {plan.total_underclocked_power_mw:.2f} MW (underclocked) / "
        f"{plan.total_max_power_mw:.2f} MW (100% clock) -> "
        f"{plan.recommended_biomass_burners}x Biomass Burner(s)"
    )
    print(
        f"3D Blueprint      : {len(layout.buildings)} buildings, "
        f"{len(layout.belts)} conveyor belts, {len(layout.power_links)} internal power links"
    )
    print(f"Total Build BOM   : {layout.total_bom}")
    return 0


def _cmd_simulate(cfg: AppConfig, catalog: GameCatalog, goal: str, max_steps: int) -> int:
    bridge = create_bridge(config=cfg, catalog=catalog)

    planner: StrategicPlanner
    if cfg.llm_provider == "openai_compatible":
        planner = OpenAICompatibleStrategicPlanner(
            catalog=catalog,
            base_url=cfg.llm_base_url,
            model=cfg.llm_model,
            api_key=cfg.llm_api_key,
        )
    else:
        planner = HeuristicStrategicPlanner(catalog=catalog)

    agent = SatisfactoryAgent(bridge=bridge, catalog=catalog, strategic_planner=planner)
    print(
        f"=== Starting Autonomous Episode (bridge={cfg.bridge_mode}, "
        f"planner={cfg.llm_provider}, goal={goal}) ==="
    )
    report = agent.run_until_milestone(goal_milestone_id=goal, max_steps=max_steps)
    for ev in report.events:
        status = "OK  " if ev.ok else "FAIL"
        print(f"  [Step {ev.step:02d}] [{status}] {ev.intent:<36} | {ev.summary}")

    snap = report.final_snapshot
    print("\n=== Episode Summary ===")
    print(f"Goal Achieved        : {report.goal_achieved}")
    print(f"Steps Taken          : {report.steps_taken}")
    print(f"Completed Milestones : {snap.completed_milestones}")
    print(
        f"World State          : {len(snap.buildings)} buildings, {len(snap.belts)} belts, "
        f"{snap.power_grid.total_capacity_mw:.1f} MW power capacity, "
        f"{snap.elapsed_sec:.0f}s simulated time"
    )
    return 0 if report.goal_achieved else 1


def _cmd_doctor(game_dir: str | None) -> int:
    report = run_doctor(game_dir=game_dir)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


def _cmd_setup_mods(game_dir: str | None) -> int:
    report = setup_mods(game_dir=game_dir)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report.get("ok") else 1


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    cfg = AppConfig.from_env()
    catalog = GameCatalog.load_default()

    if args.command == "catalog":
        return _cmd_catalog(catalog)
    if args.command == "plan":
        return _cmd_plan(catalog, args.item, args.rate, as_json=args.as_json)
    if args.command == "simulate":
        return _cmd_simulate(cfg, catalog, args.goal, args.max_steps)
    if args.command == "doctor":
        return _cmd_doctor(args.game_dir or (cfg.game_dir or None))
    if args.command == "setup-mods":
        return _cmd_setup_mods(args.game_dir or (cfg.game_dir or None))
    if args.command == "live-test":
        explicit_dir = args.game_dir or (cfg.game_dir or None)
        report = run_live_connection_test(
            game_dir=Path(explicit_dir) if explicit_dir else None,
            frm_host=cfg.frm_host,
            frm_port=cfg.frm_port,
            mcp_host=cfg.mcp_host,
            mcp_port=cfg.mcp_port,
            boot_timeout_sec=args.timeout,
        )
        return 0 if report.get("ok") else 1
    if args.command == "tier1-verify":
        explicit_dir = args.game_dir or (cfg.game_dir or None)
        report = run_tier1_verification(
            skip_live=args.skip_live,
            game_dir=Path(explicit_dir) if explicit_dir else None,
            frm_host=cfg.frm_host,
            frm_port=cfg.frm_port,
            mcp_host=cfg.mcp_host,
            mcp_port=cfg.mcp_port,
            boot_timeout_sec=args.timeout,
        )
        return 0 if report.get("ok") else 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
