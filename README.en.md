> 🌐 **Language / 言語**: [日本語 (デフォルト)](README.md) | **English** | [🤖 AGENTS.md (For LLM Agents)](AGENTS.md)

# SatisfactoryAI

**A Hierarchical Neuro-Symbolic Planning & Pure-API Execution Layer + BYO-LLM SDK for Satisfactory 1.2+.**

Keep your own LLM architecture (OpenAI, Anthropic Claude, Gemini, Ollama/vLLM, LangGraph, CrewAI, AutoGen, multi-agent pipelines, or RL policies) while plugging in **deterministic factory math planners + a 3D collision-free layout compiler + a save-protected, zero-focus-stealing live game bridge (FRM + SatisfactoryMCP)**.

---

## 🤖 One-Prompt Deploy With Your Own LLM Agent

Paste this prompt into Claude Code, Codex, Cursor, Antigravity, or Devin to let your agent deploy, verify, and integrate this layer automatically:

```text
Read AGENTS.md, docs/en/DEPLOYMENT.md, and docs/en/LLM_INTEGRATION.md in this repository.
1) Set up the Python environment and verify offline tests (pytest + examples/custom_llm_integration.py).
2) If Satisfactory is installed locally, run `satisfactory-ai doctor`, provision any missing mods via `setup-mods`, and run `live-test`.
3) Wire `SatisfactoryToolkit` into my existing LLM agent loop as tools.
```

---

## Key Features

1. **BYO-LLM Plugin SDK (`SatisfactoryToolkit`)**
   - Exports 12 standardized tools in `openai_tool_schemas()` (OpenAI / Ollama / vLLM), `anthropic_tool_schemas()` (Claude), and `callable_tools()` (LangGraph / CrewAI / AutoGen / Google GenAI)
   - `invoke_tool(name, args)` never leaks uncaught exceptions into an LLM loop — always returns JSON-serializable `{"ok": bool, ...}`
   - Or swap only the strategic brain via the `StrategicPlanner` protocol inside `SatisfactoryAgent`
2. **Sim-to-Real Drop-In Switching (`create_bridge`)**
   - Switch between `"mock"` (fast offline physics/power/belt simulator) and `"mcp"` (live Satisfactory 1.2+ pure HTTP API, 5–30 ms latency) in **1 line of code**
3. **Deterministic Symbolic Planners (`planners/`)**
   - `ProductionChainPlanner`: topological DAG solver, shared intermediate demand aggregation, exact machine counts, underclock speeds, MW power budget, and BOM
   - `SpatialLayoutPlanner`: 3D AABB collision checks, Splitter/Merger manifold synthesis, and 4-slot Power Pole Mk.1 daisy-chain wiring
   - `GridPathfinder`: obstacle-avoiding 2.5D A* navigation
4. **Cross-PC 5-Minute Deploy & Zero-Touch Safety (`deploy.py`, `save_guard.py`)**
   - Auto-detects Steam custom library drives (`libraryfolders.vdf`) and Epic Games Store installs; turnkey `satisfactory-ai doctor` and `satisfactory-ai setup-mods`
   - Automatically discovers and blocks access to all pre-existing user saves/blueprints on any PC, with pre/post SHA-256 integrity verification
   - **Zero OS keyboard, mouse, or window focus hijacking** (`allow_os_input=False`, minimized background HTTP API execution)

---

## Plug Into Your LLM in 10 Lines

```python
from satisfactory_ai import SatisfactoryToolkit

# Use "mock" for offline development, switch to "mcp" for live Satisfactory 1.2+
kit = SatisfactoryToolkit.from_mode("mock")

# 1) Export tool definitions for your preferred LLM framework
openai_tools = kit.openai_tool_schemas()        # OpenAI / Ollama / vLLM
claude_tools = kit.anthropic_tool_schemas()     # Anthropic Claude
python_tools = kit.callable_tools()             # LangGraph / CrewAI / AutoGen / Google GenAI

# 2) Dispatch any tool call safely (always returns JSON-serializable {"ok": bool, ...})
summary = kit.invoke_tool("get_world_summary", {"max_nearest_nodes": 5})
plan = kit.invoke_tool("plan_production_chain", {"item_id": "iron_plate", "rate_per_min": 20.0})
```

See [BYO-LLM Integration Guide (`docs/en/LLM_INTEGRATION.md`)](docs/en/LLM_INTEGRATION.md) for all 4 integration patterns and run [examples/custom_llm_integration.py](examples/custom_llm_integration.py) offline with zero API keys.

---

## Cross-PC Quickstart

```powershell
# 1. Install dependencies & initialize .env
uv sync --extra dev
Copy-Item .env.example .env

# 2. Offline verification & BYO-LLM demo (works on Windows/Linux/macOS/WSL2 without the game)
uv run satisfactory-ai plan --item smart_plating --rate 2.0 --json
uv run satisfactory-ai simulate --goal phase1_project_assembly
uv run python examples/custom_llm_integration.py

# 3. Local PC readiness check (Steam/Epic auto-detection, mods, protected saves)
uv run satisfactory-ai doctor

# 4. One-command mod provisioning (SML + FicsitRemoteMonitoring + SatisfactoryMCP)
uv run satisfactory-ai setup-mods

# 5. Zero-focus background live API actuation, strict no-cheat Tier 1 audit & SHA-256 save integrity test
uv run satisfactory-ai live-test
uv run satisfactory-ai tier1-verify
```

---

## 🔧 Phase 2b Custom C++ Plugin Handoff Spec (Full-Game Tier 0 → Phase 5 Ending Audit)

Empirical verification (`uv run satisfactory-ai tier1-verify` on Satisfactory 1.2.6 + `SatisfactoryMCP v1.2.0` + `FRM 1.5.6`, `allow_os_input=False`, `allow_cheats=False`) proved:
- **Offline Physics Simulator**: Clears all 3 Tier 1 milestones, Xeno-Zapper Hog combat, low-HP tactical retreat, threat-avoiding A\*, and Space Elevator Phase 1 with **0 cheats** (`pytest` 21/21 pass).
- **Live Background Pure HTTP API**: Building, belts, wiring, localized recipes, Miner node binding, `/getCreatures` enemy radar, and `/getStorageInv` all work at 5–30 ms — while reaching **Space Elevator Phase 5 (Game Ending) 100% cheat-free without OS input** requires extending MIT-licensed `ksooad/satisfactory-mcp` with **18 orthogonal C++ RPCs** (covering fluid pipelines `UFGPipeConnectionComponentBase`, vertical lifts, Nitrogen fracking wells, Alternate Recipe class selection, Smart Splitters, power fuse reset, 5-slot equipment/Hazmat Suit/Nobelisk, MAM/Hard Drives, Trains/Drones, and HUB/Space Elevator Phase 1–5 launches).

Because compiling an SML C++ plugin requires ~45–65 GB for VS 2022 + CSS UE 5.6 on one build machine, the complete full-game audit and C++ implementation blueprint are documented in **[Phase 2b C++ Plugin Handoff Spec (`docs/en/PHASE2B_PLUGIN_SPEC.md`)](docs/en/PHASE2B_PLUGIN_SPEC.md)** so the recipient (or their LLM agent) can pick it up immediately.

For custom Steam drives, Epic Games, and Windows Game PC + Linux/WSL2 GPU Server SSH tunneling, see [Deployment Guide (`docs/en/DEPLOYMENT.md`)](docs/en/DEPLOYMENT.md).

---

## Repository Structure

```text
SatisfactoryAI/
├── AGENTS.md                         # Autonomous deployment & integration playbook for LLM agents
├── README.md                         # Japanese landing page (default)
├── README.en.md                      # English landing page
├── data/
│   └── satisfactory_v1_core.json     # Satisfactory items/recipes/buildings/milestones catalog
├── docs/                             # Japanese docs (default)
│   └── en/                           # English docs
├── examples/
│   └── custom_llm_integration.py     # Runnable offline BYO-LLM demo (no API key required)
├── src/satisfactory_ai/
│   ├── kit.py                        # SatisfactoryToolkit (OpenAI/Anthropic/Callable facade)
│   ├── deploy.py                     # Steam/Epic auto-detection, doctor, ficsit-cli mod installer
│   ├── live_test.py                  # Background zero-focus live API & SaveFileGuard test runner
│   ├── config.py                     # .env configuration loader
│   ├── cli.py                        # `satisfactory-ai` CLI
│   ├── domain/                       # 3D geometry (spatial), entities, catalog
│   ├── bridge/                       # GameBridge, create_bridge(), Mock, FRM, MCP, SaveFileGuard
│   ├── planners/                     # Production DAG, 3D manifold layout, 2.5D A* pathfinder
│   ├── skills/                       # Bootstrap gathering/crafting, power, factory build, milestones
│   └── agent/                        # Episodic memory, StrategicPlanner protocol, orchestrator
└── tests/                            # Unit tests, deploy/SDK tests, and Phase 1 E2E test
```

---

## Testing & Linting

```powershell
uv run pytest -v
uv run ruff check src tests examples
```

---

## Documentation

- 🤖 [LLM Agent Deployment & Integration Playbook (`AGENTS.md`)](AGENTS.md)
- 🔧 [Phase 2b C++ Plugin Handoff Spec — Full Phase 5 Ending Coverage (`docs/en/PHASE2B_PLUGIN_SPEC.md`)](docs/en/PHASE2B_PLUGIN_SPEC.md) | [日本語](docs/PHASE2B_PLUGIN_SPEC.md)
- 🚀 [Cross-PC & Remote Deployment Guide (`docs/en/DEPLOYMENT.md`)](docs/en/DEPLOYMENT.md) | [日本語](docs/DEPLOYMENT.md)
- 🧠 [BYO-LLM Integration Guide (`docs/en/LLM_INTEGRATION.md`)](docs/en/LLM_INTEGRATION.md) | [日本語](docs/LLM_INTEGRATION.md)
- 🏗️ [System Architecture (`docs/en/ARCHITECTURE.md`)](docs/en/ARCHITECTURE.md) | [日本語](docs/ARCHITECTURE.md)
- 🔌 [Bridge Protocol Reference (`docs/en/BRIDGE_PROTOCOL.md`)](docs/en/BRIDGE_PROTOCOL.md) | [日本語](docs/BRIDGE_PROTOCOL.md)
- 🗺️ [Development Roadmap (`docs/en/ROADMAP.md`)](docs/en/ROADMAP.md) | [日本語](docs/ROADMAP.md)
