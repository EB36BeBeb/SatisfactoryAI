"""Game knowledge catalog for Satisfactory items, recipes, buildings, and milestones."""

from __future__ import annotations

import json
from pathlib import Path

from satisfactory_ai.domain.entities import (
    BuildingSpec,
    ItemSpec,
    MilestoneSpec,
    RecipeSpec,
)

DEFAULT_CATALOG_PATH = Path(__file__).resolve().parents[3] / "data" / "satisfactory_v1_core.json"


class GameCatalog:
    """Queryable registry of Satisfactory static game knowledge."""

    def __init__(
        self,
        items: list[ItemSpec],
        recipes: list[RecipeSpec],
        buildings: list[BuildingSpec],
        milestones: list[MilestoneSpec],
    ) -> None:
        self.items: dict[str, ItemSpec] = {i.id: i for i in items}
        self.recipes: dict[str, RecipeSpec] = {r.id: r for r in recipes}
        self.buildings: dict[str, BuildingSpec] = {b.id: b for b in buildings}
        self.milestones: dict[str, MilestoneSpec] = {m.id: m for m in milestones}

        self._recipes_by_product: dict[str, list[RecipeSpec]] = {}
        for recipe in recipes:
            for prod_id in recipe.products:
                self._recipes_by_product.setdefault(prod_id, []).append(recipe)

    @classmethod
    def load_default(cls, path: Path | None = None) -> GameCatalog:
        target = path or DEFAULT_CATALOG_PATH
        raw = json.loads(target.read_text(encoding="utf-8"))
        return cls(
            items=[ItemSpec.model_validate(x) for x in raw["items"]],
            recipes=[RecipeSpec.model_validate(x) for x in raw["recipes"]],
            buildings=[BuildingSpec.model_validate(x) for x in raw["buildings"]],
            milestones=[MilestoneSpec.model_validate(x) for x in raw["milestones"]],
        )

    def get_item(self, item_id: str) -> ItemSpec:
        if item_id not in self.items:
            raise KeyError(f"Unknown item_id: {item_id!r}")
        return self.items[item_id]

    def get_recipe(self, recipe_id: str) -> RecipeSpec:
        if recipe_id not in self.recipes:
            raise KeyError(f"Unknown recipe_id: {recipe_id!r}")
        return self.recipes[recipe_id]

    def get_building(self, building_id: str) -> BuildingSpec:
        if building_id not in self.buildings:
            raise KeyError(f"Unknown building_id: {building_id!r}")
        return self.buildings[building_id]

    def get_milestone(self, milestone_id: str) -> MilestoneSpec:
        if milestone_id not in self.milestones:
            raise KeyError(f"Unknown milestone_id: {milestone_id!r}")
        return self.milestones[milestone_id]

    def recipes_for_item(
        self,
        item_id: str,
        completed_milestones: set[str] | None = None,
        require_machine: bool = False,
    ) -> list[RecipeSpec]:
        """Return available recipes producing `item_id`."""
        candidates = self._recipes_by_product.get(item_id, [])
        result: list[RecipeSpec] = []
        for recipe in candidates:
            if (
                completed_milestones is not None
                and recipe.unlocked_by
                and recipe.unlocked_by not in completed_milestones
            ):
                continue
            if require_machine and not recipe.produced_in:
                continue
            result.append(recipe)
        return result

    def is_building_unlocked(
        self, building_id: str, completed_milestones: set[str] | None = None
    ) -> bool:
        spec = self.get_building(building_id)
        if spec.unlocked_by is None or completed_milestones is None:
            return True
        return spec.unlocked_by in completed_milestones
