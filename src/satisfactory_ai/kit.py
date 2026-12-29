"""BYO-LLM Integration SDK: wrap SatisfactoryAI's planners, skills, and bridges as LLM tools.

Plug your own LLM architecture (OpenAI, Anthropic Claude, Ollama/vLLM, LangGraph,
CrewAI, AutoGen, Google GenAI, or a custom RL/planner loop) directly onto
`SatisfactoryToolkit` without coupling to any specific LLM vendor SDK.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable
from typing import Any

from satisfactory_ai.bridge import create_bridge
from satisfactory_ai.bridge.protocol import GameBridge
from satisfactory_ai.config import AppConfig
from satisfactory_ai.domain.catalog import GameCatalog
from satisfactory_ai.domain.entities import WorldSnapshot
from satisfactory_ai.domain.spatial import Transform, Vec3
from satisfactory_ai.planners.layout_planner import LayoutPlan, SpatialLayoutPlanner
from satisfactory_ai.planners.navigation import GridPathfinder
from satisfactory_ai.planners.production_planner import ProductionChainPlanner, ProductionPlan
from satisfactory_ai.skills.library import SkillLibrary

_TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "get_world_summary",
        "description": (
            "Observe a compact, token-efficient summary of the current Satisfactory world: "
            "player position & inventory, power grid capacity/demand/fuse state, building counts, "
            "completed milestones, and nearest unoccupied resource nodes."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "max_nearest_nodes": {
                    "type": "integer",
                    "description": "Maximum number of nearest unoccupied resource nodes to include.",
                    "default": 8,
                }
            },
            "required": [],
        },
    },
    {
        "name": "plan_production_chain",
        "description": (
            "Run the deterministic ProductionChainPlanner to compute exact machine counts, "
            "underclock speeds, raw ore rates, and MW power budget for a target item/min."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "item_id": {
                    "type": "string",
                    "description": "Catalog item_id (e.g. 'iron_plate', 'reinforced_iron_plate', 'smart_plating').",
                },
                "rate_per_min": {
                    "type": "number",
                    "description": "Target production rate in items per minute.",
                    "default": 10.0,
                },
                "unlocked_all": {
                    "type": "boolean",
                    "description": "If true, ignore current milestone locks and plan with all catalog recipes.",
                    "default": False,
                },
            },
            "required": ["item_id"],
        },
    },
    {
        "name": "compile_factory_layout",
        "description": (
            "Compile a collision-free 3D factory blueprint (buildings, splitter/merger manifolds, "
            "belts, power poles, and exact construction BOM) without modifying the world yet."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "item_id": {"type": "string", "description": "Target catalog item_id."},
                "rate_per_min": {
                    "type": "number",
                    "description": "Target production rate in items/min.",
                    "default": 10.0,
                },
                "anchor_x": {"type": "number", "description": "Optional anchor X in meters."},
                "anchor_y": {"type": "number", "description": "Optional anchor Y in meters."},
                "anchor_z": {"type": "number", "description": "Optional anchor Z in meters."},
                "unlocked_all": {
                    "type": "boolean",
                    "description": "If true, plan assuming all milestones are unlocked.",
                    "default": False,
                },
            },
            "required": ["item_id"],
        },
    },
    {
        "name": "plan_navigation_path",
        "description": (
            "Compute obstacle-avoiding 2.5D A* waypoints in meters from the player's current "
            "position to a target (x, y, z) coordinate."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "target_x": {
                    "type": "number",
                    "description": "Destination X coordinate in meters.",
                },
                "target_y": {
                    "type": "number",
                    "description": "Destination Y coordinate in meters.",
                },
                "target_z": {
                    "type": "number",
                    "description": "Destination Z coordinate in meters.",
                    "default": 0.0,
                },
            },
            "required": ["target_x", "target_y"],
        },
    },
    {
        "name": "move_player",
        "description": (
            "Move the pioneer character to a target (x, y, z) world coordinate in meters via "
            "pure API actuation (no OS keyboard/mouse hijacking)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "x": {"type": "number", "description": "Target X in meters."},
                "y": {"type": "number", "description": "Target Y in meters."},
                "z": {"type": "number", "description": "Target Z in meters.", "default": 0.0},
                "tolerance": {
                    "type": "number",
                    "description": "Acceptable arrival radius in meters.",
                    "default": 2.0,
                },
            },
            "required": ["x", "y"],
        },
    },
    {
        "name": "place_building",
        "description": (
            "Construct a single building (e.g. 'smelter', 'constructor', 'assembler', "
            "'miner_mk1', 'power_pole_mk1', 'storage_container') at (x, y, z, yaw_deg) "
            "and optionally configure its recipe."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "building_type": {"type": "string", "description": "Catalog building_id."},
                "x": {"type": "number", "description": "Placement X in meters."},
                "y": {"type": "number", "description": "Placement Y in meters."},
                "z": {"type": "number", "description": "Placement Z in meters.", "default": 0.0},
                "yaw_deg": {
                    "type": "number",
                    "description": "Yaw rotation in degrees.",
                    "default": 0.0,
                },
                "recipe_id": {
                    "type": "string",
                    "description": "Optional recipe_id or item_id to configure immediately.",
                },
                "target_node_id": {
                    "type": "string",
                    "description": "Resource node_id when placing an extractor.",
                },
                "clock_speed": {
                    "type": "number",
                    "description": "Machine clock speed multiplier (0.01 - 2.5).",
                    "default": 1.0,
                },
            },
            "required": ["building_type", "x", "y"],
        },
    },
    {
        "name": "set_recipe",
        "description": "Configure or switch the active manufacturing recipe on a placed machine.",
        "parameters": {
            "type": "object",
            "properties": {
                "building_id": {"type": "string", "description": "Target building entity ID."},
                "recipe_id": {
                    "type": "string",
                    "description": "Catalog recipe_id or product item_id (e.g. 'iron_ingot').",
                },
            },
            "required": ["building_id", "recipe_id"],
        },
    },
    {
        "name": "connect_conveyor",
        "description": "Route a conveyor belt between an output port of src_building_id and input port of dst_building_id.",
        "parameters": {
            "type": "object",
            "properties": {
                "src_building_id": {"type": "string", "description": "Source building entity ID."},
                "dst_building_id": {
                    "type": "string",
                    "description": "Destination building entity ID.",
                },
                "src_port": {"type": "integer", "description": "Source port index.", "default": 0},
                "dst_port": {
                    "type": "integer",
                    "description": "Destination port index.",
                    "default": 0,
                },
                "belt_type": {
                    "type": "string",
                    "description": "Belt type ('conveyor_belt_mk1' or 'conveyor_belt_mk2').",
                    "default": "conveyor_belt_mk1",
                },
            },
            "required": ["src_building_id", "dst_building_id"],
        },
    },
    {
        "name": "connect_power",
        "description": "String a power line between two buildings or power poles.",
        "parameters": {
            "type": "object",
            "properties": {
                "entity_a_id": {"type": "string", "description": "First entity ID."},
                "entity_b_id": {"type": "string", "description": "Second entity ID."},
            },
            "required": ["entity_a_id", "entity_b_id"],
        },
    },
    {
        "name": "dismantle_building",
        "description": "Dismantle a placed building entity by its entity ID.",
        "parameters": {
            "type": "object",
            "properties": {
                "building_id": {
                    "type": "string",
                    "description": "Entity ID of the building to dismantle.",
                }
            },
            "required": ["building_id"],
        },
    },
    {
        "name": "ensure_power_capacity",
        "description": (
            "Mid-level skill: build Biomass Burners, connect them to the power spine, "
            "refuel with biomass, and reset a tripped fuse to reach target_capacity_mw."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "target_capacity_mw": {
                    "type": "number",
                    "description": "Desired total power grid capacity in MW.",
                },
                "biomass_per_burner": {
                    "type": "integer",
                    "description": "Biomass units to load per burner.",
                    "default": 80,
                },
            },
            "required": ["target_capacity_mw"],
        },
    },
    {
        "name": "build_planned_factory",
        "description": (
            "Mid-level skill: plan production DAG + compile collision-free 3D layout + "
            "execute full factory construction (miners, machines, belts, power poles) for an item/min."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "item_id": {"type": "string", "description": "Target catalog item_id."},
                "rate_per_min": {
                    "type": "number",
                    "description": "Target production rate in items/min.",
                    "default": 10.0,
                },
                "anchor_x": {"type": "number", "description": "Optional anchor X in meters."},
                "anchor_y": {"type": "number", "description": "Optional anchor Y in meters."},
                "anchor_z": {"type": "number", "description": "Optional anchor Z in meters."},
            },
            "required": ["item_id"],
        },
    },
    {
        "name": "equip_item",
        "description": "Equip a tool or weapon from the player inventory (e.g. 'xeno_zapper').",
        "parameters": {
            "type": "object",
            "properties": {
                "item_id": {
                    "type": "string",
                    "description": "Catalog item_id to equip (e.g. 'xeno_zapper').",
                }
            },
            "required": ["item_id"],
        },
    },
    {
        "name": "respond_to_threats",
        "description": (
            "Assess hostile creatures near (near_x, near_y) within radius_m; tactically retreat "
            "if player HP is critical, or equip Xeno-Zapper and neutralize hostile threats."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "near_x": {"type": "number", "description": "Optional center X in meters."},
                "near_y": {"type": "number", "description": "Optional center Y in meters."},
                "radius_m": {
                    "type": "number",
                    "description": "Threat scan radius in meters.",
                    "default": 35.0,
                },
            },
            "required": [],
        },
    },
]


class SatisfactoryToolkit:
    """Framework-agnostic facade exposing SatisfactoryAI's perception, planners, and actuation to any LLM."""

    def __init__(self, bridge: GameBridge, catalog: GameCatalog | None = None) -> None:
        self.bridge = bridge
        self.catalog = catalog or GameCatalog.load_default()
        self.production_planner = ProductionChainPlanner(self.catalog)
        self.layout_planner = SpatialLayoutPlanner(self.catalog)
        self.pathfinder = GridPathfinder(self.catalog)
        self.skills = SkillLibrary(self.bridge, self.catalog)

    @classmethod
    def from_mode(
        cls,
        mode: str | None = None,
        config: AppConfig | None = None,
        catalog: GameCatalog | None = None,
    ) -> SatisfactoryToolkit:
        """Create a toolkit bound to `mock`, `mcp`, `frm`, or `sml` (defaults to `.env`)."""
        cat = catalog or GameCatalog.load_default()
        bridge = create_bridge(mode=mode, config=config, catalog=cat)
        return cls(bridge=bridge, catalog=cat)

    # ------------------------------------------------------------------
    # Typed Python API (for direct orchestration / custom planners)
    # ------------------------------------------------------------------

    def observe_snapshot(self) -> WorldSnapshot:
        """Return the full typed `WorldSnapshot` from the active bridge."""
        return self.bridge.get_world_snapshot()

    def observe_summary(self, max_nearest_nodes: int = 8) -> dict[str, Any]:
        """Return a compact JSON-serializable state summary optimized for LLM context windows."""
        snap = self.bridge.get_world_snapshot()
        building_counts = dict(sorted(Counter(b.building_type for b in snap.buildings).items()))
        unoccupied = [n for n in snap.resource_nodes if n.occupied_by_building_id is None]
        unoccupied.sort(key=lambda n: snap.player.position.distance_2d(n.position))
        nearest_nodes = [
            {
                "node_id": n.node_id,
                "resource_item_id": n.resource_item_id,
                "purity": n.purity.value,
                "position": n.position.model_dump(),
                "distance_m": round(snap.player.position.distance_2d(n.position), 2),
            }
            for n in unoccupied[: max(0, int(max_nearest_nodes))]
        ]
        hostiles = [c for c in snap.creatures if c.is_hostile and c.health > 0]
        hostiles.sort(key=lambda c: snap.player.position.distance_2d(c.position))
        return {
            "ok": True,
            "tick": snap.tick,
            "elapsed_sec": snap.elapsed_sec,
            "player": {
                "position": snap.player.position.model_dump(),
                "yaw_deg": snap.player.yaw_deg,
                "health": snap.player.health,
                "equipped_item": snap.player.equipped_item,
                "inventory": dict(sorted(snap.player.inventory.items())),
            },
            "power_grid": snap.power_grid.model_dump(),
            "building_counts": building_counts,
            "total_buildings": len(snap.buildings),
            "total_belts": len(snap.belts),
            "completed_milestones": list(snap.completed_milestones),
            "active_milestone_id": snap.active_milestone_id,
            "milestone_submitted": dict(snap.milestone_submitted),
            "nearest_unoccupied_nodes": nearest_nodes,
            "hostile_creatures_count": len(hostiles),
            "nearest_hostiles": [
                {
                    "creature_id": c.creature_id,
                    "species": c.species,
                    "state": c.state,
                    "health": c.health,
                    "position": c.position.model_dump(),
                    "distance_m": round(snap.player.position.distance_2d(c.position), 2),
                }
                for c in hostiles[:5]
            ],
        }

    def plan_production(
        self,
        item_id: str,
        rate_per_min: float = 10.0,
        unlocked_all: bool = False,
    ) -> ProductionPlan:
        """Compute exact production DAG, clock speeds, raw resources, and power budget."""
        completed = (
            set(self.catalog.milestones.keys())
            if unlocked_all
            else set(self.bridge.get_world_snapshot().completed_milestones)
        )
        return self.production_planner.plan(
            targets={item_id: float(rate_per_min)},
            completed_milestones=completed,
        )

    def plan_layout(
        self,
        item_id: str,
        rate_per_min: float = 10.0,
        anchor: Vec3 | None = None,
        unlocked_all: bool = False,
    ) -> tuple[ProductionPlan, LayoutPlan]:
        """Compute both production DAG and collision-free 3D blueprint."""
        snap = self.bridge.get_world_snapshot()
        completed = (
            set(self.catalog.milestones.keys()) if unlocked_all else set(snap.completed_milestones)
        )
        prod_plan = self.production_planner.plan(
            targets={item_id: float(rate_per_min)},
            completed_milestones=completed,
        )
        effective_snap = (
            snap.model_copy(update={"completed_milestones": list(completed)})
            if unlocked_all
            else snap
        )
        layout = self.layout_planner.compile_layout(prod_plan, effective_snap, anchor=anchor)
        return prod_plan, layout

    # ------------------------------------------------------------------
    # LLM Tool Schemas & Callable Adapters
    # ------------------------------------------------------------------

    def openai_tool_schemas(self) -> list[dict[str, Any]]:
        """Return OpenAI / Ollama / vLLM compatible `tools=[...]` function-calling schemas."""
        return [
            {
                "type": "function",
                "function": {
                    "name": spec["name"],
                    "description": spec["description"],
                    "parameters": spec["parameters"],
                },
            }
            for spec in _TOOL_SPECS
        ]

    def anthropic_tool_schemas(self) -> list[dict[str, Any]]:
        """Return Anthropic Claude `tools=[...]` schemas (`input_schema` format)."""
        return [
            {
                "name": spec["name"],
                "description": spec["description"],
                "input_schema": spec["parameters"],
            }
            for spec in _TOOL_SPECS
        ]

    def callable_tools(self) -> list[Callable[..., dict[str, Any]]]:
        """Return typed Python callables ready for LangGraph, CrewAI, AutoGen, or Google GenAI."""

        def get_world_summary(max_nearest_nodes: int = 8) -> dict[str, Any]:
            """Observe a compact summary of the Satisfactory world, player, power grid, and nearby nodes."""
            return self.invoke_tool("get_world_summary", {"max_nearest_nodes": max_nearest_nodes})

        def plan_production_chain(
            item_id: str, rate_per_min: float = 10.0, unlocked_all: bool = False
        ) -> dict[str, Any]:
            """Compute exact machine counts, underclock speeds, raw ore rates, and MW budget for item_id."""
            return self.invoke_tool(
                "plan_production_chain",
                {
                    "item_id": item_id,
                    "rate_per_min": rate_per_min,
                    "unlocked_all": unlocked_all,
                },
            )

        def compile_factory_layout(
            item_id: str,
            rate_per_min: float = 10.0,
            anchor_x: float | None = None,
            anchor_y: float | None = None,
            anchor_z: float | None = None,
            unlocked_all: bool = False,
        ) -> dict[str, Any]:
            """Compile a collision-free 3D factory blueprint (buildings, belts, poles, BOM)."""
            return self.invoke_tool(
                "compile_factory_layout",
                {
                    "item_id": item_id,
                    "rate_per_min": rate_per_min,
                    "anchor_x": anchor_x,
                    "anchor_y": anchor_y,
                    "anchor_z": anchor_z,
                    "unlocked_all": unlocked_all,
                },
            )

        def plan_navigation_path(
            target_x: float, target_y: float, target_z: float = 0.0
        ) -> dict[str, Any]:
            """Compute obstacle-avoiding 2.5D A* waypoints from the player to (target_x, target_y, target_z)."""
            return self.invoke_tool(
                "plan_navigation_path",
                {"target_x": target_x, "target_y": target_y, "target_z": target_z},
            )

        def move_player(
            x: float, y: float, z: float = 0.0, tolerance: float = 2.0
        ) -> dict[str, Any]:
            """Move the pioneer character to (x, y, z) meters via pure API actuation."""
            return self.invoke_tool("move_player", {"x": x, "y": y, "z": z, "tolerance": tolerance})

        def place_building(
            building_type: str,
            x: float,
            y: float,
            z: float = 0.0,
            yaw_deg: float = 0.0,
            recipe_id: str | None = None,
            target_node_id: str | None = None,
            clock_speed: float = 1.0,
        ) -> dict[str, Any]:
            """Place a building at (x, y, z, yaw_deg) and optionally configure its recipe."""
            return self.invoke_tool(
                "place_building",
                {
                    "building_type": building_type,
                    "x": x,
                    "y": y,
                    "z": z,
                    "yaw_deg": yaw_deg,
                    "recipe_id": recipe_id,
                    "target_node_id": target_node_id,
                    "clock_speed": clock_speed,
                },
            )

        def set_recipe(building_id: str, recipe_id: str) -> dict[str, Any]:
            """Set or switch the recipe on a placed building."""
            return self.invoke_tool(
                "set_recipe", {"building_id": building_id, "recipe_id": recipe_id}
            )

        def connect_conveyor(
            src_building_id: str,
            dst_building_id: str,
            src_port: int = 0,
            dst_port: int = 0,
            belt_type: str = "conveyor_belt_mk1",
        ) -> dict[str, Any]:
            """Connect a conveyor belt from src_building_id to dst_building_id."""
            return self.invoke_tool(
                "connect_conveyor",
                {
                    "src_building_id": src_building_id,
                    "dst_building_id": dst_building_id,
                    "src_port": src_port,
                    "dst_port": dst_port,
                    "belt_type": belt_type,
                },
            )

        def connect_power(entity_a_id: str, entity_b_id: str) -> dict[str, Any]:
            """Connect a power cable between two buildings or power poles."""
            return self.invoke_tool(
                "connect_power", {"entity_a_id": entity_a_id, "entity_b_id": entity_b_id}
            )

        def dismantle_building(building_id: str) -> dict[str, Any]:
            """Dismantle a placed building entity."""
            return self.invoke_tool("dismantle_building", {"building_id": building_id})

        def ensure_power_capacity(
            target_capacity_mw: float, biomass_per_burner: int = 80
        ) -> dict[str, Any]:
            """Expand Biomass Burner power plant capacity, refuel burners, and reset any tripped fuse."""
            return self.invoke_tool(
                "ensure_power_capacity",
                {
                    "target_capacity_mw": target_capacity_mw,
                    "biomass_per_burner": biomass_per_burner,
                },
            )

        def build_planned_factory(
            item_id: str,
            rate_per_min: float = 10.0,
            anchor_x: float | None = None,
            anchor_y: float | None = None,
            anchor_z: float | None = None,
        ) -> dict[str, Any]:
            """Plan, compile, and construct an entire automated production line for item_id @ rate_per_min."""
            return self.invoke_tool(
                "build_planned_factory",
                {
                    "item_id": item_id,
                    "rate_per_min": rate_per_min,
                    "anchor_x": anchor_x,
                    "anchor_y": anchor_y,
                    "anchor_z": anchor_z,
                },
            )

        def equip_item(item_id: str) -> dict[str, Any]:
            """Equip a tool or weapon from the player inventory (e.g. 'xeno_zapper')."""
            return self.invoke_tool("equip_item", {"item_id": item_id})

        def respond_to_threats(
            near_x: float | None = None,
            near_y: float | None = None,
            radius_m: float = 35.0,
        ) -> dict[str, Any]:
            """Detect hostile creatures near (near_x, near_y) and retreat or engage with Xeno-Zapper."""
            return self.invoke_tool(
                "respond_to_threats",
                {"near_x": near_x, "near_y": near_y, "radius_m": radius_m},
            )

        return [
            get_world_summary,
            plan_production_chain,
            compile_factory_layout,
            plan_navigation_path,
            move_player,
            place_building,
            set_recipe,
            connect_conveyor,
            connect_power,
            dismantle_building,
            ensure_power_capacity,
            build_planned_factory,
            equip_item,
            respond_to_threats,
        ]

    # ------------------------------------------------------------------
    # Unified Safe Tool Dispatcher
    # ------------------------------------------------------------------

    def invoke_tool(
        self,
        name: str,
        arguments: dict[str, Any] | str | None = None,
    ) -> dict[str, Any]:
        """Dispatch any tool call by name and always return a JSON-serializable dict with `ok`."""
        try:
            args = self._parse_arguments(arguments)
        except ValueError as exc:
            return {"ok": False, "tool": name, "error": str(exc)}

        try:
            if name == "get_world_summary":
                return self.observe_summary(max_nearest_nodes=int(args.get("max_nearest_nodes", 8)))

            if name == "plan_production_chain":
                item_id = str(args["item_id"])
                rate = float(args.get("rate_per_min", 10.0))
                unlocked_all = bool(args.get("unlocked_all", False))
                plan = self.plan_production(item_id, rate_per_min=rate, unlocked_all=unlocked_all)
                return {"ok": True, "production_plan": plan.model_dump(mode="json")}

            if name == "compile_factory_layout":
                item_id = str(args["item_id"])
                rate = float(args.get("rate_per_min", 10.0))
                unlocked_all = bool(args.get("unlocked_all", False))
                anchor = self._extract_anchor(args)
                prod_plan, layout = self.plan_layout(
                    item_id, rate_per_min=rate, anchor=anchor, unlocked_all=unlocked_all
                )
                return {
                    "ok": True,
                    "production_plan": prod_plan.model_dump(mode="json"),
                    "layout_plan": layout.model_dump(mode="json"),
                }

            if name == "plan_navigation_path":
                snap = self.bridge.get_world_snapshot()
                goal = Vec3(
                    x=float(args["target_x"]),
                    y=float(args["target_y"]),
                    z=float(args.get("target_z", 0.0)),
                )
                waypoints = self.pathfinder.find_path(snap.player.position, goal, snap)
                return {
                    "ok": True,
                    "start": snap.player.position.model_dump(),
                    "goal": goal.model_dump(),
                    "waypoint_count": len(waypoints),
                    "waypoints": [pt.model_dump() for pt in waypoints],
                }

            if name == "move_player":
                target = Vec3(
                    x=float(args["x"]),
                    y=float(args["y"]),
                    z=float(args.get("z", 0.0)),
                )
                res = self.bridge.move_to(target, tolerance=float(args.get("tolerance", 2.0)))
                return res.model_dump(mode="json")

            if name == "place_building":
                tf = Transform(
                    position=Vec3(
                        x=float(args["x"]),
                        y=float(args["y"]),
                        z=float(args.get("z", 0.0)),
                    ),
                    yaw_deg=float(args.get("yaw_deg", 0.0)),
                )
                res = self.bridge.place_building(
                    building_type=str(args["building_type"]),
                    transform=tf,
                    recipe_id=args.get("recipe_id"),
                    target_node_id=args.get("target_node_id"),
                    clock_speed=float(args.get("clock_speed", 1.0)),
                )
                return res.model_dump(mode="json")

            if name == "set_recipe":
                res = self.bridge.set_recipe(
                    building_id=str(args["building_id"]),
                    recipe_id=str(args["recipe_id"]),
                )
                return res.model_dump(mode="json")

            if name == "connect_conveyor":
                res = self.bridge.connect_conveyor(
                    src_building_id=str(args["src_building_id"]),
                    src_port=int(args.get("src_port", 0)),
                    dst_building_id=str(args["dst_building_id"]),
                    dst_port=int(args.get("dst_port", 0)),
                    belt_type=str(args.get("belt_type", "conveyor_belt_mk1")),
                )
                return res.model_dump(mode="json")

            if name == "connect_power":
                res = self.bridge.connect_power(
                    entity_a_id=str(args["entity_a_id"]),
                    entity_b_id=str(args["entity_b_id"]),
                )
                return res.model_dump(mode="json")

            if name == "dismantle_building":
                res = self.bridge.dismantle_building(building_id=str(args["building_id"]))
                return res.model_dump(mode="json")

            if name == "ensure_power_capacity":
                skill_res = self.skills.ensure_power_capacity(
                    target_capacity_mw=float(args["target_capacity_mw"]),
                    biomass_per_burner=int(args.get("biomass_per_burner", 80)),
                )
                return skill_res.model_dump(mode="json")

            if name == "build_planned_factory":
                item_id = str(args["item_id"])
                rate = float(args.get("rate_per_min", 10.0))
                anchor = self._extract_anchor(args)
                prod_plan, layout = self.plan_layout(item_id, rate_per_min=rate, anchor=anchor)
                skill_res = self.skills.build_production_line(layout)
                out = skill_res.model_dump(mode="json")
                out["production_plan_summary"] = {
                    "target_item": item_id,
                    "rate_per_min": rate,
                    "total_max_power_mw": prod_plan.total_max_power_mw,
                    "building_count": len(layout.buildings),
                    "belt_count": len(layout.belts),
                }
                return out

            if name == "equip_item":
                res = self.bridge.equip_item(item_id=str(args["item_id"]))
                return res.model_dump(mode="json")

            if name == "respond_to_threats":
                near_pos: Vec3 | None = None
                if args.get("near_x") is not None and args.get("near_y") is not None:
                    near_pos = Vec3(x=float(args["near_x"]), y=float(args["near_y"]), z=0.0)
                skill_res = self.skills.respond_to_threats(
                    near_position=near_pos,
                    radius_m=float(args.get("radius_m", 35.0)),
                )
                return skill_res.model_dump(mode="json")

            return {
                "ok": False,
                "tool": name,
                "error": f"Unknown tool {name!r}. Available: {[s['name'] for s in _TOOL_SPECS]}",
            }
        except KeyError as exc:
            return {
                "ok": False,
                "tool": name,
                "error": f"Missing required argument: {exc}",
            }
        except Exception as exc:
            return {
                "ok": False,
                "tool": name,
                "error": f"{type(exc).__name__}: {exc}",
            }

    @staticmethod
    def _parse_arguments(arguments: dict[str, Any] | str | None) -> dict[str, Any]:
        if arguments is None:
            return {}
        if isinstance(arguments, dict):
            return arguments
        if isinstance(arguments, str):
            text = arguments.strip()
            if not text:
                return {}
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON tool arguments: {exc}") from exc
            if not isinstance(parsed, dict):
                raise ValueError("Tool arguments JSON must decode to an object")
            return parsed
        raise ValueError(f"Unsupported arguments type: {type(arguments).__name__}")

    @staticmethod
    def _extract_anchor(args: dict[str, Any]) -> Vec3 | None:
        if args.get("anchor_x") is not None and args.get("anchor_y") is not None:
            return Vec3(
                x=float(args["anchor_x"]),
                y=float(args["anchor_y"]),
                z=float(args.get("anchor_z") or 0.0),
            )
        return None
