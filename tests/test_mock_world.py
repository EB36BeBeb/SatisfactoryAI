"""Tests for MockSatisfactoryBridge physics, belts, power trip, and production ticks."""

from __future__ import annotations

from satisfactory_ai.bridge.mock_world import MockSatisfactoryBridge
from satisfactory_ai.bridge.protocol import BridgeErrorCode
from satisfactory_ai.domain.catalog import GameCatalog
from satisfactory_ai.domain.spatial import Transform, Vec3


def test_mock_world_miner_smelter_constructor_pipeline() -> None:
    catalog = GameCatalog.load_default()
    starter_inv = {
        "portable_miner": 2,
        "iron_plate": 100,
        "iron_rod": 100,
        "wire": 100,
        "cable": 50,
        "concrete": 50,
        "reinforced_iron_plate": 10,
        "biomass": 100,
    }
    bridge = MockSatisfactoryBridge(catalog=catalog, initial_inventory=starter_inv)

    burner = bridge.place_building(
        "biomass_burner", Transform(position=Vec3(x=10.0, y=20.0, z=0.0))
    )
    pole = bridge.place_building("power_pole_mk1", Transform(position=Vec3(x=20.0, y=20.0, z=0.0)))
    miner = bridge.place_building(
        "miner_mk1",
        Transform(position=Vec3(x=35.0, y=0.0, z=0.0)),
        target_node_id="node_iron_1",
    )
    smelter = bridge.place_building(
        "smelter",
        Transform(position=Vec3(x=55.0, y=0.0, z=0.0)),
        recipe_id="iron_ingot",
    )
    ctor = bridge.place_building(
        "constructor",
        Transform(position=Vec3(x=75.0, y=0.0, z=0.0)),
        recipe_id="iron_plate",
    )
    assert all(r.ok for r in (burner, pole, miner, smelter, ctor))

    bridge.transfer_to_building(burner.entity_id or "", "biomass", 50, buffer_kind="fuel")
    assert bridge.connect_power(pole.entity_id or "", burner.entity_id or "").ok
    assert bridge.connect_power(pole.entity_id or "", miner.entity_id or "").ok
    assert bridge.connect_power(pole.entity_id or "", smelter.entity_id or "").ok
    assert bridge.connect_power(pole.entity_id or "", ctor.entity_id or "").ok

    assert bridge.connect_conveyor(miner.entity_id or "", 0, smelter.entity_id or "", 0).ok
    assert bridge.connect_conveyor(smelter.entity_id or "", 0, ctor.entity_id or "", 0).ok

    bridge.step_simulation(duration_sec=45.0)
    col = bridge.collect_from_building(ctor.entity_id or "")
    assert col.ok
    assert col.payload["collected"].get("iron_plate", 0) >= 8


def test_power_overload_trips_fuse_and_rejects_collisions() -> None:
    catalog = GameCatalog.load_default()
    inv = {
        "iron_plate": 200,
        "iron_rod": 200,
        "wire": 200,
        "cable": 100,
        "concrete": 100,
        "reinforced_iron_plate": 50,
        "rotor": 30,
        "biomass": 50,
    }
    bridge = MockSatisfactoryBridge(catalog=catalog, initial_inventory=inv)
    bridge._completed_milestones.append("tier2_part_assembly")

    # Collision check at identical coordinates
    b1 = bridge.place_building("smelter", Transform(position=Vec3(x=60.0, y=60.0, z=0.0)))
    b2 = bridge.place_building("smelter", Transform(position=Vec3(x=61.0, y=60.0, z=0.0)))
    assert b1.ok
    assert not b2.ok
    assert b2.code == BridgeErrorCode.COLLISION_DETECTED

    # Overload 1x 30 MW Biomass Burner with 3x 15 MW Assemblers (45 MW active demand)
    burner = bridge.place_building(
        "biomass_burner", Transform(position=Vec3(x=80.0, y=60.0, z=0.0))
    )
    bridge.transfer_to_building(burner.entity_id or "", "biomass", 30, buffer_kind="fuel")
    p1 = bridge.place_building("power_pole_mk1", Transform(position=Vec3(x=90.0, y=60.0, z=0.0)))
    p2 = bridge.place_building("power_pole_mk1", Transform(position=Vec3(x=95.0, y=60.0, z=0.0)))
    bridge.connect_power(p1.entity_id or "", burner.entity_id or "")
    bridge.connect_power(p1.entity_id or "", p2.entity_id or "")

    for idx, pole_id in enumerate([p1.entity_id or "", p1.entity_id or "", p2.entity_id or ""]):
        asm = bridge.place_building(
            "assembler",
            Transform(position=Vec3(x=115.0, y=60.0 + idx * 25.0, z=0.0)),
            recipe_id="smart_plating",
        )
        assert asm.ok and asm.entity_id
        bridge.transfer_to_building(asm.entity_id, "reinforced_iron_plate", 5, "input")
        bridge.transfer_to_building(asm.entity_id, "rotor", 5, "input")
        assert bridge.connect_power(pole_id, asm.entity_id).ok

    snap = bridge.step_simulation(duration_sec=2.0)
    assert snap.power_grid.is_tripped is True
