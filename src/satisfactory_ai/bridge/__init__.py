"""GameBridge implementations (Mock simulator, FRM bridge, MCP bridge, & SML RPC client)."""

from __future__ import annotations

from pathlib import Path

from satisfactory_ai.bridge.frm_bridge import FrmLiveGameBridge
from satisfactory_ai.bridge.mcp_bridge import McpLiveGameBridge
from satisfactory_ai.bridge.mock_world import MockSatisfactoryBridge
from satisfactory_ai.bridge.protocol import ActionResult, BridgeErrorCode, GameBridge
from satisfactory_ai.bridge.save_guard import SaveFileGuard, SaveGuardManifest
from satisfactory_ai.bridge.sml_client import SmlSocketBridgeClient
from satisfactory_ai.config import AppConfig
from satisfactory_ai.domain.catalog import GameCatalog


def create_bridge(
    mode: str | None = None,
    config: AppConfig | None = None,
    catalog: GameCatalog | None = None,
) -> GameBridge:
    """Factory creating a configured GameBridge (`mock`, `mcp`, `frm`, or `sml`)."""
    cfg = config or AppConfig.from_env()
    selected = (mode or cfg.bridge_mode).strip().lower()
    game_dir = Path(cfg.game_dir) if cfg.game_dir else None

    if selected == "mock":
        return MockSatisfactoryBridge(catalog=catalog or GameCatalog.load_default())
    if selected == "mcp":
        frm = FrmLiveGameBridge(
            host=cfg.frm_host,
            port=cfg.frm_port,
            timeout_sec=cfg.bridge_timeout_sec,
        )
        return McpLiveGameBridge(
            host=cfg.mcp_host,
            port=cfg.mcp_port,
            token=cfg.mcp_token or None,
            game_dir=game_dir,
            frm_bridge=frm,
            timeout_sec=cfg.bridge_timeout_sec,
        )
    if selected == "frm":
        return FrmLiveGameBridge(
            host=cfg.frm_host,
            port=cfg.frm_port,
            timeout_sec=cfg.bridge_timeout_sec,
        )
    if selected == "sml":
        return SmlSocketBridgeClient(
            host=cfg.bridge_host,
            port=cfg.bridge_port,
            timeout_sec=cfg.bridge_timeout_sec,
        )
    raise ValueError(
        f"Unsupported bridge mode {selected!r}. Expected one of: 'mock', 'mcp', 'frm', 'sml'."
    )


__all__ = [
    "ActionResult",
    "BridgeErrorCode",
    "FrmLiveGameBridge",
    "GameBridge",
    "McpLiveGameBridge",
    "MockSatisfactoryBridge",
    "SaveFileGuard",
    "SaveGuardManifest",
    "SmlSocketBridgeClient",
    "create_bridge",
]
