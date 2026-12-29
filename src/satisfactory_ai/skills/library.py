"""Composable mid-level execution skills bridging strategic directives and GameBridge RPCs."""

from __future__ import annotations

import math
from typing import Any

from pydantic import BaseModel, Field

from satisfactory_ai.bridge.protocol import GameBridge
from satisfactory_ai.domain.catalog import GameCatalog
from satisfactory_ai.domain.entities import BuildingCategory
from satisfactory_ai.domain.spatial import AABB3D, Transform, Vec3
from satisfactory_ai.planners.layout_planner import LayoutPlan, SpatialLayoutPlanner


class SkillResult(BaseModel):
    ok: bool
    skill_name: str
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)


class SkillLibrary:
    """Verified mid-level skills with precondition checks, BOM resolution, and power-grid safety."""

    def __init__(self, bridge: GameBridge, catalog: GameCatalog) -> None:
        self.bridge = bridge
        self.catalog = catalog
        self.layout_planner = SpatialLayoutPlanner(catalog)

    # ------------------------------------------------------------------
    # Skill 1: Recursive Gathering & Hand-Crafting Bootstrap
    # ------------------------------------------------------------------

    def ensure_inventory_items(self, required: dict[str, int]) -> SkillResult:
        """Gather raw resources, sweep storage outputs, and recursively hand-craft deficit items."""
        self.collect_all_storage_outputs()
        completed = set(self.bridge.get_world_snapshot().completed_milestones)

        def acquire(item_id: str, target_qty: int, stack: set[str]) -> tuple[bool, str]:
            snap = self.bridge.get_world_snapshot()
            have = snap.player.inventory.get(item_id, 0)
            deficit = target_qty - have
            if deficit <= 0:
                return True, "already_in_inventory"

            item_spec = self.catalog.get_item(item_id)
            if item_spec.is_raw_resource:
                if item_id in ("leaves", "wood"):
                    loops = 0
                    while (
                        self.bridge.get_world_snapshot().player.inventory.get(item_id, 0)
                        < target_qty
                        and loops < 30
                    ):
                        res = self.bridge.gather_foliage(radius=30.0, max_items=60)
                        if not res.ok:
                            return False, res.message
                        loops += 1
                    return True, f"gathered_{item_id}"

                nodes = [n for n in snap.resource_nodes if n.resource_item_id == item_id]
                if not nodes:
                    return False, f"No resource node found for raw item {item_id!r}"
                nearest = min(nodes, key=lambda n: snap.player.position.distance_to(n.position))
                mv = self.bridge.move_to(nearest.position)
                if not mv.ok:
                    return False, mv.message
                rem = deficit
                while rem > 0:
                    batch = min(rem, 100)
                    hv = self.bridge.harvest_node(nearest.node_id, count=batch)
                    if not hv.ok:
                        return False, hv.message
                    rem -= batch
                return True, f"harvested_{item_id}"

            if item_id in stack:
                return False, f"Recursive craft cycle on {item_id!r}"

            candidates = [
                r
                for r in self.catalog.recipes_for_item(
                    item_id, completed_milestones=completed, require_machine=False
                )
                if r.hand_craftable
            ]
            if not candidates:
                return (
                    False,
                    f"Item {item_id!r} cannot be hand-crafted (requires automated factory)",
                )

            recipe = candidates[0]
            out_per_craft = recipe.products[item_id]
            batches = math.ceil(deficit / out_per_craft)

            next_stack = stack | {item_id}
            for ing_id, ing_qty in recipe.ingredients.items():
                cur_ing = self.bridge.get_world_snapshot().player.inventory.get(ing_id, 0)
                ok, msg = acquire(ing_id, cur_ing + ing_qty * batches, next_stack)
                if not ok:
                    return False, msg

            craft_res = self.bridge.hand_craft(recipe.id, count=batches)
            if not craft_res.ok:
                return False, craft_res.message
            return True, f"crafted_{batches}x_{recipe.id}"

        for item_id, qty in required.items():
            if qty <= 0:
                continue
            ok, reason = acquire(item_id, qty, set())
            if not ok:
                return SkillResult(
                    ok=False,
                    skill_name="ensure_inventory_items",
                    summary=reason,
                    details={"failed_item": item_id, "required": required},
                )

        return SkillResult(
            ok=True,
            skill_name="ensure_inventory_items",
            summary=f"Ensured BOM items: {required}",
            details={"required": required},
        )

    # ------------------------------------------------------------------
    # Skill 2: Scalable Power Plant Construction, Refueling & Fuse Recovery
    # ------------------------------------------------------------------

    def ensure_power_capacity(
        self, target_capacity_mw: float, biomass_per_burner: int = 80
    ) -> SkillResult:
        """Build Biomass Burners, link them to the expandable power spine, and refuel all burners."""
        snap = self.bridge.get_world_snapshot()
        burner_spec = self.catalog.get_building("biomass_burner")
        existing_burners = [b for b in snap.buildings if b.building_type == "biomass_burner"]
        current_potential_mw = len(existing_burners) * burner_spec.power_generation_mw
        add_count = max(
            0,
            math.ceil(
                (target_capacity_mw - current_potential_mw) / burner_spec.power_generation_mw
            ),
        )

        # Calculate total BOM for new burners + spine poles + cables + biomass fuel
        total_burners_after = len(existing_burners) + add_count
        bom: dict[str, int] = {}
        for item_id, qty in burner_spec.build_cost.items():
            bom[item_id] = bom.get(item_id, 0) + qty * add_count

        pole_cost = self.catalog.get_building("power_pole_mk1").build_cost
        est_poles = max(1, add_count + 1)
        for item_id, qty in pole_cost.items():
            bom[item_id] = bom.get(item_id, 0) + qty * est_poles
        bom["cable"] = bom.get("cable", 0) + est_poles * 2 + add_count
        bom["biomass"] = bom.get("biomass", 0) + total_burners_after * biomass_per_burner

        prep = self.ensure_inventory_items(bom)
        if not prep.ok:
            return SkillResult(
                ok=False,
                skill_name="ensure_power_capacity",
                summary=f"Failed to prepare power plant BOM: {prep.summary}",
            )

        placed_ids: list[str] = []
        for _ in range(add_count):
            cur_snap = self.bridge.get_world_snapshot()
            occupied = [
                b.aabb(self.catalog.get_building(b.building_type)) for b in cur_snap.buildings
            ]
            pos = self.layout_planner._find_free_slot(
                Vec3(x=-35.0, y=-45.0, z=0.0), burner_spec.size, occupied
            )
            res = self.bridge.place_building(
                building_type="biomass_burner",
                transform=Transform(position=pos, yaw_deg=0.0),
            )
            if not res.ok or not res.entity_id:
                return SkillResult(
                    ok=False,
                    skill_name="ensure_power_capacity",
                    summary=f"Burner placement failed: {res.message}",
                )
            placed_ids.append(res.entity_id)
            link_ok, link_msg = self._connect_entity_to_power_spine(res.entity_id)
            if not link_ok:
                return SkillResult(
                    ok=False,
                    skill_name="ensure_power_capacity",
                    summary=link_msg,
                )

        # Top up biomass fuel across every Biomass Burner and reset fuse if tripped
        cur_snap = self.bridge.get_world_snapshot()
        for bld in cur_snap.buildings:
            if bld.building_type == "biomass_burner":
                cur_fuel = bld.fuel_buffer.get("biomass", 0)
                need_fuel = max(0, biomass_per_burner - cur_fuel)
                if need_fuel > 0:
                    self.bridge.transfer_to_building(
                        bld.building_id, "biomass", need_fuel, buffer_kind="fuel"
                    )

        if self.bridge.get_world_snapshot().power_grid.is_tripped:
            fuse_res = self.bridge.reset_power_fuse()
            if not fuse_res.ok:
                return SkillResult(
                    ok=False,
                    skill_name="ensure_power_capacity",
                    summary=f"Power fuse reset failed: {fuse_res.message}",
                )

        final_grid = self.bridge.get_world_snapshot().power_grid
        return SkillResult(
            ok=True,
            skill_name="ensure_power_capacity",
            summary=(
                f"Power grid ready at {final_grid.total_capacity_mw:.1f} MW capacity "
                f"(added {len(placed_ids)} burners)"
            ),
            details={
                "added_burners": placed_ids,
                "capacity_mw": final_grid.total_capacity_mw,
            },
        )

    def _connect_entity_to_power_spine(self, target_entity_id: str) -> tuple[bool, str]:
        """Connect `target_entity_id` to the main power pole spine, expanding poles before 4/4 saturation."""
        snap = self.bridge.get_world_snapshot()
        degree: dict[str, int] = {b.building_id: 0 for b in snap.buildings}
        for line in snap.power_lines:
            degree[line.entity_a_id] = degree.get(line.entity_a_id, 0) + 1
            degree[line.entity_b_id] = degree.get(line.entity_b_id, 0) + 1

        poles = [b for b in snap.buildings if b.building_type == "power_pole_mk1"]
        pole_spec = self.catalog.get_building("power_pole_mk1")
        occupied: list[AABB3D] = [
            b.aabb(self.catalog.get_building(b.building_type)) for b in snap.buildings
        ]

        if not poles:
            # Bootstrap the very first spine pole
            pos = self.layout_planner._find_free_slot(
                Vec3(x=-25.0, y=-35.0, z=0.0), pole_spec.size, occupied
            )
            p_res = self.bridge.place_building(
                "power_pole_mk1", Transform(position=pos, yaw_deg=0.0)
            )
            if not p_res.ok or not p_res.entity_id:
                return False, f"Failed to place initial spine pole: {p_res.message}"
            c_res = self.bridge.connect_power(p_res.entity_id, target_entity_id)
            return c_res.ok, c_res.message

        # Prefer a pole with degree <= 2 so at least 1 expansion slot always remains
        roomy_poles = [p for p in poles if degree.get(p.building_id, 0) <= 2]
        if roomy_poles:
            chosen = roomy_poles[0]
            c_res = self.bridge.connect_power(chosen.building_id, target_entity_id)
            return c_res.ok, c_res.message

        # Otherwise find a pole with degree == 3, expand spine with a new pole, and attach target
        expandable = [p for p in poles if degree.get(p.building_id, 0) == 3]
        if not expandable:
            return False, "All power poles on grid are saturated (4/4 connections)"

        parent = expandable[0]
        prep = self.ensure_inventory_items({"wire": 3, "iron_rod": 1, "concrete": 1, "cable": 2})
        if not prep.ok:
            return False, prep.summary
        pos = self.layout_planner._find_free_slot(
            Vec3(
                x=parent.transform.position.x + 6.0,
                y=parent.transform.position.y,
                z=parent.transform.position.z,
            ),
            pole_spec.size,
            occupied,
        )
        p_res = self.bridge.place_building("power_pole_mk1", Transform(position=pos, yaw_deg=0.0))
        if not p_res.ok or not p_res.entity_id:
            return False, f"Failed to place expansion spine pole: {p_res.message}"
        link1 = self.bridge.connect_power(parent.building_id, p_res.entity_id)
        if not link1.ok:
            return False, link1.message
        link2 = self.bridge.connect_power(p_res.entity_id, target_entity_id)
        return link2.ok, link2.message

    # ------------------------------------------------------------------
    # Skill 3: Automated Production Line Construction
    # ------------------------------------------------------------------

    def build_production_line(self, layout: LayoutPlan) -> SkillResult:
        """Prepare BOM, place all machines/logistics/poles, wire belts & power, and join main grid."""
        prep = self.ensure_inventory_items(layout.total_bom)
        if not prep.ok:
            return SkillResult(
                ok=False,
                skill_name="build_production_line",
                summary=f"BOM preparation failed: {prep.summary}",
            )

        key_to_entity_id: dict[str, str] = {}
        output_storage_ids: list[str] = []

        for planned in layout.buildings:
            res = self.bridge.place_building(
                building_type=planned.building_type,
                transform=planned.transform,
                recipe_id=planned.recipe_id,
                target_node_id=planned.target_node_id,
                clock_speed=planned.clock_speed,
            )
            if not res.ok or not res.entity_id:
                return SkillResult(
                    ok=False,
                    skill_name="build_production_line",
                    summary=f"Failed placing {planned.plan_key} ({planned.building_type}): {res.message}",
                    details={"placed_so_far": key_to_entity_id},
                )
            key_to_entity_id[planned.plan_key] = res.entity_id
            if planned.building_type == "storage_container":
                output_storage_ids.append(res.entity_id)

        for belt in layout.belts:
            b_res = self.bridge.connect_conveyor(
                src_building_id=key_to_entity_id[belt.src_key],
                src_port=belt.src_port,
                dst_building_id=key_to_entity_id[belt.dst_key],
                dst_port=belt.dst_port,
                belt_type=belt.belt_type,
            )
            if not b_res.ok:
                return SkillResult(
                    ok=False,
                    skill_name="build_production_line",
                    summary=f"Belt connection failed ({belt.src_key} -> {belt.dst_key}): {b_res.message}",
                )

        for plink in layout.power_links:
            p_res = self.bridge.connect_power(
                key_to_entity_id[plink.key_a], key_to_entity_id[plink.key_b]
            )
            if not p_res.ok:
                return SkillResult(
                    ok=False,
                    skill_name="build_production_line",
                    summary=f"Internal power link failed ({plink.key_a} <-> {plink.key_b}): {p_res.message}",
                )

        if layout.entry_power_pole_key:
            entry_id = key_to_entity_id[layout.entry_power_pole_key]
            ok, msg = self._connect_entity_to_power_spine(entry_id)
            if not ok:
                return SkillResult(
                    ok=False,
                    skill_name="build_production_line",
                    summary=f"Failed connecting factory to main power spine: {msg}",
                )

        return SkillResult(
            ok=True,
            skill_name="build_production_line",
            summary=(
                f"Built production line ({len(layout.buildings)} buildings, "
                f"{len(layout.belts)} belts)"
            ),
            details={
                "entity_map": key_to_entity_id,
                "output_storage_ids": output_storage_ids,
            },
        )

    # ------------------------------------------------------------------
    # Skill 4: Production Tick Wait & Storage Collection
    # ------------------------------------------------------------------

    def collect_all_storage_outputs(self) -> dict[str, int]:
        snap = self.bridge.get_world_snapshot()
        totals: dict[str, int] = {}
        for bld in snap.buildings:
            spec = self.catalog.get_building(bld.building_type)
            if spec.category == BuildingCategory.STORAGE or (
                spec.category == BuildingCategory.PRODUCTION and bld.output_buffer
            ):
                res = self.bridge.collect_from_building(bld.building_id)
                for k, v in res.payload.get("collected", {}).items():
                    totals[k] = totals.get(k, 0) + v
        return totals

    def run_factory_and_collect(self, duration_sec: float = 60.0) -> SkillResult:
        """Keep burners fueled, advance factory ticks, and sweep output containers into inventory."""
        # Ensure burners don't starve mid-run
        snap = self.bridge.get_world_snapshot()
        burners = [b for b in snap.buildings if b.building_type == "biomass_burner"]
        if burners:
            low_burners = [b for b in burners if b.fuel_buffer.get("biomass", 0) < 25]
            if low_burners:
                self.ensure_inventory_items({"biomass": len(low_burners) * 50})
                for b in low_burners:
                    self.bridge.transfer_to_building(
                        b.building_id, "biomass", 50, buffer_kind="fuel"
                    )
            if self.bridge.get_world_snapshot().power_grid.is_tripped:
                self.bridge.reset_power_fuse()

        self.bridge.step_simulation(duration_sec=duration_sec)
        collected = self.collect_all_storage_outputs()
        return SkillResult(
            ok=True,
            skill_name="run_factory_and_collect",
            summary=f"Simulated {duration_sec:.0f}s and collected {collected}",
            details={"collected": collected},
        )

    # ------------------------------------------------------------------
    # Skill 5: Milestone Fulfillment & Launch
    # ------------------------------------------------------------------

    def complete_milestone(self, milestone_id: str) -> SkillResult:
        """Select milestone, gather/craft any hand-craftable shortfall, submit items, and launch."""
        ms = self.catalog.get_milestone(milestone_id)
        sel = self.bridge.select_milestone(milestone_id)
        if not sel.ok:
            return SkillResult(ok=False, skill_name="complete_milestone", summary=sel.message)

        self.collect_all_storage_outputs()
        snap = self.bridge.get_world_snapshot()
        if milestone_id in snap.completed_milestones:
            return SkillResult(
                ok=True,
                skill_name="complete_milestone",
                summary=f"Milestone {milestone_id} already completed",
            )

        still_needed: dict[str, int] = {}
        for item_id, req_qty in ms.cost.items():
            sub_qty = snap.milestone_submitted.get(item_id, 0)
            rem = req_qty - sub_qty
            if rem > 0:
                still_needed[item_id] = rem

        if still_needed:
            prep = self.ensure_inventory_items(still_needed)
            if not prep.ok:
                # Submit whatever partial items we already have in inventory
                self.bridge.submit_milestone_items(still_needed)
                return SkillResult(
                    ok=False,
                    skill_name="complete_milestone",
                    summary=f"Milestone {milestone_id} waiting on items: {prep.summary}",
                    details={"still_needed": still_needed},
                )
            sub = self.bridge.submit_milestone_items(still_needed)
            if not sub.ok:
                return SkillResult(ok=False, skill_name="complete_milestone", summary=sub.message)

        launch = self.bridge.launch_milestone()
        return SkillResult(
            ok=launch.ok,
            skill_name="complete_milestone",
            summary=launch.message,
            details=launch.payload,
        )

    # ------------------------------------------------------------------
    # Skill 6: Enemy Threat Assessment, Tactical Retreat & Melee Combat
    # ------------------------------------------------------------------

    def respond_to_threats(
        self,
        near_position: Vec3 | None = None,
        radius_m: float = 35.0,
        retreat_hp_threshold: float = 30.0,
    ) -> SkillResult:
        """Detect hostile creatures near target area; tactically retreat if low HP or engage with Xeno-Zapper."""
        snap = self.bridge.get_world_snapshot()
        center = near_position or snap.player.position
        hostiles = [
            c
            for c in snap.creatures
            if c.is_hostile and c.health > 0 and center.distance_2d(c.position) <= radius_m
        ]
        if not hostiles:
            return SkillResult(
                ok=True,
                skill_name="respond_to_threats",
                summary=f"Area clear of hostile creatures within {radius_m:.0f}m",
                details={"action": "clear", "eliminated": []},
            )

        hostiles.sort(key=lambda c: snap.player.position.distance_2d(c.position))
        if snap.player.health <= retreat_hp_threshold:
            nearest = hostiles[0]
            dx = snap.player.position.x - nearest.position.x
            dy = snap.player.position.y - nearest.position.y
            norm = math.hypot(dx, dy) or 1.0
            retreat_target = Vec3(
                x=snap.player.position.x + (dx / norm) * 35.0,
                y=snap.player.position.y + (dy / norm) * 35.0,
                z=snap.player.position.z,
            )
            mv = self.bridge.move_to(retreat_target)
            return SkillResult(
                ok=mv.ok,
                skill_name="respond_to_threats",
                summary=(
                    f"Low HP ({snap.player.health:.1f}): tactical retreat away from "
                    f"{nearest.species} ({nearest.creature_id})"
                ),
                details={
                    "action": "tactical_retreat",
                    "retreat_target": retreat_target.model_dump(),
                    "move_result": mv.model_dump(mode="json"),
                },
            )

        if snap.player.equipped_item != "xeno_zapper":
            eq = self.bridge.equip_item("xeno_zapper")
            if not eq.ok:
                return SkillResult(
                    ok=False,
                    skill_name="respond_to_threats",
                    summary=f"Cannot equip weapon against {len(hostiles)} hostile(s): {eq.message}",
                    details={
                        "action": "equip_failed",
                        "hostiles_detected": [c.model_dump() for c in hostiles],
                        "error_code": eq.code.value,
                    },
                )

        eliminated: list[str] = []
        combat_logs: list[dict[str, Any]] = []
        for target in hostiles:
            res = self.bridge.engage_creature(target.creature_id)
            combat_logs.append(res.model_dump(mode="json"))
            if not res.ok:
                return SkillResult(
                    ok=False,
                    skill_name="respond_to_threats",
                    summary=f"Combat failed against {target.creature_id}: {res.message}",
                    details={
                        "action": "combat_failed",
                        "eliminated": eliminated,
                        "combat_logs": combat_logs,
                    },
                )
            eliminated.append(target.creature_id)

        return SkillResult(
            ok=True,
            skill_name="respond_to_threats",
            summary=f"Neutralized {len(eliminated)} hostile creature(s) with Xeno-Zapper",
            details={
                "action": "eliminated_hostiles",
                "eliminated": eliminated,
                "combat_logs": combat_logs,
            },
        )
