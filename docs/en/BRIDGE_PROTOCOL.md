> 🌐 **Language / 言語**: [日本語 (デフォルト)](../BRIDGE_PROTOCOL.md) | **English** | [🤖 AGENTS.md (For LLM Agents)](../../AGENTS.md)

# Game Bridge Protocol Specification (Live FRM + SatisfactoryMCP & SML TCP RPC)

`SatisfactoryAI` unifies three live game protocols (plus the offline `MockSatisfactoryBridge`) behind the single `GameBridge` protocol.

---

## 1. Coordinate System & Unit Conversion

| Property | `satisfactory_ai` Domain | SatisfactoryMCP v1.1.0 | FicsitRemoteMonitoring (FRM) / UE | Conversion |
| :--- | :--- | :--- | :--- | :--- |
| Length Unit | Meters (`m`, `float`) | Meters (`m`, `float`) | Centimeters (`cm`) | `UE_cm = AI_m * 100.0` |
| Vertical Axis | `+Z` Up | `+Z` Up | `+Z` Up | Identical (Unreal KillZ = `-20.0 m`) |
| Yaw Rotation | `yaw_deg` (`0–360°`) | `yawDegrees` / `yaw` | `location.rotation` | Identical |

---

## 2. Active Live Pure-API Protocol (Phase 2a — Recommended)

Zero OS keyboard/mouse hijacking; runs 100% over local HTTP with **5–30 ms** actuation latency.

### 2-1. Telemetry Read: FicsitRemoteMonitoring (FRM) HTTP REST

- **Default Endpoint**: `http://127.0.0.1:8080`
- **Client**: `FrmLiveGameBridge` (`src/satisfactory_ai/bridge/frm_bridge.py`)
- **Key Endpoints (`GET`)**:
  - `/getSessionInfo` — Active session name (checked against `SaveFileGuard` protected sessions)
  - `/getPlayer` — Player coordinates (`cm`), yaw, HP, and inventory
  - `/getResourceNode` — All resource nodes, purity, and exploitation state
  - `/getFactory`, `/getExtractor`, `/getGenerators` — Live placed structures
  - `/getPower` — Power circuits (capacity, consumption, max demand, fuse state)
  - `/getSchematics`, `/getModList` — Unlocked milestones and active mod versions

### 2-2. Actuation Write: SatisfactoryMCP v1.1.0 HTTP JSON-RPC 2.0

- **Default Endpoint**: `POST http://127.0.0.1:8898/mcp`
- **Auth Header**: `Authorization: Bearer <mcp_token>` (auto-discovered from `mcp_token.txt` or overridden via `SATISFACTORY_MCP_TOKEN`)
- **Client**: `McpLiveGameBridge` (`src/satisfactory_ai/bridge/mcp_bridge.py`)
- **Core MCP Tools (`tools/call`)**:
  - `get_game_info`, `get_player_state`, `get_ground_z`, `get_machine_status`
  - `teleport_player` — Character movement (~6 ms measured)
  - `build` — Hologram validation & building construction (~29 ms measured)
  - `set_recipe` — Recipe selection with localized UI matching (~11 ms measured)
  - `wire` — Power socket wiring (~18 ms measured)
  - `build_belt` — Conveyor belt spline routing between sockets (~25 ms measured)
  - `dismantle` — Dismantle structure near coordinates (~29 ms measured)
  - `give_item`, `set_phase` — Sandbox test utilities

> **Important SatisfactoryMCP v1.1.0 Protocol Quirks**:
> - For actual `build` execution, **omit `"dry_run"`** (sending `"dry_run": false` triggers dry-run mode in v1.1.0). `McpLiveGameBridge.place_building()` handles this automatically and asserts `"built" in payload`.
> - Always probe `get_ground_z` and reject positions at or below Unreal KillZ (`-20.0 m`; keep `gz > -15.0 m`).

---

## 3. Custom SML C++ TCP Socket Protocol (Phase 2b Extension Spec)

Line-delimited (`\n`) UTF-8 JSON-RPC 2.0 over TCP (`127.0.0.1:15777`) implemented by `SmlSocketBridgeClient` (`src/satisfactory_ai/bridge/sml_client.py`) for future custom C++ mod plugins covering hand-crafting, fuel transfer, and HUB pod launch.

- **Unreal Threading Rule**: Socket I/O runs on an `FRunnable` background thread; all `UWorld` / `AActor` / `AFGBuildable` access must marshal onto `ENamedThreads::GameThread`.

| Category | RPC Methods |
| :--- | :--- |
| Observation | `world.get_snapshot`, `world.wait_and_snapshot` |
| Player & Hand-Craft | `player.move_to`, `player.harvest_node`, `player.gather_foliage`, `player.hand_craft` |
| Factory & Inventory | `factory.place_building`, `factory.set_recipe`, `factory.connect_conveyor`, `factory.connect_power`, `power.reset_fuse`, `inventory.transfer_to_building`, `inventory.collect_from_building`, `factory.dismantle` |
| HUB / Space Elevator | `hub.select_milestone`, `hub.submit_items`, `hub.launch_pod` |

---

## 4. Standard Response & Error Codes (`ActionResult`)

Every `GameBridge` write method returns an `ActionResult`:

```json
{
  "ok": true,
  "code": "OK",
  "message": "Built Desc_SmelterMk1_C (mcp_smelter_1) via MCP API in 28.9 ms",
  "entity_id": "mcp_smelter_1",
  "payload": {}
}
```

On failure (`ok: false`), `BridgeErrorCode` enables automatic recovery by skills or custom LLM loops:

- `CONNECTION_ERROR` / `INVALID_TARGET` / `OUT_OF_RANGE` / `NODE_OCCUPIED`
- `COLLISION_DETECTED` (hologram overlap — retry alternate coordinates)
- `INSUFFICIENT_ITEMS` (missing BOM items — trigger crafting/gathering)
- `LOCKED_TECH` / `INVALID_RECIPE`
- `PORT_ALREADY_CONNECTED` / `INVALID_PORT`
- `POWER_CONNECTION_LIMIT` (4-link pole limit — expand power spine)
- `POWER_TRIPPED` (grid overload — expand generation & reset fuse)
