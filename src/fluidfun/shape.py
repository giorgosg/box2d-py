"""
This module defines high-level shape objects for Box2D.
Each shape's constructor accepts a body and a shape definition.
Each shape (except Chain) subclasses a common base that implements common properties.
Each shape also has a classmethod ``create`` that takes the geometry as arguments
and ShapeDef fields as keywords, with SurfaceMaterial's fields, such as
``friction``, filling those of its ``material``; the Body ``add_*`` methods call
it. Chain is implemented as a separate class, and its ``create`` takes the
chain's own options -- loop, ghosts, filter, materials or SurfaceMaterial's
fields, user_data -- rather than ShapeDef fields; see :class:`.ChainDef`.

``Polygon.create`` and ``Box.create`` call the shape's rotation ``angle``, in
radians, where :class:`.PolygonDef` and :class:`.BoxDef` call it ``rotation``.
It is the same value under two names.
"""

from ._checked import lib, ffi
from typing import TYPE_CHECKING, Any, List, Optional, Union, Iterable, Sequence
import math

from .math import Vec2, VectorLike, AABB
from .defdata import ROUNDING, _short_values
from .shapedef import (
    ShapeDef,
    BoxDef,
    CircleDef,
    CapsuleDef,
    SegmentDef,
    PolygonDef,
    ChainDef,
)
from .material import SurfaceMaterial, _check_material, _with_fields
from .collision_filter import CollisionFilter
from .debug_draw import Color
from .dataclasses import MassData, CastResult, ContactData
from .lifetime import IdRef, is_live, join_world, raw_id
from ._fixed_attributes import FixedAttributes
from .accessors import B2Accessor, b2_bool, b2_float, b2_int

if TYPE_CHECKING:  # annotations only; these modules import this one
    from .body import Body
    from .world import World


def _alike_points(a: Vec2, b: Vec2) -> bool:
    """Whether two vectors worked out from Box2D's floats are the same."""
    return (a - b).length <= ROUNDING * (a.length + 1)


class Shape(FixedAttributes):
    """
    Base class for all non-chain shapes.
    It provides common properties like density, friction, restitution
    """

    _shape_id = IdRef(lib.b2Shape_IsValid, "shape")

    #: Any Python object the application wants kept with this shape. Other
    #: attributes cannot be added: a misspelt property would silently do
    #: nothing, so setting an unknown one raises instead.
    user_data: Any = None

    def __init__(self, body: "Body", user_data: Any = None) -> None:
        # Every shape's constructor comes here before asking Box2D for it.
        body.world._refuse_while_locked("shape", "create")
        body.world._refuse_dying(body)
        self._body = body
        join_world(self, body.world)
        self.user_data = user_data

    def _register(self) -> None:
        """Enter this shape in its world's table, and in its body's shapes.

        The world's table is how a shape id from Box2D -- a ray cast hit, an
        event -- becomes this object again, and it holds the shape until it is
        destroyed. Done here rather than in ``body.add_*``, since
        ``Circle.create`` and the rest make a shape without it.
        """
        self._body.world._track_shape(self)
        self._body._shapes.append(self)

    density: B2Accessor[float, float] = b2_float(
        lib.b2Shape_GetDensity,
        lib.b2Shape_SetDensity,
        extra_set_args=(True,),
        doc="""Get or set the mass density of the shape.

        Setting this updates the body's mass properties. Default is 1.0.
        """,
    )

    friction: B2Accessor[float, float] = b2_float(
        lib.b2Shape_GetFriction,
        lib.b2Shape_SetFriction,
        doc="""Get or set the Coulomb friction coefficient.

        Usually in the range [0,1], where 0 slides freely. Default is 0.6.
        """,
    )

    restitution: B2Accessor[float, float] = b2_float(
        lib.b2Shape_GetRestitution,
        lib.b2Shape_SetRestitution,
        doc="""Get or set the restitution, or bounciness.

        Usually in the range [0,1], where 0 does not bounce. Default is 0.0.
        """,
    )

    liquid_adhesion: B2Accessor[float, float] = b2_float(
        lib.b2Shape_GetLiquidAdhesion,
        lib.b2Shape_SetLiquidAdhesion,
        doc="""Get or set how hard this shape pulls on liquid, as a factor on
        each liquid's :attr:`~fluidfun.fluid.LiquidDef.adhesion` (fluidfun).

        Defaults to 1 on static and kinematic bodies and 0 on bodies moved by
        forces. Zero or above.
        """,
    )

    is_sensor: B2Accessor[bool, bool] = b2_bool(
        lib.b2Shape_IsSensor,
        doc="Whether this shape is a sensor, detecting overlap without colliding.",
    )

    @property
    def body(self) -> "Body":
        """Return the body to which this shape is attached."""
        # A shape never changes body, so the one it was made on is the answer.
        # The id is read for its check, so a destroyed shape still raises.
        self._shape_id  # noqa: B018
        return self._body

    @property
    def user_material(self) -> int:
        """
        Get or set the id of the shape's material, its ``user_material``.

        The world's friction and restitution mixers are given it, to tell
        materials apart. Set it to an int, or to a :class:`.SurfaceMaterial`,
        whose ``user_material`` is taken and nothing else: set
        :attr:`surface_material` to take the whole material.
        """
        return lib.b2Shape_GetUserMaterial(self._shape_id)

    @user_material.setter
    def user_material(self, value: Union[int, SurfaceMaterial]) -> None:
        if isinstance(value, SurfaceMaterial):
            value = value.user_material
        lib.b2Shape_SetUserMaterial(self._shape_id, int(value))

    @property
    def filter(self) -> CollisionFilter:
        """
        Get or set the shape collision filter.

        The collision filter determines which shapes can collide with each other
        based on category bits, mask bits, and group index.

        When setting a new filter, this operation is almost as expensive as recreating
        the shape and may cause contacts to be immediately destroyed. Contacts are not
        created until the next world step, and sensor overlap state is not updated until
        the next step.
        """
        b2filter = lib.b2Shape_GetFilter(self._shape_id)
        return CollisionFilter(
            category=b2filter.categoryBits,
            mask=b2filter.maskBits,
            group=b2filter.groupIndex,
        )

    @filter.setter
    def filter(self, value: CollisionFilter) -> None:
        lib.b2Shape_SetFilter(self._shape_id, value.b2Filter[0])

    enable_sensor_events: B2Accessor[bool, bool] = b2_bool(
        lib.b2Shape_AreSensorEventsEnabled,
        lib.b2Shape_EnableSensorEvents,
        doc="""Get or set whether this shape takes part in sensor events.

        A sensor reports a shape only when both of them have this set.
        """,
    )
    enable_contact_events: B2Accessor[bool, bool] = b2_bool(
        lib.b2Shape_AreContactEventsEnabled,
        lib.b2Shape_EnableContactEvents,
        doc="""Get or set whether this shape reports begin and end touch events.\n\n        Ignored for sensors. Changing it at run time may lose events.
        """,
    )

    enable_pre_solve_events: B2Accessor[bool, bool] = b2_bool(
        lib.b2Shape_ArePreSolveEventsEnabled,
        lib.b2Shape_EnablePreSolveEvents,
        doc="""Get or set whether this shape reports pre-solve events.\n\n        Expensive, and called from worker threads. Dynamic bodies only.
        """,
    )

    enable_hit_events: B2Accessor[bool, bool] = b2_bool(
        lib.b2Shape_AreHitEventsEnabled,
        lib.b2Shape_EnableHitEvents,
        doc="""Get or set whether this shape reports hit events above the world's\n        hit threshold. Ignored for sensors.
        """,
    )

    shape_type: B2Accessor[int, int] = b2_int(
        lib.b2Shape_GetType,
        doc="""The kind of shape this is.

        One of Box2D's shape type constants: circle, capsule, segment, polygon
        or chain segment.
        """,
    )

    @property
    def world(self) -> "World":
        """Get the world that owns this shape."""
        self._shape_id  # noqa: B018 -- read to raise if destroyed
        return self._body.world

    @property
    def parent_chain(self) -> "Chain":
        """The chain this shape is a segment of, or None.

        Only a chain segment has one. A segment created directly on a body
        rather than through a chain also returns None, because it belongs to
        no chain even though it is the same shape type.
        """
        # A ChainSegment keeps a direct reference to the Chain that built it,
        # since Box2D has no user data on chains to map an id back. Box2D is
        # still asked, because it is the authority on whether a parent exists:
        # a segment attached straight to a body belongs to no chain, and must
        # not report one.
        if not lib.b2Chain_IsValid(lib.b2Shape_GetParentChain(self._shape_id)):
            return None
        return getattr(self, "_parent_chain", None)

    @property
    def bounds(self) -> AABB:
        """
        Get the current world AABB of this shape.

        The AABB (Axis-Aligned Bounding Box) is the smallest rectangle
        that completely contains the shape in world coordinates.
        """
        b2aabb = lib.b2Shape_GetBounds(self._shape_id)
        return AABB.from_b2AABB(b2aabb)

    @property
    def mass_data(self) -> MassData:
        """
        Get the mass data for this shape.

        Returns a MassData object containing:
        - mass: The total mass of the shape
        - center: Center of mass position (Vec2)
        - rotational_inertia: Moment of inertia about the center of mass
        """
        md = lib.b2Shape_ComputeMassData(self._shape_id)
        return MassData.from_b2MassData(md)

    @property
    def is_valid(self) -> bool:
        """Whether this shape is still live, i.e. has not been destroyed."""
        return is_live(self, "_shape_id", lib.b2Shape_IsValid)

    def apply_wind(
        self,
        wind: VectorLike,
        drag: float = 1.0,
        lift: float = 0.0,
        wake: bool = True,
    ) -> None:
        """Push this shape with a wind, using the density of air.

        Box2D works out how much of the shape the wind can see and how fast the
        shape is already moving through it, so a broadside plank catches far
        more than an edge-on one, and something already moving downwind feels
        less. Call it each step for as long as the wind blows.

        Args:
            wind: Wind velocity in world space, as a vector-like.
            drag: How much of the shape's own motion the wind notices. Box2D
                computes the force from ``wind - drag * shape_velocity``, so
                this is not a force multiplier: at 1.0 the force fades to
                nothing as the shape reaches wind speed, which is the physical
                case, while at 0.0 the wind never sees the shape moving away
                and pushes it past wind speed indefinitely. Values below about
                0.5 accelerate a free body well beyond the wind.
            lift: Coefficient for the force perpendicular to the wind, which is
                what makes a shape flutter rather than simply blow away.
            wake: Wake the body if it is asleep.

        Example:
            >>> from fluidfun import World
            >>> world = World()
            >>> body = world.add_body(body_type='dynamic', position=(0, 5))
            >>> shape = body.add_box(2, 0.2)
            >>> for _ in range(60):
            ...     shape.apply_wind((10, 0), drag=0.5)
            ...     world.step(1 / 60, 4)
        """
        lib.b2Shape_ApplyWind(
            self._shape_id,
            Vec2(wind).b2Vec2[0],
            float(drag),
            float(lift),
            bool(wake),
        )

    def apply_buoyancy(
        self,
        water_normal: VectorLike = (0.0, 1.0),
        water_position: VectorLike = (0.0, 0.0),
        density: float = 1.0,
        water_velocity: VectorLike = (0.0, 0.0),
        linear_drag: float = 0.0,
        angular_drag: float = 0.0,
        wake: bool = True,
    ) -> None:
        """Float this shape on a flat body of water, using its density.

        Box2D's own buoyancy, for a water surface that is a line: it pushes
        the shape up by the weight of the water its part below the line would
        displace, at that part's centre, and drags it against the water's
        velocity. For water that sloshes, splashes and pours, use a liquid:
        see :meth:`.World.create_fluid`. Call it each step. It does nothing
        until the world has stepped, and only circles, capsules and polygons
        on dynamic bodies float.

        Args:
            water_normal: The water surface's unit normal, pointing up out of
                the water.
            water_position: A world point on the water surface.
            density: The water's density. Lower it to make the shape porous.
            water_velocity: The water's velocity, for a current.
            linear_drag: Linear drag, in 1/s.
            angular_drag: Angular drag, in 1/s.
            wake: Wake the body if it is asleep.

        Example:
            >>> from fluidfun import World
            >>> world = World()
            >>> body = world.add_body(body_type='dynamic', position=(0, 2))
            >>> shape = body.add_box(1, 1, density=0.5)
            >>> for _ in range(300):
            ...     shape.apply_buoyancy(water_position=(0, 0), linear_drag=1.0)
            ...     world.step(1 / 60, 4)
            >>> abs(body.position.y) < 0.3
            True
        """
        x, y = Vec2(water_position)
        lib.b2Shape_ApplyBuoyancy(
            self._shape_id,
            Vec2(water_normal).b2Vec2[0],
            ffi.new("b2Pos*", (x, y))[0],
            float(density),
            Vec2(water_velocity).b2Vec2[0],
            float(linear_drag),
            float(angular_drag),
            bool(wake),
        )

    def _with_settings(self, geometry: Any) -> Any:
        """``geometry`` with this shape's own settings read back into it."""
        geometry.shape = ShapeDef._read(self)
        return geometry

    def to_def(self) -> Any:
        """This shape's definition, read back from Box2D: its geometry, with
        its own settings as the definition's ``shape``.

        ``body.add_shape(shape.to_def())`` makes a shape like it. Box2D has no
        way to read back ``enable_custom_filtering``,
        ``invoke_contact_creation`` or ``update_body_mass``, so those are the
        defaults whatever the shape was made with (see
        :meth:`.DefData.fields`). ``user_data`` is left out.

        Example:
            >>> from fluidfun import World
            >>> body = World().add_body()
            >>> body.add_circle(radius=0.5, density=2.0).to_def()
            CircleDef(radius=0.5, shape=ShapeDef(density=2.0))
        """
        raise TypeError(f"{type(self).__name__} has no definition of its own")

    def destroy(self, update_body_mass: bool = True) -> None:
        """Remove this shape from its body.

        The shape raises :class:`.DestroyedError` if used afterwards. Destroying
        twice is a no-op.

        Args:
            update_body_mass: Recompute the body's mass from its remaining
                shapes. Pass False when removing several shapes at once and
                call body.update_mass_from_shapes() when done.

        Raises:
            RuntimeError: If called from a world callback during a step. Box2D
                cannot destroy anything then; destroy it after the step.
        """
        raw = raw_id(self, "_shape_id")
        if raw is None:
            return
        self._body.world._destroy(
            self, "shape", lambda: lib.b2DestroyShape(raw, bool(update_body_mass))
        )

    @property
    def surface_material(self) -> SurfaceMaterial:
        """Get or set every surface property at once, as a SurfaceMaterial.

        Reading gives a copy, so changing it does not change the shape;
        set it back for that. Setting it sets every field, the id and the
        debug colour included.
        """
        return SurfaceMaterial.from_b2SurfaceMaterial(
            lib.b2Shape_GetSurfaceMaterial(self._shape_id)
        )

    @surface_material.setter
    def surface_material(self, value: SurfaceMaterial) -> None:
        material = value.b2SurfaceMaterial
        lib.b2Shape_SetSurfaceMaterial(self._shape_id, ffi.addressof(material))

    def _set_material_field(self, field: str, value: float) -> None:
        """Change one surface property, leaving the rest of the material alone."""
        material = lib.b2Shape_GetSurfaceMaterial(self._shape_id)
        setattr(material, field, float(value))
        lib.b2Shape_SetSurfaceMaterial(self._shape_id, ffi.addressof(material))

    @property
    def tangent_speed(self) -> float:
        """Get or set the surface velocity, which drives conveyor belt effects."""
        return lib.b2Shape_GetSurfaceMaterial(self._shape_id).tangentSpeed

    @tangent_speed.setter
    def tangent_speed(self, value: float) -> None:
        self._set_material_field("tangentSpeed", value)

    @property
    def rolling_resistance(self) -> float:
        """Get or set the rolling resistance, usually in the range [0,1]."""
        return lib.b2Shape_GetSurfaceMaterial(self._shape_id).rollingResistance

    @rolling_resistance.setter
    def rolling_resistance(self, value: float) -> None:
        self._set_material_field("rollingResistance", value)

    def test_point(self, point: VectorLike) -> bool:
        """
        Test a point for overlap with this shape.

        Args:
            point: A Vec2 or tuple representing the world point to test

        Returns:
            True if the point is inside the shape, False otherwise
        """
        return lib.b2Shape_TestPoint(self._shape_id, Vec2(point).b2Vec2[0])

    def cast_ray(
        self, origin: VectorLike, translation: VectorLike
    ) -> Union[CastResult, None]:
        """
        Ray cast against this shape directly.

        Args:
            origin: The start point of the ray
            translation: The translation of the ray from the start point to the end point

        Returns:
            A CastResult describing the hit, or None if the ray misses
        """
        # 3.2 takes the origin and translation directly rather than a
        # b2RayCastInput, and always casts the full translation.
        output = lib.b2Shape_CastRay(
            self._shape_id, Vec2(origin).b2Vec2[0], Vec2(translation).b2Vec2[0]
        )
        return CastResult.from_b2CastOutput(output)

    contact_capacity: B2Accessor[int, int] = b2_int(
        lib.b2Shape_GetContactCapacity,
        doc="""Get the maximum capacity required for retrieving all the touching
        contacts on this shape.
        
        Returns:
            The required capacity for reading contact_data
        """,
    )

    @property
    def contact_data(self) -> List[ContactData]:
        """
        Get the touching contact data for this shape.

        Convenience property that automatically determines the capacity
        and returns all contact data as ContactData objects.
        """
        return self._read_contact_data()

    def _read_contact_data(self, capacity=None) -> List[ContactData]:
        """
        Get the touching contact data for this shape. The provided shape ID
        will be either shapeIdA or shapeIdB on the contact data.

        Note: Box2D uses speculative collision so some contact points may be separated.

        Args:
            capacity: Optional capacity for the contact data array.
                     If None, uses contact_capacity.

        Returns:
            A list of ContactData objects
        """
        if capacity is None:
            capacity = self.contact_capacity

        if capacity == 0:
            return []

        contact_data = ffi.new("b2ContactData[]", capacity)
        count = lib.b2Shape_GetContactData(self._shape_id, contact_data, capacity)

        shapes = self._body.world._shapes
        result = [
            ContactData.from_b2ContactData(contact_data[i], shapes)
            for i in range(count)
        ]

        return result

    sensor_capacity: B2Accessor[int, int] = b2_int(
        lib.b2Shape_GetSensorCapacity,
        doc="""Get the maximum capacity required for retrieving all the overlapped
        shapes on a sensor shape. Returns 0 if this shape is not a sensor.
        
        Returns:
            The required capacity for reading sensor_overlaps
        """,
    )

    @property
    def sensor_overlaps(self) -> List["Shape"]:
        """
        Get all shapes that overlap with this sensor shape.

        Convenience property that automatically determines the capacity
        and returns all overlapping Shape objects.

        Sensor events are opt-in on both sides, as in Box2D: a sensor sees
        nothing unless it has ``enable_sensor_events`` set itself, and then
        only the shapes that have it set too. Both default to off.

        Returns an empty list if this shape is not a sensor.
        """
        return self._read_sensor_overlaps()

    def _read_sensor_overlaps(self, capacity=None) -> List["Shape"]:
        """
        Get the overlapped shapes for a sensor shape.

        Args:
            capacity: Optional capacity for the overlaps array.
                     If None, uses sensor_capacity.

        Returns:
            A list of Shape objects that overlap with this sensor.
            Returns an empty list if this shape is not a sensor.
        """
        if capacity is None:
            capacity = self.sensor_capacity

        if capacity == 0:
            return []

        overlaps = ffi.new("b2ShapeId[]", capacity)
        count = lib.b2Shape_GetSensorData(self._shape_id, overlaps, capacity)

        # Box2D refreshes overlaps when it steps, so one may name a shape
        # destroyed since, which is no longer in the table and is left out.
        find = self._body.world._shapes.find
        result = []
        for i in range(count):
            shape = find(overlaps[i])
            if shape is not None:
                result.append(shape)

        return result

    def get_closest_point(self, target: VectorLike) -> Vec2:
        """
        Get the closest point on the shape to a target point.
        Target and result are in world space.

        Args:
            target: A Vec2 or tuple representing the target point

        Returns:
            A Vec2 representing the closest point on the shape
        """
        result = lib.b2Shape_GetClosestPoint(self._shape_id, Vec2(target).b2Vec2[0])
        return Vec2(result.x, result.y)


class Circle(Shape):
    """
    A circle shape that can be attached to a body.
    """

    def __init__(self, body: "Body", shapedef: ShapeDef, circledef: CircleDef) -> None:
        """
        Initialize a Circle shape from a body a ShapeDef and a CircleDef instance.
        """
        super().__init__(body, shapedef.user_data)
        sd = shapedef.b2ShapeDef
        self._shape_id = lib.b2CreateCircleShape(
            body._body_id, ffi.addressof(sd), circledef.b2Circle
        )
        self._register()

    def to_def(self) -> CircleDef:
        """This circle's definition, read back: see :meth:`Shape.to_def`."""
        return self._with_settings(CircleDef._read(self))

    @property
    def geometry(self) -> CircleDef:
        """
        Get or set this shape's geometry as a CircleDef.

        Setting geometry does not update the body's mass properties; call
        body.update_mass_from_shapes() if you need them recomputed.
        """
        return CircleDef.from_b2Circle(lib.b2Shape_GetCircle(self._shape_id))

    @geometry.setter
    def geometry(self, circle_def: CircleDef) -> None:
        lib.b2Shape_SetCircle(self._shape_id, circle_def.b2Circle)

    @property
    def radius(self) -> float:
        """Get or set the radius of the circle."""
        return self.geometry.radius

    @radius.setter
    def radius(self, value: float) -> None:
        self.geometry = CircleDef(radius=float(value), center=self.geometry.center)

    @property
    def center(self) -> Vec2:
        """Get or set the circle's center, relative to the body origin."""
        return self.geometry.center

    @center.setter
    def center(self, value: VectorLike) -> None:
        self.geometry = CircleDef(radius=self.geometry.radius, center=Vec2(value))

    @classmethod
    def create(
        cls,
        body: "Body",
        radius: float,
        center: VectorLike = (0, 0),
        **shapedef_kwargs: Any,
    ) -> "Circle":
        """
        Create and attach a circle shape to a body.

        ``body`` is the body to attach it to. The other arguments are the
        geometry, as in :class:`.CircleDef`, and any remaining keyword is a
        :class:`.ShapeDef` field or, filling that field of its ``material``, a
        :class:`.SurfaceMaterial` field.
        """
        circledef = CircleDef(radius, center)
        shapedef = ShapeDef._from_keywords(**shapedef_kwargs)
        return cls(body, shapedef, circledef)


class Capsule(Shape):
    """
    A capsule shape that can be attached to a body.
    """

    def __init__(
        self, body: "Body", shapedef: ShapeDef, capsuledef: CapsuleDef
    ) -> None:
        """
        Initialize a Capsule shape from a body and a CapsuleDef instance.
        """
        super().__init__(body, shapedef.user_data)
        sd = shapedef.b2ShapeDef
        self._shape_id = lib.b2CreateCapsuleShape(
            body._body_id, ffi.addressof(sd), capsuledef.b2Capsule
        )
        self._register()

    def to_def(self) -> CapsuleDef:
        """This capsule's definition, read back: see :meth:`Shape.to_def`."""
        return self._with_settings(CapsuleDef._read(self))

    @property
    def geometry(self) -> CapsuleDef:
        """
        Get or set this shape's geometry as a CapsuleDef.

        Setting geometry does not update the body's mass properties; call
        body.update_mass_from_shapes() if you need them recomputed.
        """
        return CapsuleDef.from_b2Capsule(lib.b2Shape_GetCapsule(self._shape_id))

    @geometry.setter
    def geometry(self, capsule_def: CapsuleDef) -> None:
        lib.b2Shape_SetCapsule(self._shape_id, capsule_def.b2Capsule)

    @property
    def point1(self) -> Vec2:
        """Get or set the first endpoint of the capsule's axis."""
        return self.geometry.vertex1

    @point1.setter
    def point1(self, value: VectorLike) -> None:
        current = self.geometry
        self.geometry = CapsuleDef(Vec2(value), current.vertex2, current.radius)

    @property
    def point2(self) -> Vec2:
        """Get or set the second endpoint of the capsule's axis."""
        return self.geometry.vertex2

    @point2.setter
    def point2(self, value: VectorLike) -> None:
        current = self.geometry
        self.geometry = CapsuleDef(current.vertex1, Vec2(value), current.radius)

    @property
    def radius(self) -> float:
        """Get or set the radius of the capsule's half-circles."""
        return self.geometry.radius

    @radius.setter
    def radius(self, value: float) -> None:
        current = self.geometry
        self.geometry = CapsuleDef(current.vertex1, current.vertex2, float(value))

    @classmethod
    def create(
        cls,
        body: "Body",
        point1: VectorLike,
        point2: VectorLike,
        radius: float,
        **shapedef_kwargs: Any,
    ) -> "Capsule":
        """
        Create and attach a capsule shape to a body.

        ``body`` is the body to attach it to. The other arguments are the
        geometry, as in :class:`.CapsuleDef`, and any remaining keyword is a
        :class:`.ShapeDef` field or, filling that field of its ``material``, a
        :class:`.SurfaceMaterial` field.
        """
        capsuledef = CapsuleDef(point1, point2, radius)
        shapedef = ShapeDef._from_keywords(**shapedef_kwargs)
        return cls(body, shapedef, capsuledef)


class Segment(Shape):
    """
    A line segment shape that can be attached to a body.
    """

    def __init__(
        self, body: "Body", shapedef: ShapeDef, segmentdef: SegmentDef
    ) -> None:
        """
        Initialize a Segment shape from a body and a SegmentDef instance.
        """
        super().__init__(body, shapedef.user_data)
        sd = shapedef.b2ShapeDef
        self._shape_id = lib.b2CreateSegmentShape(
            body._body_id, ffi.addressof(sd), segmentdef.b2Segment
        )
        self._register()

    def to_def(self) -> SegmentDef:
        """This segment's definition, read back: see :meth:`Shape.to_def`."""
        return self._with_settings(SegmentDef._read(self))

    @property
    def geometry(self) -> SegmentDef:
        """
        Get or set this shape's geometry as a SegmentDef.

        Setting geometry does not update the body's mass properties; call
        body.update_mass_from_shapes() if you need them recomputed.
        """
        return SegmentDef.from_b2Segment(lib.b2Shape_GetSegment(self._shape_id))

    @geometry.setter
    def geometry(self, segment_def: SegmentDef) -> None:
        lib.b2Shape_SetSegment(self._shape_id, segment_def.b2Segment)

    @property
    def point1(self) -> Vec2:
        """Get or set the first endpoint of the segment."""
        return self.geometry.vertex1

    @point1.setter
    def point1(self, value: VectorLike) -> None:
        self.geometry = SegmentDef(Vec2(value), self.geometry.vertex2)

    @property
    def point2(self) -> Vec2:
        """Get or set the second endpoint of the segment."""
        return self.geometry.vertex2

    @point2.setter
    def point2(self, value: VectorLike) -> None:
        self.geometry = SegmentDef(self.geometry.vertex1, Vec2(value))

    @classmethod
    def create(
        cls,
        body: "Body",
        point1: VectorLike,
        point2: VectorLike,
        **shapedef_kwargs: Any,
    ) -> "Segment":
        """
        Create and attach a segment shape to a body.

        ``body`` is the body to attach it to. The other arguments are the
        geometry, as in :class:`.SegmentDef`, and any remaining keyword is a
        :class:`.ShapeDef` field or, filling that field of its ``material``, a
        :class:`.SurfaceMaterial` field.
        """
        segmentdef = SegmentDef(point1, point2)
        shapedef = ShapeDef._from_keywords(**shapedef_kwargs)
        return cls(body, shapedef, segmentdef)


class Polygon(Shape):
    """
    A convex polygon shape that can be attached to a body.
    """

    def __init__(
        self, body: "Body", shapedef: ShapeDef, polygondef: PolygonDef
    ) -> None:
        """
        Initialize a Polygon shape from a body and a PolygonDef instance.
        """
        super().__init__(body, shapedef.user_data)
        sd = shapedef.b2ShapeDef
        pd = polygondef.b2Polygon
        self._shape_id = lib.b2CreatePolygonShape(
            body._body_id,
            ffi.addressof(sd),
            ffi.addressof(pd),
        )
        self._register()

    def to_def(self) -> Union[PolygonDef, BoxDef]:
        """This polygon's definition, read back: see :meth:`Shape.to_def`."""
        return self._with_settings(PolygonDef._read(self))

    @property
    def geometry(self) -> PolygonDef:
        """
        Get or set this shape's geometry as a PolygonDef.

        Setting geometry does not update the body's mass properties; call
        body.update_mass_from_shapes() if you need them recomputed.
        """
        return PolygonDef.from_b2Polygon(lib.b2Shape_GetPolygon(self._shape_id))

    @geometry.setter
    def geometry(self, polygon_def: PolygonDef) -> None:
        # The polygon has to be held in a local while Box2D reads it.
        # b2Polygon is a property that builds a fresh structure, and
        # ffi.addressof does not keep its argument alive, so addressing the
        # property directly frees the polygon before the call receives it.
        polygon = polygon_def.b2Polygon
        lib.b2Shape_SetPolygon(self._shape_id, ffi.addressof(polygon))

    @property
    def vertices(self) -> List[Vec2]:
        """Get or set the polygon's vertices, in body-local coordinates."""
        return self.geometry.vertices

    @vertices.setter
    def vertices(self, value: Iterable[VectorLike]) -> None:
        self.geometry = PolygonDef(list(value), self.geometry.radius)

    @property
    def radius(self) -> float:
        """Get or set the radius of the polygon's rounded corners."""
        return self.geometry.radius

    @radius.setter
    def radius(self, value: float) -> None:
        self.geometry = PolygonDef(self.geometry.vertices, float(value))

    @classmethod
    def create(
        cls,
        body: "Body",
        vertices: Sequence[VectorLike],
        radius: float = 0.0,
        offset: VectorLike = (0, 0),
        angle: float = 0.0,
        **shapedef_kwargs: Any,
    ) -> "Polygon":
        """
        Create and attach a polygon shape to a body.

        ``body`` is the body to attach it to. The other arguments are the
        geometry, as in :class:`.PolygonDef`, and any remaining keyword is a
        :class:`.ShapeDef` field or, filling that field of its ``material``, a
        :class:`.SurfaceMaterial` field. ``angle`` is the definition's ``rotation``:
        the polygon's rotation relative to the body, in radians.
        """
        polygondef = PolygonDef(
            vertices,
            radius=radius,
            offset=offset,
            rotation=angle,
        )
        shapedef = ShapeDef._from_keywords(**shapedef_kwargs)
        return cls(body, shapedef, polygondef)


class Box(Polygon):
    """
    A box (rectangle) shape that can be attached to a body.
    Inherits from Polygon since a box is a special case of a convex polygon.
    """

    def to_def(self) -> Union[BoxDef, PolygonDef]:
        """This box's definition, read back: see :meth:`Shape.to_def`.

        Box2D keeps a box as the polygon it made, its corners in order from
        the one at the box's own lower left, so the size, offset and rotation
        are worked out from them. A box given other ``geometry`` since, that
        is not a rectangle any more, reads back as a :class:`.PolygonDef`.
        """
        polygon = self.geometry
        if len(polygon.vertices) != 4:
            return super().to_def()
        v0, v1, v2, v3 = polygon.vertices
        edge, side = v1 - v0, v2 - v1
        square_on = abs(edge.dot(side)) <= ROUNDING * (edge.length * side.length + 1)
        if not square_on or not _alike_points(v3 - v0, side):
            return super().to_def()
        # Worked out from rotated corners, so with their rounding too.
        box = BoxDef(
            _short_values(edge.length, ROUNDING),
            _short_values(side.length, ROUNDING),
            radius=_short_values(polygon.radius or 0.0),
            offset=_short_values((v0 + v2) * 0.5, ROUNDING),
            rotation=_short_values(math.atan2(edge.y, edge.x), ROUNDING),
        )
        return self._with_settings(box)

    @classmethod
    def create(
        cls,
        body: "Body",
        width: float,
        height: float,
        radius: float = 0.0,
        offset: VectorLike = (0, 0),
        angle: float = 0.0,
        **shapedef_kwargs: Any,
    ) -> "Box":
        """
        Create and attach a box shape to a body.

        ``body`` is the body to attach it to. The other arguments are the
        geometry, as in :class:`.BoxDef`, and any remaining keyword is a
        :class:`.ShapeDef` field or, filling that field of its ``material``, a
        :class:`.SurfaceMaterial` field. ``angle`` is the definition's ``rotation``:
        the box's rotation relative to the body, in radians.
        """
        # Built directly rather than through Polygon's hull, which has a
        # minimum feature size that very thin boxes fall below.
        boxdef = BoxDef(width, height, radius=radius, offset=offset, rotation=angle)
        shapedef = ShapeDef._from_keywords(**shapedef_kwargs)
        return cls(body, shapedef, boxdef)


class ChainSegment(Shape):
    """
    A segment of a chain shape.
    Chain segments are created automatically by the Chain class and represent
    individual segments within a chain. Each segment has a reference to its parent chain.
    """

    def __init__(self, b2chainsegment: Any, chain: "Chain") -> None:
        """
        Initialize a chain segment with its parent chain and endpoints.

        Parameters:
        - b2chainsegment: The b2ChainSegment b2ShapeId
        - chain: The parent Chain object
        """
        self._shape_id = b2chainsegment
        self._parent_chain = chain
        super().__init__(chain.body)
        # In the world's table, but not in the body's shapes, which leave
        # chain segments out: the chain lists them, in its segments.
        chain.body.world._track_shape(self)

    def to_def(self) -> Any:
        """Refused: a segment is part of its chain, which has the definition.

        Raises:
            TypeError: Always; ``segment.parent_chain.to_def()`` is the one.
        """
        raise TypeError(
            "a chain segment is made by its chain: use parent_chain.to_def()"
        )

    def destroy(self, update_body_mass: bool = True) -> None:
        """A segment cannot be removed from its chain; destroy the chain.

        Box2D refuses to destroy one segment of a chain, and in a release build
        refuses silently, which would have left this object claiming to be
        destroyed while the segment carried on colliding.

        Raises:
            TypeError: Always.
        """
        raise TypeError(
            "a chain segment cannot be destroyed on its own; "
            "destroy its chain with Chain.destroy()"
        )


class Chain(FixedAttributes):
    """
    A chain shape that can be attached to a body.
    Chain shapes are not a subclass of Shape and do not have the common shape methods
    because they are typically used for static boundaries and have no density/sensor properties.
    """

    _chain_id = IdRef(lib.b2Chain_IsValid, "chain")

    #: The :class:`ChainSegment` shapes this chain was built from, in order.
    segments: List["ChainSegment"] = ()

    #: Any Python object the application wants kept with this chain. Other
    #: attributes cannot be added: a misspelt property would silently do
    #: nothing, so setting an unknown one raises instead.
    user_data: Any = None

    def __init__(self, body: "Body", chaindef: ChainDef) -> None:
        body.world._refuse_while_locked("chain", "create")
        body.world._refuse_dying(body)
        self._body = body
        join_world(self, body.world)
        self.user_data = chaindef.user_data
        self._is_loop = chaindef.is_loop
        cd = chaindef.b2ChainDef
        self._chain_id = lib.b2CreateChain(body._body_id, ffi.addressof(cd))
        segment_count = lib.b2Chain_GetSegmentCount(self._chain_id)
        segments = ffi.new("b2ShapeId[]", segment_count)
        returned = lib.b2Chain_GetSegments(self._chain_id, segments, segment_count)

        # Each id is copied into its own allocation rather than kept as a view
        # into this array. cffi does not keep the array alive for its elements,
        # so every segment id dangled the moment the array was collected and
        # read as garbage once anything reused the memory. Box2D makes the
        # segments, so they are of the class the world's class map says.
        segment_class = body.world.class_for(ChainSegment)
        made = []
        try:
            for i in range(returned):
                made.append(segment_class(ffi.new("b2ShapeId*", segments[i])[0], self))
        except BaseException:
            # A segment class of the application's that failed: the chain goes,
            # and the segments made so far with it, as if never made.
            # The failing one has entered the world's table too, so every
            # segment id leaves it.
            lib.b2DestroyChain(self._chain_id)
            for i in range(returned):
                body.world._shapes.remove(segments[i])
            for segment in made:
                del segment._shape_id
            del self._chain_id
            raise
        self.segments = made
        body._chains.append(self)

    @classmethod
    def create(
        cls,
        body: "Body",
        vertices: Sequence[VectorLike],
        loop: bool = False,
        ghost1: Optional[VectorLike] = None,
        ghost2: Optional[VectorLike] = None,
        filter: Optional[CollisionFilter] = None,
        materials: Optional[Sequence[SurfaceMaterial]] = None,
        friction: Optional[float] = None,
        restitution: Optional[float] = None,
        rolling_resistance: Optional[float] = None,
        tangent_speed: Optional[float] = None,
        user_material: Optional[int] = None,
        custom_color: "Optional[Color | int]" = None,
        user_data: Any = None,
        enable_sensor_events: Optional[bool] = None,
    ) -> "Chain":
        """
        Create and attach a chain shape to a body.

        The arguments are :class:`.ChainDef`'s, with the fields of
        :class:`.SurfaceMaterial` too. Each of those fills that field of every
        material in ``materials``, overriding it there without changing the
        materials passed, or, with no ``materials``, of one material for the
        whole chain that is otherwise Box2D's default. Anything left None
        takes ChainDef's default, which is Box2D's: with no material settings
        at all, the chain gets Box2D's default material.
        """
        given = {
            "friction": friction,
            "restitution": restitution,
            "rolling_resistance": rolling_resistance,
            "tangent_speed": tangent_speed,
            "user_material": user_material,
            "custom_color": custom_color,
        }
        if any(value is not None for value in given.values()):
            if materials is None:
                materials = [SurfaceMaterial()]
            for material in materials:
                _check_material(material, "ChainDef.materials")
            materials = [_with_fields(material, given) for material in materials]
        options = {}
        if enable_sensor_events is not None:
            options["enable_sensor_events"] = enable_sensor_events
        shapedef = ChainDef(
            vertices,
            loop,
            ghost1=ghost1,
            ghost2=ghost2,
            filter=filter,
            materials=materials,
            user_data=user_data,
            **options,
        )
        return cls(body, shapedef)

    def to_def(self) -> ChainDef:
        """This chain's definition, read back from its segments.

        Every field is read back: one material when the segments share it,
        and none when that is Box2D's default; the filter and sensor flag of
        the first segment, as a chain is made with one of each. ``user_data``
        is left out.

        Example:
            >>> from fluidfun import World
            >>> body = World().add_body()
            >>> body.add_chain([(0, 0), (1, 0), (2, 1)]).to_def()
            ChainDef(vertices=[Vec2(0.0, 0.0), Vec2(1.0, 0.0), Vec2(2.0, 1.0)])
        """
        pieces = [
            lib.b2Shape_GetChainSegment(segment._shape_id) for segment in self.segments
        ]
        vertices = [Vec2.from_b2Vec2(piece.segment.point1) for piece in pieces]
        if not self._is_loop:
            vertices.append(Vec2.from_b2Vec2(pieces[-1].segment.point2))
        materials = [
            SurfaceMaterial.from_b2SurfaceMaterial(
                lib.b2Chain_GetSurfaceMaterial(self._chain_id, i)
            )
            for i in range(len(pieces))
        ]
        if all(material == materials[0] for material in materials):
            materials = materials[:1]
            if not materials[0].to_dict():
                materials = None
        first = self.segments[0]
        return ChainDef(
            _short_values(vertices),
            is_loop=self._is_loop,
            ghost1=_short_values(Vec2.from_b2Vec2(pieces[0].ghost1)),
            ghost2=_short_values(Vec2.from_b2Vec2(pieces[-1].ghost2)),
            materials=_short_values(materials),
            filter=first.filter,
            enable_sensor_events=first.enable_sensor_events,
        )

    @property
    def body(self) -> "Body":
        """Return the body this chain is attached to."""
        return self._body

    def destroy(self) -> None:
        """Remove this chain, and every segment of it, from its body.

        The chain and its segments raise :class:`.DestroyedError` if used
        afterwards. Destroying twice is a no-op, as is destroying a chain whose
        body has already gone.

        Raises:
            RuntimeError: If called from a world callback during a step. Box2D
                cannot destroy anything then; destroy it after the step.
        """
        raw = raw_id(self, "_chain_id")
        if raw is None:
            return
        self._body.world._destroy(self, "chain", lambda: lib.b2DestroyChain(raw))

    @property
    def is_valid(self) -> bool:
        """Whether this chain is still live, i.e. has not been destroyed."""
        return is_live(self, "_chain_id", lib.b2Chain_IsValid)

    @property
    def world(self) -> "World":
        """
        Get the world that owns this chain.

        Returns:
            The World object that owns this chain
        """
        self._chain_id  # noqa: B018 -- read to raise if destroyed
        return self._body.world

    def get_surface_material(self, segment_index: int = 0) -> SurfaceMaterial:
        """Read the material a segment is using.

        Args:
            segment_index: Index into :attr:`.segments`.

        Returns:
            SurfaceMaterial: A copy, so changing it does not affect the chain.
        """
        self._check_segment_index(segment_index)
        return SurfaceMaterial.from_b2SurfaceMaterial(
            lib.b2Chain_GetSurfaceMaterial(self._chain_id, segment_index)
        )

    def set_surface_material(
        self, material: SurfaceMaterial, segment_index: Optional[int] = None
    ) -> None:
        """Change the material on one segment, or on all of them.

        This is how a chain's friction is varied along its length -- an icy
        patch on otherwise grippy ground -- without rebuilding it.

        Args:
            material: The material to apply.
            segment_index: Which segment to change, as an index into
                :attr:`.segments`. Omit it to change every segment at once.
        """
        c_material = material.b2SurfaceMaterial
        if segment_index is None:
            lib.b2Chain_SetAllSurfaceMaterials(
                self._chain_id, ffi.addressof(c_material)
            )
            return
        self._check_segment_index(segment_index)
        lib.b2Chain_SetSurfaceMaterial(
            self._chain_id, ffi.addressof(c_material), segment_index
        )

    def _check_segment_index(self, index) -> None:
        """Box2D only asserts the index, and asserts are compiled out of a
        release build, so an index past the end would read out of bounds.
        """
        count = len(self.segments)
        if not 0 <= index < count:
            raise IndexError(
                f"segment index {index} out of range; this chain has {count} "
                f"segment{'s' if count != 1 else ''}"
            )
