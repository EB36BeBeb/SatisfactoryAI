> 🌐 **Language / 言語**: [日本語 (デフォルト)](../PHASE2B_PLUGIN_SPEC.md) | **English** | [🤖 AGENTS.md (For LLM Agents)](../../AGENTS.md)

# Phase 2b Custom C++ Plugin Handoff Specification (Tier 0 → Space Elevator Phase 5 Ending — Complete Equipment Coverage)

This specification documents the exact SML 3.12+ C++ plugin extensions (forking MIT-licensed `ksooad/satisfactory-mcp` v1.2.0) required to play Satisfactory 1.2+ **100% cheat-free, 100% pure background HTTP API (zero OS keyboard/mouse hijacking)** from **Tier 0 all the way through Space Elevator Phase 5 (Game Ending)**.

---

## 1. Handoff Context & Verified Baseline

### Why This Task Is Handed Off
- Compiling an SML 3.12.x C++ plugin (`.dll`) requires **~45–65 GB of free disk space and a Windows C++ build toolchain** on one build machine (Visual Studio 2022 C++, CSS Custom Unreal Engine 5.6 prebuilt editor binary, and the SML 3.12 Starter Project).
- The originating PC lacks disk/compute headroom for the Unreal Engine toolchain, so the entire **Python Neuro-Symbolic AI core, BYO-LLM SDK (`SatisfactoryToolkit`), threat-avoiding navigation & combat skills, live verification harness, and complete Phase 5 C++ RPC audit** have been prepared for handoff.
- **Key Deployment Advantage**: Only the single build PC needs Unreal Engine. Once packaged into a **~2–5 MB `SatisfactoryMCP-Windows.zip`** GitHub Release, every downstream user PC installs it in one command via `uv run satisfactory-ai setup-mods` with zero C++/UE dependencies.

### Empirical Baseline Verified via `uv run satisfactory-ai tier1-verify`

| Area | Status | Empirical Evidence |
| :--- | :---: | :--- |
| **Offline Physics Simulator (`MockSatisfactoryBridge`)** | **100% Verified** | Clears all 3 Tier 1 milestones (`Base Building`, `Logistics`, `Field Research`), neutralizes node-guarding Hogs with `Xeno-Zapper`, passes low-HP tactical retreat + threat-avoiding A\*, and clears Space Elevator Phase 1 with **0 cheats** (`pytest` 21/21 pass). |
| **Live Factory Build, Belts, Wiring, Recipes, Miner Claim** | **Verified Live** | `SatisfactoryMCP v1.2.0` (30 tools, `resource_node(fix_miner=True)` & `wire_chain` live) + `FRM 1.5.6` verified at 5–30 ms background HTTP latency. |
| **Live Creature Radar, Storage Buffers, Save Protection** | **Verified Live** | FRM `/getCreatures` and `/getStorageInv` implemented; `SaveFileGuard` verified 130/130 existing user saves SHA-256 untouched with `os_input_used: false`. |
| **Live Strict No-Cheat (`allow_cheats=False`) Clear** | **Blocked on Phase 2b C++ RPCs** | Vanilla `?skipOnboarding` spawns the Pioneer with only **`1x Xeno-Zapper`** (`0` building materials). The native hologram honestly rejects construction with `FGCDUnaffordable`, proving cheat-free bootstrap, walking, fueling, combat, and HUB/Elevator RPCs are required. |

---

## 2. Full-Game Audit: Why 6 Basic Tier-1 RPCs Are NOT Enough to Reach the Phase 5 Ending (9 Concrete Blockers)

We audited all **115 `NativeClass` groups / 547 buildables / 872 recipes / 574 schematics / 17 equipment items / 8 vehicles** from Satisfactory 1.2 (`CL-588266`) official `CommunityResources/Docs/en-US.json` against all **3,313 lines of `ksooad/satisfactory-mcp` v1.2.0 `McpTools.cpp`**, revealing **9 concrete blockers** between Tier 1 and the Space Elevator Phase 5 Ending:

| # | Blocked Game Stage | Affected Classes (`Docs/en-US.json`) | Exact Defect / Missing Capability in `SatisfactoryMCP v1.2.0` (`McpTools.cpp`) |
| :-: | :--- | :--- | :--- |
| **1** | **Tier 3 Coal Power → Tier 9 Quantum (ALL Fluids)** | `Pipeline Mk.1/2`, `PipelinePump Mk.1/2`, `Valve`, `FluidBuffer`, `PipelineJunction`, `WaterPump`, `OilPump`, `Refinery`, `Packager`, `Blender`, `Coal/Fuel/Nuclear Generator`, `Converter`, `QuantumEncoder` | **`McpTools.cpp:1831` (`ToolBuildBelt`) and `1629` (`ToolBuild` snapping) query ONLY `UFGFactoryConnectionComponent` (solid belts) and completely ignore `UFGPipeConnectionComponentBase`.** Piping fluids, snapping Pipeline Pumps/Valves, inspecting fluid sockets, and flushing clogged pipes all fail. |
| **2** | **Tier 3 Water / Tier 5 Oil / Tier 6 Geothermal / Tier 8 Nitrogen Gas** | `Build_WaterPump_C`, `Build_OilPump_C`, `Build_GeneratorGeoThermal_C`, `Build_FrackingSmasher_C`, `Build_FrackingExtractor_C` | **`McpTools.cpp:1313` (`ToolResourceNode`) casts strictly to `Cast<AFGResourceNode>(N)`, which REJECTS `AFGResourceNodeFrackingCore` and `AFGResourceNodeFrackingSatellite`** (Nitrogen Gas wells inherit from `AFGResourceNodeBase`, NOT `AFGResourceNode`!). `Water Extractor` requires `AFGWaterVolume` water-surface placement. |
| **3** | **Multi-Floor Megafactories & Cliffs (All Tiers)** | `Build_ConveyorLiftMk1_C`–`Mk6_C`, `Build_PipeHyper_C` | `AFGConveyorLiftHologram` requires a 2-endpoint vertical hologram placement pass unsupported by single-point `ToolBuild` or horizontal `ToolBuildBelt`. |
| **4** | **Tier 5 Alternate Recipes / Tier 7 Aluminum / Tier 8–9 Quantum Machines** | `Build_HadronCollider_C` (Particle Accelerator), `Build_Converter_C`, `Build_QuantumEncoder_C` + all Alternate Recipes | `AFGBuildableManufacturerVariablePower` inherits from `AFGBuildableManufacturer` so `SetRecipe` works, **BUT `McpTools.cpp:473` (`ToolSetRecipe`) matches only by localized product name**, making it impossible to pick **Alternate Recipes** sharing the same output item (e.g., *Pure Iron Ingot*, *Diluted Fuel*, *Recycled Plastic*, *Sloppy Alumina*). Also lacks **Clock Speed (`SetPendingPotential`: 1%–250%), Power Shards, and Somersloop 2x Production Boost**. |
| **5** | **Tier 5 Oil → Tier 9 Byproduct Deadlock Prevention** | `Build_ConveyorAttachmentSplitterSmart_C`, `Programmable`, `PriorityMerger`, `Build_Valve_C`, `Build_ResourceSink_C` | Multi-output loops (Oil Polymer Resin/HOR, Aluminum Water/Silica, Quantum Dark Matter Residue) permanently stall if any secondary output backs up. Requires **`Smart Splitter` `Overflow` → `AWESOME Sink` rule config** and **`Valve` flow limit (`0–600 m³/min`)**. |
| **6** | **All 4 Progression Subsystems (Required for Ending)** | `Build_TradingPost_C` (HUB), `Build_SpaceElevator_C`, `Build_Mam_C` (MAM), `AFGDropPod` (Hard Drives), `Build_ResourceSinkShop_C` (AWESOME Shop) | HUB alone stops at Tier 2. Beating the game requires: **Space Elevator Phase 1–5 Seal & Send (`StepPhase`)**, **MAM Research Trees** (Caterium/Smart Splitters, Sulfur/Nobelisk/Ammo, Mycelia/Filters, Alien Tech/Dimensional Depot/Somersloop), **Crash Site opening & Hard Drive scanning**, and **AWESOME Shop unlocks**. |
| **7** | **Power Grid Fuse Recovery (All Tiers, Crucial in Tier 8–9)** | `UFGPowerCircuit`, `Build_PowerSwitch_C`, `Build_PriorityPowerSwitch_C` | Variable-power endgame machines (`Particle Accelerator`, `Quantum Encoder`) cause transient power spikes; without **`UFGPowerCircuit::ResetFuse`**, a single fuse trip halts the world forever. |
| **8** | **Map-Wide Long-Range Logistics (1–3.5 km to Bauxite / Uranium / SAM / Nitrogen)** | `Build_RailroadTrack_C`, `Build_TrainStation_C`, `Build_TrainDockingStation_C` / `Liquid`, `Build_DroneStation_C`, `Build_TruckStation_C` | `v1.2.0` has train timetables only, missing **railroad spline laying, Block/Path signals, Locomotive/Freight Car spawning, `Freight Platform` `Load` ↔ `Unload` toggle (`SetIsInLoadMode` — defaults to `Load` so trains never unload!), and `Drone Port` pairing (`SetPairedStation`)**. |
| **9** | **All 5 Equipment Slots, Radiation/Gas Survival, Demolition & Ranged Combat** | 17 equipment items across `ES_ARMS`, `ES_BACK`, `ES_BODY`, `ES_HEAD`, `ES_LEGS`: `Xeno-Basher`, `Rebar Gun`, `Rifle`, `Chainsaw`, `Nobelisk Detonator`, `Gas Mask`, `Hazmat Suit`, `Blade Runners`, `Jetpack`, `Hoverpack`, `Inhaler` | **Tier 8 Uranium/Plutonium radiation kills the Pioneer in seconds unless `Hazmat Suit` is equipped in `ES_BODY`** (with Iodine-Infused Filters in inventory). Cracked boulders (`AFGDestructibleActor`) blocking pure SAM/Caterium/Quartz nodes require **Nobelisk demolition**. Hatchers/Alpha Spitters require **ranged fire + healing**. |

---

## 3. Complete 18-RPC Implementation Blueprint (Zero-Cheat Coverage Through Phase 5 Ending)

Adding these **18 orthogonal RPCs** on top of `ksooad/satisfactory-mcp` v1.2.0's existing 30 tools covers 100% of Satisfactory 1.2 without cheats, organized into 3 incremental milestones (**P0 → P1 → P2**):

### Milestone P0: Early Game — Tier 0 through Space Elevator Phase 1 (7 RPCs, ~600 LOC C++)

| # | RPC Tool Name | Key Parameters | Unreal C++ Target & Zero-Cheat Validation Rules |
| :-: | :--- | :--- | :--- |
| 1 | `player_move` | `mode` (`walk`/`jetpack_fly`/`hover`/`parachute_glide`/`zipline`/`stop`/`jump`), `x, y, z`, `tolerance_m`, `timeout_sec`, `hover_z`, `wire_target_x/y/z` | Tick-driven `AFGCharacterPlayer::AddMovementInput` + `SetControlRotation` + `Jump()`, unified with **Jetpack pulse thrust & landing flare (`mIsThrusting`), Hoverpack 3D flight/crouch descent (with `100 MW` grid headroom guard), Parachute mid-air deploy/detach (`mIsDeployed`), and Zipline power-cable riding (`Equip_Zipline_C::mWantToGrab`)**. |
| 2 | `harvest_world` | `mode` (`node`/`foliage`/`pickup`/`chainsaw`/`deploy_portable_miner`/`loot_portable_miner`/`pickup_portable_miner`), `x, y, z`, `radius_m`, `count`, `chainsaw_aoe` | Enforce proximity (`<= 8 m`), then run legitimate `AFGResourceNode` hand-mining, foliage gathering, ground/crate loot, Chainsaw clearing (`mIsAOEOn` single/AoE toggle + `Solid Biofuel`), AND **Portable Miner (`AFGPortableMiner` / `Equip_PortableMinerDispenser_C`, which is NOT an `AFGBuildable`!) deployment, 100-ore looting, and pickup back into inventory**. |
| 3 | `hand_craft` | `recipe_class`, `count` | Verify HUB / `Build_WorkBench_C` / `Build_Workshop_C` within `10 m`; verify unlocked `UFGRecipe`; deduct exact ingredients from player `UFGInventoryComponent` and add products. |
| 4 | `transfer_inventory` | `direction` (`to_building`/`from_building`), `x, y, z`, `radius_m`, `slot_kind` (`fuel`/`input`/`output`/`potential`/`boost`), `item_class`, `count` | Enumerate building `GetComponents<UFGInventoryComponent>()` via reflection to handle **Biomass/Coal/Nuclear fuel loading, Storage Container withdrawal, and Power Shard (`potential`) / Somersloop (`boost`) insertion**. |
| 5 | `manage_equipment` | `action` (`equip`/`unequip`/`select_hand_slot`/`set_jetpack_fuel`/`set_ammo`/`reload`/`consume_heal`/`scan`/`deploy_cart`), `slot` (`arms`/`back`/`body`/`head`/`legs`), `hand_slot_index`, `item_class`, `fuel_or_ammo_class`, `scan_target` | Full 5-slot `EEquipmentSlot` control (up to 6 `ES_ARMS` hand slots worn simultaneously with `HEAD`/`BODY`/`BACK`/`LEGS`), **Jetpack 6-fuel selector (`mSelectedFuelType`)**, **weapon/Nobelisk ammo switcher (`SetDesiredAmmoClass`)**, reload, consumable healing, **`Object Scanner` (`Equip_ObjectScanner_C`) & built-in `Resource Scanner` (`V`)**, and Factory Cart deploy/pickup. |
| 6 | `combat_and_demolition` | `mode` (`melee`/`ranged`/`nobelisk_throw`/`nobelisk_detonate`), `target_x, target_y, target_z`, `target_id`, `throw_charge` (`0.0–1.0`) | Enforce equipped weapon range (`<= 4.5 m` melee; LOS raycast + consume 1 selected ammo for Rebar/Rifle) and apply `ApplyDamage` to `AFGCreature`. Two-step Nobelisk **throw (`mMinThrowForce..mMaxThrowForce`) → detonate (`mDispensedProjectiles`)** (or `Explosive Rebar`) destroys `AFGDestructibleActor` boulders/gas pillars. |
| 7 | `hub_and_elevator` | `action` (`hub_select`/`hub_pay_and_launch`/`elevator_pay`/`elevator_send`), `schematic_class` | `AFGSchematicManager` Tier 0–9 selection, inventory item deduction & `LaunchShip`; `AFGBuildableSpaceElevator` **Phase 1–5 delivery & Ending Rocket Launch (`StepPhase`)**. |

### Milestone P1: Mid-Game — Fluids, Vertical Lifts, Clocking & Smart Logistics (6 RPCs + 2 Patches, ~650 LOC C++)

| # | RPC Tool Name | Key Parameters | Unreal C++ Target & Required Fixes |
| :-: | :--- | :--- | :--- |
| 8 | `build_pipeline` | `from_x/y/z`, `to_x/y/z`, `query` (`Desc_Pipeline_C`/`Mk2`), `mode`, `via`, `flush` | Snap `UFGPipeConnectionComponentBase` ports via `AFGPipelineHologram`. **Also patch `get_machine_status` to emit fluid sockets and `ToolBuild:1629` attachment snapping to check `UFGPipeConnectionComponentBase`** (unlocks Pipeline Pumps & Valves). `flush=true` purges pipe networks. |
| 9 | `build_lift_or_hypertube` | `kind` (`lift`/`hypertube`), `from_x/y/z`, `to_x/y/z`, `query`, `reverse` | 2-endpoint hologram placement for `Conveyor Lift Mk.1–Mk.6` (`AFGConveyorLiftHologram`) and `Hypertube`. |
| 10 | `claim_extractor_site` | `kind` (`miner`/`oil`/`water`/`geothermal`/`fracking_core`/`fracking_satellite`), `x, y, z`, `radius_m` | Generalize `resource_node` to `AFGResourceNodeBase` so `Water Extractor` (`AFGWaterVolume`), `Oil Extractor`, `Geothermal Generator`, and **Nitrogen Gas `AFGResourceNodeFrackingCore` / `Satellite`** all bind cleanly. |
| 11 | `configure_machine` | `x, y, z`, `radius_m`, `recipe_class`, `clock_speed` (`0.01–2.50`), `standby`, `valve_flow_limit` | **Exact `Recipe_*_C` class matching (fixes Alternate Recipe ambiguity)**, `SetPendingPotential` clock speed, standby toggle, and `Build_Valve_C` flow limit (`0–600 m³/min`). |
| 12 | `configure_smart_splitter` | `x, y, z`, `radius_m`, `left_rule`, `center_rule`, `right_rule`, `priority_order` | Configure `AFGBuildableSplitterSmart` (Smart/Programmable Splitter) `ItemClass`/`Any`/`AnyUndefined`/`Overflow` rules + `Priority Merger` priorities. |
| 13 | `power_circuit_control` | `action` (`reset_fuse`/`toggle_switch`/`set_priority_group`), `x, y, z`, `group`, `enabled` | `UFGPowerCircuit::ResetFuse()` outage recovery + `Power Switch` / `Priority Power Switch` control. |

### Milestone P2: Late-Game — MAM, AWESOME Shop, Trains, Drones & Portals (5 RPCs, ~550 LOC C++)

| # | RPC Tool Name | Key Parameters | Unreal C++ Target |
| :-: | :--- | :--- | :--- |
| 14 | `mam_and_hard_drive` | `action` (`research_node`/`open_drop_pod`/`scan_drive`/`claim_reward`), `tree_or_schematic`, `reward_index`, `x, y, z` | `AFGResearchManager` MAM tree unlocks (deducting real ingredients), `AFGDropPod` legitimate Crash Site unlock, and Hard Drive scan/reward selection (`0`/`1`/reroll). |
| 15 | `awesome_shop_and_depot` | `action` (`print_coupons`/`buy_schematic`/`depot_withdraw`), `schematic_class`, `item_class`, `count` | `AFGResourceSinkSubsystem` coupon printing & shop purchases + `FGCentralStorageContainer` (Dimensional Depot) withdrawal. |
| 16 | `build_railway_and_consist` | `action` (`lay_track`/`place_signal`/`spawn_train`/`set_platform_mode`), `from_x/y/z`, `to_x/y/z`, `load_mode` (`load`/`unload`), `wagons` | `AFGRailroadTrackHologram` track splines, Block/Path signals, Locomotive/Freight Car placement (deducting real BOM), and **`AFGBuildableTrainPlatformCargo::SetIsInLoadMode`** (`Load` ↔ `Unload`). |
| 17 | `configure_drone_and_truck` | `action` (`spawn_drone`/`pair_drone_ports`/`set_truck_station_mode`), `home_port`, `target_port`, `load_mode` | `AFGBuildableDroneStation` drone spawning, station naming & pairing (`SetPairedStation`), plus Truck Station `Load`/`Unload` toggle. |
| 18 | `configure_portal_and_blueprint` | `action` (`link_portal`/`build_blueprint`), `main_portal`, `satellite_portal`, `blueprint_name`, `x, y, z`, `yaw` | Tier 9 `Main Portal` ↔ `Satellite Portal` linking and `AFGBlueprintHologram` `.sbp` blueprint construction (deducting full BOM). |

### 3.5 Complete 18-Equipment & Active Tool Mechanics Matrix (Audited Against `Docs/en-US.json`)

In Satisfactory 1.0/1.2, the Pioneer wears **`ES_HEAD`, `ES_BODY`, `ES_BACK`, `ES_LEGS`, and up to 6 `ES_ARMS` hand slots simultaneously**. Beyond simply placing an item into a slot, every active traversal/utility mechanic is mapped below:

| Slot | Equipment / Tool (`Equip_*_C`) | Fuel / Ammo / Filter Dependency | Operating RPC & Active Mechanics |
| :--- | :--- | :--- | :--- |
| **`ES_BACK`** *(1 active)* | **Jetpack** (`Equip_JetPack_C`) | 6 selectable fuels (`JFP_*`): `Solid Biofuel`, `Liquid Biofuel`, `Fuel`, `Turbofuel`, `Rocket Fuel`, `Ionized Fuel` | `manage_equipment(set_jetpack_fuel)` sets `mSelectedFuelType`; `player_move(mode="jetpack_fly")` executes pulsed thrust climb, gap crossing, and landing flare (`mCurrentFuel`). |
| **`ES_BACK`** | **Hoverpack** (`Equip_HoverPack_C`) | **100 MW** wireless power draw from nearby poles/rails (`mHasConnection`) | `player_move(mode="hover", hover_z=...)` for 3D hover, crouch descent, and slow-fall; verifies `>= 100 MW` grid headroom before activating to prevent fuse trips. |
| **`ES_BACK`** | **Parachute** (`Equip_Parachute_C`) | None (reusable in 1.0+) | `player_move(mode="parachute_glide")` triggers mid-air `mIsDeployed` glide across canyons and safe detachment prior to Jetpack unlock. |
| **`ES_LEGS`** | **Blade Runners** (`Equip_JumpingStilts_C`) | None (passive) | `manage_equipment(equip, slot="legs")` — faster sprint, higher jump, reduced fall damage; worn simultaneously with Jetpack/Hoverpack & Hazmat Suit. |
| **`ES_HEAD`** | **Gas Mask** (`Equip_GasMask_C`) | `Desc_Filter_C` (Gas Filters) | `manage_equipment(equip, slot="head")` — auto-consumes filters from inventory inside poison gas clouds. |
| **`ES_BODY`** | **Hazmat Suit** (`Equip_HazmatSuit_C`) | `Desc_HazmatFilter_C` (Iodine-Infused Filters) | `manage_equipment(equip, slot="body")` — mandatory for Tier 8 Uranium/Plutonium radiation survival; auto-consumes filters. |
| **`ES_ARMS`** *(up to 6)* | **Zipline** (`Equip_Zipline_C`) | None | `player_move(mode="zipline")` engages `mWantToGrab` onto overhead `AFGBuildableWire` (Power Lines / Power Towers) for rapid canyon traversal. |
| **`ES_ARMS`** | **Portable Miner** (`Equip_PortableMinerDispenser_C`) | None *(NOT an `AFGBuildable` — `ToolBuild` cannot place it!)* | `harvest_world(deploy_portable_miner / loot_portable_miner / pickup_portable_miner)` deploys `AFGPortableMiner` onto ore nodes, collects 100-ore stacks, and retrieves it for `Miner Mk.1/2/3` crafting. |
| **`ES_ARMS`** | **Object Scanner** (`Equip_ObjectScanner_C`) + Built-in **Resource Scanner (`V`)** | None | `manage_equipment(action="scan")` cycles scan target (Hard Drives/Crash Sites, Power Slugs, Mercer Spheres, Somersloops, Berries/Nuts/Mushrooms, Ore Nodes) and reads `mClosestObject` (`250 m` range, angle & distance). |
| **`ES_ARMS`** | **Chainsaw** (`Equip_Chainsaw_C`) | `Solid Biofuel` (`mEnergyStored`) | `harvest_world(mode="chainsaw", chainsaw_aoe=true/false)` toggles `mIsAOEOn` (single tree vs AoE clear so healing berry bushes aren't destroyed). |
| **`ES_ARMS`** | **Xeno-Zapper** / **Xeno-Basher** (`Equip_ShockShank_C` / `Equip_StunSpear_C`) | None | `combat_and_demolition(mode="melee")` 2-swing combo within weapon reach. |
| **`ES_ARMS`** | **Rebar Gun** (`Equip_RebarGun_Projectile_C`) | 4 ammos: `Iron`, `Stun`, `Shatter`, **`Explosive Rebar`** | `manage_equipment(set_ammo / reload)` + `combat_and_demolition(mode="ranged")`. `Explosive Rebar` also destroys cracked boulders/gas pillars at range. |
| **`ES_ARMS`** | **Rifle** (`Equip_Rifle_C`) | 3 ammos: `Rifle Ammo`, **`Homing Rifle Ammo`**, `Turbo Ammo` | `manage_equipment(set_ammo / reload)` + `combat_and_demolition(mode="ranged")`. `Homing Rifle Ammo` auto-tracks flying Hatcher swarms. |
| **`ES_ARMS`** | **Nobelisk Detonator** (`Equip_NobeliskDetonator_C`) | 5 ammos: `Nobelisk`, `Pulse`, `Cluster`, `Gas`, `Nuke` | Two-step `combat_and_demolition(mode="nobelisk_throw", throw_charge=...)` → `nobelisk_detonate` demolishes `AFGDestructibleActor` boulders/gas pillars & hostile groups. |
| **`ES_ARMS`** | **Healing Consumables** (`Equip_MedKit_C` / `BP_ConsumeableEquipment_C`) | `Medicinal Inhaler` (full HP), `Bacon Agaric`, `Paleberry`, `Beryl Nut` | `manage_equipment(action="consume_heal", item_class=...)` restores player HP. |
| **`ES_ARMS`** | **Factory Cart** (`Equip_GolfCartDispenser_C`) | None (zero fuel) | `manage_equipment(action="deploy_cart")` deploys/retrieves personal cart on foundations. |

---

## 4. Mandatory SML 3.12 C++ Safety Guardrails (Preventing Runtime Crashes)

Confirmed directly from `ksooad/satisfactory-mcp v1.2.0` source analysis:
1. **Header-Drift `ACCESS_VIOLATION` Guard**: Public SML 3.12 headers have slight vtable offset drift against shipped Satisfactory 1.2 binaries on subclasses like `AFGBuildableStorage`, `AFGBuildableGeneratorFuel`, and `IFGDismantleInterface`. **Always** enumerate components (`GetComponents<UFGInventoryComponent>()`) and invoke `UFunction*` via `FindFunction(...)` + `ProcessEvent(...)` rather than calling drifted subclass virtuals directly.
2. **GameThread Marshalling**: Execute every `UWorld` / `AActor` / inventory operation inside `RunOnGameThread([&]() { ... })`.
3. **Zero-Cheat Integrity**: Validate proximity, inventory deduction, unlocked recipes/schematics, and ammo consumption inside every RPC so `McpLiveGameBridge(allow_cheats=False)` remains 100% legitimate.

---

## 5. Build, Package & Verification Workflow for the Recipient (or Recipient's LLM Agent)

1. **One-Time Toolchain Setup (~45–65 GB)** per [docs.ficsit.app](https://docs.ficsit.app/satisfactory-modding/latest/Development/BeginnersGuide/dependencies.html):
   - Install **Visual Studio 2022 Community** (`Desktop development with C++`, `Game development with C++`, `.NET Framework SDK`).
   - Link **Epic Games ↔ GitHub** and install prebuilt **`UnrealEngine-CSS-Editor-Win64.exe`** (UE 5.6 CSS).
   - Clone the **SML 3.12+ Starter Project** and fork **`https://github.com/ksooad/satisfactory-mcp`** (MIT) into `Mods/SatisfactoryMCP/`.
2. **Implement P0 → P1 → P2 in `Source/SatisfactoryMCP/Private/McpTools.cpp` and Build (~15–45 s per build)**:
   ```powershell
   RunUAT.bat -ScriptsForProject=FactoryGame.uproject PackagePlugin `
     -project=FactoryGame.uproject -clientconfig=Shipping -DLCName=SatisfactoryMCP `
     -build -platform=Win64 -nocompileeditor
   ```
   Package `Mods/SatisfactoryMCP/` (`SatisfactoryMCP.uplugin`, `Binaries/Win64/*.dll`, `Content/Paks/*`) as `SatisfactoryMCP-Windows.zip` on GitHub Releases.
3. **Wire Into `SatisfactoryAI` & Run Live No-Cheat Verification**:
   - Point `SATISFACTORY_MCP_V12_ZIP_URL` in `src/satisfactory_ai/deploy.py` to your release ZIP.
   - Connect the new RPCs in `src/satisfactory_ai/bridge/mcp_bridge.py` (replacing `_not_supported` stubs).
   - Run:
     ```powershell
     uv run pytest -v
     uv run satisfactory-ai tier1-verify
     ```
