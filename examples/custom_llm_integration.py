"""Runnable BYO-LLM integration example (offline, no external API keys required).

Demonstrates two ways to plug your own LLM architecture onto SatisfactoryAI:
  1. Pattern A: Tool-calling loop via `SatisfactoryToolkit`
     (compatible with OpenAI, Ollama, vLLM, Anthropic Claude, LangGraph, CrewAI, Google GenAI)
  2. Pattern B: Custom `StrategicPlanner` brain injected into `SatisfactoryAgent`

Switch from offline simulation to the live Satisfactory 1.2+ game by changing
`"mock"` -> `"mcp"` (with FRM + SatisfactoryMCP running in a sandbox session).
"""

from __future__ import annotations

import json
from typing import Any

from satisfactory_ai import (
    AgentDirective,
    GameCatalog,
    SatisfactoryAgent,
    SatisfactoryToolkit,
    create_bridge,
)


def demo_pattern_a_tool_calling() -> None:
    """Simulate a custom LLM tool-calling loop using SatisfactoryToolkit."""
    print("=== Pattern A: Custom LLM Tool-Calling via SatisfactoryToolkit ===")
    kit = SatisfactoryToolkit.from_mode("mock")

    openai_tools = kit.openai_tool_schemas()
    anthropic_tools = kit.anthropic_tool_schemas()
    py_callables = kit.callable_tools()
    print(
        f"Exported schemas -> OpenAI: {len(openai_tools)}, "
        f"Anthropic: {len(anthropic_tools)}, Python callables: {len(py_callables)}"
    )

    # Imagine your custom LLM emits this sequence of tool calls
    scripted_llm_tool_calls: list[tuple[str, dict[str, Any]]] = [
        ("get_world_summary", {"max_nearest_nodes": 4}),
        ("plan_production_chain", {"item_id": "iron_plate", "rate_per_min": 20.0}),
        ("compile_factory_layout", {"item_id": "iron_plate", "rate_per_min": 20.0}),
        ("ensure_power_capacity", {"target_capacity_mw": 30.0}),
        ("build_planned_factory", {"item_id": "iron_plate", "rate_per_min": 20.0}),
        ("plan_navigation_path", {"target_x": 45.0, "target_y": 25.0, "target_z": 0.0}),
        ("move_player", {"x": 45.0, "y": 25.0, "z": 0.0}),
    ]

    for idx, (tool_name, args) in enumerate(scripted_llm_tool_calls, start=1):
        result = kit.invoke_tool(tool_name, json.dumps(args))
        assert result["ok"] is True, f"Tool {tool_name} failed: {result}"
        brief = (
            result.get("summary")
            or result.get("message")
            or (
                f"stages={len(result['production_plan']['stages'])}, "
                f"power={result['production_plan']['total_max_power_mw']}MW"
                if "production_plan" in result
                else f"waypoints={result['waypoint_count']}"
                if "waypoint_count" in result
                else f"buildings={result['total_buildings']}, nodes={len(result['nearest_unoccupied_nodes'])}"
            )
        )
        print(f"  [{idx}] {tool_name:<24} -> ok={result['ok']} | {brief}")

    # Direct Python callable usage (same functions passed to LangGraph / CrewAI / Google GenAI)
    get_summary_fn = py_callables[0]
    final_summary = get_summary_fn(max_nearest_nodes=2)
    print(
        f"  Final World State -> buildings={final_summary['total_buildings']}, "
        f"belts={final_summary['total_belts']}, "
        f"power_cap={final_summary['power_grid']['total_capacity_mw']} MW"
    )


class ExampleCustomBrain:
    """Minimal StrategicPlanner showing how to swap in your own LLM reasoning engine."""

    def decide(self, context: dict[str, Any]) -> AgentDirective:
        power = context["power_grid"]
        if power["is_tripped"] or power["total_capacity_mw"] < 30.0:
            return AgentDirective(
                intent="expand_power",
                target_capacity_mw=30.0,
                rationale="Bootstrap 30 MW before building automated lines",
            )
        if not context["active_factory_lines"]:
            return AgentDirective(
                intent="build_factory",
                target_item="iron_plate",
                target_rate_per_min=20.0,
                rationale="Automate Iron Plate production first",
            )
        return AgentDirective(
            intent="produce_and_collect",
            wait_duration_sec=60.0,
            rationale="Run newly built line and collect output buffers",
        )


def demo_pattern_b_custom_brain() -> None:
    """Inject a custom StrategicPlanner into SatisfactoryAgent."""
    print("\n=== Pattern B: Custom StrategicPlanner Injected into SatisfactoryAgent ===")
    catalog = GameCatalog.load_default()
    bridge = create_bridge("mock", catalog=catalog)
    agent = SatisfactoryAgent(
        bridge=bridge,
        catalog=catalog,
        strategic_planner=ExampleCustomBrain(),
    )

    for step_num in range(1, 4):
        directive, result = agent.step(step_num, goal_milestone_id="tier1_logistics")
        assert result.ok, f"Step {step_num} failed: {result.summary}"
        print(
            f"  [Step {step_num}] intent={directive.intent:<20} | ok={result.ok} | {result.summary}"
        )


def main() -> None:
    demo_pattern_a_tool_calling()
    demo_pattern_b_custom_brain()
    print("\nAll BYO-LLM integration demos succeeded!")


if __name__ == "__main__":
    main()
