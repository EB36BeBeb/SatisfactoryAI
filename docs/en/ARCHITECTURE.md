> 🌐 **Language / 言語**: [日本語 (デフォルト)](../ARCHITECTURE.md) | **English** | [🤖 AGENTS.md (For LLM Agents)](../../AGENTS.md)

# SatisfactoryAI System Architecture

## 1. Architecture Overview

Autonomous Satisfactory play requires solving **long-horizon tech-tree planning (hours to days)** simultaneously with **strict engineering constraints (per-minute material conservation, 3D AABB collision avoidance, conveyor port matching, power budgets, and 4-connection Power Pole limits)**.

`SatisfactoryAI` implements a **5-layer Hierarchical Neuro-Symbolic Architecture** exposed through a vendor-agnostic `SatisfactoryToolkit` facade so any external LLM architecture can drive it cleanly.

```mermaid
flowchart TD
    LLM["Strategic Brain (Your Custom LLM / StrategicPlanner)"]
    KIT["BYO-LLM Facade (SatisfactoryToolkit)"]
    MEM["Episodic World Memory (EpisodicWorldMemory)"]
    ORCH["Agent Orchestrator (SatisfactoryAgent)"]
    PROD["Production Chain Planner (ProductionChainPlanner)"]
    LAYOUT["3D Spatial & Wiring Planner (SpatialLayoutPlanner)"]
    NAV["2.5D A* Pathfinder (GridPathfinder)"]
    SKILLS["Execution Skill Library (SkillLibrary)"]
    BRIDGE["Abstract Bridge Contract (GameBridge Protocol + SaveFileGuard)"]
    MOCK["Offline Simulator (MockSatisfactoryBridge)"]
    LIVE["Live Pure-API Bridge (FRM :8080 + SatisfactoryMCP :8898)"]
    SML["Custom TCP Socket Client (SmlSocketBridgeClient :15777)"]

    LLM <-->|"OpenAI / Anthropic / Callable Tools"| KIT
    MEM -->|"Token-Compact JSON Context"| LLM
    LLM -->|"Structured AgentDirective"| ORCH
    KIT --> PROD
    KIT --> LAYOUT
    KIT --> NAV
    KIT --> SKILLS
    KIT --> BRIDGE
    ORCH --> PROD
    PROD -->|"ProductionPlan (Machines, MW, BOM)"| LAYOUT
    LAYOUT -->|"LayoutPlan (3D Poses, Belts, Poles)"| SKILLS
    NAV --> SKILLS
    ORCH --> SKILLS
    SKILLS -->|"Atomic RPCs / Verification"| BRIDGE
    BRIDGE --> MOCK
    BRIDGE --> LIVE
    BRIDGE --> SML
    BRIDGE -->|"WorldSnapshot"| MEM
```

---

## 2. Responsibility Boundary (LLM vs. Deterministic Code)

| Concern | Module | Rationale |
| :--- | :--- | :--- |
| Milestone priority & bottleneck recovery | Custom LLM or `agent/llm_provider.py` | Strong at flexible high-level reasoning and adapting to failures |
| BYO-LLM tool schemas & safe dispatch | `kit.py` (`SatisfactoryToolkit`) | Exposes 12 standardized tools and normalizes errors into JSON `{"ok": False}` |
| Recipe ratios, shared intermediates, MW power | `planners/production_planner.py` | Topological DAG math guarantees 0% ratio error (e.g., shared `screw` demand in `smart_plating`) |
| 3D coordinates, AABB collision, port indices | `planners/layout_planner.py` | Guarantees overlap-free placement and valid input/output port wiring |
| Power Pole connection limit (`Mk.1 = 4`) | `planners/layout_planner.py` & `skills/library.py` | 2 machines + 2 spine links per pole with automatic spine expansion |
| Gathering, recursive crafting, line construction | `skills/library.py` | Resolves full BOM deficits before executing transactional build sequences |
| State serialization, zero-focus actuation, save guard | `bridge/` (`mock`, `frm`, `mcp`, `save_guard`) | 100% code reuse between offline simulator and live Satisfactory 1.2+ |

---

## 3. Autonomous Closed-Loop Cycle

```mermaid
sequenceDiagram
    participant B as GameBridge (Mock / MCP+FRM)
    participant M as EpisodicWorldMemory
    participant P as StrategicPlanner (LLM)
    participant C as Symbolic Planners
    participant S as SkillLibrary

    B->>M: get_world_snapshot()
    M->>P: build_llm_context() (power_grid, free_resource_nodes, stock, missing items)
    P-->>C: AgentDirective (e.g. build_factory, smart_plating, 2.0/min)
    C-->>S: ProductionPlan + LayoutPlan (total BOM, 3D poses, manifolds, poles)
    S->>B: ensure_inventory_items(BOM) -> place_building -> connect_conveyor -> connect_power
    B-->>M: ActionResult & updated WorldSnapshot
```

---

## 4. Core Engineering Invariants

1. **Power Spine Expansion Invariant**:
   - `Power Pole Mk.1` supports at most `4` connections.
   - Spine poles always reserve at least 1 expansion slot; when degree reaches `3`, `SkillLibrary` automatically places and links a new spine pole before attaching the next machine.
2. **Tech-Aware Logistics Synthesis**:
   - Before `Tier 1 - Logistics` is unlocked, `SpatialLayoutPlanner` wires `1:1` direct belts without Splitters/Mergers.
   - Once unlocked, multiple producers are consolidated via `Merger` cascades and fanned out via `Splitter` manifolds.
3. **Metric Coordinate Normalization**:
   - `satisfactory_ai.domain` and `SatisfactoryMCP` v1.1.0 use **meters (`m`)**.
   - Raw `FicsitRemoteMonitoring` JSON uses Unreal **centimeters (`cm`)**; `FrmLiveGameBridge` converts automatically (`1 m = 100 cm`).
4. **Official `Docs.json` Extensibility**:
   - Dumping Satisfactory's `CommunityResources/Docs/Docs.json` into the `data/satisfactory_v1_core.json` schema lets the exact same planners scale up to Tiers 3–9 and Alternate Recipes.
