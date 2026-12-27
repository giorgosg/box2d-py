from .world import (
    World,
    HAS_THREADS,
    HAS_AVX2,
    BOX2D_VERSION,
    FLUIDFUN_VERSION,
    classes_with,
)
from .math import Vec2, Rot, Transform, AABB, Mat22, ScaledTransform
from .body import Body, BodyBuilder
from .dataclasses import BodyDef, BodyType
from .defdata import DEFAULTS_VERSION, DefData, DefField, def_from_dict
from .shape import Box, Capsule, Chain, ChainSegment, Circle, Polygon, Segment, Shape
from .shapedef import (
    ShapeDef,
    CircleDef,
    CapsuleDef,
    SegmentDef,
    PolygonDef,
    BoxDef,
    ChainDef,
    ChainResult,
    compute_chains,
)
from .material import SurfaceMaterial
from .joint import (
    Joint,
    DistanceJoint,
    FilterJoint,
    MotionLockJoint,
    MotorJoint,
    MouseJoint,
    MoverJoint,
    PogoJoint,
    PrismaticJoint,
    RevoluteJoint,
    WeldJoint,
    WheelJoint,
)
from .debug_draw import DebugDraw, Color
from .collision_filter import CollisionFilter, CollisionCategoryRegistry
from .events import (
    BodyMoveEvent,
    Contact,
    ContactBeginEvent,
    ContactEndEvent,
    ContactEvents,
    ContactHitEvent,
    JointEvent,
)
from .mover import (
    CollisionPlane,
    MoverResult,
    Plane,
    clip_vector,
    solve_planes,
)
from .query import MAX_PROXY_POINTS, ShapeProxy
from .diagnostics import Capacity, Counters, Profile
from .jointdef import (
    JointDef,
    FilterJointDef,
    WeldJointDef,
    MotionLockJointDef,
    RevoluteJointDef,
    PrismaticJointDef,
    WheelJointDef,
    DistanceJointDef,
    MotorJointDef,
    MoverJointDef,
    PogoJointDef,
    MouseJointDef,
)
from .lifetime import DestroyedError
from .fluid import (
    MAX_EMITTERS,
    MAX_LIQUIDS,
    Emitter,
    EmitterDef,
    FluidAmount,
    FluidBodyEvent,
    FluidBodyState,
    FluidEvents,
    FluidSensorEvent,
    FluidSprings,
    FluidSurface,
    FluidSurfacePart,
    Region,
    PARTICLE_FIELDS,
    Fluid,
    FluidDef,
    FluidParticles,
    FluidProfile,
    Liquid,
    LiquidDef,
)
from .snapshot import Snapshot
from .records import DRAW_PARTICLE_RECORD, MOVE_RECORD, MoveFlags
from ._checked import InvalidInputError
from ._version import find_version as _find_version

#: This binding's version, such as ``"3.2.0rc1"``: the installed fluidfun-python
#: package's. Box2D's own version is BOX2D_VERSION, and fluidfun's
#: FLUIDFUN_VERSION.
__version__ = _find_version()
del _find_version

__all__ = [
    # world
    "World",
    "Snapshot",
    "classes_with",
    "HAS_THREADS",
    "HAS_AVX2",
    "BOX2D_VERSION",
    "FLUIDFUN_VERSION",
    # math
    "Vec2",
    "Rot",
    "Transform",
    "AABB",
    "Mat22",
    "ScaledTransform",
    # bodies and shapes
    "Body",
    "BodyBuilder",
    "BodyType",
    "Shape",
    "Box",
    "Capsule",
    "Chain",
    "ChainSegment",
    "Circle",
    "Polygon",
    "Segment",
    "ShapeDef",
    "CircleDef",
    "CapsuleDef",
    "SegmentDef",
    "PolygonDef",
    "BoxDef",
    "ChainDef",
    "ChainResult",
    "compute_chains",
    "SurfaceMaterial",
    "CollisionFilter",
    "CollisionCategoryRegistry",
    # joints
    "Joint",
    "DistanceJoint",
    "FilterJoint",
    "MotionLockJoint",
    "MotorJoint",
    "MouseJoint",
    "MoverJoint",
    "PogoJoint",
    "PrismaticJoint",
    "RevoluteJoint",
    "WeldJoint",
    "WheelJoint",
    "JointDef",
    "DistanceJointDef",
    "FilterJointDef",
    "MotionLockJointDef",
    "MotorJointDef",
    "MouseJointDef",
    "MoverJointDef",
    "PogoJointDef",
    "PrismaticJointDef",
    "RevoluteJointDef",
    "WeldJointDef",
    "WheelJointDef",
    # events
    "BodyMoveEvent",
    "Contact",
    "ContactBeginEvent",
    "ContactEndEvent",
    "ContactEvents",
    "ContactHitEvent",
    "JointEvent",
    # character movement
    "CollisionPlane",
    "MoverResult",
    "Plane",
    "clip_vector",
    "solve_planes",
    # queries, drawing, diagnostics
    "MAX_PROXY_POINTS",
    "ShapeProxy",
    "DebugDraw",
    "Color",
    "Capacity",
    "Counters",
    "Profile",
    # definitions as data
    "BodyDef",
    "DEFAULTS_VERSION",
    "DefData",
    "DefField",
    "def_from_dict",
    # records
    "DRAW_PARTICLE_RECORD",
    "MOVE_RECORD",
    "MoveFlags",
    # errors
    "DestroyedError",
    "InvalidInputError",
    # liquids (fluidfun)
    "MAX_EMITTERS",
    "MAX_LIQUIDS",
    "Emitter",
    "EmitterDef",
    "FluidAmount",
    "FluidBodyEvent",
    "FluidBodyState",
    "FluidEvents",
    "FluidSensorEvent",
    "FluidSprings",
    "FluidSurface",
    "FluidSurfacePart",
    "Region",
    "PARTICLE_FIELDS",
    "Fluid",
    "FluidDef",
    "FluidParticles",
    "FluidProfile",
    "Liquid",
    "LiquidDef",
]
