"""Environment and runtime configuration loader."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _load_dotenv(dotenv_path: Path) -> None:
    """Lightweight .env parser without external dependencies."""
    if not dotenv_path.is_file():
        return
    for raw_line in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip("'").strip('"')
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass(frozen=True)
class AppConfig:
    """Global configuration for SatisfactoryAI."""

    llm_provider: str = "heuristic"
    llm_base_url: str = "http://localhost:11434/v1"
    llm_model: str = "qwen2.5-coder:14b"
    llm_api_key: str = "ollama"

    bridge_mode: str = "mock"
    bridge_host: str = "127.0.0.1"
    bridge_port: int = 15777
    bridge_timeout_sec: float = 5.0
    frm_host: str = "127.0.0.1"
    frm_port: int = 8080
    mcp_host: str = "127.0.0.1"
    mcp_port: int = 8898
    mcp_token: str = ""

    game_dir: str = ""
    docs_json_path: str = ""

    @classmethod
    def from_env(cls, dotenv_file: str | Path = ".env") -> AppConfig:
        _load_dotenv(Path(dotenv_file))
        return cls(
            llm_provider=os.getenv("SATISFACTORY_AI_LLM_PROVIDER", "heuristic"),
            llm_base_url=os.getenv("SATISFACTORY_AI_LLM_BASE_URL", "http://localhost:11434/v1"),
            llm_model=os.getenv("SATISFACTORY_AI_LLM_MODEL", "qwen2.5-coder:14b"),
            llm_api_key=os.getenv("SATISFACTORY_AI_LLM_API_KEY", "ollama"),
            bridge_mode=os.getenv("SATISFACTORY_BRIDGE_MODE", "mock"),
            bridge_host=os.getenv("SATISFACTORY_BRIDGE_HOST", "127.0.0.1"),
            bridge_port=int(os.getenv("SATISFACTORY_BRIDGE_PORT", "15777")),
            bridge_timeout_sec=float(os.getenv("SATISFACTORY_BRIDGE_TIMEOUT_SEC", "5.0")),
            frm_host=os.getenv("SATISFACTORY_FRM_HOST", "127.0.0.1"),
            frm_port=int(os.getenv("SATISFACTORY_FRM_PORT", "8080")),
            mcp_host=os.getenv("SATISFACTORY_MCP_HOST", "127.0.0.1"),
            mcp_port=int(os.getenv("SATISFACTORY_MCP_PORT", "8898")),
            mcp_token=os.getenv("SATISFACTORY_MCP_TOKEN", ""),
            game_dir=os.getenv("SATISFACTORY_GAME_DIR", ""),
            docs_json_path=os.getenv("SATISFACTORY_DOCS_JSON_PATH", ""),
        )
