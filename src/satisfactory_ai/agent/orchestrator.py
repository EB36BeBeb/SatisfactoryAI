"""Hierarchical Perceive -> Plan -> Compile -> Execute -> Verify agent loop."""

from __future__ import annotations

from pydantic import BaseModel, Field

from satisfactory_ai.agent.llm_provider import (
    AgentDirective,
    HeuristicStrategicPlanner,
    StrategicPlanner,
)
from satisfactory_ai.agent.memory import AgentStepEvent, EpisodicWorldMemory, FactoryLineRecord
from satisfactory_ai.bridge.protocol import GameBridge
from satisfactory_ai.domain.catalog import GameCatalog
from satisfactory_ai.domain.entities import WorldSnapshot
from satisfactory_ai.planners.layout_planner import SpatialLayoutPlanner
from satisfactory_ai.planners.production_planner import ProductionChainPlanner
from satisfactory_ai.skills.library import SkillLibrary, SkillResult


class EpisodeReport(BaseModel):
    goal_milestone_id: str
    goal_achieved: bool
    steps_taken: int
    final_snapshot: WorldSnapshot
    factory_lines: list[FactoryLineRecord] = Field(default_factory=list)
    events: list[AgentStepEvent] = Field(default_factory=list)


class SatisfactoryAgent:
    """Top-level autonomous agent orchestrating LLM strategy, symbolic planners, and skills."""

    def __init__(
        self,
        bridge: GameBridge,
        catalog: GameCatalog | None = None,
        strategic_planner: StrategicPlanner | None = None,
        max_consecutive_failures: int = 5,
    ) -> None:
        self.catalog = catalog or GameCatalog.load_default()
        self.bridge = bridge
        self.strategic_planner: StrategicPlanner = strategic_planner or HeuristicStrategicPlanner(
            self.catalog
        )
        self.production_planner = ProductionChainPlanner(self.catalog)
        self.layout_planner = SpatialLayoutPlanner(self.catalog)
        self.skills = SkillLibrary(self.bridge, self.catalog)
        self.memory = EpisodicWorldMemory()
        self.max_consecutive_failures = max_consecutive_failures

    def step(self, step_num: int, goal_milestone_id: str) -> tuple[AgentDirective, SkillResult]:
        snapshot = self.bridge.get_world_snapshot()
        context = self.memory.build_llm_context(snapshot, self.catalog, goal_milestone_id)
        directive = self.strategic_planner.decide(context)
        result = self._execute_directive(directive, snapshot)
        self.memory.record_event(
            step=step_num,
            intent=f"{directive.intent}({directive.target_item or directive.target_milestone_id or ''})",
            ok=result.ok,
            summary=result.summary,
        )
        return directive, result

    def _execute_directive(self, directive: AgentDirective, snapshot: WorldSnapshot) -> SkillResult:
        if directive.intent in ("recover_power", "expand_power"):
            return self.skills.ensure_power_capacity(
                target_capacity_mw=directive.target_capacity_mw
            )

        if directive.intent == "build_factory":
            if not directive.target_item:
                return SkillResult(
                    ok=False,
                    skill_name="build_production_line",
                    summary="Directive missing target_item",
                )
            prod_plan = self.production_planner.plan(
                targets={directive.target_item: directive.target_rate_per_min},
                completed_milestones=set(snapshot.completed_milestones),
            )
            layout = self.layout_planner.compile_layout(prod_plan, snapshot)
            res = self.skills.build_production_line(layout)
            if res.ok:
                self.memory.record_factory_line(
                    target_item=directive.target_item,
                    target_rate_per_min=directive.target_rate_per_min,
                    building_count=len(layout.buildings),
                    power_mw=prod_plan.total_max_power_mw,
                    output_storage_ids=res.details.get("output_storage_ids", []),
                    tick=self.bridge.get_world_snapshot().tick,
                )
            return res

        if directive.intent == "produce_and_collect":
            return self.skills.run_factory_and_collect(duration_sec=directive.wait_duration_sec)

        if directive.intent == "complete_milestone":
            ms_id = directive.target_milestone_id
            if not ms_id:
                return SkillResult(
                    ok=False,
                    skill_name="complete_milestone",
                    summary="Directive missing target_milestone_id",
                )
            return self.skills.complete_milestone(ms_id)

        return SkillResult(
            ok=False,
            skill_name="unknown",
            summary=f"Unsupported directive intent: {directive.intent}",
        )

    def run_until_milestone(
        self,
        goal_milestone_id: str = "phase1_project_assembly",
        max_steps: int = 35,
    ) -> EpisodeReport:
        for step_num in range(1, max_steps + 1):
            snap = self.bridge.get_world_snapshot()
            if goal_milestone_id in snap.completed_milestones:
                return EpisodeReport(
                    goal_milestone_id=goal_milestone_id,
                    goal_achieved=True,
                    steps_taken=step_num - 1,
                    final_snapshot=snap,
                    factory_lines=list(self.memory.factory_lines),
                    events=list(self.memory.events),
                )

            self.step(step_num, goal_milestone_id)

            if self.memory.consecutive_failures >= self.max_consecutive_failures:
                break

        final_snap = self.bridge.get_world_snapshot()
        return EpisodeReport(
            goal_milestone_id=goal_milestone_id,
            goal_achieved=goal_milestone_id in final_snap.completed_milestones,
            steps_taken=len(self.memory.events),
            final_snapshot=final_snap,
            factory_lines=list(self.memory.factory_lines),
            events=list(self.memory.events),
        )
