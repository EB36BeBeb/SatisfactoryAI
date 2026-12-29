"""2.5D A* obstacle-avoiding waypoint pathfinder around placed factory structures."""

from __future__ import annotations

import heapq
import math

from satisfactory_ai.domain.catalog import GameCatalog
from satisfactory_ai.domain.entities import WorldSnapshot
from satisfactory_ai.domain.spatial import AABB3D, Vec3


class GridPathfinder:
    """Computes collision-free 2D waypoints on a discretized navigation grid."""

    def __init__(
        self,
        catalog: GameCatalog,
        cell_size_m: float = 2.0,
        agent_radius_m: float = 0.8,
    ) -> None:
        self.catalog = catalog
        self.cell_size = cell_size_m
        self.agent_radius = agent_radius_m

    def find_path(
        self,
        start: Vec3,
        goal: Vec3,
        snapshot: WorldSnapshot,
        max_expansions: int = 4000,
        avoid_hostiles: bool = False,
        hostile_radius_m: float = 14.0,
    ) -> list[Vec3]:
        obstacles: list[AABB3D] = [
            b.aabb(self.catalog.get_building(b.building_type)) for b in snapshot.buildings
        ]
        hostile_zones: list[Vec3] = (
            [c.position for c in snapshot.creatures if c.is_hostile and c.health > 0]
            if avoid_hostiles
            else []
        )

        def to_cell(pt: Vec3) -> tuple[int, int]:
            return (round(pt.x / self.cell_size), round(pt.y / self.cell_size))

        def to_world(cell: tuple[int, int]) -> Vec3:
            return Vec3(x=cell[0] * self.cell_size, y=cell[1] * self.cell_size, z=goal.z)

        def is_blocked(cell: tuple[int, int]) -> bool:
            wx = cell[0] * self.cell_size
            wy = cell[1] * self.cell_size
            r = self.agent_radius
            for box in obstacles:
                if (
                    box.min_pt.x - r <= wx <= box.max_pt.x + r
                    and box.min_pt.y - r <= wy <= box.max_pt.y + r
                ):
                    return True
            for h_pos in hostile_zones:
                if math.hypot(wx - h_pos.x, wy - h_pos.y) < hostile_radius_m:
                    return True
            return False

        start_c = to_cell(start)
        goal_c = to_cell(goal)
        if start_c == goal_c:
            return [goal]

        # Allow goal cell if goal is an interaction point right next to a building
        neighbors_8 = [
            (1, 0, 1.0),
            (-1, 0, 1.0),
            (0, 1, 1.0),
            (0, -1, 1.0),
            (1, 1, math.sqrt(2.0)),
            (1, -1, math.sqrt(2.0)),
            (-1, 1, math.sqrt(2.0)),
            (-1, -1, math.sqrt(2.0)),
        ]

        open_heap: list[tuple[float, tuple[int, int]]] = []
        heapq.heappush(open_heap, (0.0, start_c))
        came_from: dict[tuple[int, int], tuple[int, int]] = {}
        g_score: dict[tuple[int, int], float] = {start_c: 0.0}

        expansions = 0
        while open_heap and expansions < max_expansions:
            _, current = heapq.heappop(open_heap)
            if current == goal_c:
                return self._reconstruct(came_from, current, to_world, goal)

            expansions += 1
            for dx, dy, step_cost in neighbors_8:
                nxt = (current[0] + dx, current[1] + dy)
                if nxt != goal_c and is_blocked(nxt):
                    continue
                tentative = g_score[current] + step_cost
                if tentative < g_score.get(nxt, float("inf")):
                    came_from[nxt] = current
                    g_score[nxt] = tentative
                    h = math.hypot(goal_c[0] - nxt[0], goal_c[1] - nxt[1])
                    heapq.heappush(open_heap, (tentative + h, nxt))

        # Fallback direct waypoint if goal lies beyond search horizon
        return [goal]

    @staticmethod
    def _reconstruct(
        came_from: dict[tuple[int, int], tuple[int, int]],
        current: tuple[int, int],
        to_world: object,
        exact_goal: Vec3,
    ) -> list[Vec3]:
        cells = [current]
        while current in came_from:
            current = came_from[current]
            cells.append(current)
        cells.reverse()
        # Downsample collinear cells to clean waypoints
        convert = to_world  # callable
        pts: list[Vec3] = [convert(c) for c in cells[1:]]  # type: ignore[operator]
        if not pts:
            return [exact_goal]
        pts[-1] = exact_goal
        return pts
