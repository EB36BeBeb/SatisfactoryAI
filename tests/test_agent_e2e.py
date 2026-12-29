"""End-to-end integration test of autonomous SatisfactoryAgent from empty start to Phase 1."""

from __future__ import annotations

from satisfactory_ai.agent.orchestrator import SatisfactoryAgent
from satisfactory_ai.bridge.mock_world import MockSatisfactoryBridge
from satisfactory_ai.domain.catalog import GameCatalog


def test_autonomous_agent_completes_space_elevator_phase1_from_scratch() -> None:
    catalog = GameCatalog.load_default()
    bridge = MockSatisfactoryBridge(catalog=catalog)
    agent = SatisfactoryAgent(bridge=bridge, catalog=catalog)

    report = agent.run_until_milestone(
        goal_milestone_id="phase1_project_assembly",
        max_steps=35,
    )

    assert report.goal_achieved is True
    completed = set(report.final_snapshot.completed_milestones)
    assert "tier1_logistics" in completed
    assert "tier2_part_assembly" in completed
    assert "phase1_project_assembly" in completed
    assert agent.memory.has_factory_for("smart_plating")
    assert report.final_snapshot.power_grid.is_tripped is False
