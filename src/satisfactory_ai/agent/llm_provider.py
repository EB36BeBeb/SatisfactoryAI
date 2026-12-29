"""Pluggable LLM / Heuristic strategic planner producing typed AgentDirectives."""

from __future__ import annotations

import json
import urllib.request
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

from satisfactory_ai.domain.catalog import GameCatalog
from satisfactory_ai.planners.production_planner import ProductionChainPlanner

DirectiveIntent = Literal[
    "recover_power",
    "expand_power",
    "build_factory",
    "produce_and_collect",
    "complete_milestone",
]


class AgentDirective(BaseModel):
    """High-level strategic action emitted by the LLM / policy layer."""

    intent: DirectiveIntent
    target_item: str | None = None
    target_rate_per_min: float = 2.0
    target_capacity_mw: float = 60.0
    target_milestone_id: str | None = None
    wait_duration_sec: float = 120.0
    rationale: str = Field(default="")


class StrategicPlanner(Protocol):
    def decide(self, context: dict[str, Any]) -> AgentDirective: ...


class HeuristicStrategicPlanner:
    """Offline zero-key hierarchical policy (also serves as fallback guardrail for LLMs)."""

    def __init__(self, catalog: GameCatalog) -> None:
        self.catalog = catalog
        self.prod_planner = ProductionChainPlanner(catalog)

    def decide(self, context: dict[str, Any]) -> AgentDirective:
        grid = context["power_grid"]
        if grid["is_tripped"]:
            needed_mw = max(60.0, grid["max_demand_mw"] + 30.0)
            return AgentDirective(
                intent="recover_power",
                target_capacity_mw=needed_mw,
                rationale="Power grid fuse is tripped; adding Biomass Burner capacity and refueling.",
            )

        next_ms = context.get("next_milestone")
        if not next_ms:
            return AgentDirective(
                intent="produce_and_collect",
                wait_duration_sec=30.0,
                rationale="All target milestones already completed.",
            )

        ms_id: str = next_ms["id"]
        missing: dict[str, dict[str, Any]] = next_ms.get("missing_items", {})
        completed_set = set(context.get("completed_milestones", []))
        built_items = {f["target_item"] for f in context.get("active_factory_lines", [])}

        # Check if any missing item MUST be automated (not hand-craftable, e.g., smart_plating)
        non_hand_items = [
            item_id for item_id, meta in missing.items() if not meta.get("hand_craftable", True)
        ]
        if non_hand_items:
            target_item = non_hand_items[0]
            if target_item not in built_items:
                recipe = self.catalog.recipes_for_item(
                    target_item, completed_milestones=completed_set, require_machine=True
                )[0]
                rate = recipe.output_rate_per_min(target_item, clock_speed=1.0)
                plan = self.prod_planner.plan(
                    {target_item: rate}, completed_milestones=completed_set
                )
                required_cap = grid["max_demand_mw"] + plan.total_max_power_mw + 15.0
                if grid["total_capacity_mw"] < required_cap:
                    return AgentDirective(
                        intent="expand_power",
                        target_capacity_mw=required_cap,
                        rationale=(
                            f"Expanding power capacity to {required_cap:.0f} MW before building "
                            f"automated {target_item} factory."
                        ),
                    )
                return AgentDirective(
                    intent="build_factory",
                    target_item=target_item,
                    target_rate_per_min=rate,
                    rationale=f"{target_item} requires an automated factory line for {ms_id}.",
                )

            return AgentDirective(
                intent="produce_and_collect",
                wait_duration_sec=180.0,
                rationale=f"Running automated {target_item} factory to accumulate stock for {ms_id}.",
            )

        # Also build a starter Iron Plate factory early so the base produces passive construction plates
        if (
            "iron_plate" not in built_items
            and context["free_resource_nodes"].get("iron_ore", 0) >= 2
        ):
            if grid["total_capacity_mw"] < 30.0:
                return AgentDirective(
                    intent="expand_power",
                    target_capacity_mw=60.0,
                    rationale="Bootstrapping initial 60 MW Biomass Burner power plant.",
                )
            return AgentDirective(
                intent="build_factory",
                target_item="iron_plate",
                target_rate_per_min=20.0,
                rationale="Building foundational automated Iron Plate line (20/min).",
            )

        return AgentDirective(
            intent="complete_milestone",
            target_milestone_id=ms_id,
            rationale=f"Acquiring remaining items and launching milestone {ms_id}.",
        )


SYSTEM_PROMPT = """You are SatisfactoryAI, the strategic planning brain of an autonomous Satisfactory factory agent.
Given the JSON world summary, respond ONLY with a single JSON object matching this schema:
{
  "intent": "recover_power" | "expand_power" | "build_factory" | "produce_and_collect" | "complete_milestone",
  "target_item": string | null,
  "target_rate_per_min": number,
  "target_capacity_mw": number,
  "target_milestone_id": string | null,
  "wait_duration_sec": number,
  "rationale": string
}
Rules:
1. If power_grid.is_tripped is true, choose "recover_power".
2. Before "build_factory", ensure power_grid.total_capacity_mw exceeds max_demand_mw + new factory MW; otherwise choose "expand_power".
3. Items with hand_craftable=false (e.g., "smart_plating") MUST have an active factory built via "build_factory", followed by "produce_and_collect".
4. Do NOT output raw coordinates or belt port numbers; deterministic planners compile your directive into 3D placements.
"""


class OpenAICompatibleStrategicPlanner:
    """Connects to Ollama, vLLM, llama.cpp, OpenAI, or Gemini OpenAI-compatible endpoints."""

    def __init__(
        self,
        catalog: GameCatalog,
        base_url: str,
        model: str,
        api_key: str = "ollama",
        timeout_sec: float = 30.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout_sec = timeout_sec
        self.fallback = HeuristicStrategicPlanner(catalog)

    def decide(self, context: dict[str, Any]) -> AgentDirective:
        payload = {
            "model": self.model,
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
            ],
        }
        req = urllib.request.Request(
            url=f"{self.base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            content = body["choices"][0]["message"]["content"]
            return AgentDirective.model_validate_json(content)
        except Exception as exc:
            directive = self.fallback.decide(context)
            return directive.model_copy(
                update={"rationale": f"[Fallback due to LLM error: {exc}] {directive.rationale}"}
            )
