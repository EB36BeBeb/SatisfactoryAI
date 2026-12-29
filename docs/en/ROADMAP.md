> 🌐 **Language / 言語**: [日本語 (デフォルト)](../ROADMAP.md) | **English** | [🤖 AGENTS.md (For LLM Agents)](../../AGENTS.md)

# SatisfactoryAI Development Roadmap

---

## Phase 1: Core Architecture & Offline Autonomous Play Foundation (Completed)

- [x] Python 3.11+ / `uv` project layout and `satisfactory-ai` CLI
- [x] Satisfactory 3D spatial domain (`Vec3`, `Transform`, `AABB3D`, UE `cm` conversion) and core catalog
- [x] `GameBridge` protocol and tick-based offline simulator (`MockSatisfactoryBridge`)
- [x] Topological DAG `ProductionChainPlanner`, 3D manifold/pole `SpatialLayoutPlanner`, and 2.5D A* `GridPathfinder`
- [x] Mid-level skills: bootstrap gathering/crafting, power expansion/fuse recovery, factory line build, milestone launch
- [x] Empty world → Space Elevator Phase 1 (`50x Smart Plating`) full autonomous E2E verification

---

## Phase 2a: Live Satisfactory 1.2+ Pure-API Bridge & BYO-LLM SDK (Completed & Verified)

- [x] One-command `SML` + `FicsitRemoteMonitoring` + `SatisfactoryMCP` provisioning via `ficsit-cli` (`satisfactory-ai setup-mods`)
- [x] Dynamic session discovery + SHA-256 `SaveFileGuard` and minimized background `live-test` (zero OS input hijacking)
- [x] Verified 5–30 ms live actuation via `McpLiveGameBridge` + `FrmLiveGameBridge` (character teleport, building placement, multi-locale recipe setting, power wiring, conveyor belt routing, dismantling)
- [x] Cross-PC Steam custom-drive / Epic Games auto-detection (`deploy.py`, `satisfactory-ai doctor`) and split-host SSH tunnel support
- [x] Automatic `SatisfactoryMCP v1.2.0` overlay (`resource_node(fix_miner=True)`, `wire_chain`), FRM `/getCreatures` & `/getStorageInv` telemetry, threat-avoiding A\*, combat/tactical retreat skills, and strict no-cheat Tier 1 verification (`satisfactory-ai tier1-verify`)
- [x] Vendor-agnostic `SatisfactoryToolkit` (14 tools), `plan --json`, offline example, `AGENTS.md`, JA/EN docs, and full-game Phase 2b handoff spec

---

## Phase 2b: SML C++ Plugin Extension — Complete Tier 0 → Phase 5 Ending Coverage (Handoff Ready)

> See **[Phase 2b C++ Plugin Handoff Spec (`docs/en/PHASE2B_PLUGIN_SPEC.md`)](PHASE2B_PLUGIN_SPEC.md)** for the full 115-NativeClass audit, SML 3.12 header-drift guardrails, and 18-RPC implementation blueprint.

- [ ] **P0 (Early Game → Phase 1 / 7 RPCs)**: `player_move`, `harvest_world`, `hand_craft`, `transfer_inventory`, `manage_equipment`, `combat_and_demolition`, `hub_and_elevator`
- [ ] **P1 (Mid-Game Fluids, Lifts & Smart Logistics / 6 RPCs)**: `build_pipeline` (`UFGPipeConnectionComponentBase` support), `build_lift_or_hypertube`, `claim_extractor_site` (incl. Nitrogen fracking wells), `configure_machine` (exact Alternate Recipe class, clock speed, Somersloop), `configure_smart_splitter`, `power_circuit_control` (`ResetFuse`)
- [ ] **P2 (Late-Game MAM, Trains, Drones & Quantum Phase 5 / 5 RPCs)**: `mam_and_hard_drive`, `awesome_shop_and_depot`, `build_railway_and_consist` (`Load`/`Unload` toggle), `configure_drone_and_truck`, `configure_portal_and_blueprint`

---

## Phase 3: 3D Terrain Adaptation, Foundation Grids & Fluid Pipelines

1. **World-Grid Foundation Paving Skill**: Automatically lay `8m x 8m` concrete foundation decks over uneven terrain before factory placement.
2. **3D Spline Belts & Conveyor Lifts**: Multi-level routing respecting slope and curvature constraints.
3. **Fluid & Pipeline Planner**: Flow (`m³/min`) and head-lift budgeting for Water Extractors, Coal Generators, and Refineries.

---

## Phase 4: Late-Game Logistics, Alternate Recipe Optimization & Trains/Drones

1. **Full Official `Docs.json` Importer**: Automatically ingest Tiers 0–9 items, buildings, and Alternate Recipes from `CommunityResources/Docs/Docs.json`.
2. **LP / MILP Alternate Recipe Solver**: Handle byproduct feedback loops (Heavy Oil Residue, Recycled Plastic/Rubber, Aluminum water loops).
3. **Long-Range Transport Networks**: Automated tractor/truck routes, railway signaling/timetables, and drone fuel distribution.

---

## Phase 5: Exploration, Combat, Hard Drive Recovery & Live Dashboard

1. **Autonomous Exploration & Survival**: Creature avoidance, healing, Crash Site Hard Drive recovery, and MAM research.
2. **Real-Time Web Control Dashboard**: Visualize LLM reasoning traces, 2D/3D factory blueprints, and live power/throughput telemetry.
