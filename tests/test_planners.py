"""Unit tests for deterministic production chain, 3D spatial layout, and A* path planners."""

from __future__ import annotations

import pytest

from satisfactory_ai.bridge.mock_world import MockSatisfactoryBridge
from satisfactory_ai.domain.catalog import GameCatalog
from satisfactory_ai.domain.spatial import Vec3
from satisfactory_ai.planners.layout_planner import SpatialLayoutPlanner
from satisfactory_ai.planners.navigation import GridPathfinder
from satisfactory_ai.planners.production_planner import ProductionChainPlanner


def test_smart_plating_dag_aggregates_shared_intermediates() -> None:
    catalog = GameCatalog.load_default()
    planner = ProductionChainPlanner(catalog)
    all_unlocked = set(catalog.milestones.keys())

    plan = planner.plan({"smart_plating": 2.0}, completed_milestones=all_unlocked)
    by_item = {stage.item_id: stage for stage in plan.stages}

    # 2/min Smart Plating -> 2/min RIP (24 screws) + 2/min Rotor (50 screws) = 74 screws/min
    assert by_item["smart_plating"].machine_count == 1
    assert by_item["screw"].required_rate_per_min == pytest.approx(74.0)
    assert by_item["screw"].machine_count == 2  # 40/min per Constructor -> ceil(1.85) = 2

    # Iron Rod: 10/min (for Rotor) + 18.5/min (for 74 screws) = 28.5/min
    assert by_item["iron_rod"].required_rate_per_min == pytest.approx(28.5)
    assert by_item["iron_rod"].machine_count == 2

    # Iron Ingot: 18.0/min (for 12 Iron Plates) + 28.5/min (for Iron Rods) = 46.5/min
    assert by_item["iron_ingot"].required_rate_per_min == pytest.approx(46.5)
    assert by_item["iron_ingot"].machine_count == 2
    assert plan.raw_resources_per_min["iron_ore"] == pytest.approx(46.5)


def test_spatial_layout_has_zero_collisions_and_valid_pole_degrees() -> None:
    catalog = GameCatalog.load_default()
    mock = MockSatisfactoryBridge(catalog=catalog)
    mock._completed_milestones = list(catalog.milestones.keys())

    prod_plan = ProductionChainPlanner(catalog).plan(
        {"smart_plating": 2.0}, completed_milestones=set(catalog.milestones.keys())
    )
    layout = SpatialLayoutPlanner(catalog).compile_layout(prod_plan, mock.get_world_snapshot())

    # 1. Verify zero pairwise AABB collisions among all planned buildings + existing world
    boxes = [
        b.aabb(catalog.get_building(b.building_type)) for b in mock.get_world_snapshot().buildings
    ]
    for planned in layout.buildings:
        spec = catalog.get_building(planned.building_type)
        new_box = spec.size
        from satisfactory_ai.domain.spatial import AABB3D

        candidate = AABB3D.from_building_pose(planned.transform, new_box)
        assert not any(candidate.intersects(existing) for existing in boxes)
        boxes.append(candidate)

    # 2. Verify power pole connection limits (max 4, and entry pole <= 3 so 1 slot remains for main grid)
    degree: dict[str, int] = {}
    for link in layout.power_links:
        degree[link.key_a] = degree.get(link.key_a, 0) + 1
        degree[link.key_b] = degree.get(link.key_b, 0) + 1

    b_by_key = {b.plan_key: b for b in layout.buildings}
    for key, deg in degree.items():
        max_conn = catalog.get_building(b_by_key[key].building_type).max_power_connections
        assert deg <= max_conn
    assert layout.entry_power_pole_key is not None
    assert degree.get(layout.entry_power_pole_key, 0) <= 3


def test_grid_pathfinder_avoids_hub_obstacle() -> None:
    catalog = GameCatalog.load_default()
    mock = MockSatisfactoryBridge(catalog=catalog)
    snap = mock.get_world_snapshot()
    hub = snap.buildings[0]
    hub_box = hub.aabb(catalog.get_building(hub.building_type))

    pathfinder = GridPathfinder(catalog)
    start = Vec3(x=-15.0, y=-40.0, z=0.0)
    goal = Vec3(x=-15.0, y=5.0, z=0.0)
    waypoints = pathfinder.find_path(start, goal, snap)

    assert waypoints[-1] == goal
    assert len(waypoints) > 2
    for wp in waypoints[:-1]:
        inside_hub = (
            hub_box.min_pt.x < wp.x < hub_box.max_pt.x
            and hub_box.min_pt.y < wp.y < hub_box.max_pt.y
        )
        assert not inside_hub
