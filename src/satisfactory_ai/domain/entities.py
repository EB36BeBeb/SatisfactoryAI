"""Domain specifications and live world-state models for Satisfactory."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field

from satisfactory_ai.domain.spatial import AABB3D, Transform, Vec3


class NodePurity(StrEnum):
    IMPURE = "impure"
    NORMAL = "normal"
    PURE = "pure"

    @property
    def multiplier(self) -> float:
        if self == NodePurity.IMPURE:
            return 0.5
        if self == NodePurity.PURE:
            return 2.0
        return 1.0


class BuildingCategory(StrEnum):
    EXTRACTOR = "extractor"
    PRODUCTION = "production"
    GENERATOR = "generator"
    LOGISTICS = "logistics"
    POWER = "power"
    STORAGE = "storage"
    SPECIAL = "special"


class ItemSpec(BaseModel):
    model_config = {"frozen": True}

    id: str
    name: str
    stack_size: int = 100
    energy_mj: float = 0.0
    is_raw_resource: bool = False


class RecipeSpec(BaseModel):
    model_config = {"frozen": True}

    id: str
    name: str
    duration_sec: float
    ingredients: dict[str, int]
    products: dict[str, int]
    produced_in: list[str] = Field(default_factory=list)
    hand_craftable: bool = False
    unlocked_by: str | None = None

    @property
    def cycles_per_min(self) -> float:
        return 60.0 / self.duration_sec

    def output_rate_per_min(self, item_id: str, clock_speed: float = 1.0) -> float:
        qty = self.products.get(item_id, 0)
        return qty * self.cycles_per_min * clock_speed

    def input_rate_per_min(self, item_id: str, clock_speed: float = 1.0) -> float:
        qty = self.ingredients.get(item_id, 0)
        return qty * self.cycles_per_min * clock_speed

    @property
    def primary_product(self) -> str:
        return next(iter(self.products.keys()))

    @property
    def primary_machine(self) -> str | None:
        return self.produced_in[0] if self.produced_in else None


class BuildingSpec(BaseModel):
    model_config = {"frozen": True}

    id: str
    name: str
    category: BuildingCategory
    size: Vec3
    power_usage_mw: float = 0.0
    power_generation_mw: float = 0.0
    base_extraction_per_min: float = 0.0
    max_belt_throughput: float = 0.0
    max_power_connections: int = 1
    input_ports: int = 0
    output_ports: int = 0
    build_cost: dict[str, int] = Field(default_factory=dict)
    unlocked_by: str | None = None


class MilestoneSpec(BaseModel):
    model_config = {"frozen": True}

    id: str
    name: str
    tier: int
    cost: dict[str, int]
    unlocks_recipes: list[str] = Field(default_factory=list)
    unlocks_buildings: list[str] = Field(default_factory=list)
    required_for_progression: bool = True


class ResourceNodeState(BaseModel):
    node_id: str
    resource_item_id: str
    purity: NodePurity = NodePurity.NORMAL
    position: Vec3
    occupied_by_building_id: str | None = None


class PlacedBuildingState(BaseModel):
    building_id: str
    building_type: str
    transform: Transform
    recipe_id: str | None = None
    clock_speed: float = 1.0
    input_buffer: dict[str, int] = Field(default_factory=dict)
    output_buffer: dict[str, int] = Field(default_factory=dict)
    fuel_buffer: dict[str, int] = Field(default_factory=dict)
    fuel_energy_remaining_mj: float = 0.0
    craft_progress_sec: float = 0.0
    is_running: bool = False
    status_reason: str = "idle"
    target_node_id: str | None = None

    def aabb(self, spec: BuildingSpec) -> AABB3D:
        return AABB3D.from_building_pose(self.transform, spec.size)


class ConveyorEdgeState(BaseModel):
    belt_id: str
    belt_type: str = "conveyor_belt_mk1"
    src_building_id: str
    src_port: int = 0
    dst_building_id: str
    dst_port: int = 0


class PowerConnectionState(BaseModel):
    line_id: str
    entity_a_id: str
    entity_b_id: str


class PowerGridSummary(BaseModel):
    total_capacity_mw: float = 0.0
    total_consumption_mw: float = 0.0
    max_demand_mw: float = 0.0
    is_tripped: bool = False


class CreatureState(BaseModel):
    creature_id: str
    species: str = "unknown"
    class_name: str = ""
    state: str = "CS_Default"
    is_hostile: bool = False
    health: float = 20.0
    max_health: float = 20.0
    position: Vec3 = Field(default_factory=Vec3)


class PlayerState(BaseModel):
    position: Vec3 = Field(default_factory=Vec3)
    yaw_deg: float = 0.0
    health: float = 100.0
    equipped_item: str | None = None
    inventory: dict[str, int] = Field(default_factory=dict)


class WorldSnapshot(BaseModel):
    """Complete serializable observation snapshot of the Satisfactory game state."""

    tick: int = 0
    elapsed_sec: float = 0.0
    player: PlayerState = Field(default_factory=PlayerState)
    resource_nodes: list[ResourceNodeState] = Field(default_factory=list)
    buildings: list[PlacedBuildingState] = Field(default_factory=list)
    belts: list[ConveyorEdgeState] = Field(default_factory=list)
    power_lines: list[PowerConnectionState] = Field(default_factory=list)
    power_grid: PowerGridSummary = Field(default_factory=PowerGridSummary)
    creatures: list[CreatureState] = Field(default_factory=list)
    active_milestone_id: str | None = None
    milestone_submitted: dict[str, int] = Field(default_factory=dict)
    completed_milestones: list[str] = Field(default_factory=list)
