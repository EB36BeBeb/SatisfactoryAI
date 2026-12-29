"""Core domain package for SatisfactoryAI."""

from satisfactory_ai.domain.catalog import GameCatalog
from satisfactory_ai.domain.entities import (
    BuildingCategory,
    BuildingSpec,
    ConveyorEdgeState,
    ItemSpec,
    MilestoneSpec,
    NodePurity,
    PlacedBuildingState,
    PlayerState,
    PowerConnectionState,
    PowerGridSummary,
    RecipeSpec,
    ResourceNodeState,
    WorldSnapshot,
)
from satisfactory_ai.domain.spatial import AABB3D, Transform, Vec3, rotate_xy

__all__ = [
    "AABB3D",
    "BuildingCategory",
    "BuildingSpec",
    "ConveyorEdgeState",
    "GameCatalog",
    "ItemSpec",
    "MilestoneSpec",
    "NodePurity",
    "PlacedBuildingState",
    "PlayerState",
    "PowerConnectionState",
    "PowerGridSummary",
    "RecipeSpec",
    "ResourceNodeState",
    "Transform",
    "Vec3",
    "WorldSnapshot",
    "rotate_xy",
]
