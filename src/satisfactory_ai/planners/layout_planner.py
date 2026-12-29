"""3D spatial layout, manifold splitter/merger routing, and power pole planner."""

from __future__ import annotations

from pydantic import BaseModel, Field

from satisfactory_ai.domain.catalog import GameCatalog
from satisfactory_ai.domain.entities import BuildingCategory, WorldSnapshot
from satisfactory_ai.domain.spatial import AABB3D, Transform, Vec3
from satisfactory_ai.planners.production_planner import ProductionPlan


class PlannedBuilding(BaseModel):
    """Blueprint entry for a single building to place in the world."""

    plan_key: str
    building_type: str
    transform: Transform
    recipe_id: str | None = None
    target_node_id: str | None = None
    clock_speed: float = 1.0
    produces_item_id: str | None = None


class PlannedBelt(BaseModel):
    """Blueprint entry for a conveyor connection between two planned buildings."""

    src_key: str
    src_port: int = 0
    dst_key: str
    dst_port: int = 0
    belt_type: str = "conveyor_belt_mk1"


class PlannedPowerLink(BaseModel):
    """Blueprint entry for a power cable between two planned (or existing) entities."""

    key_a: str
    key_b: str


class LayoutPlan(BaseModel):
    """Collision-checked 3D factory blueprint ready for sequential execution."""

    anchor: Vec3
    buildings: list[PlannedBuilding]
    belts: list[PlannedBelt]
    power_links: list[PlannedPowerLink]
    entry_power_pole_key: str | None = None
    total_bom: dict[str, int] = Field(default_factory=dict)


class SpatialLayoutPlanner:
    """Compiles a mathematical `ProductionPlan` into a 3D collision-free blueprint."""

    STAGE_SPACING_X = 22.0
    MACHINE_SPACING_Y = 18.0
    LOGISTICS_OFFSET_X = 8.0

    def __init__(self, catalog: GameCatalog) -> None:
        self.catalog = catalog

    def compile_layout(
        self,
        production_plan: ProductionPlan,
        snapshot: WorldSnapshot,
        anchor: Vec3 | None = None,
        include_output_storage: bool = True,
    ) -> LayoutPlan:
        completed = set(snapshot.completed_milestones)
        logistics_unlocked = self.catalog.is_building_unlocked("splitter", completed) and (
            self.catalog.is_building_unlocked("merger", completed)
        )
        belt_type = (
            "conveyor_belt_mk2"
            if self.catalog.is_building_unlocked("conveyor_belt_mk2", completed)
            else "conveyor_belt_mk1"
        )

        occupied_boxes: list[AABB3D] = [
            b.aabb(self.catalog.get_building(b.building_type)) for b in snapshot.buildings
        ]
        base_anchor = anchor or self._find_clear_anchor(occupied_boxes)

        buildings: list[PlannedBuilding] = []
        belts: list[PlannedBelt] = []
        power_links: list[PlannedPowerLink] = []

        # Track producers by item_id -> list[(plan_key, out_port)]
        producers_by_item: dict[str, list[tuple[str, int]]] = {}
        # Track consumers by item_id -> list[(plan_key, in_port)]
        consumers_by_item: dict[str, list[tuple[str, int]]] = {}

        claimed_nodes = {
            n.node_id for n in snapshot.resource_nodes if n.occupied_by_building_id is not None
        }

        non_extractor_col = 0
        seq = 0

        def next_key(prefix: str) -> str:
            nonlocal seq
            seq += 1
            return f"{prefix}_{seq}"

        # 1. Place Extractors on free matching resource nodes, and Production stages on grid columns
        for stage in production_plan.stages:
            spec = self.catalog.get_building(stage.building_type)
            if spec.category == BuildingCategory.EXTRACTOR:
                free_nodes = [
                    n
                    for n in snapshot.resource_nodes
                    if n.resource_item_id == stage.item_id and n.node_id not in claimed_nodes
                ]
                if not free_nodes:
                    raise ValueError(f"No unoccupied resource node found for {stage.item_id!r}")
                count_to_place = min(stage.machine_count, len(free_nodes))
                for idx in range(count_to_place):
                    node = free_nodes[idx]
                    claimed_nodes.add(node.node_id)
                    key = next_key("miner")
                    tf = Transform(position=node.position, yaw_deg=0.0)
                    buildings.append(
                        PlannedBuilding(
                            plan_key=key,
                            building_type=stage.building_type,
                            transform=tf,
                            target_node_id=node.node_id,
                            clock_speed=1.0
                            if count_to_place < stage.machine_count
                            else stage.recommended_clock_speed,
                            produces_item_id=stage.item_id,
                        )
                    )
                    occupied_boxes.append(AABB3D.from_building_pose(tf, spec.size))
                    producers_by_item.setdefault(stage.item_id, []).append((key, 0))
            else:
                col_x = base_anchor.x + non_extractor_col * self.STAGE_SPACING_X
                non_extractor_col += 1
                recipe = self.catalog.get_recipe(stage.recipe_id) if stage.recipe_id else None
                ing_list = list(recipe.ingredients.keys()) if recipe else []

                effective_count = stage.machine_count if logistics_unlocked else 1
                for m_idx in range(effective_count):
                    pos = self._find_free_slot(
                        Vec3(
                            x=col_x,
                            y=base_anchor.y + m_idx * self.MACHINE_SPACING_Y,
                            z=base_anchor.z,
                        ),
                        spec.size,
                        occupied_boxes,
                    )
                    tf = Transform(position=pos, yaw_deg=0.0)
                    key = next_key(stage.building_type)
                    buildings.append(
                        PlannedBuilding(
                            plan_key=key,
                            building_type=stage.building_type,
                            transform=tf,
                            recipe_id=stage.recipe_id,
                            clock_speed=1.0
                            if effective_count < stage.machine_count
                            else stage.recommended_clock_speed,
                            produces_item_id=stage.item_id,
                        )
                    )
                    occupied_boxes.append(AABB3D.from_building_pose(tf, spec.size))
                    producers_by_item.setdefault(stage.item_id, []).append((key, 0))
                    for port_idx, ing_id in enumerate(ing_list):
                        consumers_by_item.setdefault(ing_id, []).append((key, port_idx))

        # 2. Place output Storage Containers for final target items
        if include_output_storage:
            storage_spec = self.catalog.get_building("storage_container")
            col_x = base_anchor.x + non_extractor_col * self.STAGE_SPACING_X
            for t_idx, target_item in enumerate(production_plan.targets):
                pos = self._find_free_slot(
                    Vec3(
                        x=col_x,
                        y=base_anchor.y + t_idx * self.MACHINE_SPACING_Y,
                        z=base_anchor.z,
                    ),
                    storage_spec.size,
                    occupied_boxes,
                )
                tf = Transform(position=pos, yaw_deg=0.0)
                key = next_key("storage")
                buildings.append(
                    PlannedBuilding(
                        plan_key=key,
                        building_type="storage_container",
                        transform=tf,
                        produces_item_id=target_item,
                    )
                )
                occupied_boxes.append(AABB3D.from_building_pose(tf, storage_spec.size))
                consumers_by_item.setdefault(target_item, []).append((key, 0))

        # 3. Synthesize Conveyor Belt & Merger/Splitter Manifold Topology
        building_pos_map = {b.plan_key: b.transform.position for b in buildings}
        for item_id, prods in producers_by_item.items():
            cons = consumers_by_item.get(item_id, [])
            if not prods or not cons:
                continue
            if len(prods) == 1 and len(cons) == 1:
                belts.append(
                    PlannedBelt(
                        src_key=prods[0][0],
                        src_port=prods[0][1],
                        dst_key=cons[0][0],
                        dst_port=cons[0][1],
                        belt_type=belt_type,
                    )
                )
                continue

            if not logistics_unlocked:
                # Pair 1-to-1 up to min(len(prods), len(cons)) when splitters/mergers are locked
                for (p_key, p_port), (c_key, c_port) in zip(prods, cons, strict=False):
                    belts.append(
                        PlannedBelt(
                            src_key=p_key,
                            src_port=p_port,
                            dst_key=c_key,
                            dst_port=c_port,
                            belt_type=belt_type,
                        )
                    )
                continue

            # Consolidate multiple producers with a Merger cascade (each merger: 3 in, 1 out)
            stream_src_key, stream_src_port = prods[0]
            merger_spec = self.catalog.get_building("merger")
            idx = 1
            while idx < len(prods):
                batch = prods[idx : idx + 2]
                idx += 2
                ref_pos = building_pos_map[stream_src_key]
                m_pos = self._find_free_slot(
                    Vec3(x=ref_pos.x + self.LOGISTICS_OFFSET_X, y=ref_pos.y, z=base_anchor.z),
                    merger_spec.size,
                    occupied_boxes,
                )
                m_tf = Transform(position=m_pos, yaw_deg=0.0)
                m_key = next_key("merger")
                buildings.append(
                    PlannedBuilding(plan_key=m_key, building_type="merger", transform=m_tf)
                )
                building_pos_map[m_key] = m_pos
                occupied_boxes.append(AABB3D.from_building_pose(m_tf, merger_spec.size))

                belts.append(
                    PlannedBelt(
                        src_key=stream_src_key,
                        src_port=stream_src_port,
                        dst_key=m_key,
                        dst_port=0,
                        belt_type=belt_type,
                    )
                )
                for b_i, (p_key, p_port) in enumerate(batch, start=1):
                    belts.append(
                        PlannedBelt(
                            src_key=p_key,
                            src_port=p_port,
                            dst_key=m_key,
                            dst_port=b_i,
                            belt_type=belt_type,
                        )
                    )
                stream_src_key, stream_src_port = m_key, 0

            # Fan-out consolidated stream to consumers using a Splitter cascade (1 in, 3 out)
            if len(cons) == 1:
                belts.append(
                    PlannedBelt(
                        src_key=stream_src_key,
                        src_port=stream_src_port,
                        dst_key=cons[0][0],
                        dst_port=cons[0][1],
                        belt_type=belt_type,
                    )
                )
            else:
                splitter_spec = self.catalog.get_building("splitter")
                remaining = list(cons)
                cur_src_key, cur_src_port = stream_src_key, stream_src_port
                while remaining:
                    ref_pos = building_pos_map[remaining[0][0]]
                    s_pos = self._find_free_slot(
                        Vec3(
                            x=ref_pos.x - self.LOGISTICS_OFFSET_X,
                            y=ref_pos.y,
                            z=base_anchor.z,
                        ),
                        splitter_spec.size,
                        occupied_boxes,
                    )
                    s_tf = Transform(position=s_pos, yaw_deg=0.0)
                    s_key = next_key("splitter")
                    buildings.append(
                        PlannedBuilding(plan_key=s_key, building_type="splitter", transform=s_tf)
                    )
                    building_pos_map[s_key] = s_pos
                    occupied_boxes.append(AABB3D.from_building_pose(s_tf, splitter_spec.size))

                    belts.append(
                        PlannedBelt(
                            src_key=cur_src_key,
                            src_port=cur_src_port,
                            dst_key=s_key,
                            dst_port=0,
                            belt_type=belt_type,
                        )
                    )

                    if len(remaining) <= 3:
                        for out_p, (c_key, c_port) in enumerate(remaining):
                            belts.append(
                                PlannedBelt(
                                    src_key=s_key,
                                    src_port=out_p,
                                    dst_key=c_key,
                                    dst_port=c_port,
                                    belt_type=belt_type,
                                )
                            )
                        remaining.clear()
                    else:
                        # Feed 2 consumers directly on ports 0 & 1, cascade port 2 to next splitter
                        for out_p in (0, 1):
                            c_key, c_port = remaining.pop(0)
                            belts.append(
                                PlannedBelt(
                                    src_key=s_key,
                                    src_port=out_p,
                                    dst_key=c_key,
                                    dst_port=c_port,
                                    belt_type=belt_type,
                                )
                            )
                        cur_src_key, cur_src_port = s_key, 2

        # 4. Daisy-chain Power Pole Mk.1 network (2 powered machines per pole -> max 4 links respected)
        powered_machines = [
            b for b in buildings if self.catalog.get_building(b.building_type).power_usage_mw > 0
        ]
        pole_spec = self.catalog.get_building("power_pole_mk1")
        pole_keys: list[str] = []

        for idx in range(0, len(powered_machines), 2):
            group = powered_machines[idx : idx + 2]
            ref = group[0].transform.position
            pole_pos = self._find_free_slot(
                Vec3(x=ref.x - 5.0, y=ref.y - 7.0, z=base_anchor.z),
                pole_spec.size,
                occupied_boxes,
            )
            pole_tf = Transform(position=pole_pos, yaw_deg=0.0)
            p_key = next_key("pole")
            buildings.append(
                PlannedBuilding(plan_key=p_key, building_type="power_pole_mk1", transform=pole_tf)
            )
            occupied_boxes.append(AABB3D.from_building_pose(pole_tf, pole_spec.size))
            pole_keys.append(p_key)

            for m in group:
                power_links.append(PlannedPowerLink(key_a=p_key, key_b=m.plan_key))

        for i in range(len(pole_keys) - 1):
            power_links.append(PlannedPowerLink(key_a=pole_keys[i], key_b=pole_keys[i + 1]))

        # 5. Compute exact Total Construction BOM (all buildings + poles + belts + power cables)
        total_bom: dict[str, int] = {}
        for b in buildings:
            b_cost = self.catalog.get_building(b.building_type).build_cost
            for item_id, qty in b_cost.items():
                total_bom[item_id] = total_bom.get(item_id, 0) + qty

        for belt in belts:
            belt_cost = self.catalog.get_building(belt.belt_type).build_cost
            for item_id, qty in belt_cost.items():
                total_bom[item_id] = total_bom.get(item_id, 0) + qty

        if power_links:
            # +1 extra cable for linking entry_power_pole_key to base power grid
            total_bom["cable"] = total_bom.get("cable", 0) + len(power_links) + 1

        return LayoutPlan(
            anchor=base_anchor,
            buildings=buildings,
            belts=belts,
            power_links=power_links,
            entry_power_pole_key=pole_keys[0] if pole_keys else None,
            total_bom=total_bom,
        )

    def _find_clear_anchor(self, occupied_boxes: list[AABB3D]) -> Vec3:
        """Pick a clean factory build zone along +X/+Y clear of existing structures."""
        candidate_y = 70.0
        probe_size = Vec3(x=80.0, y=50.0, z=20.0)
        for attempt in range(30):
            cand = Vec3(x=10.0, y=candidate_y + attempt * 55.0, z=0.0)
            probe = AABB3D.from_building_pose(
                Transform(position=Vec3(x=cand.x + 35.0, y=cand.y + 20.0, z=0.0)), probe_size
            )
            if not any(probe.intersects(box) for box in occupied_boxes):
                return cand
        return Vec3(x=150.0, y=150.0, z=0.0)

    @staticmethod
    def _find_free_slot(desired: Vec3, size: Vec3, occupied_boxes: list[AABB3D]) -> Vec3:
        """Nudge candidate coordinates on a 2m grid until zero 3D AABB overlap."""
        for dy_step in range(0, 40):
            for dx_step in range(0, 10):
                cand = Vec3(
                    x=desired.x + dx_step * 2.0,
                    y=desired.y + dy_step * 3.0,
                    z=desired.z,
                ).snap_to_grid(1.0)
                box = AABB3D.from_building_pose(Transform(position=cand), size)
                if not any(box.intersects(existing) for existing in occupied_boxes):
                    return cand
        raise RuntimeError(f"Unable to find collision-free placement near {desired}")
