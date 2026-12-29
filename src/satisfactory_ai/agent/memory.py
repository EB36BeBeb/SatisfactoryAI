"""Episodic world memory and compact state serializer for LLM strategic planning."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from satisfactory_ai.domain.catalog import GameCatalog
from satisfactory_ai.domain.entities import WorldSnapshot


class FactoryLineRecord(BaseModel):
    line_id: str
    target_item: str
    target_rate_per_min: float
    building_count: int
    power_mw: float
    output_storage_ids: list[str] = Field(default_factory=list)
    built_at_tick: int = 0


class AgentStepEvent(BaseModel):
    step: int
    intent: str
    ok: bool
    summary: str


class EpisodicWorldMemory:
    """Maintains high-level semantic state across long-horizon Satisfactory sessions."""

    def __init__(self) -> None:
        self.factory_lines: list[FactoryLineRecord] = []
        self.events: list[AgentStepEvent] = []
        self.consecutive_failures: int = 0

    def record_factory_line(
        self,
        target_item: str,
        target_rate_per_min: float,
        building_count: int,
        power_mw: float,
        output_storage_ids: list[str],
        tick: int,
    ) -> FactoryLineRecord:
        rec = FactoryLineRecord(
            line_id=f"line_{len(self.factory_lines) + 1}_{target_item}",
            target_item=target_item,
            target_rate_per_min=target_rate_per_min,
            building_count=building_count,
            power_mw=power_mw,
            output_storage_ids=output_storage_ids,
            built_at_tick=tick,
        )
        self.factory_lines.append(rec)
        return rec

    def has_factory_for(self, item_id: str) -> bool:
        return any(line.target_item == item_id for line in self.factory_lines)

    def record_event(self, step: int, intent: str, ok: bool, summary: str) -> None:
        self.events.append(AgentStepEvent(step=step, intent=intent, ok=ok, summary=summary))
        if ok:
            self.consecutive_failures = 0
        else:
            self.consecutive_failures += 1

    def build_llm_context(
        self,
        snapshot: WorldSnapshot,
        catalog: GameCatalog,
        goal_milestone_id: str,
    ) -> dict[str, Any]:
        free_nodes: dict[str, int] = {}
        for node in snapshot.resource_nodes:
            if node.occupied_by_building_id is None:
                free_nodes[node.resource_item_id] = free_nodes.get(node.resource_item_id, 0) + 1

        # Include storage buffer counts alongside player inventory so LLM sees total available stock
        available_stock = dict(snapshot.player.inventory)
        for bld in snapshot.buildings:
            for k, v in bld.output_buffer.items():
                available_stock[k] = available_stock.get(k, 0) + v

        milestone_chain = self.resolve_milestone_chain(
            goal_milestone_id, set(snapshot.completed_milestones), catalog
        )

        next_ms_info: dict[str, Any] | None = None
        if milestone_chain:
            ms = catalog.get_milestone(milestone_chain[0])
            missing = {}
            for item_id, req in ms.cost.items():
                sub = (
                    snapshot.milestone_submitted.get(item_id, 0)
                    if snapshot.active_milestone_id == ms.id
                    else 0
                )
                have = available_stock.get(item_id, 0)
                rem = max(0, req - sub - have)
                if rem > 0:
                    hand_ok = any(
                        r.hand_craftable
                        for r in catalog.recipes_for_item(
                            item_id,
                            completed_milestones=set(snapshot.completed_milestones),
                            require_machine=False,
                        )
                    )
                    missing[item_id] = {"deficit": rem, "hand_craftable": hand_ok}
            next_ms_info = {
                "id": ms.id,
                "name": ms.name,
                "cost": dict(ms.cost),
                "missing_items": missing,
            }

        return {
            "tick": snapshot.tick,
            "elapsed_sec": snapshot.elapsed_sec,
            "goal_milestone_id": goal_milestone_id,
            "completed_milestones": snapshot.completed_milestones,
            "pending_milestone_chain": milestone_chain,
            "next_milestone": next_ms_info,
            "power_grid": snapshot.power_grid.model_dump(),
            "free_resource_nodes": free_nodes,
            "available_stock": available_stock,
            "active_factory_lines": [f.model_dump() for f in self.factory_lines],
            "recent_events": [e.model_dump() for e in self.events[-5:]],
        }

    @staticmethod
    def resolve_milestone_chain(
        goal_milestone_id: str,
        completed: set[str],
        catalog: GameCatalog,
    ) -> list[str]:
        """Order unlocked prerequisites up to `goal_milestone_id` by tier & dependency."""
        if goal_milestone_id in completed:
            return []
        goal = catalog.get_milestone(goal_milestone_id)
        ordered = [
            m.id
            for m in sorted(catalog.milestones.values(), key=lambda x: x.tier)
            if m.tier <= goal.tier
            and m.id not in completed
            and m.id != goal_milestone_id
            and m.required_for_progression
        ]
        ordered.append(goal_milestone_id)
        return ordered
