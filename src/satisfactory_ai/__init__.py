"""SatisfactoryAI: Autonomous hierarchical AI agent, deterministic planners & BYO-LLM toolkit."""

from satisfactory_ai.agent.llm_provider import AgentDirective, StrategicPlanner
from satisfactory_ai.agent.orchestrator import SatisfactoryAgent
from satisfactory_ai.bridge import create_bridge
from satisfactory_ai.config import AppConfig
from satisfactory_ai.domain.catalog import GameCatalog
from satisfactory_ai.kit import SatisfactoryToolkit

__version__ = "0.1.0"

__all__ = [
    "AgentDirective",
    "AppConfig",
    "GameCatalog",
    "SatisfactoryAgent",
    "SatisfactoryToolkit",
    "StrategicPlanner",
    "__version__",
    "create_bridge",
]
