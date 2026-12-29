> 🌐 **Language / 言語**: [日本語 (デフォルト)](../LLM_INTEGRATION.md) | **English** | [🤖 AGENTS.md (For LLM Agents)](../../AGENTS.md)

# Custom LLM Architecture Integration Guide (BYO-LLM)

`SatisfactoryAI` is a **vendor-agnostic Neuro-Symbolic execution and planning layer**.

Bring your own LLM stack — OpenAI, Anthropic Claude, Gemini, local Ollama/vLLM, LangGraph, CrewAI, AutoGen, multi-agent systems, tree search, or RL policies — and attach it directly to **deterministic factory math planners, a 3D collision-free layout compiler, and a save-protected pure-API live game bridge**.

---

## 1. Architecture Boundary: What You Own vs. What This Layer Provides

```mermaid
flowchart TB
    subgraph UserBrain["Your Custom LLM Architecture (What You Build)"]
        direction LR
        Policy["Strategy / Long-Horizon Planning / Memory / Multi-Agent Coordination\n(OpenAI · Anthropic · Gemini · Ollama/vLLM · LangGraph · CrewAI · Custom)"]
    end

    subgraph Layer["SatisfactoryAI Execution & Planning Layer (This Repo)"]
        direction TB
        Kit["SatisfactoryToolkit\n(OpenAI/Anthropic JSON Schemas · Python Callables · Safe Tool Dispatcher)"]
        Planners["Deterministic Symbolic Planners\nProductionChainPlanner · SpatialLayoutPlanner · GridPathfinder"]
        Skills["SkillLibrary (Mid-Level Skills)\nensure_power_capacity · build_production_line · complete_milestone"]
        Bridge["GameBridge Protocol + SaveFileGuard\ncreate_bridge('mock' | 'mcp' | 'frm' | 'sml')"]
        Kit --> Planners
        Kit --> Skills
        Kit --> Bridge
        Skills --> Bridge
    end

    subgraph World["Game Environment"]
        Mock["MockSatisfactoryBridge\n(Fast Offline Simulator)"]
        Live["Satisfactory 1.2+ Live\n(FRM :8080 + SatisfactoryMCP :8898)"]
    end

    UserBrain <-->|"Tool Calls / AgentDirective / JSON"| Layer
    Bridge <-->|"Identical Interface (Zero Code Change)"| Mock
    Bridge <-->|"5-30ms Background Pure HTTP API"| Live
```

### Why Insert This Layer?
1. **Eliminate Geometric & Ratio Hallucinations**: LLMs excel at strategic prioritization and recovery, while deterministic solvers guarantee exact item/min ratios, zero 3D AABB overlaps, valid Splitter/Merger manifolds, and 4-connection Power Pole limits.
2. **One-Line Sim-to-Real**: Iterate rapidly against `SatisfactoryToolkit.from_mode("mock")`, then switch `"mock"` -> `"mcp"` to deploy to live Satisfactory 1.2+.
3. **Never Crash Your Agent Loop**: `toolkit.invoke_tool()` always catches validation/domain errors and returns a JSON-serializable `{"ok": bool, ...}` dict.

---

## 2. Four Integration Patterns

### Pattern A: `SatisfactoryToolkit` Tool-Calling Facade (Most General · Recommended)

Attach **14 standardized tools** directly to your LLM tool-calling loop.

#### A-1. OpenAI SDK / Ollama / vLLM / OpenAI-Compatible Endpoints

```python
import json
from openai import OpenAI
from satisfactory_ai import SatisfactoryToolkit

# Offline testing: "mock" | Live Satisfactory 1.2+: "mcp"
kit = SatisfactoryToolkit.from_mode("mock")
tools = kit.openai_tool_schemas()

client = OpenAI()  # For Ollama/vLLM: OpenAI(base_url="http://localhost:11434/v1", api_key="local")
messages = [
    {"role": "system", "content": "You are an autonomous Satisfactory factory engineer."},
    {"role": "user", "content": "Inspect the world and design an iron_plate 20/min factory."},
]

for _ in range(10):
    resp = client.chat.completions.create(
        model="gpt-4o",
        messages=messages,
        tools=tools,
    )
    msg = resp.choices[0].message
    messages.append(msg)

    if not msg.tool_calls:
        print(msg.content)
        break

    for tc in msg.tool_calls:
        # Parses JSON strings automatically; returns {"ok": False, "error": ...} instead of raising
        result = kit.invoke_tool(tc.function.name, tc.function.arguments)
        messages.append(
            {
                "role": "tool",
                "tool_call_id": tc.id,
                "content": json.dumps(result, ensure_ascii=False),
            }
        )
```

#### A-2. Anthropic Claude SDK

```python
import json
import anthropic
from satisfactory_ai import SatisfactoryToolkit

kit = SatisfactoryToolkit.from_mode("mock")
client = anthropic.Anthropic()

messages = [{"role": "user", "content": "Inspect the world and plan an iron_plate 20/min factory."}]

resp = client.messages.create(
    model="claude-sonnet-4-20250514",
    max_tokens=1024,
    tools=kit.anthropic_tool_schemas(),
    messages=messages,
)

for block in resp.content:
    if block.type == "tool_use":
        result = kit.invoke_tool(block.name, block.input)
        print(block.name, "->", json.dumps(result, ensure_ascii=False)[:200])
```

#### A-3. LangGraph / LangChain / CrewAI / AutoGen / Google GenAI

`kit.callable_tools()` returns 12 typed Python functions with docstrings ready for direct framework tool binding:

```python
from satisfactory_ai import SatisfactoryToolkit

kit = SatisfactoryToolkit.from_mode("mock")
py_tools = kit.callable_tools()

# Example 1: LangGraph prebuilt ReAct agent
# from langgraph.prebuilt import create_react_agent
# graph = create_react_agent(llm, tools=py_tools)

# Example 2: Google GenAI SDK
# response = client.models.generate_content(
#     model="gemini-2.5-pro",
#     contents="Inspect the world and compute an iron_plate 20/min plan.",
#     config={"tools": py_tools},
# )

# Example 3: Direct Python invocation
summary = py_tools[0](max_nearest_nodes=5)  # get_world_summary
```

---

### Pattern B: Swap Only the Brain (`StrategicPlanner`) Inside `SatisfactoryAgent`

Reuse `SatisfactoryAgent`'s built-in **observe → summarize memory → execute skills → track failures** loop while supplying your own `StrategicPlanner`:

```python
from typing import Any
from satisfactory_ai import (
    AgentDirective,
    GameCatalog,
    SatisfactoryAgent,
    create_bridge,
)


class MyCustomLLMPlanner:
    """Implements StrategicPlanner: only decide(context) -> AgentDirective is required."""

    def decide(self, context: dict[str, Any]) -> AgentDirective:
        # context contains: power_grid, available_stock, free_resource_nodes, next_milestone,
        # completed_milestones, goal_milestone_id, active_factory_lines, recent_events
        grid = context["power_grid"]
        if grid["is_tripped"] or grid["total_capacity_mw"] < 30.0:
            return AgentDirective(
                intent="expand_power",
                target_capacity_mw=60.0,
                rationale="Ensure sufficient power headroom",
            )
        # Insert your own LLM call + structured output parser here
        return AgentDirective(
            intent="build_factory",
            target_item="iron_plate",
            target_rate_per_min=20.0,
            rationale="Automate Iron Plate production",
        )


bridge = create_bridge("mock")
agent = SatisfactoryAgent(
    bridge=bridge,
    catalog=GameCatalog.load_default(),
    strategic_planner=MyCustomLLMPlanner(),
)
report = agent.run_until_milestone("tier1_logistics", max_steps=15)
print(report.goal_achieved, report.steps_taken)
```

Supported `AgentDirective.intent` values:
- `"expand_power"` / `"recover_power"`: Build Biomass Burners, wire to power spine, refuel, and reset tripped fuse
- `"build_factory"`: Compute DAG → compile 3D collision-free blueprint → construct entire line
- `"produce_and_collect"`: Advance factory production and sweep storage buffers
- `"complete_milestone"`: Gather/craft deficit items, submit to HUB/Space Elevator, and launch

---

### Pattern C: Direct Low-Level Composition (Multi-Agent / RL / Custom Loops)

```python
from satisfactory_ai import GameCatalog, create_bridge
from satisfactory_ai.planners import (
    GridPathfinder,
    ProductionChainPlanner,
    SpatialLayoutPlanner,
)
from satisfactory_ai.skills import SkillLibrary

catalog = GameCatalog.load_default()
bridge = create_bridge("mock", catalog=catalog)  # or "mcp"

snapshot = bridge.get_world_snapshot()
prod_plan = ProductionChainPlanner(catalog).plan(
    {"smart_plating": 2.0},
    completed_milestones=set(catalog.milestones.keys()),
)
layout = SpatialLayoutPlanner(catalog).compile_layout(prod_plan, snapshot)
waypoints = GridPathfinder(catalog).find_path(
    snapshot.player.position,
    layout.anchor,
    snapshot,
)
skills = SkillLibrary(bridge, catalog)
```

---

### Pattern D: Non-Python Agents (TypeScript / Go / Rust / n8n)

1. **Deterministic Planner CLI (JSON stdout)**:
   ```powershell
   satisfactory-ai plan --item smart_plating --rate 2.0 --json
   ```
   Emits `{"production_plan": ..., "layout_plan": ...}` with 3D coordinates, rotations, belts, power links, and BOM.
2. **Direct Live HTTP APIs**:
   - **Telemetry (FRM)**: `GET http://127.0.0.1:8080/getPlayer`, `/getFactory`, `/getPower`, `/getResourceNode`, `/getSessionInfo`
   - **Actuation (SatisfactoryMCP)**: `POST http://127.0.0.1:8898/mcp` (`Authorization: Bearer <mcp_token>`, JSON-RPC 2.0 `tools/list`, `tools/call`)
   - See [BRIDGE_PROTOCOL.md](BRIDGE_PROTOCOL.md) for protocol details.

---

## 3. `SatisfactoryToolkit` Tool Reference (14 Tools)

| Tool Name | Layer | Key Arguments | Purpose | Mock | Live (`mcp`) |
| --- | --- | --- | --- | :---: | :---: |
| `get_world_summary` | Observe | `max_nearest_nodes` | Compact player, inventory, power grid, buildings, nearest free nodes & hostile creatures | Yes | Yes |
| `plan_production_chain` | Planner | `item_id`, `rate_per_min`, `unlocked_all` | Exact machine counts, underclock %, raw ore/min, MW power budget | Yes | Yes |
| `compile_factory_layout` | Planner | `item_id`, `rate_per_min`, `anchor_*` | 3D collision-free blueprint (buildings, belts, poles, BOM) | Yes | Yes |
| `plan_navigation_path` | Planner | `target_x`, `target_y`, `target_z` | Obstacle- & threat-avoiding 2.5D A* waypoints in meters | Yes | Yes |
| `move_player` | Actuate | `x`, `y`, `z`, `tolerance` | Movement (`mcp` blocks `teleport_player` under default `allow_cheats=False`) | Yes | Phase 2b* |
| `place_building` | Actuate | `building_type`, `x`, `y`, `z`, `yaw_deg`, `recipe_id` | Place building, configure recipe, auto-claim `miner_mk1` via v1.2.0 `resource_node` | Yes | Yes |
| `set_recipe` | Actuate | `building_id`, `recipe_id` | Set or change recipe on a placed machine | Yes | Yes |
| `connect_conveyor` | Actuate | `src_building_id`, `dst_building_id`, `belt_type` | Connect conveyor belt from output port to input port | Yes | Yes |
| `connect_power` | Actuate | `entity_a_id`, `entity_b_id` | String power line between two buildings/poles | Yes | Yes |
| `dismantle_building` | Actuate | `building_id` | Dismantle a placed building entity | Yes | Yes |
| `ensure_power_capacity` | Skill | `target_capacity_mw`, `biomass_per_burner` | Build burners, wire power spine, refuel, reset fuse | Yes | Partial* |
| `build_planned_factory` | Skill | `item_id`, `rate_per_min`, `anchor_*` | Plan → layout → full factory construction | Yes | Partial* |
| `equip_item` | Equipment | `item_id` | Equip tool/weapon from inventory (e.g. `xeno_zapper`) | Yes | Phase 2b* |
| `respond_to_threats` | Combat/Evasion | `near_x`, `near_y`, `radius_m` | Detect hostiles, tactically retreat at low HP, or engage with Xeno-Zapper | Yes | Radar only* |

> \* **Live (`mcp`) Phase 2b Note**: `McpLiveGameBridge` defaults to `allow_cheats=False` (blocking `give_item`, `set_phase`, and `teleport_player`). See [Phase 2b C++ Plugin Handoff Spec (`PHASE2B_PLUGIN_SPEC.md`)](PHASE2B_PLUGIN_SPEC.md) for the complete 18-RPC extension blueprint covering Tier 0 through Space Elevator Phase 5 Ending.

---

## 4. Sim-to-Real Workflow

1. **Step 1 — Offline Iteration (`mode="mock"`)**: Develop prompts, tool loops, memory, and recovery policies without running Satisfactory.
2. **Step 2 — Readiness & Save Integrity (`doctor` + `live-test`)**: Verify mods, API latencies, and zero-touch SHA-256 save protection.
3. **Step 3 — Live Deployment (`mode="mcp"`)**: Switch `SatisfactoryToolkit.from_mode("mock")` -> `"mcp"` against an isolated sandbox session.

---

## 5. Runnable Example

Run [examples/custom_llm_integration.py](../../examples/custom_llm_integration.py) offline with zero API keys to test both Pattern A and Pattern B:

```powershell
uv run python examples/custom_llm_integration.py
```
