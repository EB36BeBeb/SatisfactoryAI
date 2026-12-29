"""3D spatial primitives aligned with Satisfactory / Unreal Engine coordinate conventions.

Coordinate conventions:
- AI planner domain uses **meters (m)** with **Z-up** (`x`: East/Forward, `y`: South/Right, `z`: Up).
- Unreal Engine / SML runtime uses **centimeters (cm)** (`1 m = 100 cm`).
- Building pivot points are centered on `(x, y)` and anchored at bottom `z`.
"""

from __future__ import annotations

import math

from pydantic import BaseModel, Field


class Vec3(BaseModel):
    """Immutable 3D vector in meters."""

    model_config = {"frozen": True}

    x: float = 0.0
    y: float = 0.0
    z: float = 0.0

    def __add__(self, other: Vec3) -> Vec3:
        return Vec3(x=self.x + other.x, y=self.y + other.y, z=self.z + other.z)

    def __sub__(self, other: Vec3) -> Vec3:
        return Vec3(x=self.x - other.x, y=self.y - other.y, z=self.z - other.z)

    def distance_to(self, other: Vec3) -> float:
        return math.sqrt(
            (self.x - other.x) ** 2 + (self.y - other.y) ** 2 + (self.z - other.z) ** 2
        )

    def distance_2d(self, other: Vec3) -> float:
        return math.hypot(self.x - other.x, self.y - other.y)

    def snap_to_grid(self, xy_step: float = 1.0, z_step: float = 1.0) -> Vec3:
        return Vec3(
            x=round(self.x / xy_step) * xy_step,
            y=round(self.y / xy_step) * xy_step,
            z=round(self.z / z_step) * z_step,
        )

    def to_ue_cm(self) -> tuple[float, float, float]:
        """Convert meters to Unreal Engine centimeters."""
        return (self.x * 100.0, self.y * 100.0, self.z * 100.0)

    @classmethod
    def from_ue_cm(cls, x_cm: float, y_cm: float, z_cm: float) -> Vec3:
        return cls(x=x_cm / 100.0, y=y_cm / 100.0, z=z_cm / 100.0)


def rotate_xy(dx: float, dy: float, yaw_deg: float) -> tuple[float, float]:
    """Rotate a 2D offset by yaw angle in degrees around the Z axis."""
    rad = math.radians(yaw_deg)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)
    return (dx * cos_a - dy * sin_a, dx * sin_a + dy * cos_a)


class Transform(BaseModel):
    """3D placement pose (position in meters + Z-axis yaw in degrees)."""

    model_config = {"frozen": True}

    position: Vec3 = Field(default_factory=Vec3)
    yaw_deg: float = 0.0

    def local_to_world(self, local_offset: Vec3) -> Vec3:
        rx, ry = rotate_xy(local_offset.x, local_offset.y, self.yaw_deg)
        return Vec3(
            x=self.position.x + rx,
            y=self.position.y + ry,
            z=self.position.z + local_offset.z,
        )


class AABB3D(BaseModel):
    """Axis-aligned 3D bounding box in meters for fast collision checks."""

    model_config = {"frozen": True}

    min_pt: Vec3
    max_pt: Vec3

    @classmethod
    def from_building_pose(cls, transform: Transform, size: Vec3) -> AABB3D:
        """Compute world AABB for a building of `size=(width_x, length_y, height_z)`."""
        rad = math.radians(transform.yaw_deg)
        cos_a = abs(math.cos(rad))
        sin_a = abs(math.sin(rad))
        world_x = size.x * cos_a + size.y * sin_a
        world_y = size.x * sin_a + size.y * cos_a
        half_x = world_x / 2.0
        half_y = world_y / 2.0
        pos = transform.position
        return cls(
            min_pt=Vec3(x=pos.x - half_x, y=pos.y - half_y, z=pos.z),
            max_pt=Vec3(x=pos.x + half_x, y=pos.y + half_y, z=pos.z + size.z),
        )

    def intersects(self, other: AABB3D, clearance: float = 0.01) -> bool:
        """Return True if two boxes overlap beyond `clearance` tolerance."""
        return (
            self.min_pt.x + clearance < other.max_pt.x
            and self.max_pt.x - clearance > other.min_pt.x
            and self.min_pt.y + clearance < other.max_pt.y
            and self.max_pt.y - clearance > other.min_pt.y
            and self.min_pt.z + clearance < other.max_pt.z
            and self.max_pt.z - clearance > other.min_pt.z
        )
