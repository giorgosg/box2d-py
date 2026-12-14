import dataclasses

from ._checked import lib, ffi
from .math import Vec2, Rot, Transform, VectorLike, AABB
from .shape import Box, Circle, Capsule, Segment, Polygon, Chain
from .shapedef import (
    BoxDef,
    CapsuleDef,
    ChainDef,
    CircleDef,
    PolygonDef,
    SegmentDef,
    ShapeDef,
)
from .joint import Joint
from typing import (
    TYPE_CHECKING,
    Any,
    Callable,
    ClassVar,
    Optional,
    Sequence,
    List,
    TypeVar,
    Union,
)
from .dataclasses import (
    MassData,
    ContactData,
    BodyDef,
    BodyType,
    _NAME_LENGTH,
    _name_bytes,
)
from .accessors import B2Accessor, b2_bool, b2_float, b2_int
from .lifetime import IdRef, raw_id, is_live, join_world
from ._fixed_attributes import FixedAttributes

#: What BodyBuilder.extend decorates, handed back unchanged.
_F = TypeVar("_F", bound=Callable[..., Any])

if TYPE_CHECKING:  # annotations only; these modules import this one
    from .shape import Shape
    from .world import World


class BodyBuilder:
    """Builder for creating Box2D bodies with chained configuration methods.

    Each configuration method returns the builder, so calls chain, and
    :meth:`build` creates the body.

    Example:
        >>> from fluidfun import World
        >>> world = World()
        >>> body = (
        ...     world.new_body()
        ...     .dynamic()
        ...     .position(2, 3)
        ...     .box(width=2, height=1)
        ...     .circle(radius=0.5, center=(1, 0))
        ...     .build()
        ... )
        >>> len(body.shapes)
        2
    """

    def __init__(self, world: "World") -> None:
        """Initialize the BodyBuilder with the world context.

        Args:
            world: The World instance where the body will be created.
        """
        self.world = world
        # Accumulated keyword arguments for World.add_body. The builder is sugar
        # over that call and holds no body state of its own.
        self._body_args = {}
        self._shape_defs = []

    @classmethod
    def extend(cls, func: _F) -> _F:
        """
        Decorator that adds a new method to the BodyBuilder class.

        When decorating a function with @BodyBuilder.extend, the function is attached as a new method
        to the BodyBuilder class. This enables you to extend the builder with custom configuration methods
        that can be chained with the built-in methods.

        Example::

            >>> from fluidfun import BodyBuilder, World
            >>> @BodyBuilder.extend
            ... def custom_shape(self, value):
            ...     # Custom functionality
            ...     return self
            >>> builder = World().new_body().custom_shape(10)

        Args:
            func (callable): A function to be added as a method to BodyBuilder. The function should accept
                             'self' as its first argument.

        Returns:
            callable: The unchanged original function.
        """
        setattr(cls, func.__name__, func)
        return func

    def dynamic(self) -> "BodyBuilder":
        """Set the body type to dynamic.

        Dynamic bodies are affected by forces and impulses. Returns the builder instance.
        """
        self._body_args["body_type"] = "dynamic"
        return self

    def static(self) -> "BodyBuilder":
        """Set the body type to static.

        Static bodies cannot move and are unaffected by forces. Returns the builder instance.
        """
        self._body_args["body_type"] = "static"
        return self

    def kinematic(self) -> "BodyBuilder":
        """Set the body type to kinematic.

        Kinematic bodies are moved by setting their velocity. Returns the builder instance.
        """
        self._body_args["body_type"] = "kinematic"
        return self

    def lock_rotation(self, lock: bool = True) -> "BodyBuilder":
        """Prevent the body from rotating.

        Useful for objects like characters. See also lock_x and lock_y.

        Args:
            lock: Boolean indicating whether rotation should be locked
        Returns:
            The builder instance
        """
        self._body_args["lock_rotation"] = lock
        return self

    def lock_x(self, lock: bool = True) -> "BodyBuilder":
        """Prevent the body from translating along the world x-axis.

        Args:
            lock: Boolean indicating whether x translation should be locked
        Returns:
            The builder instance
        """
        self._body_args["lock_x"] = lock
        return self

    def lock_y(self, lock: bool = True) -> "BodyBuilder":
        """Prevent the body from translating along the world y-axis.

        Args:
            lock: Boolean indicating whether y translation should be locked
        Returns:
            The builder instance
        """
        self._body_args["lock_y"] = lock
        return self

    def bullet(self, bullet: bool = True) -> "BodyBuilder":
        """Set whether the body is treated as a bullet.

        Bullet bodies perform continuous collision detection, suitable for fast-moving objects.

        Args:
            bullet: Boolean indicating whether to enable bullet behavior
        Returns:
            The builder instance
        """
        self._body_args["is_bullet"] = bullet
        return self

    def awake(self, awake: bool = True) -> "BodyBuilder":
        """Set whether the body starts awake.

        A body built asleep stays put until something touches it, which is how
        a scene is shown at rest rather than dropping into place.

        Args:
            awake: False to build the body asleep
        Returns:
            The builder instance
        """
        self._body_args["is_awake"] = awake
        return self

    def enabled(self, enabled: bool = True) -> "BodyBuilder":
        """Set whether the body is enabled.

        A disabled body does not move or collide, and costs nothing to have
        around until it is enabled again.

        Args:
            enabled: False to build the body disabled
        Returns:
            The builder instance
        """
        self._body_args["is_enabled"] = enabled
        return self

    def allow_fast_rotation(self, allow: bool = True) -> "BodyBuilder":
        """Bypass the rotational speed limit for this body.

        Box2D caps rotation to keep collision reliable. Round things like
        wheels can safely spin faster than that cap.

        Args:
            allow: True to lift the limit
        Returns:
            The builder instance
        """
        self._body_args["allow_fast_rotation"] = allow
        return self

    def enable_contact_recycling(self, enable: bool = True) -> "BodyBuilder":
        """Set whether this body's contacts may be reused between steps.

        Args:
            enable: False to rebuild contacts each step
        Returns:
            The builder instance
        """
        self._body_args["enable_contact_recycling"] = enable
        return self

    def name(self, name: str) -> "BodyBuilder":
        """Give the body a name, which debug draw can show.

        Args:
            name: Box2D keeps its first 10 bytes of UTF-8, cut at the last
                whole character that fits
        Returns:
            The builder instance
        """
        self._body_args["name"] = name
        return self

    def user_data(self, data: Any) -> "BodyBuilder":
        """Attach your own object to the body.

        Args:
            data: Anything; it is kept on the Body, not passed to Box2D
        Returns:
            The builder instance
        """
        self._body_args["user_data"] = data
        return self

    def gravity_scale(self, scale: float) -> "BodyBuilder":
        """Set the gravity scale for the body.

        Adjusts the effect of gravity on this body relative to the world gravity.

        Args:
            scale: Float value representing the gravity scale factor
        Returns:
            The builder instance
        """
        self._body_args["gravity_scale"] = scale
        return self

    def position(
        self, x: Union[float, VectorLike], y: Optional[float] = None
    ) -> "BodyBuilder":
        """Set the initial position of the body.

        Args:
            x: The position as a vector-like, or its x-coordinate when 'y' is given.
            y: The y-coordinate, when passing the coordinates separately.
        Returns:
            The builder instance

        Example:
            >>> from fluidfun import World
            >>> world = World()
            >>> builder = world.new_body().position(2, 3)
            >>> builder = world.new_body().position((2, 3))
        """
        self._body_args["position"] = Vec2(x, y)
        return self

    def rotation(self, rotation: float) -> "BodyBuilder":
        """Set the initial rotation of the body.

        Args:
            rotation: The rotation in radians
        Returns:
            The builder instance
        """
        self._body_args["rotation"] = rotation
        return self

    def linear_velocity(
        self, x: Union[float, VectorLike], y: Optional[float] = None
    ) -> "BodyBuilder":
        """Set the initial linear velocity of the body.

        Args:
            x: The velocity as a vector-like, or its x-component when 'y' is given.
            y: The y-component, when passing the components separately.
        Returns:
            The builder instance
        """
        self._body_args["linear_velocity"] = Vec2(x, y)
        return self

    def angular_velocity(self, radians: float) -> "BodyBuilder":
        """Set the initial angular velocity of the body.

        Args:
            radians: The angular velocity in radians per second
        Returns:
            The builder instance
        """
        self._body_args["angular_velocity"] = radians
        return self

    def linear_damping(self, damping: float) -> "BodyBuilder":
        """Set the linear damping of the body.

        Damping reduces the linear velocity over time.

        Args:
            damping: Float value for linear damping
        Returns:
            The builder instance
        """
        self._body_args["linear_damping"] = damping
        return self

    def angular_damping(self, damping: float) -> "BodyBuilder":
        """Set the angular damping of the body.

        Damping reduces the angular velocity over time.

        Args:
            damping: Float value for angular damping
        Returns:
            The builder instance
        """
        self._body_args["angular_damping"] = damping
        return self

    def enable_sleep(self, enable: bool) -> "BodyBuilder":
        """Set whether the body is allowed to sleep.

        Sleeping bodies are skipped in simulations for performance optimization.

        Args:
            enable: Boolean indicating whether sleeping is enabled
        Returns:
            The builder instance
        """
        self._body_args["enable_sleep"] = enable
        return self

    def sleep_threshold(self, threshold: float) -> "BodyBuilder":
        """Set the sleep threshold for the body.

        The minimum velocity below which the body will go to sleep.

        Args:
            threshold: Float value representing the sleep threshold
        Returns:
            The builder instance
        """
        self._body_args["sleep_threshold"] = threshold
        return self

    def safety_factor(self, factor: float) -> "BodyBuilder":
        """Set the continuous collision safety factor for the body.

        See :attr:`.Body.safety_factor`.

        Args:
            factor: Non-dimensional, recommended range [0.01, 0.5].
        Returns:
            The builder instance
        """
        self._body_args["safety_factor"] = factor
        return self

    def box(
        self,
        width: float,
        height: float,
        radius: float = 0.0,
        offset: VectorLike = (0, 0),
        angle: float = 0.0,
        **shapedef_args: Any,
    ) -> "BodyBuilder":
        """Add a box shape to the body during construction.

        Args:
            width: Full width of the box.
            height: Full height of the box.
            radius: The radius of the rounded corners (default: 0.0).
            offset: The offset of the box from the body's position (default: (0, 0)).
            angle: The box's rotation relative to the body, in radians
                (default: 0.0). :class:`.BoxDef` calls this ``rotation``.
            **shapedef_args: :class:`.ShapeDef` fields, such as ``density``, and
                :class:`.SurfaceMaterial` fields, such as ``friction``, which fill
                those of its ``material``.
        Returns:
            Self for method chaining.
        """
        self._shape_defs.append(
            {
                "type": "box",
                "params": (width, height),
                "kwargs": {
                    "radius": radius,
                    "offset": offset,
                    "angle": angle,
                    **shapedef_args,
                },
            }
        )
        return self

    def circle(
        self,
        radius: float,
        center: VectorLike = (0, 0),
        **shapedef_args: Any,
    ) -> "BodyBuilder":
        """Add a circle shape to the body during construction.

        Args:
            radius: Radius of the circle.
            center: Local center position (x, y).
            **shapedef_args: :class:`.ShapeDef` fields, such as ``density``, and
                :class:`.SurfaceMaterial` fields, such as ``friction``, which fill
                those of its ``material``.
        Returns:
            Self for method chaining.
        """
        self._shape_defs.append(
            {
                "type": "circle",
                "params": (radius, center),
                "kwargs": {
                    **shapedef_args,
                },
            }
        )
        return self

    def capsule(
        self,
        point1: VectorLike,
        point2: VectorLike,
        radius: float,
        **shapedef_args: Any,
    ) -> "BodyBuilder":
        """Add a capsule shape: a segment between two points, rounded by a radius.

        The endpoints may be anywhere in the body's local frame, so the capsule
        can lie at any angle.

        Args:
            point1: The first endpoint of the capsule, in local coordinates.
            point2: The second endpoint of the capsule, in local coordinates.
            radius: Radius of the capsule (half its thickness), which is also
                the radius of its rounded ends.
            **shapedef_args: :class:`.ShapeDef` fields, such as ``density``, and
                :class:`.SurfaceMaterial` fields, such as ``friction``, which fill
                those of its ``material``.
        Returns:
            Self for method chaining.
        """
        self._shape_defs.append(
            {
                "type": "capsule",
                "params": (point1, point2, radius),
                "kwargs": {
                    **shapedef_args,
                },
            }
        )
        return self

    def polygon(
        self,
        vertices: Sequence[VectorLike],
        radius: float = 0.0,
        **shapedef_args: Any,
    ) -> "BodyBuilder":
        """Add a convex polygon shape.

        The given vertices are processed to compute their convex hull. An exception will be raised
        if the provided vertices do not form a valid convex polygon.

        Args:
            vertices: List of points that define the polygon shape.
            radius: The radius of the rounded corners (default: 0.0).
            **shapedef_args: :class:`.ShapeDef` fields, such as ``density``, and
                :class:`.SurfaceMaterial` fields, such as ``friction``, which fill
                those of its ``material``.

        Returns:
            Self for method chaining.
        Raises:
            Exception: If the vertices cannot form a convex polygon.
        """
        self._shape_defs.append(
            {
                "type": "polygon",
                "params": (vertices,),
                "kwargs": {
                    "radius": radius,
                    **shapedef_args,
                },
            }
        )
        return self

    def segment(
        self,
        point1: VectorLike,
        point2: VectorLike,
        **shapedef_args: Any,
    ) -> "BodyBuilder":
        """Add a line segment shape with optional edge radius.

        Args:
            point1: The first endpoint, in local coordinates.
            point2: The second endpoint, in local coordinates.
            **shapedef_args: :class:`.ShapeDef` fields, such as ``density``, and
                :class:`.SurfaceMaterial` fields, such as ``friction``, which fill
                those of its ``material``.
        Returns:
            Self for method chaining.
        """
        self._shape_defs.append(
            {
                "type": "segment",
                "params": (point1, point2),
                "kwargs": {
                    **shapedef_args,
                },
            }
        )
        return self

    def chain(
        self,
        vertices: Sequence[VectorLike],
        loop: bool = False,
        **chaindef_args: Any,
    ) -> "BodyBuilder":
        """Add a chain shape to the body during construction.

        Args:
            vertices: The chain's points: at least 2 for an open chain, 3 for a loop.
            loop: Boolean indicating whether the chain should be closed (looped). Default is False.
            **chaindef_args: Additional parameters for the shape definition, such as
                ``ghost1``/``ghost2``, ``materials`` or ``friction``. See
                :meth:`.Chain.create`.
        Returns:
            Self for method chaining.
        """
        self._shape_defs.append(
            {
                "type": "chain",
                "params": (vertices,),
                "kwargs": {
                    "loop": loop,
                    **chaindef_args,
                },
            }
        )
        return self

    def build(self) -> "Body":
        """Finalize the body creation and attach configured shapes.

        Creates the body through :meth:`.World.add_body` and attaches the shapes
        configured on this builder. The builder may be reused to create several
        bodies; each build produces an independent body.

        Returns:
            The newly created Body instance
        """
        body = self.world.add_body(**self._body_args)

        # Create shapes
        for shape_def in self._shape_defs:
            method = getattr(body, f"add_{shape_def['type']}")
            method(*shape_def["params"], **shape_def["kwargs"])

        return body


class Body(FixedAttributes):
    """Represents a rigid body in the 2D physics simulation.

    Bodies can be dynamic, kinematic, or static, and can have various forces,
    impulses, and constraints applied to them.
    """

    types: ClassVar[dict[str, int]] = {
        "static": lib.b2_staticBody,
        "kinematic": lib.b2_kinematicBody,
        "dynamic": lib.b2_dynamicBody,
    }

    _body_id = IdRef(lib.b2Body_IsValid, "body")

    #: The world this body belongs to.
    world: "World" = None

    #: Any Python object the application wants kept with this body. Other
    #: attributes cannot be added: a misspelt property would silently do
    #: nothing, so setting an unknown one raises instead.
    user_data: Any = None

    def __init__(self, world: "World", body_def: BodyDef) -> None:
        """
        Initialize a Body instance.

        Prefer :meth:`.World.add_body`, which is the supported way to create a
        body. This constructor is the single point where a BodyDef becomes a
        live body, and everything else routes through it.

        Args:
            world: The World instance in which this body exists.
            body_def: The body definition used to create this body. It is not
                modified, so a definition may be reused to create many bodies.

        Raises:
            RuntimeError: If called from a world callback during a step.
        """
        world._refuse_while_locked("body", "create")
        self.world = world
        join_world(self, world)

        # The caller's user_data lives on the Body: Box2D's userData is a
        # void pointer, which cannot hold a Python object by itself.
        self.user_data = body_def.user_data

        b2BodyDef = body_def.b2BodyDef
        self._body_id = lib.b2CreateBody(self.world._world_id, ffi.addressof(b2BodyDef))
        self._shapes = []
        self._chains = []
        self.world._track_body(self)

    @property
    def shapes(self) -> "List[Shape]":
        """Get the shapes attached to this body."""
        return self._shapes

    @property
    def chains(self) -> "List[Chain]":
        """Get the chains attached to this body.

        Chains are tracked separately from shapes: a chain is not a Shape, and
        its segments appear here only through the chain that owns them.
        """
        return self._chains

    @property
    def position(self) -> Vec2:
        """Get the world position of the body."""
        pos = lib.b2Body_GetPosition(self._body_id)
        return Vec2(pos.x, pos.y)

    @position.setter
    def position(self, value: VectorLike) -> None:
        """Set the world position of the body."""
        rot = lib.b2Body_GetRotation(self._body_id)
        value = Vec2(value)
        lib.b2Body_SetTransform(self._body_id, value.b2Vec2[0], rot)

    @property
    def linear_velocity(self) -> Vec2:
        """Get the linear velocity of the body."""
        vel = lib.b2Body_GetLinearVelocity(self._body_id)
        return Vec2(vel.x, vel.y)

    @linear_velocity.setter
    def linear_velocity(self, value: VectorLike) -> None:
        """Set the linear velocity of the body."""
        value = Vec2(value).b2Vec2[0]
        lib.b2Body_SetLinearVelocity(self._body_id, value)

    angular_velocity: B2Accessor[float, float] = b2_float(
        lib.b2Body_GetAngularVelocity,
        lib.b2Body_SetAngularVelocity,
        doc="Get angular velocity in radians/sec.",
    )
    linear_damping: B2Accessor[float, float] = b2_float(
        lib.b2Body_GetLinearDamping,
        lib.b2Body_SetLinearDamping,
        doc="Get the current linear damping value.",
    )
    angular_damping: B2Accessor[float, float] = b2_float(
        lib.b2Body_GetAngularDamping,
        lib.b2Body_SetAngularDamping,
        doc="Get the current angular damping value.",
    )
    sleep_threshold: B2Accessor[float, float] = b2_float(
        lib.b2Body_GetSleepThreshold,
        lib.b2Body_SetSleepThreshold,
        doc="Get the sleep threshold value.",
    )
    safety_factor: B2Accessor[float, float] = b2_float(
        lib.b2Body_GetSafetyFactor,
        lib.b2Body_SetSafetyFactor,
        doc="""Get or set the continuous collision safety factor.

        A body only uses continuous collision when it moves far enough in one
        step to risk tunnelling through something, and this is the fraction of
        that distance which counts as far enough. Smaller is safer but costs
        speed and can make movement hitch. Non-dimensional; recommended range
        [0.01, 0.5], default 0.5.
        """,
    )

    @property
    def min_extent(self) -> float:
        """The minimum distance from any point on the body's shapes to its centre of mass.

        Continuous collision measures how far a body can move before it risks
        tunnelling against this.
        """
        return lib.b2Body_GetMinExtent(self._body_id)

    @property
    def max_extent(self) -> float:
        """The maximum distance from any point on the body's shapes to its centre of mass."""
        return lib.b2Body_GetMaxExtent(self._body_id)

    @property
    def max_extent_from_origin(self) -> float:
        """The largest distance from the body origin to any point of its shapes.

        Conservative: it may overestimate, never underestimate.
        """
        return lib.b2Body_GetMaxExtentFromOrigin(self._body_id)

    def _set_motion_lock(self, axis: str, value: bool) -> None:
        """Set one of the three motion locks, leaving the others alone."""
        locks = lib.b2Body_GetMotionLocks(self._body_id)
        setattr(locks, axis, bool(value))
        lib.b2Body_SetMotionLocks(self._body_id, locks)

    @property
    def lock_x(self) -> bool:
        """Get or set whether translation along the world x-axis is prevented."""
        return lib.b2Body_GetMotionLocks(self._body_id).linearX

    @lock_x.setter
    def lock_x(self, value: bool) -> None:
        self._set_motion_lock("linearX", value)

    @property
    def lock_y(self) -> bool:
        """Get or set whether translation along the world y-axis is prevented."""
        return lib.b2Body_GetMotionLocks(self._body_id).linearY

    @lock_y.setter
    def lock_y(self, value: bool) -> None:
        self._set_motion_lock("linearY", value)

    @property
    def lock_rotation(self) -> bool:
        """Get or set whether the body is prevented from rotating."""
        return lib.b2Body_GetMotionLocks(self._body_id).angularZ

    @lock_rotation.setter
    def lock_rotation(self, value: bool) -> None:
        self._set_motion_lock("angularZ", value)

    is_bullet: B2Accessor[bool, bool] = b2_bool(
        lib.b2Body_IsBullet,
        lib.b2Body_SetBullet,
        doc="Check if the body is treated as a bullet.",
    )
    enable_contact_recycling: B2Accessor[bool, bool] = b2_bool(
        lib.b2Body_IsContactRecyclingEnabled,
        lib.b2Body_EnableContactRecycling,
        doc="""Whether this body's contacts may be reused between steps.

        A contact is only reused when both of its bodies allow it.

        While two shapes stay within the world's contact_recycle_distance of
        where they were when last collided, their contact keeps its points and
        only has their separation updated, rather than being collided again.
        That is cheaper and keeps stacks steady, but a reused contact can be
        stale enough to cause ghost collisions, which is why Box2D suggests
        turning it off for characters, at the cost of more work per step.
        Contacts of fast-moving bodies are recycled too.

        Existing contacts keep the setting they were created with, so a change
        takes effect for contacts made after it.
        """,
    )
    gravity_scale: B2Accessor[float, float] = b2_float(
        lib.b2Body_GetGravityScale,
        lib.b2Body_SetGravityScale,
        doc="Get the gravity scale factor for this body.",
    )
    awake: B2Accessor[bool, bool] = b2_bool(
        lib.b2Body_IsAwake,
        lib.b2Body_SetAwake,
        doc="""Get the awake state of the body.
        
        Returns:
            bool: True if the body is awake, False otherwise.
        """,
    )

    @property
    def enabled(self) -> bool:
        """Get whether the body is enabled.

        Returns:
            bool: True if the body is enabled, False otherwise.
        """
        return lib.b2Body_IsEnabled(self._body_id)

    @enabled.setter
    def enabled(self, value: bool) -> None:
        """Set whether the body is enabled.

        Args:
            value (bool): True to enable the body, False to disable it.
        """
        if value:
            lib.b2Body_Enable(self._body_id)
        else:
            lib.b2Body_Disable(self._body_id)

    @property
    def rotation(self) -> float:
        """Get the world rotation of the body in radians.

        Returns:
            float: The body's rotation angle in radians.
        """
        rot = lib.b2Body_GetRotation(self._body_id)
        return Rot.from_b2Rot(rot).angle_radians

    @rotation.setter
    def rotation(self, angle: float) -> None:
        """Set the world rotation of the body in radians.

        Args:
            angle (float): The new rotation angle in radians.
        """
        pos = lib.b2Body_GetPosition(self._body_id)
        rot = Rot(angle).b2Rot
        lib.b2Body_SetTransform(self._body_id, pos, rot[0])

    mass: B2Accessor[float, float] = b2_float(
        lib.b2Body_GetMass,
        doc="Get the mass of the body in kilograms",
    )
    rotational_inertia: B2Accessor[float, float] = b2_float(
        lib.b2Body_GetRotationalInertia,
        doc="Get the rotational inertia of the body.",
    )

    @property
    def transform(self) -> Transform:
        """Get the body Transform. You can use it to convert world coordinates to body coordinates."""
        b2transform = lib.b2Body_GetTransform(self._body_id)
        return Transform.from_b2Transform(b2transform)

    enable_sleeping: B2Accessor[bool, bool] = b2_bool(
        lib.b2Body_IsSleepingEnabled,
        lib.b2Body_EnableSleeping,
        doc="Get or set whether this body is allowed to fall asleep.",
    )

    def clear_forces(self) -> None:
        """Discard forces and torques applied but not yet integrated.

        Box2D clears these itself after every step, so this is only needed when
        abandoning input already applied this frame.
        """
        lib.b2Body_ClearForces(self._body_id)

    def wake_touching(self) -> None:
        """Wake every body currently touching this one.

        Useful after moving a static or kinematic body by hand, since anything
        resting on it is otherwise left asleep and will not notice.
        """
        lib.b2Body_WakeTouching(self._body_id)

    def set_target_transform(
        self, position: VectorLike, rotation: float, dt: float, wake: bool = True
    ) -> None:
        """Drive a kinematic body toward a pose over one step.

        Sets the velocities needed to arrive at the target after 'dt', which
        keeps collision working properly. Teleporting by assigning position
        skips the space between, so moving platforms should use this.

        Args:
            position: Where the body should end up, as a vector-like.
            rotation: The rotation it should end up at, in radians.
            dt: The timestep it has to get there.
            wake: Wake the body if it is asleep. A sleeping body ignores the
                target when the implied velocity is below its sleep threshold.
        """
        transform = ffi.new("b2Transform*")
        transform.p = Vec2(position).b2Vec2[0]
        transform.q = Rot(rotation).b2Rot[0]
        lib.b2Body_SetTargetTransform(
            self._body_id, transform[0], float(dt), bool(wake)
        )

    def enable_contact_events(self, enable: bool = True) -> None:
        """Turn contact events on or off for every shape on this body.

        Convenience for the common case of wanting begin and end touch events
        from a whole body rather than picking shapes individually.

        Args:
            enable: True to report contacts, False to stop.
        """
        lib.b2Body_EnableContactEvents(self._body_id, bool(enable))

    def enable_hit_events(self, enable: bool = True) -> None:
        """Turn hit events on or off for every shape on this body.

        Hits are reported only above the world's hit_event_threshold.

        Args:
            enable: True to report hits, False to stop.
        """
        lib.b2Body_EnableHitEvents(self._body_id, bool(enable))

    def apply_force(
        self, force: VectorLike, point: Optional[VectorLike] = None, wake: bool = True
    ) -> None:
        """Apply a force at a world point.

        Args:
            force: The force vector as a vector-like.
            point: The application point as a vector-like. Defaults to the center of mass.
            wake: Boolean indicating whether to wake the body.
        """
        force = Vec2(force).b2Vec2[0]
        if point is None:
            lib.b2Body_ApplyForceToCenter(self._body_id, force, wake)
        else:
            lib.b2Body_ApplyForce(self._body_id, force, Vec2(point).b2Vec2[0], wake)

    def apply_torque(self, torque: float, wake: bool = True) -> None:
        """Apply a torque to the body.

        Args:
            torque: Float value representing the torque.
            wake: Boolean indicating whether to wake the body.
        """
        lib.b2Body_ApplyTorque(self._body_id, torque, wake)

    def apply_linear_impulse(
        self, impulse: VectorLike, point: Optional[VectorLike] = None, wake: bool = True
    ) -> None:
        """Apply a linear impulse at a world point.

        Args:
            impulse: The impulse vector as a vector-like.
            point: The application point as a vector-like. Defaults to the center of mass.
            wake: Boolean indicating whether to wake the body.
        """
        impulse = Vec2(impulse).b2Vec2[0]
        if point is None:
            lib.b2Body_ApplyLinearImpulseToCenter(self._body_id, impulse, wake)
        else:
            lib.b2Body_ApplyLinearImpulse(
                self._body_id, impulse, Vec2(point).b2Vec2[0], wake
            )

    def add_box(
        self,
        width: float,
        height: float,
        radius: float = 0.0,
        offset: VectorLike = (0, 0),
        angle: float = 0.0,
        **shapedef_args: Any,
    ) -> Box:
        """Add a box shape to the body.

        Args:
            width: Full width of the box.
            height: Full height of the box.
            radius: The radius of the rounded corners (default: 0.0).
            offset: The offset of the box from the body's position (default: (0, 0)).
            angle: The box's rotation relative to the body, in radians
                (default: 0.0). :class:`.BoxDef` calls this ``rotation``.
            **shapedef_args: :class:`.ShapeDef` fields, such as ``density``, and
                :class:`.SurfaceMaterial` fields, such as ``friction``, which fill
                those of its ``material``.

        Returns:
            The created box shape.
        """

        shape = self.world._make(
            Box,
            self,
            width,
            height,
            radius,
            offset,
            angle,
            **shapedef_args,
            _via="create",
        )
        return shape

    def add_circle(
        self,
        radius: float,
        center: VectorLike = (0, 0),
        **shapedef_args: Any,
    ) -> Circle:
        """Add a circle shape to the body.

        Args:
            radius: Radius of the circle.
            center: Center of the circle (default: (0, 0)).
            **shapedef_args: :class:`.ShapeDef` fields, such as ``density``, and
                :class:`.SurfaceMaterial` fields, such as ``friction``, which fill
                those of its ``material``.

        Returns:
            The created circle shape.
        """

        shape = self.world._make(
            Circle,
            self,
            radius,
            center,
            **shapedef_args,
            _via="create",
        )
        return shape

    def add_capsule(
        self,
        point1: VectorLike,
        point2: VectorLike,
        radius: float,
        **shapedef_args: Any,
    ) -> Capsule:
        """Add a capsule shape to the body.

        Args:
            point1: First endpoint of the capsule.
            point2: Second endpoint of the capsule.
            radius: Radius of the capsule.
            **shapedef_args: :class:`.ShapeDef` fields, such as ``density``, and
                :class:`.SurfaceMaterial` fields, such as ``friction``, which fill
                those of its ``material``.

        Returns:
            The created capsule shape.
        """

        shape = self.world._make(
            Capsule,
            self,
            point1,
            point2,
            radius,
            **shapedef_args,
            _via="create",
        )
        return shape

    def add_polygon(
        self,
        vertices: Sequence[VectorLike],
        radius: float = 0.0,
        **shapedef_args: Any,
    ) -> Polygon:
        """Add a convex polygon shape to the body.

        Args:
            vertices: List of vertices defining the polygon.
            radius: Optional radius for rounded corners (default: 0.0).
            **shapedef_args: :class:`.ShapeDef` fields, such as ``density``, and
                :class:`.SurfaceMaterial` fields, such as ``friction``, which fill
                those of its ``material``.

        Returns:
            The created polygon shape.
        """

        shape = self.world._make(
            Polygon,
            self,
            vertices,
            radius,
            **shapedef_args,
            _via="create",
        )
        return shape

    def add_segment(
        self,
        point1: VectorLike,
        point2: VectorLike,
        **shapedef_args: Any,
    ) -> Segment:
        """Add a line segment shape to the body.

        Args:
            point1: Starting point of the segment.
            point2: Ending point of the segment.
            **shapedef_args: :class:`.ShapeDef` fields, such as ``density``, and
                :class:`.SurfaceMaterial` fields, such as ``friction``, which fill
                those of its ``material``.

        Returns:
            The created segment shape.
        """

        shape = self.world._make(
            Segment,
            self,
            point1,
            point2,
            **shapedef_args,
            _via="create",
        )
        return shape

    def add_chain(
        self,
        vertices: Sequence[VectorLike],
        loop: bool = False,
        **chaindef_args: Any,
    ) -> Chain:
        """Add a chain shape to the body.

        Args:
            vertices: The chain's points: at least 2 for an open chain, 3 for a loop.
            loop: Boolean indicating whether the chain should be closed (looped).
            **chaindef_args: Additional parameters for the chain, such as
                ``ghost1``/``ghost2``, ``materials`` or ``friction``. See
                :meth:`.Chain.create`.

        Returns:
            The created chain shape.
        """
        chain = self.world._make(
            Chain,
            self,
            vertices,
            loop,
            **chaindef_args,
            _via="create",
        )
        return chain

    def remove_shape(self, shape: "Shape") -> None:
        """Remove a shape from the body, updating the body's mass.

        The same as ``shape.destroy()``. A shape that is not on this body is
        left alone.
        """
        if shape in self._shapes:
            shape.destroy()

    def to_def(self) -> BodyDef:
        """This body's definition, read back from Box2D.

        ``world.add_body_def(body.to_def())`` makes a body like it, without
        its shapes: read those with each ``shape.to_def()``. Box2D has no way to read back
        ``allow_fast_rotation``, so that is the default whatever the body was
        made with. ``user_data`` is left out.

        Example:
            >>> from fluidfun import World
            >>> world = World()
            >>> world.add_body(body_type="dynamic", position=(1, 2)).to_def()
            BodyDef(type='dynamic', position=Vec2(1.0, 2.0))
        """
        return BodyDef._read(self)

    def add_shape(self, geometry: Any) -> Any:
        """Add the shape or chain a definition describes.

        Args:
            geometry: A :class:`.CircleDef`, :class:`.CapsuleDef`,
                :class:`.SegmentDef`, :class:`.BoxDef`, :class:`.PolygonDef`
                or :class:`.ChainDef`, as ``shape.to_def()`` or
                :func:`~fluidfun.defdata.def_from_dict` gives. A geometry definition's
                ``shape`` holds the shape's own settings.

        Returns:
            The shape made, or the chain.

        Example:
            >>> from fluidfun import CircleDef, ShapeDef, World
            >>> body = World().add_body(body_type="dynamic")
            >>> body.add_shape(CircleDef(0.5, shape=ShapeDef(density=2.0))).density
            2.0
        """
        if isinstance(geometry, ChainDef):
            return self.world._make(Chain, self, geometry)
        if not isinstance(
            geometry, (CircleDef, CapsuleDef, SegmentDef, BoxDef, PolygonDef)
        ):
            raise TypeError(f"{geometry!r} is not a shape or chain definition")
        settings = geometry.shape if geometry.shape is not None else ShapeDef()
        keywords = {
            field.name: getattr(settings, field.name)
            for field in dataclasses.fields(settings)
        }
        if isinstance(geometry, CircleDef):
            return self.add_circle(geometry.radius, geometry.center, **keywords)
        if isinstance(geometry, CapsuleDef):
            return self.add_capsule(
                geometry.vertex1, geometry.vertex2, geometry.radius, **keywords
            )
        if isinstance(geometry, SegmentDef):
            return self.add_segment(geometry.vertex1, geometry.vertex2, **keywords)
        rotation = geometry.rotation or 0.0
        angle = rotation.angle if isinstance(rotation, Rot) else rotation
        if isinstance(geometry, BoxDef):
            return self.add_box(
                geometry.width,
                geometry.height,
                radius=geometry.radius,
                offset=geometry.offset,
                angle=angle,
                **keywords,
            )
        return self.add_polygon(
            geometry.vertices,
            radius=geometry.radius or 0.0,
            offset=geometry.offset if geometry.offset is not None else (0, 0),
            angle=angle,
            **keywords,
        )

    @property
    def key(self) -> int:
        """The body's slot in Box2D's body array, a small integer, never 0.

        A key is the body's for as long as it lives, and identifies it within
        its world, so it is what :meth:`World.write_moves
        <fluidfun.world.World.write_moves>` writes in place of the body. Once the
        body is destroyed, Box2D gives its slot to the next body made, so a
        program that maps keys to its own objects updates the map from
        :meth:`~fluidfun.world.World.object_destroyed` and
        :meth:`~fluidfun.world.World.object_created`.
        """
        return self._body_id.index1

    @property
    def is_valid(self) -> bool:
        """Whether this body is still live, i.e. has not been destroyed."""
        return is_live(self, "_body_id", lib.b2Body_IsValid)

    def destroy(self) -> None:
        """
        Destroy this body and remove it from the world.

        Destroying a body also destroys its shapes and every joint attached to
        it. The body, its shapes and those joints raise
        :class:`.DestroyedError` if used afterwards. Destroying twice is a
        no-op.

        Raises:
            RuntimeError: If called from a world callback during a step. Box2D
                cannot destroy anything then; destroy it after the step.
        """
        # Read past the validity check: an id Box2D no longer recognises still
        # has to leave the world's table.
        raw = raw_id(self, "_body_id")
        if raw is None:
            return
        self.world._destroy(self, "body", lambda: lib.b2DestroyBody(raw))

    def get_local_point(self, world_point: VectorLike) -> Vec2:
        """Convert a point from world space to local body space.

        Args:
            world_point: A point in world coordinates.

        Returns:
            The point in local body coordinates.
        """
        point = Vec2(world_point).b2Vec2[0]
        local_point = lib.b2Body_GetLocalPoint(self._body_id, point)
        return Vec2(local_point.x, local_point.y)

    def get_world_point(self, local_point: VectorLike) -> Vec2:
        """Convert a point from local body space to world space.

        Args:
            local_point: A point in local body coordinates.

        Returns:
            The point in world coordinates.
        """
        point = Vec2(local_point).b2Vec2
        world_point = lib.b2Body_GetWorldPoint(self._body_id, point[0])
        return Vec2.from_b2Vec2(world_point)

    def get_local_vector(self, world_vector: VectorLike) -> Vec2:
        """Convert a vector from world space to local body space.

        Args:
            world_vector: A vector in world coordinates.

        Returns:
            The vector in local body coordinates.
        """
        vector = Vec2(world_vector).b2Vec2
        local_vector = lib.b2Body_GetLocalVector(self._body_id, vector[0])
        return Vec2.from_b2Vec2(local_vector)

    def get_world_vector(self, local_vector: VectorLike) -> Vec2:
        """Convert a vector from local body space to world space.

        Args:
            local_vector: A vector in local body coordinates.

        Returns:
            The vector in world coordinates.
        """
        vector = Vec2(local_vector).b2Vec2
        world_vector = lib.b2Body_GetWorldVector(self._body_id, vector[0])
        return Vec2.from_b2Vec2(world_vector)

    def get_local_point_velocity(self, local_point: VectorLike) -> Vec2:
        """Get the velocity of a local point on the body.

        Args:
            local_point: A point in local body coordinates.

        Returns:
            The velocity of the point in world coordinates.
        """
        point = Vec2(local_point).b2Vec2
        velocity = lib.b2Body_GetLocalPointVelocity(self._body_id, point[0])
        return Vec2.from_b2Vec2(velocity)

    def get_world_point_velocity(self, world_point: VectorLike) -> Vec2:
        """Get the velocity of a world point if it were attached to the body.

        Args:
            world_point: A point in world coordinates.

        Returns:
            The velocity of the point in world coordinates.
        """
        point = Vec2(world_point).b2Vec2
        velocity = lib.b2Body_GetWorldPointVelocity(self._body_id, point[0])
        return Vec2.from_b2Vec2(velocity)

    def apply_angular_impulse(self, impulse: float, wake: bool = True) -> None:
        """Apply an angular impulse to the body.

        Args:
            impulse: The angular impulse in kg*m^2/s.
            wake: Whether to wake the body.
        """
        lib.b2Body_ApplyAngularImpulse(self._body_id, float(impulse), wake)

    @property
    def local_center(self) -> Vec2:
        """Get the center of mass position in local space.

        Returns:
            Center of mass in local coordinates.
        """
        center = lib.b2Body_GetLocalCenter(self._body_id)
        return Vec2.from_b2Vec2(center)

    @property
    def world_center(self) -> Vec2:
        """Get the center of mass position in world space.

        Returns:
            Center of mass in world coordinates.
        """
        center = lib.b2Body_GetWorldCenter(self._body_id)
        return Vec2.from_b2Vec2(center)

    @property
    def mass_data(self) -> MassData:
        """Get the complete mass data for the body.

        Returns:
            MassData object containing mass, center of mass, and rotational inertia.
        """
        b2_mass_data = lib.b2Body_GetMassData(self._body_id)
        return MassData.from_b2MassData(b2_mass_data)

    @mass_data.setter
    def mass_data(self, mass_data: MassData) -> None:
        """Override the body's mass properties.

        Args:
            mass_data: Mass data to apply to the body.
        """
        b2_mass_data = mass_data.b2MassData
        lib.b2Body_SetMassData(self._body_id, b2_mass_data[0])

    def update_mass_from_shapes(self) -> None:
        """Update mass properties to the sum of the mass properties of the shapes.

        This normally doesn't need to be called unless you set :attr:`mass_data`
        to override the mass and later want to reset the mass.
        """
        lib.b2Body_UpdateMassFromShapes(self._body_id)

    @property
    def bounds(self) -> AABB:
        """The world AABB enclosing all shapes attached to the body.

        It need not contain the body origin. A body with no shapes gets an
        empty box at its origin.
        """
        b2_aabb = lib.b2Body_ComputeBounds(self._body_id)
        return AABB(
            Vec2.from_b2Vec2(b2_aabb.lowerBound),
            Vec2.from_b2Vec2(b2_aabb.upperBound),
        )

    joint_count: B2Accessor[int, int] = b2_int(
        lib.b2Body_GetJointCount,
        doc="""Get the number of joints attached to this body.
        
        Returns:
            The number of attached joints.
        """,
    )

    def _read_joints(self, strict: bool = True) -> List[Joint]:
        """Get the joints attached to this body.

        Args:
            strict: Raise LookupError for a joint not in the world's table,
                rather than leave it out.

        Returns:
            List of Joint objects attached to this body.
        """
        count = self.joint_count
        if count == 0:
            return []

        joint_ids = ffi.new("b2JointId[]", count)
        actual_count = lib.b2Body_GetJoints(self._body_id, joint_ids, count)

        table = self.world._joints
        if strict:
            return [table.require(joint_ids[i]) for i in range(actual_count)]
        found = (table.find(joint_ids[i]) for i in range(actual_count))
        return [joint for joint in found if joint is not None]

    @property
    def joints(self) -> List[Joint]:
        """The joints attached to this body, as a list.

        They are the same objects the ``add_*_joint`` methods returned, whether
        or not those were kept.
        """
        return self._read_joints()

    contact_capacity: B2Accessor[int, int] = b2_int(
        lib.b2Body_GetContactCapacity,
        doc="""Get the maximum capacity for contacts on this body.
        
        Returns:
            The maximum capacity for contacts.
        """,
    )

    def _read_contact_data(self) -> List[ContactData]:
        """Get contact data for all active contacts involving this body.

        Returns:
            List of ContactData objects for touching contacts.
        """
        capacity = self.contact_capacity
        if capacity == 0:
            return []

        contact_data_array = ffi.new("b2ContactData[]", capacity)
        count = lib.b2Body_GetContactData(self._body_id, contact_data_array, capacity)

        contacts = []
        shapes = self.world._shapes
        for i in range(count):
            contacts.append(
                ContactData.from_b2ContactData(contact_data_array[i], shapes)
            )

        return contacts

    @property
    def contact_data(self) -> List[ContactData]:
        """Get all active contacts for this body.

        Returns:
            List of ContactData objects.
        """
        return self._read_contact_data()

    @property
    def name(self) -> str:
        """Get the name of the body.

        Returns:
            The name of the body, or None if no name is set.
        """
        name = lib.b2Body_GetName(self._body_id)
        if name == ffi.NULL:
            return None
        return ffi.string(name).decode("utf-8")

    @name.setter
    def name(self, value: str) -> None:
        """Set the name of the body.

        Args:
            value: The name to set for the body. Box2D keeps its first 10
                bytes of UTF-8; a longer name is cut at the last whole
                character that fits, with a warning.
        """
        if value is None:
            lib.b2Body_SetName(self._body_id, ffi.NULL)
        else:
            encoded, cut = _name_bytes(value)
            if cut:
                import warnings

                warnings.warn(
                    f"Body name cut to Box2D's {_NAME_LENGTH} bytes: "
                    f"{encoded.decode('utf-8')!r}",
                    stacklevel=2,
                )
            lib.b2Body_SetName(self._body_id, encoded)

    def get_next_body(self) -> Optional["Body"]:
        """Get the next body in the world's body list.

        Returns:
            The next body in the world or None if this is the last body.
        """
        # Box2D 3.1 removed b2Body_GetNext along with the engine-side body
        # list, so this walks the world's own tracked bodies instead.
        bodies = self.world.bodies
        try:
            index = bodies.index(self)
        except ValueError:
            return None
        return bodies[index + 1] if index + 1 < len(bodies) else None

    @staticmethod
    def resolve_type(body_type: "BodyType | str") -> int:
        """Convert a body type to the Box2D constant.

        Args:
            body_type: A name -- 'static', 'kinematic' or 'dynamic' -- or a BodyType.

        Returns:
            The Box2D body type constant.

        Raises:
            ValueError: If the name is not a valid body type.
        """
        if isinstance(body_type, str):
            try:
                return Body.types[body_type]
            except KeyError:
                raise ValueError(
                    f"Invalid body type: {body_type!r}. "
                    f"Must be one of: {', '.join(sorted(Body.types))}."
                ) from None
        return int(body_type)

    @property
    def type(self) -> str:
        """Get or set the body type.

        Reads back as a name -- 'static', 'kinematic' or 'dynamic'. Accepts
        either a name or a BodyType when set.

        Changing type is not free: it destroys and recreates the body's
        contacts, and wakes both this body and anything touching it.
        """
        type_id = lib.b2Body_GetType(self._body_id)
        for name, value in Body.types.items():
            if value == type_id:
                return name

    @type.setter
    def type(self, body_type: "BodyType | str") -> None:
        lib.b2Body_SetType(self._body_id, Body.resolve_type(body_type))
