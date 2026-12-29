> 🌐 **Language / 言語**: [日本語 (デフォルト)](../DEPLOYMENT.md) | **English** | [🤖 AGENTS.md (For LLM Agents)](../../AGENTS.md)

# Cross-PC & Remote Deployment Guide

This guide explains how to deploy `SatisfactoryAI` onto a **fresh Windows PC** or a **split Windows Game PC + Linux/WSL2 GPU/LLM Server** setup while guaranteeing zero modifications to any existing user save files.

> 🤖 **Deploying via an LLM Coding Agent?** Point your agent directly at [AGENTS.md](../../AGENTS.md) for a step-by-step deterministic runbook.

---

## 1. Prerequisites

| Component | Requirement | Notes |
| --- | --- | --- |
| **OS (Game Host)** | Windows 10 / 11 (64-bit) | Offline `mock` simulator & planners also run on Linux / macOS / WSL2 |
| **Satisfactory** | 1.2+ (Steam or Epic Games Store) | Custom Steam drives and EGS binaries are auto-detected |
| **Python** | Python 3.11+ | Managed automatically by `uv` |
| **Package Manager** | `uv` (recommended) or `pip` | PowerShell: `irm https://astral.sh/uv/install.ps1 \| iex` |
| **Required Mods** | `SML`, `FicsitRemoteMonitoring (FRM)`, `SatisfactoryMCP` | Installed in one command via `satisfactory-ai setup-mods` |

---

## 2. Five-Minute Fresh-PC Setup (Turnkey Quickstart)

### 2-1. Clone & Sync Python Environment

```powershell
git clone https://github.com/EB36BeBeb/SatisfactoryAI.git
cd SatisfactoryAI

# Create .venv and install dependencies with uv
uv sync --extra dev

# Initialize environment config
Copy-Item .env.example .env
```

> Using standard `pip` instead of `uv`:
> ```powershell
> python -m venv .venv
> .\.venv\Scripts\Activate.ps1
> pip install -e ".[dev]"
> ```

### 2-2. Offline Verification (Works Without the Game Installed)

```powershell
# 1) Inspect game catalog
uv run satisfactory-ai catalog

# 2) Compile production chain & 3D blueprint to JSON
uv run satisfactory-ai plan --item smart_plating --rate 2.0 --json

# 3) Run full autonomous Space Elevator Phase 1 episode on offline mock world
uv run satisfactory-ai simulate --goal phase1_project_assembly

# 4) Run BYO-LLM integration example (no API keys required)
uv run python examples/custom_llm_integration.py
```

### 2-3. Local PC Readiness Check (`doctor`)

```powershell
uv run satisfactory-ai doctor
```

`doctor` performs a read-only check and prints JSON diagnostics:
- `game_install`: Auto-detected Steam (`libraryfolders.vdf` + drive scan) or Epic Games installation path
- `mods`: Presence of `SML`, `FicsitRemoteMonitoring`, `SatisfactoryMCP`, and `mcp_token.txt`
- `save_guard`: Number of existing save/blueprint files under `%LOCALAPPDATA%\FactoryGame\Saved\SaveGames` and auto-discovered protected session names
- `ready_for_live_api`: Whether all required mods are installed

> If Satisfactory is installed in a non-standard directory, set it in `.env` or pass `--game-dir`:
> ```dotenv
> SATISFACTORY_GAME_DIR=D:\Games\Satisfactory
> ```
> ```powershell
> uv run satisfactory-ai doctor --game-dir "D:\Games\Satisfactory"
> ```

### 2-4. One-Command Mod Provisioning (`setup-mods`)

```powershell
uv run satisfactory-ai setup-mods
```

This automatically:
1. Downloads the latest Windows `ficsit-cli` binary to `tools/ficsit.exe` if absent.
2. Creates a dedicated `SatisfactoryAI` mod profile pointing at the detected game folder.
3. Installs **SML + FicsitRemoteMonitoring + SatisfactoryMCP**.

> **Note**: `mcp_token.txt` is auto-generated inside `FactoryGame\Mods\SatisfactoryMCP\` on the first game boot with mods active.

### 2-5. Zero-Focus Background Live API Verification (`live-test`)

Close any running Satisfactory window first, then run:

```powershell
uv run satisfactory-ai live-test
```

This runs **100% in the background with zero keyboard, mouse, or focus hijacking**:
1. Locks SHA-256 hashes of every existing save/blueprint file (`runs/save_guard_manifest.json`).
2. Backs up `GameUserSettings.ini`, temporarily enables FRM HTTP autostart, and restores original bytes verbatim on exit.
3. Launches Satisfactory minimized (`SW_SHOWMINNOACTIVE`) into an isolated session (`SatisfactoryAI_Sandbox`).
4. Verifies FRM (`127.0.0.1:8080`) + SatisfactoryMCP (`127.0.0.1:8898/mcp`):
   - 40 m API character teleport (`teleport_player`) cross-verified via FRM `/getPlayer`
   - Building placement (`build`), recipe configuration (`set_recipe`), power pole placement, power wiring (`wire`), conveyor routing (`build_belt`), FRM `/getFactory` cross-verification, and dismantling (`dismantle`)
5. Cleans up temporary sandbox `.sav` files and re-verifies every pre-existing save file's SHA-256 hash (`runs/live_connection_report.json`).

---

## 3. Save Protection & Non-Intrusive Safety Guarantees

1. **Dynamic Protected Session Discovery (`SaveFileGuard.discover_protected_sessions`)**
   - Automatically scans `%LOCALAPPDATA%\FactoryGame\Saved\SaveGames` for all `.sav` filename prefixes (stripping autosave/timestamp suffixes) and `blueprints/<session_name>` folders.
   - Add extra protected keywords anytime via `.env`:
     ```dotenv
     SATISFACTORY_PROTECTED_SESSIONS=MyMainFactory,CoopWorld
     ```
2. **Runtime Session Abort**
   - `FrmLiveGameBridge` and `McpLiveGameBridge` raise `RuntimeError` immediately if `get_world_snapshot()` detects an active session matching any protected name.
3. **OS Input Disabled by Default**
   - `FrmLiveGameBridge(allow_os_input=False)` is enforced by default; all character and factory actuation runs through pure HTTP JSON-RPC (`SatisfactoryMCP`).

---

## 4. Split-Host Deployment (Windows Game PC + Remote Linux / WSL2 / GPU LLM Server)

Run your custom LLM agent on a Linux GPU box, macOS laptop, WSL2, or container while controlling Satisfactory running on a Windows PC:

```mermaid
flowchart LR
    subgraph Remote["Linux / macOS / WSL2 / GPU Server"]
        LLM["Your Custom LLM Architecture"]
        SDK["SatisfactoryAI (SatisfactoryToolkit)"]
        LLM <--> SDK
    end

    subgraph Tunnel["SSH Local Port Forward (Keep 127.0.0.1)"]
        T1["8080 -> GamePC:8080 (FRM)"]
        T2["8898 -> GamePC:8898 (MCP)"]
    end

    subgraph WinPC["Windows Game Host PC"]
        Game["Satisfactory 1.2+ (SML)"]
        FRM["FRM HTTP :8080"]
        MCP["SatisfactoryMCP :8898"]
        Game --- FRM
        Game --- MCP
    end

    SDK --> T1 --> FRM
    SDK --> T2 --> MCP
```

### Setup Steps

1. **On the Windows Game PC**:
   - Launch Satisfactory in a dedicated sandbox session with FRM (`8080`) and SatisfactoryMCP (`8898`) listening on `127.0.0.1`.
   - Copy the bearer token string from `<GameDir>\FactoryGame\Mods\SatisfactoryMCP\...\mcp_token.txt`.
   - **Security recommendation**: Keep ports bound to `127.0.0.1` and use an SSH tunnel rather than exposing ports on LAN/WAN.

2. **On the Remote LLM / GPU Server**:
   ```bash
   ssh -N -L 8080:127.0.0.1:8080 -L 8898:127.0.0.1:8898 <windows-user>@<game-pc-ip>
   ```
   Configure `.env` on the LLM server:
   ```dotenv
   SATISFACTORY_BRIDGE_MODE=mcp
   SATISFACTORY_FRM_HOST=127.0.0.1
   SATISFACTORY_FRM_PORT=8080
   SATISFACTORY_MCP_HOST=127.0.0.1
   SATISFACTORY_MCP_PORT=8898
   SATISFACTORY_MCP_TOKEN=<exact contents of mcp_token.txt>
   ```
   `SatisfactoryToolkit.from_mode("mcp")` will authenticate using `SATISFACTORY_MCP_TOKEN` without needing local access to the Windows filesystem.

---

## 5. Multi-Locale Game UI Notes (Japanese / English / Korean, etc.)

- **Building (`build`) and Item Granting (`give_item`)**: Resolve Unreal internal class names (`Desc_SmelterMk1_C`, `Desc_IronPlate_C`, etc.) first, making them locale-independent.
- **Recipe Setting (`set_recipe`)**: SatisfactoryMCP v1.1.0 matches localized UI display names. `ITEM_DISPLAY_CANDIDATES` in `src/satisfactory_ai/bridge/mcp_bridge.py` ships with **Japanese, English, and Korean** display names out of the box; add entries there for additional game languages.

---

## 6. Environment Variables Reference (`.env`)

| Variable | Default | Description |
| --- | --- | --- |
| `SATISFACTORY_BRIDGE_MODE` | `mock` | Bridge mode: `mock` (offline sim), `mcp` (live read+write), `frm` (live read-only), `sml` (custom TCP socket) |
| `SATISFACTORY_GAME_DIR` | *(auto-detect)* | Explicit Satisfactory installation directory |
| `SATISFACTORY_FRM_HOST` / `PORT` | `127.0.0.1` / `8080` | FicsitRemoteMonitoring HTTP API host/port |
| `SATISFACTORY_MCP_HOST` / `PORT` | `127.0.0.1` / `8898` | SatisfactoryMCP JSON-RPC endpoint host/port |
| `SATISFACTORY_MCP_TOKEN` | *(auto-discover)* | Bearer token override (required for split-host/container setups) |
| `SATISFACTORY_PROTECTED_SESSIONS` | *(auto-discover)* | Extra comma-separated session names to protect |
| `SATISFACTORY_LLM_PROVIDER` | `heuristic` | Planner for built-in `simulate` CLI (`heuristic` or `openai_compatible`) |

---

## 7. Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `Could not auto-detect Satisfactory installation` | Non-standard install directory | Set `SATISFACTORY_GAME_DIR=<path>` in `.env` and re-run `satisfactory-ai doctor` |
| `mcp_token.txt not found` | Game never booted after mod install, or remote host | Local: run `live-test` or boot game once; Remote: set `SATISFACTORY_MCP_TOKEN` in `.env` |
| `Satisfactory is already running` | Safety check preventing interference with open game | Save & close existing game before `live-test`, or connect directly via `SatisfactoryToolkit.from_mode("mcp")` |
| `ABORT: Protected session ... detected` | An existing user save is loaded | Safety guard working as intended — switch to an isolated sandbox session |
| FRM (`127.0.0.1:8080`) unreachable | FRM HTTP server not started in manual game session | Type `/frm http start` in game chat or enable FRM `Autostart` in mod config |
| `ConnectionRefusedError` (remote) | SSH tunnel down or port mismatch | Verify `ssh -N -L 8080:127.0.0.1:8080 -L 8898:127.0.0.1:8898 ...` is active |
