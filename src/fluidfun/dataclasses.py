from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, List, Optional, Union
from enum import IntEnum
from .math import Vec2, Rot, VectorLike
from ._checked import lib, ffi
from .defdata import BODY_TYPES, NON_NEGATIVE, DefData, _f

if TYPE_CHECKING:  # annotations only; these modules import this one
    from .shape import Shape

#: How many bytes of a body's name Box2D keeps: B2_NAME_LENGTH in its
#: constants.h, which the compiled module does not expose.
_NAME_LENGTH = 10


def _name_bytes(name: str) -> tuple[bytes, bool]:
    """A body name as the UTF-8 bytes Box2D will keep, and whether it was cut.

    Box2D copies at most _NAME_LENGTH bytes, which can end partway through a
    character and leave a name that no longer decodes. Cutting here, at the
    last whole character that fits, keeps the name readable.
    """
    encoded = name.encode("utf-8")
    if len(encoded) <= _NAME_LENGTH:
        return encoded, False
    return encoded[:_NAME_LENGTH].decode("utf-8", "ignore").encode("utf-8"), True


@dataclass
class MassData:
    """
    Mass data for a shape.

    Attributes:
        mass: The mass of the shape in kg.
        center: Center of mass relative to the shape's origin (Vec2).
        rotational_inertia: Moment of inertia about the center of mass.
    """

    mass: float
    center: Vec2
    rotational_inertia: float

    @classmethod
    def from_b2MassData(cls, mass_data: Any) -> "MassData":
        """Build one from Box2D's ``b2MassData``."""
        return cls(
            mass=mass_data.mass,
            center=Vec2.from_b2Vec2(mass_data.center),
            rotational_inertia=mass_data.rotationalInertia,
        )

    @property
    def b2MassData(self) -> Any:
        mass_data = ffi.new("b2MassData*")
        mass_data.mass = self.mass
        mass_data.center = Vec2(self.center).b2Vec2[0]
        mass_data.rotationalInertia = self.rotational_inertia
        return mass_data


@dataclass
class CastResult:
    """
    Result of a ray cast operation.

    Attributes:
        point: Hit point in world coordinates (Vec2).
        normal: Surface normal at the hit point (Vec2).
        fraction: Fraction of the ray length where the hit occurred.
        iterations: Number of iterations used in the calculation.
    """

    point: Optional[Vec2] = None
    normal: Optional[Vec2] = None
    fraction: Optional[float] = None
    iterations: Optional[int] = None

    @classmethod
    def from_b2CastOutput(cls, output: Any) -> Optional["CastResult"]:
        """Build one from Box2D's ``b2CastOutput``, or None if it missed."""
        if output.hit:
            return cls(
                point=Vec2.from_b2Vec2(output.point),
                normal=Vec2.from_b2Vec2(output.normal),
                fraction=output.fraction,
                iterations=output.iterations,
            )
        else:
            return None


@dataclass
class ManifoldPoint:
    """
    A contact point belonging to a contact manifold.

    Attributes:
        anchor_a: Contact point relative to body A's centre of mass.
        anchor_b: Contact point relative to body B's centre of mass.
        separation: Separation of the contact point, negative if penetrating.
        base_separation: Separation at the start of the step, before the solver
            moved anything.
        normal_impulse: Impulse along the manifold normal vector.
        tangent_impulse: Friction impulse.
        total_normal_impulse: Normal impulse accumulated over the sub-steps.
        normal_velocity: Relative normal velocity pre-solve. Negative means shapes approaching.
        id: Uniquely identifies a contact point between two shapes.
        persisted: True if the contact point existed in the previous step.

    Note:
        Box2D 3.2 removed the world-space ``point`` this used to carry, and
        renamed ``maxNormalImpulse`` to ``totalNormalImpulse``. The conversion
        here still read both, so building one raised AttributeError -- unnoticed
        because nothing had ever produced a manifold with points in it.
    """

    anchor_a: Vec2
    anchor_b: Vec2
    separation: float
    base_separation: float
    normal_impulse: float
    tangent_impulse: float
    total_normal_impulse: float
    normal_velocity: float
    id: int
    persisted: bool

    @classmethod
    def from_b2ManifoldPoint(cls, manifold_point: Any) -> "ManifoldPoint":
        """Build one from Box2D's ``b2ManifoldPoint``."""
        return cls(
            anchor_a=Vec2.from_b2Vec2(manifold_point.anchorA),
            anchor_b=Vec2.from_b2Vec2(manifold_point.anchorB),
            separation=manifold_point.separation,
            base_separation=manifold_point.baseSeparation,
            normal_impulse=manifold_point.normalImpulse,
            tangent_impulse=manifold_point.tangentImpulse,
            total_normal_impulse=manifold_point.totalNormalImpulse,
            normal_velocity=manifold_point.normalVelocity,
            id=manifold_point.id,
            persisted=bool(manifold_point.persisted),
        )

    def _write_to(self, c_point) -> None:
        """Copy this point back into a b2ManifoldPoint."""
        c_point.anchorA = self.anchor_a.b2Vec2[0]
        c_point.anchorB = self.anchor_b.b2Vec2[0]
        c_point.separation = self.separation
        c_point.baseSeparation = self.base_separation
        c_point.normalImpulse = self.normal_impulse
        c_point.tangentImpulse = self.tangent_impulse
        c_point.totalNormalImpulse = self.total_normal_impulse
        c_point.normalVelocity = self.normal_velocity
        c_point.id = self.id
        c_point.persisted = self.persisted


@dataclass
class Manifold:
    """
    A contact manifold describing contact points between colliding shapes.

    Attributes:
        normal: The unit normal vector in world space, points from shape A to shape B.
        rolling_impulse: Angular impulse applied for rolling resistance.
        points: List of ManifoldPoint objects, up to two points in 2D.
    """

    normal: Vec2
    rolling_impulse: float
    points: List[ManifoldPoint]

    @classmethod
    def from_b2Manifold(cls, manifold: Any) -> "Manifold":
        """Build one from Box2D's ``b2Manifold``."""
        normal = Vec2.from_b2Vec2(manifold.normal)
        rolling_impulse = manifold.rollingImpulse
        points = [
            ManifoldPoint.from_b2ManifoldPoint(manifold.points[i])
            for i in range(manifold.pointCount)
        ]
        return cls(normal=normal, rolling_impulse=rolling_impulse, points=points)

    def _write_to(self, c_manifold) -> None:
        """Copy this manifold back into a b2Manifold, as pre-solve edits it.

        Points can be removed but not added: a b2Manifold holds two at most.
        """
        if len(self.points) > 2:
            raise ValueError("a manifold holds at most 2 points")
        c_manifold.normal = Vec2(self.normal).b2Vec2[0]
        c_manifold.rollingImpulse = self.rolling_impulse
        for i, point in enumerate(self.points):
            point._write_to(c_manifold.points[i])
        c_manifold.pointCount = len(self.points)


@dataclass
class ContactData:
    """
    Data about a contact between two shapes.

    Attributes:
        shape_a: The first shape in the contact.
        shape_b: The second shape in the contact.
        manifold: The contact manifold describing the collision.
        enabled: Whether the contact is enabled.
        touching: Whether the shapes are touching.
    """

    shape_a: "Shape"
    shape_b: "Shape"
    manifold: Manifold

    @classmethod
    def from_b2ContactData(cls, contact_data: Any, shapes: Any) -> "ContactData":
        """Build from Box2D's contact data.

        Args:
            contact_data: A ``b2ContactData``.
            shapes: The ``_IdTable`` of shapes of the
                world the contact is in.

        Raises:
            LookupError: If a shape is not in ``shapes``. A contact exists
                only between live shapes, so that would be a bug.
        """
        return cls(
            shape_a=shapes.require(contact_data.shapeIdA),
            shape_b=shapes.require(contact_data.shapeIdB),
            manifold=Manifold.from_b2Manifold(contact_data.manifold),
        )


class BodyType(IntEnum):
    """
    Enum for body types: static (0), kinematic (1), or dynamic (2).
    """

    STATIC = lib.b2_staticBody
    KINEMATIC = lib.b2_kinematicBody
    DYNAMIC = lib.b2_dynamicBody


_default_body_def = lib.b2DefaultBodyDef()


def _was_awake(body: Any) -> bool:
    """Whether a body counts as made awake: only one that can sleep can not."""
    return body.awake or body.type == "static" or not body.enabled


@dataclass(repr=False, eq=False)
class BodyDef(DefData):
    """
    A body definition holds all the data needed to construct a rigid body.

    You can safely re-use body definitions. Shapes are added to a body after construction.

    It is data both ways: :meth:`~.DefData.to_dict` and
    :meth:`~.DefData.from_dict`, and :meth:`.Body.to_def` to read one back
    from a body (see :mod:`fluidfun.defdata`).

    Attributes:
        type: The body type: ``"static"``, ``"kinematic"`` or ``"dynamic"``,
            or a :class:`BodyType`, which it is kept as.
        position: The initial world position of the body (Vec2).
        rotation: The initial world rotation of the body, as a Rot or an
            angle in radians, which is kept as a Rot.
        linear_velocity: The initial linear velocity of the body's origin.
        angular_velocity: The initial angular velocity of the body in radians per second.
        linear_damping: Linear damping reduces linear velocity. Can be > 1.
        angular_damping: Angular damping reduces angular velocity. Can be > 1.
        gravity_scale: Scale the gravity applied to this body. Non-dimensional.
        sleep_threshold: Sleep speed threshold, default is 0.05 meters per second.
        safety_factor: Continuous collision safety factor. See
            :attr:`.Body.safety_factor`. Default 0.5.
        name: Optional body name for debugging. Box2D keeps its first 10 bytes
            of UTF-8; a longer one is cut at the last whole character that fits.
        user_data: Application specific body data.
        enable_sleep: Set to false if this body should never fall asleep.
        is_awake: Is this body initially awake or sleeping?
        lock_x: Prevent translation along the world x-axis.
        lock_y: Prevent translation along the world y-axis.
        lock_rotation: Prevent rotation. Box2D 3.2 generalised the old
            fixed_rotation flag into these three independent locks.
        enable_contact_recycling: Reuse contacts between steps where possible.
        is_bullet: Treat this body as high speed object for continuous collision detection.
        is_enabled: Used to disable a body. A disabled body doesn't move or collide.
        allow_fast_rotation: Bypass rotational speed limits. For circular objects like wheels.
    """

    type: Union[int, str] = BodyType(_default_body_def.type)
    position: VectorLike = Vec2.from_b2Vec2(_default_body_def.position)
    rotation: Union[Rot, float] = Rot.from_b2Rot(_default_body_def.rotation)
    linear_velocity: VectorLike = Vec2.from_b2Vec2(_default_body_def.linearVelocity)
    angular_velocity: float = _default_body_def.angularVelocity
    linear_damping: float = _default_body_def.linearDamping
    angular_damping: float = _default_body_def.angularDamping
    gravity_scale: float = _default_body_def.gravityScale
    sleep_threshold: float = _default_body_def.sleepThreshold
    safety_factor: float = _default_body_def.safetyFactor
    name: Optional[str] = None
    user_data: Optional[object] = None
    enable_sleep: bool = _default_body_def.enableSleep
    is_awake: bool = _default_body_def.isAwake
    lock_x: bool = _default_body_def.motionLocks.linearX
    lock_y: bool = _default_body_def.motionLocks.linearY
    lock_rotation: bool = _default_body_def.motionLocks.angularZ
    enable_contact_recycling: bool = _default_body_def.enableContactRecycling
    is_bullet: bool = _default_body_def.isBullet
    is_enabled: bool = _default_body_def.isEnabled
    allow_fast_rotation: bool = _default_body_def.allowFastRotation

    _c_struct = "b2BodyDef"
    _table = {
        "type": _f("body_type", c="type"),
        "position": _f("vec2", "m", c="position"),
        "rotation": _f("angle", "rad", c="rotation"),
        "linear_velocity": _f("vec2", "m/s", c="linearVelocity"),
        "angular_velocity": _f("float", "rad/s", c="angularVelocity"),
        "linear_damping": _f("float", "1/s", NON_NEGATIVE, c="linearDamping"),
        "angular_damping": _f("float", "1/s", NON_NEGATIVE, c="angularDamping"),
        "gravity_scale": _f("float", c="gravityScale"),
        "sleep_threshold": _f("float", "m/s", NON_NEGATIVE, c="sleepThreshold"),
        "safety_factor": _f("float", range=NON_NEGATIVE, c="safetyFactor"),
        # Box2D reads a body with no name back as an empty one.
        "name": _f("str", live=lambda body: body.name or None, c="name"),
        "enable_sleep": _f("bool", live="enable_sleeping", c="enableSleep"),
        # A static or disabled body reads as not awake, though it was made so.
        "is_awake": _f("bool", live=_was_awake, c="isAwake"),
        "lock_x": _f("bool", c="motionLocks.linearX"),
        "lock_y": _f("bool", c="motionLocks.linearY"),
        "lock_rotation": _f("bool", c="motionLocks.angularZ"),
        "enable_contact_recycling": _f("bool", c="enableContactRecycling"),
        "is_bullet": _f("bool", c="isBullet"),
        "is_enabled": _f("bool", live="enabled", c="isEnabled"),
        # Box2D keeps the flag, but has no function that reads it back.
        "allow_fast_rotation": _f("bool", live=None, c="allowFastRotation"),
    }

    def __post_init__(self) -> None:
        if isinstance(self.type, str):
            if self.type not in BODY_TYPES:
                raise ValueError(
                    f"a body type is one of {BODY_TYPES}, not {self.type!r}"
                )
            self.type = BodyType[self.type.upper()]
        elif not isinstance(self.type, BodyType) and self.type in BodyType:
            self.type = BodyType(self.type)
        if not isinstance(self.rotation, Rot):
            self.rotation = Rot(self.rotation)
        self.position = Vec2(self.position)
        self.linear_velocity = Vec2(self.linear_velocity)

    @property
    def b2BodyDef(self) -> Any:
        """
        Creates and returns the C structure for this body definition.

        Uses b2DefaultBodyDef() to get default values and only
        overrides properties that have been explicitly set.

        Returns:
            A b2BodyDef C structure representing this body definition
        """
        # Start with defaults
        body_def = lib.b2DefaultBodyDef()

        # Override with any explicitly set values
        body_def.type = self.type
        body_def.position = self.position.b2Vec2[0]
        body_def.rotation = self.rotation.b2Rot[0]
        body_def.linearVelocity = self.linear_velocity.b2Vec2[0]
        body_def.angularVelocity = self.angular_velocity
        body_def.linearDamping = self.linear_damping
        body_def.angularDamping = self.angular_damping
        body_def.gravityScale = self.gravity_scale
        body_def.sleepThreshold = self.sleep_threshold
        body_def.safetyFactor = self.safety_factor

        if self.name is not None:
            # Need to keep a reference to the C string
            self._name_string = ffi.new("char[]", _name_bytes(self.name)[0])
            body_def.name = self._name_string

        # user_data is deliberately not written here: Box2D's userData is a
        # void pointer, which cannot hold a Python object by itself. The
        # caller's value is carried on the Body as an attribute instead.

        body_def.enableSleep = self.enable_sleep
        body_def.isAwake = self.is_awake
        body_def.motionLocks.linearX = self.lock_x
        body_def.motionLocks.linearY = self.lock_y
        body_def.motionLocks.angularZ = self.lock_rotation
        body_def.enableContactRecycling = self.enable_contact_recycling
        body_def.isBullet = self.is_bullet
        body_def.isEnabled = self.is_enabled
        body_def.allowFastRotation = self.allow_fast_rotation

        return body_def
