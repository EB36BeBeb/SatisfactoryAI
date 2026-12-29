# AGENTS.md — Autonomous Deployment & Integration Playbook for LLM Agents

> 🤖 **日本語サマリー**: このファイルは、Claude Code / Codex / Cursor / Antigravity / Devin などのコーディング・LLMエージェントが `SatisfactoryAI` を**迷わず1パスでデプロイし、独自のLLMアーキテクチャへ統合するための機械可読プレイブック**です。人間向けドキュメントは [README.md](README.md)（日本語デフォルト）および [README.en.md](README.en.md)（English）を参照してください。
>
> 🤖 **English Summary**: Machine-actionable runbook for coding/LLM agents deploying `SatisfactoryAI` on a fresh machine or wiring it into a custom LLM architecture. Human guides: [README.md](README.md) (Japanese) | [README.en.md](README.en.md) (English).

---

## 1. Deployment Decision Tree (Execute in Order)

Determine which environment you are running in and follow the matching path.

### Case A — Offline Development / Simulation / Custom LLM Integration (Windows, Linux, macOS, WSL2 — No Game Required)

1. Install Python 3.11+ dependencies:
   ```bash
   # Preferred (uv)
   uv sync --extra dev

   # Fallback (standard venv + pip)
   python -m venv .venv
   # Windows: .venv\Scripts\pip install -e ".[dev]"
   # Linux/macOS: .venv/bin/pip install -e ".[dev]"
   ```
2. Copy environment template:
   ```bash
   cp .env.example .env   # PowerShell: Copy-Item .env.example .env
   ```
3. Run offline verification (all 4 must exit `0`):
   ```bash
   uv run pytest -v
   uv run satisfactory-ai plan --item smart_plating --rate 2.0 --json
   uv run satisfactory-ai tier1-verify --skip-live
   uv run python examples/custom_llm_integration.py
   ```
4. Done. Your custom LLM can immediately develop against `SatisfactoryToolkit.from_mode("mock")`.

---

### Case B — Local Windows PC with Satisfactory 1.2+ (Steam or Epic Games Store)

1. Complete **Case A** first so the Python environment and tests are verified.
2. Run the non-destructive environment diagnostic:
   ```powershell
   uv run satisfactory-ai doctor
   ```
   Inspect the JSON output:
   - `game_install.found`: If `false`, ask the user for their Satisfactory install folder, set `SATISFACTORY_GAME_DIR=<path>` in `.env`, and re-run `uv run satisfactory-ai doctor`.
   - `mods.SML`, `mods.FicsitRemoteMonitoring`, `mods.SatisfactoryMCP`: If any is `false`, install all 3 automatically in one command:
     ```powershell
     uv run satisfactory-ai setup-mods
     ```
     (Downloads `ficsit-cli` to `tools/ficsit.exe`, installs `SML` + `FicsitRemoteMonitoring` + `SatisfactoryMCP`, and overlays `SatisfactoryMCP v1.2.0` from GitHub Release.)
   - `save_guard.protected_sessions`: Lists every pre-existing user save/blueprint session discovered automatically on this PC. Never load or alter these sessions.
3. Ensure no Satisfactory game window is currently running, then run the background live verifications:
   ```powershell
   uv run satisfactory-ai live-test       # API protocol smoke test (allow_cheats=True sandbox)
   uv run satisfactory-ai tier1-verify    # Strict no-cheat Tier 1 sim + live pure-API audit (allow_cheats=False)
   ```
   What `live-test` verifies automatically:
   - Hashes every existing save/blueprint file under `%LOCALAPPDATA%\FactoryGame\Saved\SaveGames` (SHA-256).
   - Backs up `GameUserSettings.ini`, temporarily enables FRM HTTP autostart, and restores original bytes verbatim on exit.
   - Launches Satisfactory minimized (`SW_SHOWMINNOACTIVE`) into isolated session `SatisfactoryAI_Sandbox` (zero OS keyboard/mouse/focus hijacking).
   - Verifies FRM (`127.0.0.1:8080`) + SatisfactoryMCP (`127.0.0.1:8898/mcp`) character teleport, building placement, recipe setting, power wiring, conveyor belt routing, dismantling, and post-run SHA-256 save integrity.
   - Saves report to `runs/live_connection_report.json` (`"ok": true` and `"all_untouched": true`).
4. When connecting your live custom LLM agent later, set `SATISFACTORY_BRIDGE_MODE=mcp` in `.env` (or pass `mode="mcp"` to `SatisfactoryToolkit.from_mode("mcp")`) while Satisfactory is running in a **dedicated sandbox session**.

---

### Case C — Split-Host Deployment (LLM / GPU Server on Linux / macOS / WSL2 -> Windows Game PC)

1. On the **Windows Game PC**, run **Case B** through `setup-mods` and boot Satisfactory at least once so `mcp_token.txt` is generated under `<GameDir>\FactoryGame\Mods\SatisfactoryMCP\`.
2. Keep FRM (`8080`) and SatisfactoryMCP (`8898`) bound to `127.0.0.1` on Windows (do not expose them publicly).
3. On the **LLM / GPU Server**, open an SSH local port forward:
   ```bash
   ssh -N -L 8080:127.0.0.1:8080 -L 8898:127.0.0.1:8898 <windows-user>@<windows-pc-ip>
   ```
4. Set `.env` on the **LLM / GPU Server**:
   ```dotenv
   SATISFACTORY_BRIDGE_MODE=mcp
   SATISFACTORY_FRM_HOST=127.0.0.1
   SATISFACTORY_FRM_PORT=8080
   SATISFACTORY_MCP_HOST=127.0.0.1
   SATISFACTORY_MCP_PORT=8898
   SATISFACTORY_MCP_TOKEN=<exact contents of mcp_token.txt from Windows PC>
   ```
5. Use `SatisfactoryToolkit.from_mode("mcp")` normally; `mcp_token.txt` does not need to exist locally when `SATISFACTORY_MCP_TOKEN` is set.

---

## 2. Integrating Into a Custom LLM Architecture (Exact Public API)

Public top-level exports (`src/satisfactory_ai/__init__.py`):

```python
from satisfactory_ai import (
    AgentDirective,
    AppConfig,
    GameCatalog,
    SatisfactoryAgent,
    SatisfactoryToolkit,
    StrategicPlanner,
    create_bridge,
)
```

### Pattern A — Tool-Calling Facade (`SatisfactoryToolkit`, Recommended)

Works with OpenAI, Ollama, vLLM, Anthropic Claude, LangGraph, CrewAI, AutoGen, Google GenAI, or any custom ReAct/agent loop:

```python
kit = SatisfactoryToolkit.from_mode("mock")  # Switch to "mcp" for live Satisfactory 1.2+

openai_tools    = kit.openai_tool_schemas()     # list[dict] -> OpenAI / Ollama / vLLM tools=[...]
anthropic_tools = kit.anthropic_tool_schemas()  # list[dict] -> Anthropic Claude tools=[...]
python_tools    = kit.callable_tools()          # list[Callable] -> LangGraph / CrewAI / Google GenAI

# Safe dispatcher: accepts dict or JSON string; NEVER raises uncaught exceptions; always returns {"ok": bool, ...}
result = kit.invoke_tool("get_world_summary", {"max_nearest_nodes": 6})
```

All 14 registered tool names:
1. `get_world_summary`
2. `plan_production_chain`
3. `compile_factory_layout`
4. `plan_navigation_path`
5. `move_player`
6. `place_building`
7. `set_recipe`
8. `connect_conveyor`
9. `connect_power`
10. `dismantle_building`
11. `ensure_power_capacity` *(full support in `mock`; partial in `mcp` v1.2.0 until Phase 2b `transfer_inventory`/`harvest_world` RPCs are added)*
12. `build_planned_factory` *(full support in `mock`; partial in `mcp` v1.2.0 when inventory BOM is not pre-stocked)*
13. `equip_item` *(full support in `mock`; Phase 2b `manage_equipment` RPC for live)*
14. `respond_to_threats` *(live `/getCreatures` detection + threat-avoiding A\* active; combat strike requires Phase 2b `combat_and_demolition` RPC)*

### Pattern B — Swap Only the Brain (`StrategicPlanner` Protocol)

Implement `decide(self, context: dict[str, Any]) -> AgentDirective` and inject into `SatisfactoryAgent(bridge=..., strategic_planner=...)`.

Exact keys in `context` produced by `EpisodicWorldMemory.build_llm_context()`:
- `tick: int`, `elapsed_sec: float`, `goal_milestone_id: str`
- `completed_milestones: list[str]`, `pending_milestone_chain: list[str]`
- `next_milestone: dict | None` (`id`, `name`, `cost`, `missing_items`)
- `power_grid: dict` (`total_capacity_mw`, `total_consumption_mw`, `max_demand_mw`, `is_tripped`)
- `free_resource_nodes: dict[str, int]`
- `available_stock: dict[str, int]`
- `active_factory_lines: list[dict]`
- `recent_events: list[dict]`

Supported `AgentDirective.intent` values:
`"expand_power"`, `"recover_power"`, `"build_factory"`, `"produce_and_collect"`, `"complete_milestone"`.

### Pattern C — Non-Python Agents (TypeScript / Go / Rust / n8n)

- **Deterministic Planner CLI**: `satisfactory-ai plan --item <item_id> --rate <float> --json` emits `{"production_plan": ..., "layout_plan": ...}` to `stdout`.
- **Direct Live HTTP APIs**:
  - Read (FRM): `GET http://127.0.0.1:8080/{getPlayer,getFactory,getExtractor,getGenerators,getPower,getResourceNode,getSchematics,getSessionInfo}`
  - Actuate (SatisfactoryMCP): `POST http://127.0.0.1:8898/mcp` with `Authorization: Bearer <token>`, JSON-RPC 2.0 `initialize` -> `tools/list` / `tools/call`.

---

## 3. Hard Safety & Protocol Invariants (Do Not Violate)

1. **Zero-Touch Save Protection**: Never load, overwrite, or disable `SaveFileGuard` on existing user saves. Live sessions must use an isolated `SatisfactoryAI_*` session name. Additional protected keywords can be added via `SATISFACTORY_PROTECTED_SESSIONS=SessionA,SessionB`.
2. **Zero OS Input Hijacking**: Keep `FrmLiveGameBridge(allow_os_input=False)` (default). Never send `SendInput` / `SetForegroundWindow` during background runs; use `McpLiveGameBridge` HTTP JSON-RPC.
3. **Coordinate Units**:
   - `satisfactory_ai.domain` (`Vec3`, `Transform`, `AABB3D`) and `SatisfactoryMCP` v1.1.0 operate in **meters (`m`)**.
   - Raw `FicsitRemoteMonitoring` JSON uses Unreal **centimeters (`cm`)** (`1 m = 100 cm`). `FrmLiveGameBridge` converts to meters automatically.
4. **SatisfactoryMCP v1.1.0 `build` Quirk**:
   - When calling raw MCP `build` for actual construction, **omit `"dry_run"`** (do **NOT** send `"dry_run": false`, which triggers dry-run behavior in v1.1.0). Always verify `"built" in payload` and `not payload.get("dryRun")`. `McpLiveGameBridge.place_building()` already enforces this.
5. **Unreal KillZ & Terrain Probing**:
   - Unreal KillZ is `-20.0 m`. Always query `get_ground_z` before teleporting or placing structures and reject spots with `gz <= -15.0 m`.
6. **Localized UI (`set_recipe`)**:
   - `build` and `give_item` resolve Unreal `Desc_*_C` class names (locale-independent).
   - `set_recipe` matches localized product display names; `ITEM_DISPLAY_CANDIDATES` in `src/satisfactory_ai/bridge/mcp_bridge.py` includes Japanese, English, and Korean out of the box. Add localized strings there if targeting another game UI language.

---

## 4. Key File Map

- `src/satisfactory_ai/kit.py` — `SatisfactoryToolkit` (OpenAI/Anthropic/Callable schemas + safe dispatcher)
- `src/satisfactory_ai/deploy.py` — Steam/Epic auto-detection, `run_doctor()`, `setup_mods()`
- `src/satisfactory_ai/bridge/__init__.py` — `create_bridge(mode="mock"|"mcp"|"frm"|"sml")`
- `src/satisfactory_ai/bridge/save_guard.py` — SHA-256 `SaveFileGuard` & dynamic session discovery
- `src/satisfactory_ai/bridge/mcp_bridge.py` — Pure HTTP JSON-RPC actuation bridge (`SatisfactoryMCP`)
- `src/satisfactory_ai/bridge/frm_bridge.py` — Live telemetry HTTP bridge (`FicsitRemoteMonitoring`)
- `src/satisfactory_ai/planners/` — `ProductionChainPlanner`, `SpatialLayoutPlanner`, `GridPathfinder`
- `src/satisfactory_ai/skills/library.py` — `SkillLibrary`
- `examples/custom_llm_integration.py` — Runnable offline BYO-LLM demo (Patterns A & B)
- `docs/DEPLOYMENT.md` / `docs/en/DEPLOYMENT.md` — Full deployment guide (JA / EN)
- `docs/LLM_INTEGRATION.md` / `docs/en/LLM_INTEGRATION.md` — Full BYO-LLM guide (JA / EN)
- `docs/PHASE2B_PLUGIN_SPEC.md` / `docs/en/PHASE2B_PLUGIN_SPEC.md` — Complete Phase 2b C++ plugin handoff spec covering Tier 0 → Space Elevator Phase 5 Ending (JA / EN)

---

## 5. Phase 2b C++ Plugin Handoff (For Agents on a Build Machine with VS 2022 + CSS UE 5.6)

`SatisfactoryMCP v1.2.0` (`ksooad/satisfactory-mcp`, MIT) covers native hologram building, conveyor belts, power wiring, localized recipes, and Miner node binding (`resource_node(fix_miner=True)`), **but does NOT expose non-cheat pure-API RPCs for physical walking, harvesting, hand-crafting, fuel/storage transfer, multi-slot equipment/combat, HUB/Space Elevator delivery, fluid pipelines (`UFGPipeConnectionComponentBase`), vertical lifts, alternate recipe class matching, Smart Splitters, power fuse reset, MAM/Hard Drives, or Train/Drone configuration**.

If you are running on a Windows build machine with ~45–65 GB free disk space (VS 2022 C++ + CSS UE 5.6 + SML 3.12 Starter Project):
1. Read `docs/en/PHASE2B_PLUGIN_SPEC.md` (or Japanese `docs/PHASE2B_PLUGIN_SPEC.md`) for the complete **18-RPC blueprint (P0 Early Game [7] → P1 Fluids/Logistics [6] → P2 Endgame Trains/Drones/Nuclear/Quantum Phase 5 [5])** and SML 3.12 header-drift reflection guardrails.
2. Fork `https://github.com/ksooad/satisfactory-mcp`, implement P0 first in `Source/SatisfactoryMCP/Private/McpTools.cpp`, package with `RunUAT.bat PackagePlugin -DLCName=SatisfactoryMCP -clientconfig=Shipping -platform=Win64 -nocompileeditor`, and wire the new RPCs into `src/satisfactory_ai/bridge/mcp_bridge.py`.
3. Verify end-to-end no-cheat clear via `uv run satisfactory-ai tier1-verify`.
