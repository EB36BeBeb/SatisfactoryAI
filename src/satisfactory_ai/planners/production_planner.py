"""Deterministic DAG production chain, power budget, and BOM planner."""

from __future__ import annotations

import math

from pydantic import BaseModel, Field

from satisfactory_ai.domain.catalog import GameCatalog
from satisfactory_ai.domain.entities import NodePurity, RecipeSpec


class ProductionStage(BaseModel):
    """Single aggregated recipe or raw extraction stage in a production DAG."""

    item_id: str
    recipe_id: str | None = None
    building_type: str
    required_rate_per_min: float
    per_machine_output_per_min: float
    exact_machines: float
    machine_count: int
    recommended_clock_speed: float
    underclocked_power_mw: float
    max_power_mw: float
    inputs_per_min: dict[str, float] = Field(default_factory=dict)


class ProductionPlan(BaseModel):
    """Complete mathematical plan for a target factory output."""

    targets: dict[str, float]
    stages: list[ProductionStage]
    raw_resources_per_min: dict[str, float]
    total_underclocked_power_mw: float
    total_max_power_mw: float
    recommended_biomass_burners: int
    machine_bom: dict[str, int]


class ProductionChainPlanner:
    """Computes exact multi-stage machine ratios, raw ore rates, MW draw, and build BOM."""

    def __init__(self, catalog: GameCatalog) -> None:
        self.catalog = catalog

    def plan(
        self,
        targets: dict[str, float],
        completed_milestones: set[str] | None = None,
        default_node_purity: NodePurity = NodePurity.NORMAL,
        recipe_overrides: dict[str, str] | None = None,
    ) -> ProductionPlan:
        overrides = recipe_overrides or {}

        # 1. Select active recipe for each craftable item reachable from targets
        selected_recipe: dict[str, RecipeSpec] = {}
        visiting: set[str] = set()
        topo_order: list[str] = []  # downstream-first postorder reversal -> topological

        def visit(item_id: str) -> None:
            if item_id in selected_recipe or self.catalog.get_item(item_id).is_raw_resource:
                return
            if item_id in visiting:
                raise ValueError(f"Cyclic recipe dependency detected at {item_id!r}")
            visiting.add(item_id)

            if item_id in overrides:
                recipe = self.catalog.get_recipe(overrides[item_id])
            else:
                candidates = self.catalog.recipes_for_item(
                    item_id, completed_milestones=completed_milestones, require_machine=True
                )
                if not candidates:
                    raise ValueError(f"No unlocked machine recipe available for item {item_id!r}")
                recipe = candidates[0]

            selected_recipe[item_id] = recipe
            for ing_id in recipe.ingredients:
                visit(ing_id)
            visiting.remove(item_id)
            topo_order.append(item_id)

        for target_item, rate in targets.items():
            if rate > 0:
                visit(target_item)

        # `topo_order` currently has upstream leaves first and final targets last.
        # Reverse it to propagate demand strictly from downstream targets to upstream inputs!
        demand_per_min: dict[str, float] = {k: float(v) for k, v in targets.items() if v > 0}
        raw_resources: dict[str, float] = {}

        for item_id in list(demand_per_min.keys()):
            if self.catalog.get_item(item_id).is_raw_resource:
                raw_resources[item_id] = raw_resources.get(item_id, 0.0) + demand_per_min[item_id]

        crafted_stages_downstream_first: list[ProductionStage] = []
        for item_id in reversed(topo_order):
            needed_rate = demand_per_min.get(item_id, 0.0)
            if needed_rate <= 1e-9:
                continue
            recipe = selected_recipe[item_id]
            machine_id = recipe.primary_machine
            assert machine_id is not None
            machine_spec = self.catalog.get_building(machine_id)

            unit_out = recipe.output_rate_per_min(item_id, clock_speed=1.0)
            exact_machines = needed_rate / unit_out
            machine_count = max(1, math.ceil(exact_machines - 1e-9))
            clock = round(exact_machines / machine_count, 4)

            inputs_rate: dict[str, float] = {}
            for ing_id in recipe.ingredients:
                ing_rate = recipe.input_rate_per_min(ing_id, clock_speed=1.0) * exact_machines
                inputs_rate[ing_id] = round(ing_rate, 4)
                demand_per_min[ing_id] = demand_per_min.get(ing_id, 0.0) + ing_rate
                if self.catalog.get_item(ing_id).is_raw_resource:
                    raw_resources[ing_id] = raw_resources.get(ing_id, 0.0) + ing_rate

            underclock_mw = machine_count * machine_spec.power_usage_mw * (clock**1.321928)
            max_mw = machine_count * machine_spec.power_usage_mw

            crafted_stages_downstream_first.append(
                ProductionStage(
                    item_id=item_id,
                    recipe_id=recipe.id,
                    building_type=machine_id,
                    required_rate_per_min=round(needed_rate, 4),
                    per_machine_output_per_min=round(unit_out, 4),
                    exact_machines=round(exact_machines, 4),
                    machine_count=machine_count,
                    recommended_clock_speed=max(0.01, clock),
                    underclocked_power_mw=round(underclock_mw, 2),
                    max_power_mw=round(max_mw, 2),
                    inputs_per_min=inputs_rate,
                )
            )

        # 2. Add raw resource extractor stages (upstream first)
        extractor_stages: list[ProductionStage] = []
        miner_spec = self.catalog.get_building("miner_mk1")
        per_miner_rate = miner_spec.base_extraction_per_min * default_node_purity.multiplier

        for raw_id, raw_rate in sorted(raw_resources.items()):
            if raw_id in ("leaves", "wood"):
                continue
            exact_miners = raw_rate / per_miner_rate
            miner_count = max(1, math.ceil(exact_miners - 1e-9))
            clock = round(exact_miners / miner_count, 4)
            underclock_mw = miner_count * miner_spec.power_usage_mw * (clock**1.321928)
            max_mw = miner_count * miner_spec.power_usage_mw
            extractor_stages.append(
                ProductionStage(
                    item_id=raw_id,
                    recipe_id=None,
                    building_type="miner_mk1",
                    required_rate_per_min=round(raw_rate, 4),
                    per_machine_output_per_min=round(per_miner_rate, 4),
                    exact_machines=round(exact_miners, 4),
                    machine_count=miner_count,
                    recommended_clock_speed=max(0.01, clock),
                    underclocked_power_mw=round(underclock_mw, 2),
                    max_power_mw=round(max_mw, 2),
                    inputs_per_min={},
                )
            )

        stages = extractor_stages + list(reversed(crafted_stages_downstream_first))

        # 3. Aggregate power & base machine BOM
        total_underclock_mw = round(sum(s.underclocked_power_mw for s in stages), 2)
        total_max_mw = round(sum(s.max_power_mw for s in stages), 2)
        burner_spec = self.catalog.get_building("biomass_burner")
        burners_needed = max(1, math.ceil(total_max_mw / burner_spec.power_generation_mw))

        bom: dict[str, int] = {}
        for stage in stages:
            b_spec = self.catalog.get_building(stage.building_type)
            for item_id, qty in b_spec.build_cost.items():
                bom[item_id] = bom.get(item_id, 0) + qty * stage.machine_count

        return ProductionPlan(
            targets=dict(targets),
            stages=stages,
            raw_resources_per_min={k: round(v, 4) for k, v in raw_resources.items()},
            total_underclocked_power_mw=total_underclock_mw,
            total_max_power_mw=total_max_mw,
            recommended_biomass_burners=burners_needed,
            machine_bom=bom,
        )
