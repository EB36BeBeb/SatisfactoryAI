"""Deterministic offline Satisfactory world simulator implementing GameBridge.

Allows full AI agent, factory planner, and skill development/testing prior to
connecting the Unreal Engine / SML C++ mod runtime.
"""

from __future__ import annotations

from collections import deque

from satisfactory_ai.bridge.protocol import ActionResult, BridgeErrorCode
from satisfactory_ai.domain.catalog import GameCatalog
from satisfactory_ai.domain.entities import (
    BuildingCategory,
    ConveyorEdgeState,
    CreatureState,
    NodePurity,
    PlacedBuildingState,
    PlayerState,
    PowerConnectionState,
    PowerGridSummary,
    ResourceNodeState,
    WorldSnapshot,
)
from satisfactory_ai.domain.spatial import AABB3D, Transform, Vec3


class MockSatisfactoryBridge:
    """Tick-driven Satisfactory physics, power grid, logistics, and factory simulator."""

    def __init__(
        self,
        catalog: GameCatalog | None = None,
        initial_nodes: list[ResourceNodeState] | None = None,
        initial_inventory: dict[str, int] | None = None,
        initial_creatures: list[CreatureState] | None = None,
    ) -> None:
        self.catalog = catalog or GameCatalog.load_default()
        self._tick = 0
        self._elapsed_sec = 0.0
        self._entity_seq = 0

        self._player = PlayerState(
            position=Vec3(x=8.0, y=0.0, z=0.0),
            inventory=dict(initial_inventory or {}),
        )
        self._nodes: dict[str, ResourceNodeState] = {}
        for node in initial_nodes or self._default_nodes():
            self._nodes[node.node_id] = node.model_copy(deep=True)
        self._creatures: dict[str, CreatureState] = {}
        for creature in initial_creatures or []:
            self._creatures[creature.creature_id] = creature.model_copy(deep=True)

        self._buildings: dict[str, PlacedBuildingState] = {}
        self._belts: dict[str, ConveyorEdgeState] = {}
        self._power_lines: dict[str, PowerConnectionState] = {}
        self._belt_carry: dict[str, float] = {}
        self._extractor_carry: dict[str, float] = {}
        self._splitter_rr: dict[str, int] = {}

        self._power_tripped = False
        self._active_milestone_id: str | None = None
        self._milestone_submitted: dict[str, int] = {}
        self._completed_milestones: list[str] = []

        # Pre-place The HUB at origin
        hub_id = "bld_hub_0"
        self._buildings[hub_id] = PlacedBuildingState(
            building_id=hub_id,
            building_type="hub",
            transform=Transform(position=Vec3(x=-15.0, y=-20.0, z=0.0), yaw_deg=0.0),
            status_reason="ready",
        )

    @classmethod
    def from_skip_onboarding(
        cls,
        catalog: GameCatalog | None = None,
    ) -> MockSatisfactoryBridge:
        """Create a vanilla Tier 1 Skip-Onboarding world with starter items and node-guarding Hogs."""
        starter_inv = {
            "iron_plate": 200,
            "iron_rod": 200,
            "wire": 500,
            "cable": 200,
            "concrete": 200,
            "reinforced_iron_plate": 20,
            "portable_miner": 3,
            "biomass": 200,
            "xeno_zapper": 1,
        }
        creatures = [
            CreatureState(
                creature_id="hog_iron_guard_1",
                species="hog",
                class_name="Char_Hog_C",
                state="CS_Roam",
                is_hostile=True,
                health=20.0,
                max_health=20.0,
                position=Vec3(x=32.0, y=3.0, z=0.0),
            ),
            CreatureState(
                creature_id="hog_copper_guard_2",
                species="hog",
                class_name="Char_Hog_C",
                state="CS_Roam",
                is_hostile=True,
                health=20.0,
                max_health=20.0,
                position=Vec3(x=32.0, y=-42.0, z=0.0),
            ),
            CreatureState(
                creature_id="bean_passive_1",
                species="passive",
                class_name="Char_SpaceGiraffe_C",
                state="CS_Roam",
                is_hostile=False,
                health=100.0,
                max_health=100.0,
                position=Vec3(x=-10.0, y=25.0, z=0.0),
            ),
        ]
        return cls(
            catalog=catalog,
            initial_inventory=starter_inv,
            initial_creatures=creatures,
        )

    @staticmethod
    def _default_nodes() -> list[ResourceNodeState]:
        return [
            ResourceNodeState(
                node_id="node_iron_1",
                resource_item_id="iron_ore",
                purity=NodePurity.NORMAL,
                position=Vec3(x=35.0, y=0.0, z=0.0),
            ),
            ResourceNodeState(
                node_id="node_iron_2",
                resource_item_id="iron_ore",
                purity=NodePurity.NORMAL,
                position=Vec3(x=35.0, y=40.0, z=0.0),
            ),
            ResourceNodeState(
                node_id="node_copper_1",
                resource_item_id="copper_ore",
                purity=NodePurity.NORMAL,
                position=Vec3(x=35.0, y=-45.0, z=0.0),
            ),
            ResourceNodeState(
                node_id="node_limestone_1",
                resource_item_id="limestone",
                purity=NodePurity.NORMAL,
                position=Vec3(x=-45.0, y=35.0, z=0.0),
            ),
            ResourceNodeState(
                node_id="node_coal_1",
                resource_item_id="coal",
                purity=NodePurity.NORMAL,
                position=Vec3(x=110.0, y=80.0, z=0.0),
            ),
        ]

    def _next_id(self, prefix: str) -> str:
        self._entity_seq += 1
        return f"{prefix}_{self._entity_seq}"

    def _has_items(self, required: dict[str, int]) -> bool:
        return all(self._player.inventory.get(k, 0) >= v for k, v in required.items())

    def _consume_items(self, required: dict[str, int]) -> None:
        for item_id, qty in required.items():
            if qty <= 0:
                continue
            rem = self._player.inventory.get(item_id, 0) - qty
            if rem <= 0:
                self._player.inventory.pop(item_id, None)
            else:
                self._player.inventory[item_id] = rem

    def _add_player_items(self, item_id: str, qty: int) -> None:
        if qty <= 0:
            return
        self._player.inventory[item_id] = self._player.inventory.get(item_id, 0) + qty

    def get_world_snapshot(self) -> WorldSnapshot:
        grid = self._compute_power_summary()
        return WorldSnapshot(
            tick=self._tick,
            elapsed_sec=round(self._elapsed_sec, 3),
            player=self._player.model_copy(deep=True),
            resource_nodes=[n.model_copy(deep=True) for n in self._nodes.values()],
            buildings=[b.model_copy(deep=True) for b in self._buildings.values()],
            belts=[e.model_copy(deep=True) for e in self._belts.values()],
            power_lines=[p.model_copy(deep=True) for p in self._power_lines.values()],
            power_grid=grid,
            creatures=[c.model_copy(deep=True) for c in self._creatures.values() if c.health > 0],
            active_milestone_id=self._active_milestone_id,
            milestone_submitted=dict(self._milestone_submitted),
            completed_milestones=list(self._completed_milestones),
        )

    def move_to(self, target: Vec3, tolerance: float = 2.0) -> ActionResult:
        dist = self._player.position.distance_to(target)
        # Simulate physical sprint/walk speed ~9 m/s (no teleportation)
        walk_time = dist / 9.0
        self._elapsed_sec += walk_time
        self._player.position = target
        damage_taken = 0.0
        for c in self._creatures.values():
            if c.is_hostile and c.health > 0 and target.distance_2d(c.position) <= 6.0:
                c.state = "CS_Fight"
                damage_taken += 8.0
                self._player.health = max(5.0, self._player.health - 8.0)
        return ActionResult.success(
            message=f"Moved to ({target.x:.1f}, {target.y:.1f}, {target.z:.1f})",
            payload={
                "distance_m": round(dist, 2),
                "walk_time_sec": round(walk_time, 2),
                "tolerance": tolerance,
                "contact_damage_taken": damage_taken,
                "player_hp": self._player.health,
            },
        )

    def equip_item(self, item_id: str) -> ActionResult:
        if self._player.inventory.get(item_id, 0) <= 0:
            return ActionResult.failure(
                BridgeErrorCode.INSUFFICIENT_ITEMS,
                f"Cannot equip {item_id!r}: not present in player inventory",
            )
        self._player.equipped_item = item_id
        return ActionResult.success(
            message=f"Equipped {item_id}",
            payload={"equipped_item": item_id},
        )

    def engage_creature(self, creature_id: str) -> ActionResult:
        creature = self._creatures.get(creature_id)
        if creature is None or creature.health <= 0:
            return ActionResult.failure(
                BridgeErrorCode.INVALID_TARGET,
                f"Unknown or already eliminated creature: {creature_id}",
            )
        if self._player.equipped_item != "xeno_zapper":
            return ActionResult.failure(
                BridgeErrorCode.INVALID_TARGET,
                "Equip 'xeno_zapper' before engaging hostile creatures",
            )
        if self._player.health <= 25.0:
            return ActionResult.failure(
                BridgeErrorCode.OUT_OF_RANGE,
                f"Player HP too low ({self._player.health:.1f}) for melee combat; retreat first",
            )

        dist = self._player.position.distance_2d(creature.position)
        if dist > 3.0:
            self._elapsed_sec += (dist - 3.0) / 9.0
            self._player.position = Vec3(
                x=creature.position.x - 2.5,
                y=creature.position.y,
                z=creature.position.z,
            )

        strikes = 0
        damage_dealt = 0.0
        damage_taken = 0.0
        creature.state = "CS_Fight"
        while creature.health > 0:
            strikes += 1
            hit = 5.0
            creature.health = max(0.0, creature.health - hit)
            damage_dealt += hit
            self._elapsed_sec += 0.6
            if strikes == 2 and creature.health > 0 and creature.is_hostile:
                self._player.health = max(5.0, self._player.health - 5.0)
                damage_taken += 5.0

        return ActionResult.success(
            message=(
                f"Eliminated {creature.species} ({creature.creature_id}) in {strikes} "
                f"Xeno-Zapper strikes (HP={self._player.health:.1f})"
            ),
            entity_id=creature.creature_id,
            payload={
                "species": creature.species,
                "strikes": strikes,
                "damage_dealt": damage_dealt,
                "damage_taken": damage_taken,
                "player_hp_after": self._player.health,
                "eliminated": True,
            },
        )

    def harvest_node(self, node_id: str, count: int = 10) -> ActionResult:
        node = self._nodes.get(node_id)
        if node is None:
            return ActionResult.failure(
                BridgeErrorCode.INVALID_TARGET, f"Unknown resource node: {node_id}"
            )
        if self._player.position.distance_to(node.position) > 12.0:
            return ActionResult.failure(
                BridgeErrorCode.OUT_OF_RANGE,
                f"Player too far from {node_id}; move within 12m first",
            )
        qty = max(1, min(count, 100))
        self._add_player_items(node.resource_item_id, qty)
        self._elapsed_sec += qty * 0.25
        return ActionResult.success(
            message=f"Harvested {qty}x {node.resource_item_id} from {node_id}",
            payload={"item_id": node.resource_item_id, "count": qty},
        )

    def gather_foliage(self, radius: float = 25.0, max_items: int = 50) -> ActionResult:
        leaves_qty = max(5, min(max_items, int(radius * 2)))
        wood_qty = max(1, leaves_qty // 10)
        self._add_player_items("leaves", leaves_qty)
        self._add_player_items("wood", wood_qty)
        self._elapsed_sec += 2.0
        return ActionResult.success(
            message=f"Gathered {leaves_qty}x leaves and {wood_qty}x wood",
            payload={"leaves": leaves_qty, "wood": wood_qty},
        )

    def hand_craft(self, recipe_id: str, count: int = 1) -> ActionResult:
        if recipe_id not in self.catalog.recipes:
            return ActionResult.failure(
                BridgeErrorCode.INVALID_RECIPE, f"Unknown recipe: {recipe_id}"
            )
        recipe = self.catalog.get_recipe(recipe_id)
        if not recipe.hand_craftable:
            return ActionResult.failure(
                BridgeErrorCode.INVALID_RECIPE,
                f"Recipe {recipe_id!r} cannot be hand-crafted at Craft Bench",
            )
        if recipe.unlocked_by and recipe.unlocked_by not in self._completed_milestones:
            return ActionResult.failure(
                BridgeErrorCode.LOCKED_TECH,
                f"Recipe {recipe_id!r} requires milestone {recipe.unlocked_by!r}",
            )
        total_req = {k: v * count for k, v in recipe.ingredients.items()}
        if not self._has_items(total_req):
            return ActionResult.failure(
                BridgeErrorCode.INSUFFICIENT_ITEMS,
                f"Missing ingredients for {count}x {recipe_id}: need {total_req}",
                payload={"required": total_req, "inventory": dict(self._player.inventory)},
            )
        self._consume_items(total_req)
        produced: dict[str, int] = {}
        for prod_id, qty in recipe.products.items():
            total_out = qty * count
            self._add_player_items(prod_id, total_out)
            produced[prod_id] = total_out
        self._elapsed_sec += recipe.duration_sec * 0.25 * count
        return ActionResult.success(
            message=f"Hand-crafted {count}x {recipe.name}",
            payload={"produced": produced},
        )

    def place_building(
        self,
        building_type: str,
        transform: Transform,
        recipe_id: str | None = None,
        target_node_id: str | None = None,
        clock_speed: float = 1.0,
    ) -> ActionResult:
        if building_type not in self.catalog.buildings:
            return ActionResult.failure(
                BridgeErrorCode.INVALID_TARGET, f"Unknown building type: {building_type}"
            )
        spec = self.catalog.get_building(building_type)
        if spec.unlocked_by and spec.unlocked_by not in self._completed_milestones:
            return ActionResult.failure(
                BridgeErrorCode.LOCKED_TECH,
                f"Building {building_type!r} requires milestone {spec.unlocked_by!r}",
            )
        if not self._has_items(spec.build_cost):
            return ActionResult.failure(
                BridgeErrorCode.INSUFFICIENT_ITEMS,
                f"Missing build cost for {building_type}: need {spec.build_cost}",
                payload={"required": spec.build_cost},
            )

        actual_transform = transform
        if spec.category == BuildingCategory.EXTRACTOR:
            if not target_node_id or target_node_id not in self._nodes:
                return ActionResult.failure(
                    BridgeErrorCode.INVALID_TARGET,
                    "Extractor placement requires a valid target_node_id",
                )
            node = self._nodes[target_node_id]
            if node.occupied_by_building_id is not None:
                return ActionResult.failure(
                    BridgeErrorCode.NODE_OCCUPIED,
                    f"Node {target_node_id} is already occupied by {node.occupied_by_building_id}",
                )
            actual_transform = Transform(position=node.position, yaw_deg=transform.yaw_deg)

        if recipe_id is not None:
            check = self._validate_recipe_for_building(building_type, recipe_id)
            if check is not None:
                return check

        new_box = AABB3D.from_building_pose(actual_transform, spec.size)
        for existing in self._buildings.values():
            ex_spec = self.catalog.get_building(existing.building_type)
            if new_box.intersects(existing.aabb(ex_spec)):
                return ActionResult.failure(
                    BridgeErrorCode.COLLISION_DETECTED,
                    f"Placement of {building_type} collides with {existing.building_id} "
                    f"({existing.building_type})",
                    payload={"colliding_building_id": existing.building_id},
                )

        self._consume_items(spec.build_cost)
        bld_id = self._next_id(f"bld_{building_type}")
        state = PlacedBuildingState(
            building_id=bld_id,
            building_type=building_type,
            transform=actual_transform,
            recipe_id=recipe_id,
            clock_speed=max(0.01, min(clock_speed, 2.5)),
            target_node_id=target_node_id,
            status_reason="placed",
        )
        self._buildings[bld_id] = state
        if target_node_id:
            self._nodes[target_node_id].occupied_by_building_id = bld_id

        return ActionResult.success(
            message=f"Placed {spec.name} ({bld_id})",
            entity_id=bld_id,
        )

    def _validate_recipe_for_building(
        self, building_type: str, recipe_id: str
    ) -> ActionResult | None:
        if recipe_id not in self.catalog.recipes:
            return ActionResult.failure(
                BridgeErrorCode.INVALID_RECIPE, f"Unknown recipe: {recipe_id}"
            )
        recipe = self.catalog.get_recipe(recipe_id)
        if recipe.unlocked_by and recipe.unlocked_by not in self._completed_milestones:
            return ActionResult.failure(
                BridgeErrorCode.LOCKED_TECH,
                f"Recipe {recipe_id!r} requires milestone {recipe.unlocked_by!r}",
            )
        if building_type not in recipe.produced_in:
            return ActionResult.failure(
                BridgeErrorCode.INVALID_RECIPE,
                f"Recipe {recipe_id!r} cannot run in {building_type!r}",
            )
        return None

    def set_recipe(self, building_id: str, recipe_id: str) -> ActionResult:
        bld = self._buildings.get(building_id)
        if bld is None:
            return ActionResult.failure(
                BridgeErrorCode.INVALID_TARGET, f"Unknown building: {building_id}"
            )
        err = self._validate_recipe_for_building(bld.building_type, recipe_id)
        if err is not None:
            return err
        bld.recipe_id = recipe_id
        bld.craft_progress_sec = 0.0
        return ActionResult.success(message=f"Set recipe {recipe_id} on {building_id}")

    def connect_conveyor(
        self,
        src_building_id: str,
        src_port: int,
        dst_building_id: str,
        dst_port: int,
        belt_type: str = "conveyor_belt_mk1",
    ) -> ActionResult:
        src = self._buildings.get(src_building_id)
        dst = self._buildings.get(dst_building_id)
        if src is None or dst is None:
            return ActionResult.failure(
                BridgeErrorCode.INVALID_TARGET, "Invalid source or destination building_id"
            )
        if belt_type not in self.catalog.buildings:
            return ActionResult.failure(
                BridgeErrorCode.INVALID_TARGET, f"Unknown belt type: {belt_type}"
            )
        belt_spec = self.catalog.get_building(belt_type)
        if belt_spec.unlocked_by and belt_spec.unlocked_by not in self._completed_milestones:
            return ActionResult.failure(
                BridgeErrorCode.LOCKED_TECH,
                f"Belt {belt_type!r} requires milestone {belt_spec.unlocked_by!r}",
            )
        src_spec = self.catalog.get_building(src.building_type)
        dst_spec = self.catalog.get_building(dst.building_type)
        if src_port < 0 or src_port >= src_spec.output_ports:
            return ActionResult.failure(
                BridgeErrorCode.INVALID_PORT,
                f"{src_building_id} output port {src_port} out of range (max {src_spec.output_ports})",
            )
        if dst_port < 0 or dst_port >= dst_spec.input_ports:
            return ActionResult.failure(
                BridgeErrorCode.INVALID_PORT,
                f"{dst_building_id} input port {dst_port} out of range (max {dst_spec.input_ports})",
            )
        for edge in self._belts.values():
            if edge.src_building_id == src_building_id and edge.src_port == src_port:
                return ActionResult.failure(
                    BridgeErrorCode.PORT_ALREADY_CONNECTED,
                    f"Source port {src_building_id}:{src_port} already connected",
                )
            if edge.dst_building_id == dst_building_id and edge.dst_port == dst_port:
                return ActionResult.failure(
                    BridgeErrorCode.PORT_ALREADY_CONNECTED,
                    f"Destination port {dst_building_id}:{dst_port} already connected",
                )

        if not self._has_items(belt_spec.build_cost):
            return ActionResult.failure(
                BridgeErrorCode.INSUFFICIENT_ITEMS,
                f"Missing belt cost: {belt_spec.build_cost}",
            )
        self._consume_items(belt_spec.build_cost)
        belt_id = self._next_id("belt")
        self._belts[belt_id] = ConveyorEdgeState(
            belt_id=belt_id,
            belt_type=belt_type,
            src_building_id=src_building_id,
            src_port=src_port,
            dst_building_id=dst_building_id,
            dst_port=dst_port,
        )
        return ActionResult.success(
            message=f"Connected {belt_type} {src_building_id}:{src_port} -> {dst_building_id}:{dst_port}",
            entity_id=belt_id,
        )

    def _power_degree(self, entity_id: str) -> int:
        return sum(
            1
            for p in self._power_lines.values()
            if p.entity_a_id == entity_id or p.entity_b_id == entity_id
        )

    def connect_power(self, entity_a_id: str, entity_b_id: str) -> ActionResult:
        if entity_a_id == entity_b_id:
            return ActionResult.failure(
                BridgeErrorCode.INVALID_TARGET, "Cannot connect entity power to itself"
            )
        a = self._buildings.get(entity_a_id)
        b = self._buildings.get(entity_b_id)
        if a is None or b is None:
            return ActionResult.failure(
                BridgeErrorCode.INVALID_TARGET, "Unknown building ID in connect_power"
            )
        for line in self._power_lines.values():
            if {line.entity_a_id, line.entity_b_id} == {entity_a_id, entity_b_id}:
                return ActionResult.success(
                    message="Power line already exists", entity_id=line.line_id
                )

        spec_a = self.catalog.get_building(a.building_type)
        spec_b = self.catalog.get_building(b.building_type)
        if self._power_degree(entity_a_id) >= spec_a.max_power_connections:
            return ActionResult.failure(
                BridgeErrorCode.POWER_CONNECTION_LIMIT,
                f"{entity_a_id} ({a.building_type}) reached max power connections ({spec_a.max_power_connections})",
            )
        if self._power_degree(entity_b_id) >= spec_b.max_power_connections:
            return ActionResult.failure(
                BridgeErrorCode.POWER_CONNECTION_LIMIT,
                f"{entity_b_id} ({b.building_type}) reached max power connections ({spec_b.max_power_connections})",
            )

        cable_cost = {"cable": 1}
        if not self._has_items(cable_cost):
            return ActionResult.failure(
                BridgeErrorCode.INSUFFICIENT_ITEMS, "Need 1x cable to connect power line"
            )
        self._consume_items(cable_cost)
        line_id = self._next_id("pwr")
        self._power_lines[line_id] = PowerConnectionState(
            line_id=line_id, entity_a_id=entity_a_id, entity_b_id=entity_b_id
        )
        return ActionResult.success(
            message=f"Connected power {entity_a_id} <-> {entity_b_id}",
            entity_id=line_id,
        )

    def reset_power_fuse(self) -> ActionResult:
        self._power_tripped = False
        summary = self._compute_power_summary()
        if summary.is_tripped:
            return ActionResult.failure(
                BridgeErrorCode.POWER_TRIPPED,
                f"Fuse tripped again immediately: demand {summary.total_consumption_mw:.1f} MW > "
                f"capacity {summary.total_capacity_mw:.1f} MW",
            )
        return ActionResult.success("Power fuse reset successfully")

    def transfer_to_building(
        self,
        building_id: str,
        item_id: str,
        count: int,
        buffer_kind: str = "fuel",
    ) -> ActionResult:
        bld = self._buildings.get(building_id)
        if bld is None:
            return ActionResult.failure(
                BridgeErrorCode.INVALID_TARGET, f"Unknown building: {building_id}"
            )
        avail = self._player.inventory.get(item_id, 0)
        qty = min(max(0, count), avail)
        if qty <= 0:
            return ActionResult.failure(
                BridgeErrorCode.INSUFFICIENT_ITEMS,
                f"Player has no {item_id} to transfer",
            )
        self._consume_items({item_id: qty})
        target_buf = bld.fuel_buffer if buffer_kind == "fuel" else bld.input_buffer
        target_buf[item_id] = target_buf.get(item_id, 0) + qty
        return ActionResult.success(
            message=f"Transferred {qty}x {item_id} to {building_id} ({buffer_kind})",
            payload={"transferred": qty},
        )

    def collect_from_building(
        self,
        building_id: str,
        item_id: str | None = None,
        max_count: int = 500,
    ) -> ActionResult:
        bld = self._buildings.get(building_id)
        if bld is None:
            return ActionResult.failure(
                BridgeErrorCode.INVALID_TARGET, f"Unknown building: {building_id}"
            )
        spec = self.catalog.get_building(bld.building_type)
        # Storage containers store items in input_buffer/output_buffer combined
        buffers = (
            [bld.output_buffer, bld.input_buffer]
            if spec.category == BuildingCategory.STORAGE
            else [bld.output_buffer]
        )
        collected: dict[str, int] = {}
        remaining_quota = max_count
        for buf in buffers:
            for k in list(buf.keys()):
                if item_id is not None and k != item_id:
                    continue
                take = min(buf[k], remaining_quota)
                if take > 0:
                    self._add_player_items(k, take)
                    collected[k] = collected.get(k, 0) + take
                    buf[k] -= take
                    remaining_quota -= take
                    if buf[k] <= 0:
                        buf.pop(k, None)
                if remaining_quota <= 0:
                    break
        return ActionResult.success(
            message=f"Collected {collected} from {building_id}",
            payload={"collected": collected},
        )

    def dismantle_building(self, building_id: str) -> ActionResult:
        bld = self._buildings.get(building_id)
        if bld is None or bld.building_type == "hub":
            return ActionResult.failure(
                BridgeErrorCode.INVALID_TARGET, f"Cannot dismantle {building_id}"
            )
        spec = self.catalog.get_building(bld.building_type)
        for item_id, qty in spec.build_cost.items():
            self._add_player_items(item_id, qty)
        for buf in (bld.input_buffer, bld.output_buffer, bld.fuel_buffer):
            for item_id, qty in buf.items():
                self._add_player_items(item_id, qty)
        if bld.target_node_id and bld.target_node_id in self._nodes:
            self._nodes[bld.target_node_id].occupied_by_building_id = None

        # Remove attached belts and power lines
        for belt_id in [
            bid
            for bid, e in self._belts.items()
            if e.src_building_id == building_id or e.dst_building_id == building_id
        ]:
            belt_spec = self.catalog.get_building(self._belts[belt_id].belt_type)
            for k, v in belt_spec.build_cost.items():
                self._add_player_items(k, v)
            self._belts.pop(belt_id, None)

        for line_id in [
            lid
            for lid, p in self._power_lines.items()
            if p.entity_a_id == building_id or p.entity_b_id == building_id
        ]:
            self._add_player_items("cable", 1)
            self._power_lines.pop(line_id, None)

        self._buildings.pop(building_id, None)
        return ActionResult.success(f"Dismantled {building_id}")

    def select_milestone(self, milestone_id: str) -> ActionResult:
        if milestone_id not in self.catalog.milestones:
            return ActionResult.failure(
                BridgeErrorCode.INVALID_TARGET, f"Unknown milestone: {milestone_id}"
            )
        if milestone_id in self._completed_milestones:
            return ActionResult.success(f"Milestone {milestone_id} already completed")
        if self._active_milestone_id != milestone_id:
            self._active_milestone_id = milestone_id
            self._milestone_submitted = {}
        return ActionResult.success(f"Selected milestone {milestone_id}")

    def submit_milestone_items(self, items: dict[str, int]) -> ActionResult:
        if not self._active_milestone_id:
            return ActionResult.failure(
                BridgeErrorCode.INVALID_TARGET, "No active milestone selected"
            )
        ms = self.catalog.get_milestone(self._active_milestone_id)
        submitted_now: dict[str, int] = {}
        for item_id, qty in items.items():
            if item_id not in ms.cost or qty <= 0:
                continue
            needed = ms.cost[item_id] - self._milestone_submitted.get(item_id, 0)
            avail = self._player.inventory.get(item_id, 0)
            take = min(qty, needed, avail)
            if take > 0:
                self._consume_items({item_id: take})
                self._milestone_submitted[item_id] = (
                    self._milestone_submitted.get(item_id, 0) + take
                )
                submitted_now[item_id] = take
        return ActionResult.success(
            message=f"Submitted {submitted_now} toward {ms.name}",
            payload={
                "submitted_now": submitted_now,
                "total_submitted": dict(self._milestone_submitted),
                "required": dict(ms.cost),
            },
        )

    def launch_milestone(self) -> ActionResult:
        if not self._active_milestone_id:
            return ActionResult.failure(
                BridgeErrorCode.INVALID_TARGET, "No active milestone selected"
            )
        ms = self.catalog.get_milestone(self._active_milestone_id)
        missing = {
            k: req - self._milestone_submitted.get(k, 0)
            for k, req in ms.cost.items()
            if self._milestone_submitted.get(k, 0) < req
        }
        if missing:
            return ActionResult.failure(
                BridgeErrorCode.INSUFFICIENT_ITEMS,
                f"Milestone {ms.id} still missing items: {missing}",
                payload={"missing": missing},
            )
        completed_id = ms.id
        self._completed_milestones.append(completed_id)
        self._active_milestone_id = None
        self._milestone_submitted = {}
        return ActionResult.success(
            message=f"Completed milestone {ms.name}!",
            payload={
                "completed_milestone": completed_id,
                "unlocked_recipes": list(ms.unlocks_recipes),
                "unlocked_buildings": list(ms.unlocks_buildings),
            },
        )

    # ------------------------------------------------------------------
    # Simulation Tick Engine
    # ------------------------------------------------------------------

    def _connected_power_components(self) -> list[set[str]]:
        adj: dict[str, set[str]] = {bid: set() for bid in self._buildings}
        for line in self._power_lines.values():
            if line.entity_a_id in adj and line.entity_b_id in adj:
                adj[line.entity_a_id].add(line.entity_b_id)
                adj[line.entity_b_id].add(line.entity_a_id)

        visited: set[str] = set()
        components: list[set[str]] = []
        for bid in adj:
            if bid in visited or not adj[bid]:
                continue
            comp: set[str] = set()
            queue: deque[str] = deque([bid])
            visited.add(bid)
            while queue:
                cur = queue.popleft()
                comp.add(cur)
                for nxt in adj[cur]:
                    if nxt not in visited:
                        visited.add(nxt)
                        queue.append(nxt)
            components.append(comp)
        return components

    def _generator_has_fuel(self, bld: PlacedBuildingState) -> bool:
        if bld.fuel_energy_remaining_mj > 0:
            return True
        # Auto-pull fuel from belt-fed input_buffer as supported in Satisfactory 1.0
        for buf in (bld.fuel_buffer, bld.input_buffer):
            for item_id, qty in buf.items():
                if qty > 0 and self.catalog.get_item(item_id).energy_mj > 0:
                    return True
        return False

    def _machine_wants_power(self, bld: PlacedBuildingState) -> bool:
        spec = self.catalog.get_building(bld.building_type)
        if spec.power_usage_mw <= 0:
            return False
        if spec.category == BuildingCategory.EXTRACTOR:
            return bld.target_node_id is not None
        if spec.category == BuildingCategory.PRODUCTION and bld.recipe_id:
            recipe = self.catalog.get_recipe(bld.recipe_id)
            return all(bld.input_buffer.get(k, 0) >= v for k, v in recipe.ingredients.items())
        return False

    def _compute_power_summary(self) -> PowerGridSummary:
        total_cap = 0.0
        total_cons = 0.0
        max_demand = 0.0

        for bld in self._buildings.values():
            spec = self.catalog.get_building(bld.building_type)
            if spec.power_usage_mw > 0:
                max_demand += spec.power_usage_mw * (bld.clock_speed**1.321928)

        for comp in self._connected_power_components():
            comp_cap = 0.0
            comp_cons = 0.0
            has_generator = False
            for bid in comp:
                bld = self._buildings[bid]
                spec = self.catalog.get_building(bld.building_type)
                if spec.category == BuildingCategory.GENERATOR:
                    has_generator = True
                    if self._generator_has_fuel(bld):
                        comp_cap += spec.power_generation_mw
                elif self._machine_wants_power(bld):
                    comp_cons += spec.power_usage_mw * (bld.clock_speed**1.321928)
            total_cap += comp_cap
            total_cons += comp_cons
            if has_generator and comp_cons > comp_cap and comp_cons > 0:
                self._power_tripped = True

        return PowerGridSummary(
            total_capacity_mw=round(total_cap, 2),
            total_consumption_mw=0.0 if self._power_tripped else round(total_cons, 2),
            max_demand_mw=round(max_demand, 2),
            is_tripped=self._power_tripped,
        )

    def step_simulation(self, duration_sec: float = 1.0) -> WorldSnapshot:
        steps = max(1, int(round(duration_sec)))
        dt = duration_sec / steps
        for _ in range(steps):
            self._step_once(dt)
        return self.get_world_snapshot()

    def _step_once(self, dt: float) -> None:
        self._tick += 1
        self._elapsed_sec += dt

        # 1. Logistics helper structures (storage, splitters, mergers)
        for bld in self._buildings.values():
            spec = self.catalog.get_building(bld.building_type)
            if spec.category == BuildingCategory.STORAGE or bld.building_type == "merger":
                for item_id, qty in list(bld.input_buffer.items()):
                    if qty > 0:
                        bld.output_buffer[item_id] = bld.output_buffer.get(item_id, 0) + qty
                        bld.input_buffer.pop(item_id, None)
            elif bld.building_type == "biomass_burner":
                # Move belt-fed fuel items from input_buffer -> fuel_buffer
                for item_id, qty in list(bld.input_buffer.items()):
                    if qty > 0 and self.catalog.get_item(item_id).energy_mj > 0:
                        bld.fuel_buffer[item_id] = bld.fuel_buffer.get(item_id, 0) + qty
                        bld.input_buffer.pop(item_id, None)

        # 2. Evaluate power components and consume generator fuel
        powered_buildings: set[str] = set()
        for comp in self._connected_power_components():
            comp_cap = 0.0
            comp_cons = 0.0
            has_generator = False
            generators: list[PlacedBuildingState] = []
            for bid in comp:
                bld = self._buildings[bid]
                spec = self.catalog.get_building(bld.building_type)
                if spec.category == BuildingCategory.GENERATOR:
                    has_generator = True
                    if self._generator_has_fuel(bld):
                        comp_cap += spec.power_generation_mw
                        generators.append(bld)
                elif self._machine_wants_power(bld):
                    comp_cons += spec.power_usage_mw * (bld.clock_speed**1.321928)

            if has_generator and comp_cons > comp_cap and comp_cons > 0:
                self._power_tripped = True

            if not self._power_tripped and comp_cap > 0:
                powered_buildings.update(comp)
                load_ratio = min(1.0, comp_cons / comp_cap) if comp_cap > 0 else 0.0
                for gen in generators:
                    gen_spec = self.catalog.get_building(gen.building_type)
                    mj_needed = gen_spec.power_generation_mw * load_ratio * dt
                    while gen.fuel_energy_remaining_mj < mj_needed:
                        consumed_item = False
                        for item_id, qty in list(gen.fuel_buffer.items()):
                            energy = self.catalog.get_item(item_id).energy_mj
                            if qty > 0 and energy > 0:
                                gen.fuel_buffer[item_id] -= 1
                                if gen.fuel_buffer[item_id] <= 0:
                                    gen.fuel_buffer.pop(item_id, None)
                                gen.fuel_energy_remaining_mj += energy
                                consumed_item = True
                                break
                        if not consumed_item:
                            break
                    gen.fuel_energy_remaining_mj = max(
                        0.0, gen.fuel_energy_remaining_mj - mj_needed
                    )
                    gen.is_running = load_ratio > 0
                    gen.status_reason = "generating" if gen.is_running else "standby"

        # 3. Extractors & Production machines
        for bid, bld in self._buildings.items():
            spec = self.catalog.get_building(bld.building_type)
            if spec.category == BuildingCategory.EXTRACTOR:
                if bid not in powered_buildings or not bld.target_node_id:
                    bld.is_running = False
                    bld.status_reason = "no_power" if not self._power_tripped else "power_tripped"
                    continue
                node = self._nodes[bld.target_node_id]
                rate_per_sec = (
                    spec.base_extraction_per_min * node.purity.multiplier * bld.clock_speed / 60.0
                )
                acc = self._extractor_carry.get(bid, 0.0) + rate_per_sec * dt
                whole = int(acc)
                self._extractor_carry[bid] = acc - whole
                if whole > 0:
                    cur_out = bld.output_buffer.get(node.resource_item_id, 0)
                    if cur_out < 100:
                        bld.output_buffer[node.resource_item_id] = min(100, cur_out + whole)
                bld.is_running = True
                bld.status_reason = "extracting"

            elif spec.category == BuildingCategory.PRODUCTION:
                if not bld.recipe_id:
                    bld.is_running = False
                    bld.status_reason = "no_recipe"
                    continue
                if bid not in powered_buildings:
                    bld.is_running = False
                    bld.status_reason = "no_power" if not self._power_tripped else "power_tripped"
                    continue
                recipe = self.catalog.get_recipe(bld.recipe_id)
                has_inputs = all(
                    bld.input_buffer.get(k, 0) >= v for k, v in recipe.ingredients.items()
                )
                if not has_inputs:
                    bld.is_running = False
                    bld.status_reason = "starved_input"
                    continue
                output_full = any(
                    bld.output_buffer.get(k, 0) >= self.catalog.get_item(k).stack_size
                    for k in recipe.products
                )
                if output_full:
                    bld.is_running = False
                    bld.status_reason = "blocked_output"
                    continue

                bld.is_running = True
                bld.status_reason = "producing"
                bld.craft_progress_sec += dt * bld.clock_speed
                eff_duration = recipe.duration_sec
                while bld.craft_progress_sec >= eff_duration:
                    if not all(
                        bld.input_buffer.get(k, 0) >= v for k, v in recipe.ingredients.items()
                    ):
                        break
                    bld.craft_progress_sec -= eff_duration
                    for k, v in recipe.ingredients.items():
                        bld.input_buffer[k] -= v
                        if bld.input_buffer[k] <= 0:
                            bld.input_buffer.pop(k, None)
                    for k, v in recipe.products.items():
                        bld.output_buffer[k] = bld.output_buffer.get(k, 0) + v

        # 4. Conveyor Belt & Splitter transfers
        outgoing_by_src: dict[str, list[ConveyorEdgeState]] = {}
        for edge in self._belts.values():
            outgoing_by_src.setdefault(edge.src_building_id, []).append(edge)

        for src_id, edges in outgoing_by_src.items():
            src_bld = self._buildings[src_id]
            if src_bld.building_type == "splitter":
                self._step_splitter(src_bld, edges, dt)
            else:
                for edge in edges:
                    self._step_single_belt(src_bld, self._buildings[edge.dst_building_id], edge, dt)

    def _step_single_belt(
        self,
        src: PlacedBuildingState,
        dst: PlacedBuildingState,
        edge: ConveyorEdgeState,
        dt: float,
    ) -> None:
        belt_spec = self.catalog.get_building(edge.belt_type)
        acc = self._belt_carry.get(edge.belt_id, 0.0) + (belt_spec.max_belt_throughput / 60.0) * dt
        quota = int(acc)
        if quota <= 0:
            self._belt_carry[edge.belt_id] = acc
            return

        moved = 0
        for item_id in list(src.output_buffer.keys()):
            if moved >= quota:
                break
            avail = src.output_buffer.get(item_id, 0)
            if avail <= 0:
                continue
            if not self._can_accept_item(dst, item_id):
                continue
            take = min(avail, quota - moved)
            src.output_buffer[item_id] -= take
            if src.output_buffer[item_id] <= 0:
                src.output_buffer.pop(item_id, None)
            dst.input_buffer[item_id] = dst.input_buffer.get(item_id, 0) + take
            moved += take

        self._belt_carry[edge.belt_id] = (acc - quota) if moved > 0 else min(acc, 1.0)

    def _step_splitter(
        self,
        splitter: PlacedBuildingState,
        edges: list[ConveyorEdgeState],
        dt: float,
    ) -> None:
        if not edges or not splitter.input_buffer:
            return
        edges_sorted = sorted(edges, key=lambda e: e.src_port)
        max_rate = max(
            self.catalog.get_building(e.belt_type).max_belt_throughput for e in edges_sorted
        )
        key = f"split_{splitter.building_id}"
        acc = self._belt_carry.get(key, 0.0) + (max_rate / 60.0) * dt
        quota = int(acc)
        if quota <= 0:
            self._belt_carry[key] = acc
            return

        idx = self._splitter_rr.get(splitter.building_id, 0)
        moved = 0
        for _ in range(quota):
            item_id = next((k for k, v in splitter.input_buffer.items() if v > 0), None)
            if item_id is None:
                break
            placed = False
            for offset in range(len(edges_sorted)):
                edge = edges_sorted[(idx + offset) % len(edges_sorted)]
                dst = self._buildings[edge.dst_building_id]
                if self._can_accept_item(dst, item_id):
                    splitter.input_buffer[item_id] -= 1
                    if splitter.input_buffer[item_id] <= 0:
                        splitter.input_buffer.pop(item_id, None)
                    dst.input_buffer[item_id] = dst.input_buffer.get(item_id, 0) + 1
                    idx = (idx + offset + 1) % len(edges_sorted)
                    moved += 1
                    placed = True
                    break
            if not placed:
                break
        self._splitter_rr[splitter.building_id] = idx
        self._belt_carry[key] = (acc - quota) if moved > 0 else min(acc, 1.0)

    def _can_accept_item(self, dst: PlacedBuildingState, item_id: str) -> bool:
        spec = self.catalog.get_building(dst.building_type)
        stack_limit = self.catalog.get_item(item_id).stack_size
        if spec.category == BuildingCategory.PRODUCTION:
            if not dst.recipe_id:
                return False
            recipe = self.catalog.get_recipe(dst.recipe_id)
            if item_id not in recipe.ingredients:
                return False
            return dst.input_buffer.get(item_id, 0) < stack_limit
        if dst.building_type == "biomass_burner":
            return (
                self.catalog.get_item(item_id).energy_mj > 0
                and dst.fuel_buffer.get(item_id, 0) < stack_limit
            )
        if spec.category == BuildingCategory.STORAGE:
            total_stacks = sum(
                (qty + self.catalog.get_item(k).stack_size - 1)
                // self.catalog.get_item(k).stack_size
                for k, qty in dst.output_buffer.items()
            )
            return total_stacks < 24
        return sum(dst.input_buffer.values()) < 30
