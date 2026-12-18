# joint.py

import math

from ._checked import lib, ffi
from .math import Vec2, Rot, Transform, VectorLike
from .accessors import B2Accessor, b2_bool, b2_float, b2_int
from .lifetime import IdRef, raw_id, is_live, join_world
from ._fixed_attributes import FixedAttributes
from typing import TYPE_CHECKING, Any, Optional

if TYPE_CHECKING:  # annotations only; world imports this module
    from .body import Body
    from .world import World


def _unit_vector(vector, what="a joint axis"):
    """A joint direction as a unit vector.

    Box2D uses these directions as given: an axis becomes the rotation of the
    joint's local frames, and a pogo normal scales the spring. A longer vector
    made a rotation that was not unit length, which Box2D now rejects, or a
    spring that was quietly stronger than asked for.
    """
    unit = Vec2(vector).normalize()
    if unit.length == 0:
        raise ValueError(f"{what} needs a direction, not a zero vector")
    return unit


def _ordered(lower, upper, what):
    """``(lower, upper)`` as floats, refusing a lower bound above the upper.

    Box2D asserts this only in debug builds, and otherwise swaps the two --
    so setting one bound past the other quietly moved the other one.

    Both are compared as the 32-bit floats Box2D stores: setting one bound
    equal to the other compares it with a bound read back from Box2D, and
    0.1 read back is not the 0.1 that was set.

    At creation it is given the definition's values once defaults are filled
    in, since one bound given alone can cross the other's default.
    """
    lower, upper = (float(ffi.cast("float", bound)) for bound in (lower, upper))
    if lower > upper:
        raise ValueError(f"{what}: lower {lower} is above upper {upper}")
    return lower, upper


#: How the limit checks at creation describe themselves. Box2D defaults both
#: limits to zero, so a lower limit given alone can be refused for crossing an
#: upper limit nobody set.
_UNSET_LIMITS = "joint limits (a limit not given is 0)"


def _distance_bounds():
    """``(floor, cap)``: the shortest and longest a distance joint's lengths are.

    Box2D holds a distance joint's rest length and limits to at least its
    linear slop (0.005 m) and at most B2_HUGE (100 km).
    """
    floor = float(ffi.cast("float", 0.005 * lib.b2GetLengthUnitsPerMeter()))
    default = lib.b2DefaultDistanceJointDef()
    return floor, default.maxLength  # B2_HUGE


def _distance_limits(lower, upper):
    """``(lower, upper)`` as Box2D will store a distance joint's limits.

    Box2D holds each to :func:`_distance_bounds`, so the ordering check
    compares those values: an upper limit of 0.003 is no limit below the
    0.005 lower default. The error, though, names the values that were given.
    A value that is not finite is passed through for Box2D to refuse.
    """
    floor, cap = _distance_bounds()
    given = float(lower), float(upper)
    stored = tuple(
        min(max(bound, floor), cap) if math.isfinite(bound) else bound
        for bound in given
    )
    try:
        return _ordered(*stored, "distance joint limits")
    except ValueError:
        raise ValueError(
            f"distance joint limits: lower {given[0]} is above upper {given[1]}"
        ) from None


def _anchor_distance(body_a, local_anchor_a, body_b, local_anchor_b):
    """How far apart two local anchors are in the world, as a rest length.

    Held to :func:`_distance_bounds`, as Box2D holds a rest length it is given.
    """
    distance = (
        body_b.get_world_point(local_anchor_b) - body_a.get_world_point(local_anchor_a)
    ).length
    floor, cap = _distance_bounds()
    return min(max(distance, floor), cap)


class Joint(FixedAttributes):
    """Base class for all physics joints connecting two rigid bodies.

    Manages the lifecycle and common properties of constraints between bodies,
    such as anchors and collision handling between connected bodies.
    """

    _joint_id = IdRef(lib.b2Joint_IsValid, "joint")

    #: The world this joint belongs to.
    world: "World" = None

    #: Any Python object the application wants kept with this joint. Other
    #: attributes cannot be added: a misspelt property would silently do
    #: nothing, so setting an unknown one raises instead.
    user_data: Any = None

    def _join(self, world) -> None:
        """Make this joint part of ``world``, before anything is built for it.

        Box2D creates nothing while the world is stepping, so that is refused
        here, ahead of every joint's first call into Box2D -- a mouse joint
        would otherwise make its proxy body first.
        """
        world._refuse_while_locked("joint", "create")
        self.world = world
        join_world(self, world)

    def _register(self) -> None:
        """Enter this joint in its world's joint table.

        Called once the joint exists. The table is how a joint id read back
        from Box2D -- ``body.joints``, joint events -- becomes this object
        again, and it holds the joint until Box2D no longer has it.
        """
        self.world._track_joint(self)

    def to_def(self) -> Any:
        """This joint's definition, read back from Box2D.

        The bodies are the joint's, and each setting is read from the joint,
        anchors as local anchors. Box2D 3.2 keeps an axis or a reference
        angle as the rotation of the joint's local frames, which they are
        worked out from. A pogo joint's normal, maximum forces and starting
        velocity have no way to be read back, so they are the defaults
        whatever the joint was made with (see :meth:`.DefData.fields`).
        What is set on a joint once made and is no part of a definition,
        such as ``force_threshold``, is not read.

        ``world.add_joint`` on the definition, which is of this joint's kind,
        makes a joint like this one.

        Example:
            >>> from fluidfun import World
            >>> world = World()
            >>> a = world.add_body()
            >>> b = world.add_body(body_type="dynamic", position=(1, 0))
            >>> world.add_weld_joint(a, b, linear_hertz=2.0).to_def().linear_hertz
            2.0
        """
        from .jointdef import _definition_for

        return _definition_for(type(self))._read(self)

    def destroy(self) -> None:
        """Destroy the joint and remove it from the world.

        Both bodies it connected are woken, so they can react to losing the
        constraint. The joint raises :class:`.DestroyedError` if used
        afterwards. Destroying twice is a no-op.

        Raises:
            RuntimeError: If called from a world callback during a step. Box2D
                cannot destroy anything then; destroy it after the step.
        """
        # Read past the validity check so destroy stays callable on a joint
        # Box2D has already reclaimed.
        raw = raw_id(self, "_joint_id")
        if raw is None:
            return
        self.world._destroy(self, "joint", lambda: lib.b2DestroyJoint(raw))

    @property
    def is_valid(self) -> bool:
        """Check if the joint is currently active in the simulation.

        Returns:
            True if the joint still connects its bodies, False if it has been
            removed or destroyed
        """
        return is_live(self, "_joint_id", lib.b2Joint_IsValid)

    @property
    def body_a(self) -> "Body":
        """Get the first body connected by this joint.

        Returns:
            Body: The first body, which may be static, kinematic or dynamic
        """
        return self.world._bodies.require(lib.b2Joint_GetBodyA(self._joint_id))

    @property
    def body_b(self) -> "Body":
        """Get the second body connected by this joint.

        Returns:
            Body: The second body, which may be static, kinematic or dynamic
        """
        return self.world._bodies.require(lib.b2Joint_GetBodyB(self._joint_id))

    @property
    def local_anchor_a(self) -> Vec2:
        """Local connection point on the first body.

        Setting this moves where the joint attaches without rebuilding it,
        which is how a joint is retargeted at runtime. The frame's rotation is
        preserved; use :attr:`local_frame_a` to set both at once.

        Returns:
            Vec2: Position where the joint attaches to body_a in its local coordinates
        """
        # Reading .p off the returned frame directly would outlive it: taking a
        # struct field does not keep the structure it came from alive, so the
        # frame is freed while vec still points into it.
        frame = lib.b2Joint_GetLocalFrameA(self._joint_id)
        return Vec2(frame.p.x, frame.p.y)

    @local_anchor_a.setter
    def local_anchor_a(self, value: VectorLike) -> None:
        frame = self.local_frame_a
        self.local_frame_a = Transform(Vec2(value), frame.q)

    @property
    def local_anchor_b(self) -> Vec2:
        """Local connection point on the second body.

        Settable, like :attr:`local_anchor_a`.

        Returns:
            Vec2: Position where the joint attaches to body_b in its local coordinates
        """
        # Held in a local for the same reason as local_anchor_a.
        frame = lib.b2Joint_GetLocalFrameB(self._joint_id)
        return Vec2(frame.p.x, frame.p.y)

    @local_anchor_b.setter
    def local_anchor_b(self, value: VectorLike) -> None:
        frame = self.local_frame_b
        self.local_frame_b = Transform(Vec2(value), frame.q)

    @property
    def local_frame_a(self) -> Transform:
        """The joint's frame on body_a -- attachment point and orientation.

        The anchor alone positions a joint; the frame's rotation is what the
        joint measures its angle or axis against, so a revolute joint's zero
        angle and a prismatic joint's axis both come from here.
        """
        return Transform.from_b2Transform(lib.b2Joint_GetLocalFrameA(self._joint_id))

    @local_frame_a.setter
    def local_frame_a(self, value: Transform) -> None:
        lib.b2Joint_SetLocalFrameA(self._joint_id, value.b2Transform[0])

    @property
    def local_frame_b(self) -> Transform:
        """The joint's frame on body_b. See :attr:`local_frame_a`."""
        return Transform.from_b2Transform(lib.b2Joint_GetLocalFrameB(self._joint_id))

    @local_frame_b.setter
    def local_frame_b(self, value: Transform) -> None:
        lib.b2Joint_SetLocalFrameB(self._joint_id, value.b2Transform[0])

    @property
    def constraint_tuning(self) -> tuple[float, float]:
        """How stiffly the solver enforces this joint, as ``(hertz, damping_ratio)``.

        Giving a joint a low stiffness makes it soft, so it can be pulled out
        of place and springs back -- the mechanism behind a suspension that
        yields under load.

        The scale is not monotonic: zero hertz means rigid, and so does a high
        value, with the softest behaviour in between. Measured on a hinge under
        a heavy weight, separation is 0.0002m at 0Hz, peaks near 0.02m around
        1-2Hz, and is back to 0.0001m by 60Hz. The default is (60.0, 2.0),
        which is stiff enough to look rigid.
        """
        hertz = ffi.new("float*")
        damping_ratio = ffi.new("float*")
        lib.b2Joint_GetConstraintTuning(self._joint_id, hertz, damping_ratio)
        return (hertz[0], damping_ratio[0])

    @constraint_tuning.setter
    def constraint_tuning(self, value: tuple[float, float]) -> None:
        hertz, damping_ratio = value
        lib.b2Joint_SetConstraintTuning(
            self._joint_id, float(hertz), float(damping_ratio)
        )

    @property
    def constraint_force(self) -> Vec2:
        """Current force exerted by the joint to maintain its constraint.

        Returns:
            Vec2: Constraint force vector in world coordinates
        """
        vec = lib.b2Joint_GetConstraintForce(self._joint_id)
        return Vec2(vec.x, vec.y)

    constraint_torque: B2Accessor[float, float] = b2_float(
        lib.b2Joint_GetConstraintTorque,
        doc="""Current torque exerted by the joint to maintain rotation constraints.
        
        Returns:
            float: Constraint torque value
        """,
    )
    collide_connected: B2Accessor[bool, bool] = b2_bool(
        lib.b2Joint_GetCollideConnected,
        lib.b2Joint_SetCollideConnected,
        doc="""Check if connected bodies can collide with each other.
        
        Returns:
            bool: True if connected bodies can collide, False otherwise
        """,
    )

    joint_type: B2Accessor[int, int] = b2_int(
        lib.b2Joint_GetType,
        doc="The Box2D constant identifying which kind of joint this is.",
    )

    linear_separation: B2Accessor[float, float] = b2_float(
        lib.b2Joint_GetLinearSeparation,
        doc="""How far apart the joint's two frames have drifted, in metres.

        A perfectly satisfied joint reads zero; a large value means the solver
        is losing the constraint, which is what a breakable joint watches.
        """,
    )

    angular_separation: B2Accessor[float, float] = b2_float(
        lib.b2Joint_GetAngularSeparation,
        doc="The angular counterpart of linear_separation, in radians.",
    )

    force_threshold: B2Accessor[float, float] = b2_float(
        lib.b2Joint_GetForceThreshold,
        lib.b2Joint_SetForceThreshold,
        doc="""Get or set the force above which this joint reports an event.

        A joint reports nothing through World.get_joint_events until one of its
        thresholds is set, so this is how a breakable construction learns which
        of its joints is about to give. Defaults to FLT_MAX, the largest
        32-bit float (about 3.4e38).
        """,
    )

    torque_threshold: B2Accessor[float, float] = b2_float(
        lib.b2Joint_GetTorqueThreshold,
        lib.b2Joint_SetTorqueThreshold,
        doc="""Get or set the torque above which this joint reports an event.

        The rotational counterpart of force_threshold. Defaults to FLT_MAX,
        the largest 32-bit float (about 3.4e38).
        """,
    )

    def wake_bodies(self) -> None:
        """Ensure connected bodies are active and responsive to movement.

        Useful when restarting dragging after bodies entered sleep state.
        """
        lib.b2Joint_WakeBodies(self._joint_id)


class MouseJoint(Joint):
    """Interactive joint for dragging bodies with mouse-like movement.

    Designed for smoothly pulling dynamic bodies to target positions,
    with spring-like behavior controls for realistic manipulation.

    Box2D 3.2 deleted b2MouseJoint. This keeps the same Python API by building
    what upstream's own samples now use for dragging: a kinematic proxy body at
    the target, joined to the dragged body by a motor joint with a linear
    spring. Moving the target moves the proxy, and the spring pulls the body
    after it. The proxy is destroyed along with the joint, whether by
    :meth:`destroy` or by Box2D taking the joint down with the dragged body.

    The proxy is an ordinary kinematic body in the world while the joint
    exists, which shows in a few places:

    - it is listed in :attr:`.World.bodies` and counted in
      :attr:`.World.counters` and :attr:`.World.max_capacity`;
    - :attr:`~.Joint.body_a` is the proxy, and :attr:`~.Joint.body_b` the
      dragged body;
    - :attr:`~.Joint.joint_type` reports Box2D's motor joint type, ``b2_motorJoint``.
    """

    def __init__(
        self,
        world: "World",
        body: "Body",
        target: VectorLike,
        max_force: float = 1000.0,
        damping_ratio: float = 0.7,
        hertz: float = 5.0,
    ) -> None:
        """Create a drag-and-move joint for interactive manipulation.

        Box2D 3.2 has no mouse joint, so it has no defaults to follow here:
        these are box2d-py's own.

        Args:
            world: The physics world where the joint exists
            body: Dynamic body to be dragged
            target: Initial world position (x,y) to pull toward
            max_force: Maximum force allowed for movement
            damping_ratio: Spring damping
            hertz: Spring stiffness in Hz
        """
        self._join(world)
        self._body = body

        # The kinematic proxy the spring pulls towards. It must not sleep, or
        # dragging would stall once the proxy settles.
        # Made as the class map says, and reported by the world once the joint
        # exists, before it, so that a report raising cannot leave it behind.
        # Imported here: body imports this module.
        from .body import Body
        from .dataclasses import BodyDef

        target = Vec2(target)
        self._proxy = world.class_for(Body)(
            world,
            BodyDef(type=lib.b2_kinematicBody, position=target, enable_sleep=False),
        )

        # Nothing else holds the proxy, so if the joint cannot be made -- a
        # NaN spring setting, say -- it is destroyed rather than left behind.
        try:
            defn = lib.b2DefaultMotorJointDef()
            defn.base.bodyIdA = self._proxy._body_id
            defn.base.bodyIdB = body._body_id
            defn.base.localFrameB.p = body.get_local_point(target).b2Vec2[0]
            defn.base.collideConnected = False
            defn.linearHertz = hertz
            defn.linearDampingRatio = damping_ratio
            defn.maxSpringForce = max_force
            self._def = defn

            self._joint_id = lib.b2CreateMotorJoint(
                self.world._world_id, ffi.addressof(self._def)
            )
        except BaseException:
            proxy, self._proxy = self._proxy, None
            proxy.destroy()
            raise
        self._register()
        self.wake_bodies()

    def destroy(self) -> None:
        """Destroy the joint and the kinematic proxy body backing it.

        Destroying twice is a no-op.

        Raises:
            RuntimeError: If called from a world callback during a step. Box2D
                cannot destroy anything then; destroy it after the step.
        """
        # The world takes the proxy down too, however the joint goes: on its
        # own, or with the dragged body or the proxy. See World._doomed.
        super().destroy()

    @property
    def target(self) -> Vec2:
        """Current target position to drag toward.

        Returns:
            Vec2: World coordinates of the drag target
        """
        return self._live_proxy().position

    @target.setter
    def target(self, value: VectorLike) -> None:
        """Update the position being dragged toward.

        Args:
            value (tuple/Vec2): New target position in world coordinates
        """
        self._live_proxy().position = Vec2(value)
        self.wake_bodies()

    def _live_proxy(self):
        """The proxy body, raising DestroyedError once the joint is gone.

        The target lives on the proxy rather than the joint, so the joint's own
        check has to be made here: once the joint is gone, so is the proxy.
        """
        _ = self._joint_id  # raises if the joint is gone
        return self._proxy

    max_force: B2Accessor[float, float] = b2_float(
        lib.b2MotorJoint_GetMaxSpringForce,
        lib.b2MotorJoint_SetMaxSpringForce,
        doc="Maximum pulling force available to move the body.",
    )
    damping_ratio: B2Accessor[float, float] = b2_float(
        lib.b2MotorJoint_GetLinearDampingRatio,
        lib.b2MotorJoint_SetLinearDampingRatio,
        doc="Spring damping controlling movement smoothness.",
    )
    hertz: B2Accessor[float, float] = b2_float(
        lib.b2MotorJoint_GetLinearHertz,
        lib.b2MotorJoint_SetLinearHertz,
        doc="Spring stiffness in Hz.",
    )


class FilterJoint(Joint):
    """Stops two specific bodies from colliding, and nothing else.

    Collision categories and masks work per shape and in groups, so they cannot
    say "these two bodies ignore each other" without also affecting everything
    sharing their category. A filter joint says exactly that and constrains
    nothing else: the bodies move independently, they simply pass through.

    Cheaper and simpler than a custom filter callback when the rule is a fixed
    pair rather than a computation.
    """

    def __init__(
        self,
        world: "World",
        body_a: "Body",
        body_b: "Body",
        collide_connected: bool = False,
    ) -> None:
        """Create a filter joint between two bodies.

        Args:
            world: The physics world where the joint exists
            body_a: First body
            body_b: Second body
            collide_connected: Ignored. A filter joint exists to stop these two
                colliding, so honouring this would defeat it.
        """
        self._join(world)

        defn = lib.b2DefaultFilterJointDef()
        defn.base.bodyIdA = body_a._body_id
        defn.base.bodyIdB = body_b._body_id
        self._def = defn

        self._joint_id = lib.b2CreateFilterJoint(
            self.world._world_id, ffi.addressof(self._def)
        )
        self._register()


class WeldJoint(Joint):
    """WeldJoint connects two bodies rigidly, fully constraining their relative
    translation and rotation while allowing for softness when spring parameters
    are configured.

    The weld joint "welds" two bodies together using provided local anchor points.
    These anchors are specified in each body's local coordinate system.

    Args:
        world: The physics world instance.
        body_a: The first body to be joined.
        body_b: The second body to be joined.
        local_anchor_a (tuple): Local coordinates (x, y) on body_a where the joint is attached.
        local_anchor_b (tuple): Local coordinates (x, y) on body_b where the joint is attached.
        collide_connected (bool, optional): If True, the connected bodies will collide.
        linear_hertz (float, optional): Linear spring stiffness in Hertz
        linear_damping_ratio (float, optional): Linear damping ratio
        angular_hertz (float, optional): Angular spring stiffness in Hertz
        angular_damping_ratio (float, optional): Angular damping ratio
        reference_angle (float, optional): The reference angle between the two bodies.
    """

    def __init__(
        self,
        world: "World",
        body_a: "Body",
        body_b: "Body",
        local_anchor_a: VectorLike,
        local_anchor_b: VectorLike,
        collide_connected: bool = False,
        linear_hertz: Optional[float] = None,
        linear_damping_ratio: Optional[float] = None,
        angular_hertz: Optional[float] = None,
        angular_damping_ratio: Optional[float] = None,
        reference_angle: Optional[float] = None,
    ) -> None:
        self._local_anchor_a = Vec2(local_anchor_a)
        self._local_anchor_b = Vec2(local_anchor_b)
        self._linear_hertz = linear_hertz
        self._linear_damping_ratio = linear_damping_ratio
        self._angular_hertz = angular_hertz
        self._angular_damping_ratio = angular_damping_ratio
        self._reference_angle = reference_angle
        self._join(world)
        defn = lib.b2DefaultWeldJointDef()
        defn.base.bodyIdA = body_a._body_id
        defn.base.bodyIdB = body_b._body_id
        defn.base.collideConnected = collide_connected

        # Use the provided local anchor points directly.
        defn.base.localFrameA.p = self._local_anchor_a.b2Vec2[0]
        defn.base.localFrameB.p = self._local_anchor_b.b2Vec2[0]
        if self._reference_angle is not None:
            # 3.2 removed referenceAngle; the reference orientation is now
            # carried by the rotation of the first local frame.
            defn.base.localFrameA.q = Rot(self._reference_angle).b2Rot[0]

        # Set the spring/damping parameters to allow for soft welding.
        if self._linear_hertz is not None:
            defn.linearHertz = self._linear_hertz
        if self._linear_damping_ratio is not None:
            defn.linearDampingRatio = self._linear_damping_ratio
        if self._angular_hertz is not None:
            defn.angularHertz = self._angular_hertz
        if self._angular_damping_ratio is not None:
            defn.angularDampingRatio = self._angular_damping_ratio
        self._def = defn
        self._joint_id = lib.b2CreateWeldJoint(
            self.world._world_id, ffi.addressof(self._def)
        )
        self._register()

    linear_hertz: B2Accessor[float, float] = b2_float(
        lib.b2WeldJoint_GetLinearHertz,
        lib.b2WeldJoint_SetLinearHertz,
        doc="The linear stiffness (in Hertz) of the weld joint spring.",
    )
    linear_damping_ratio: B2Accessor[float, float] = b2_float(
        lib.b2WeldJoint_GetLinearDampingRatio,
        lib.b2WeldJoint_SetLinearDampingRatio,
        doc="The linear damping ratio (non-dimensional) of the weld joint spring.",
    )
    angular_hertz: B2Accessor[float, float] = b2_float(
        lib.b2WeldJoint_GetAngularHertz,
        lib.b2WeldJoint_SetAngularHertz,
        doc="The angular stiffness (in Hertz) of the weld joint.",
    )
    angular_damping_ratio: B2Accessor[float, float] = b2_float(
        lib.b2WeldJoint_GetAngularDampingRatio,
        lib.b2WeldJoint_SetAngularDampingRatio,
        doc="The angular damping ratio (non-dimensional) of the weld joint.",
    )


class MotionLockJoint(Joint):
    """Keeps a body from moving along x, along y, or both.

    The axes are those of body_a's joint frame, which line up with the world's
    when body_a is the unrotated ground. Each lock can be switched on and off
    while the joint lives. To keep a body from rotating, set its
    :attr:`.Body.fixed_rotation` instead.
    """

    def __init__(
        self,
        world: "World",
        body_a: "Body",
        body_b: "Body",
        local_anchor_a: VectorLike,
        local_anchor_b: VectorLike,
        collide_connected: bool = False,
        lock_linear_x: Optional[bool] = None,
        lock_linear_y: Optional[bool] = None,
    ) -> None:
        """Initialize a motion lock joint.

        Args:
            world: The physics world instance.
            body_a: The body the locks are relative to, usually the ground.
            body_b: The body that is locked.
            local_anchor_a (tuple): The anchor in body_a's local coordinates.
            local_anchor_b (tuple): The anchor in body_b's local coordinates.
            collide_connected (bool, optional): If True, connected bodies collide.
            lock_linear_x (bool, optional): Keep the anchor from moving along x.
            lock_linear_y (bool, optional): Keep the anchor from moving along y.
        """
        self._join(world)
        defn = lib.b2DefaultMotionLockJointDef()
        defn.base.bodyIdA = body_a._body_id
        defn.base.bodyIdB = body_b._body_id
        defn.base.collideConnected = collide_connected
        defn.base.localFrameA.p = Vec2(local_anchor_a).b2Vec2[0]
        defn.base.localFrameB.p = Vec2(local_anchor_b).b2Vec2[0]
        if lock_linear_x is not None:
            defn.lockLinearX = lock_linear_x
        if lock_linear_y is not None:
            defn.lockLinearY = lock_linear_y
        self._def = defn
        self._joint_id = lib.b2CreateMotionLockJoint(
            self.world._world_id, ffi.addressof(self._def)
        )
        self._register()

    @property
    def lock_linear_x(self) -> bool:
        """Get or set whether the anchor is kept from moving along x."""
        return lib.b2MotionLockJoint_IsLinearLockEnabled(self._joint_id, 0)

    @lock_linear_x.setter
    def lock_linear_x(self, value: bool) -> None:
        lib.b2MotionLockJoint_EnableLinearLock(self._joint_id, 0, bool(value))

    @property
    def lock_linear_y(self) -> bool:
        """Get or set whether the anchor is kept from moving along y."""
        return lib.b2MotionLockJoint_IsLinearLockEnabled(self._joint_id, 1)

    @lock_linear_y.setter
    def lock_linear_y(self, value: bool) -> None:
        lib.b2MotionLockJoint_EnableLinearLock(self._joint_id, 1, bool(value))


class RevoluteJoint(Joint):
    """
    RevoluteJoint connects two bodies at a pair of anchor points, allowing for
    relative rotation about a shared axis. Optionally, joint limits and a motor
    can be enabled.
    """

    def __init__(
        self,
        world: "World",
        body_a: "Body",
        body_b: "Body",
        local_anchor_a: VectorLike,
        local_anchor_b: VectorLike,
        collide_connected: bool = False,
        lower_limit: Optional[float] = None,
        upper_limit: Optional[float] = None,
        enable_limit: Optional[bool] = None,
        target_motor_speed: Optional[float] = None,
        max_motor_torque: Optional[float] = None,
        enable_motor: Optional[bool] = None,
        reference_angle: Optional[float] = None,
        enable_spring: Optional[bool] = None,
        spring_hertz: Optional[float] = None,
        spring_damping_ratio: Optional[float] = None,
        target_angle: Optional[float] = None,
        max_spring_torque: Optional[float] = None,
    ) -> None:
        """
        Initialize a revolute joint with separate local anchor points for each body.

        Args:
            world: The physics world instance.
            body_a: The first body to connect.
            body_b: The second body to connect.
            local_anchor_a (tuple): The local (x, y) coordinates on body_a for the joint.
            local_anchor_b (tuple): The local (x, y) coordinates on body_b for the joint.
            collide_connected (bool, optional): If True, connected bodies will collide.
            lower_limit (float, optional): Lower joint limit in radians.
            upper_limit (float, optional): Upper joint limit in radians.
            enable_limit (bool, optional): Whether to enable joint limits.
            target_motor_speed (float, optional): Desired motor speed in radians/sec.
            max_motor_torque (float, optional): Maximum motor torque in newton-metres.
            enable_motor (bool, optional): Whether to enable the joint motor.
            reference_angle (float, optional): Reference angle between the two bodies.
            enable_spring (bool, optional): Whether a spring pulls the joint
                towards target_angle.
            spring_hertz (float, optional): Spring frequency.
            spring_damping_ratio (float, optional): Spring damping ratio.
            target_angle (float, optional): The angle the spring pulls towards.
            max_spring_torque (float, optional): Torque the spring may apply,
                in newton-metres. Unlimited by default.

        Raises:
            ValueError: If lower_limit is above upper_limit.
        """
        self._join(world)
        self._localAnchorA = Vec2(local_anchor_a)
        self._localAnchorB = Vec2(local_anchor_b)
        self._lower_limit = lower_limit
        self._upper_limit = upper_limit
        self._enable_limit = enable_limit
        self._target_motor_speed = target_motor_speed
        self._max_motor_torque = max_motor_torque
        self._enable_motor = enable_motor
        self._reference_angle = reference_angle

        # Get a default revolute joint definition from Box2D.
        defn = lib.b2DefaultRevoluteJointDef()
        defn.base.bodyIdA = body_a._body_id
        defn.base.bodyIdB = body_b._body_id
        defn.base.collideConnected = collide_connected

        # Use the provided local anchors for each body.
        defn.base.localFrameA.p = self._localAnchorA.b2Vec2[0]
        defn.base.localFrameB.p = self._localAnchorB.b2Vec2[0]

        if self._reference_angle is not None:
            # 3.2 removed referenceAngle; the reference orientation is now
            # carried by the rotation of the first local frame.
            defn.base.localFrameA.q = Rot(self._reference_angle).b2Rot[0]

        # Configure joint limits.
        if self._lower_limit is not None:
            defn.lowerAngle = self._lower_limit
        if self._upper_limit is not None:
            defn.upperAngle = self._upper_limit
        if self._enable_limit is not None:
            defn.enableLimit = self._enable_limit
        _ordered(defn.lowerAngle, defn.upperAngle, f"revolute {_UNSET_LIMITS}")

        # Configure motor parameters.
        if self._target_motor_speed is not None:
            defn.motorSpeed = self._target_motor_speed
        if self._max_motor_torque is not None:
            defn.maxMotorTorque = self._max_motor_torque
        if self._enable_motor is not None:
            defn.enableMotor = self._enable_motor

        # Spring parameters, which pull the joint back towards target_angle.
        if enable_spring is not None:
            defn.enableSpring = enable_spring
        if spring_hertz is not None:
            defn.hertz = spring_hertz
        if spring_damping_ratio is not None:
            defn.dampingRatio = spring_damping_ratio
        if target_angle is not None:
            defn.targetAngle = target_angle
        if max_spring_torque is not None:
            defn.maxSpringTorque = max_spring_torque

        self._def = defn
        self._joint_id = lib.b2CreateRevoluteJoint(
            self.world._world_id, ffi.addressof(self._def)
        )
        self._register()

    current_angle: B2Accessor[float, float] = b2_float(
        lib.b2RevoluteJoint_GetCurrentAngle,
        doc="""The joint's angle right now, in radians, wrapped into [-pi, pi].

        The rotation of body_b's local frame relative to body_a's: body_b's
        angle less body_a's, less the difference between the two frames' own
        rotations. That difference starts as the reference_angle the joint
        was made with, and changes if local_frame_a or local_frame_b is set.
        """,
    )
    current_speed: B2Accessor[float, float] = b2_float(
        lib.b2RevoluteJoint_GetCurrentSpeed,
        doc="""How fast the joint is turning right now, in radians per second.

        body_b's angular velocity less body_a's. Compare target_motor_speed,
        which is only the speed the motor is driving towards. A body that is
        asleep counts as not turning.
        """,
    )
    target_motor_speed: B2Accessor[float, float] = b2_float(
        lib.b2RevoluteJoint_GetTargetMotorSpeed,
        lib.b2RevoluteJoint_SetTargetMotorSpeed,
        doc="""The speed the motor drives the joint towards, in radians per second.

        A setting, not a measurement: the motor only gets there if
        max_motor_torque allows. current_speed is how fast the joint is
        actually turning.
        """,
    )
    max_motor_torque: B2Accessor[float, float] = b2_float(
        lib.b2RevoluteJoint_GetMaxMotorTorque,
        lib.b2RevoluteJoint_SetMaxMotorTorque,
        doc="Maximum motor torque in newton-metres.",
    )

    @property
    def lower_limit(self) -> float:
        """The lower joint limit in radians. Cannot be set above the upper."""
        return lib.b2RevoluteJoint_GetLowerLimit(self._joint_id)

    @lower_limit.setter
    def lower_limit(self, lower: float) -> None:
        self.set_limits(lower, self.upper_limit)

    @property
    def upper_limit(self) -> float:
        """The upper joint limit in radians. Cannot be set below the lower."""
        return lib.b2RevoluteJoint_GetUpperLimit(self._joint_id)

    @upper_limit.setter
    def upper_limit(self, upper: float) -> None:
        self.set_limits(self.lower_limit, upper)

    def set_limits(self, lower: float, upper: float) -> None:
        """
        Set the joint limits in radians.

        Args:
            lower (float): Lower limit angle.
            upper (float): Upper limit angle.

        Raises:
            ValueError: If lower is above upper.
        """
        lower, upper = _ordered(lower, upper, "revolute joint limits")
        lib.b2RevoluteJoint_SetLimits(self._joint_id, lower, upper)

    enable_limit: B2Accessor[bool, bool] = b2_bool(
        lib.b2RevoluteJoint_IsLimitEnabled,
        lib.b2RevoluteJoint_EnableLimit,
        doc="Get or set whether the joint limit is enforced.",
    )
    enable_motor: B2Accessor[bool, bool] = b2_bool(
        lib.b2RevoluteJoint_IsMotorEnabled,
        lib.b2RevoluteJoint_EnableMotor,
        doc="Get or set whether the motor drives the joint.",
    )
    current_motor_torque: B2Accessor[float, float] = b2_float(
        lib.b2RevoluteJoint_GetCurrentMotorTorque,
        doc="The torque the motor applied in the last step, in newton-metres.",
    )
    enable_spring: B2Accessor[bool, bool] = b2_bool(
        lib.b2RevoluteJoint_IsSpringEnabled,
        lib.b2RevoluteJoint_EnableSpring,
        doc="Get or set whether the joint's angular spring is active.",
    )
    spring_hertz: B2Accessor[float, float] = b2_float(
        lib.b2RevoluteJoint_GetSpringHertz,
        lib.b2RevoluteJoint_SetSpringHertz,
        doc="Get or set the angular spring frequency in Hz.",
    )
    spring_damping_ratio: B2Accessor[float, float] = b2_float(
        lib.b2RevoluteJoint_GetSpringDampingRatio,
        lib.b2RevoluteJoint_SetSpringDampingRatio,
        doc="Get or set the angular spring damping ratio.",
    )
    max_spring_torque: B2Accessor[float, float] = b2_float(
        lib.b2RevoluteJoint_GetMaxSpringTorque,
        lib.b2RevoluteJoint_SetMaxSpringTorque,
        doc="""Get or set the most torque the spring may apply, in newton-metres.

        Unlimited by default. Box2D reads a negative value as zero.
        """,
    )
    target_angle: B2Accessor[float, float] = b2_float(
        lib.b2RevoluteJoint_GetTargetAngle,
        lib.b2RevoluteJoint_SetTargetAngle,
        doc="""Get or set the angle the spring pulls towards, in radians.
        
        New in Box2D 3.2, replacing the old reference angle as the way to say
        where the joint wants to rest.
        """,
    )


class PrismaticJoint(Joint):
    """
    A prismatic joint constrains two bodies to translate along a shared axis while
    preventing relative rotation. Also known as a slider joint.

    The prismatic joint is useful for things like:
    - Pistons and linear actuators
    - Moving platforms and elevators
    - Sliding doors and drawers
    - Any motion constrained to a line

    Features include:
    - Linear limits to restrict range of motion
    - Motor to drive relative motion
    - Spring to create soft constraints
    """

    def __init__(
        self,
        world: "World",
        body_a: "Body",
        body_b: "Body",
        local_anchor_a: VectorLike,
        local_anchor_b: VectorLike,
        axis: VectorLike,
        collide_connected: bool = False,
        lower_limit: Optional[float] = None,
        upper_limit: Optional[float] = None,
        enable_limit: Optional[bool] = None,
        target_motor_speed: Optional[float] = None,
        max_motor_force: Optional[float] = None,
        enable_motor: Optional[bool] = None,
        reference_angle: Optional[float] = None,
        enable_spring: Optional[bool] = None,
        spring_hertz: Optional[float] = None,
        spring_damping_ratio: Optional[float] = None,
        target_translation: Optional[float] = None,
    ) -> None:
        """Initialize a prismatic joint between two bodies.

        Args:
            world: The physics world instance
            body_a: First body to connect
            body_b: Second body to connect
            local_anchor_a (tuple): Local anchor point on body A (x,y)
            local_anchor_b (tuple): Local anchor point on body B (x,y)
            axis (tuple): The axis defining allowed translation (x,y) in body A's frame
            collide_connected (bool): Whether bodies can collide
            lower_limit (float): Lower translation limit
            upper_limit (float): Upper translation limit
            enable_limit (bool): Whether to enable joint limits
            target_motor_speed (float): Desired motor speed in metres per second
            max_motor_force (float): Maximum motor force in newtons
            enable_motor (bool): Whether to enable the joint motor
            reference_angle (float): The angle body_b is held at relative to
                body_a, body_b's angle less body_a's, in radians. Defaults to
                0, which turns the bodies to the same angle.
            enable_spring (bool): Enable spring behavior
            spring_hertz (float): Spring oscillation frequency in Hz
            spring_damping_ratio (float): Spring damping ratio
            target_translation (float): Where along the axis the spring pulls

        Raises:
            ValueError: If lower_limit is above upper_limit.
        """
        self._local_anchor_a = Vec2(local_anchor_a)
        self._local_anchor_b = Vec2(local_anchor_b)
        self._local_axis_a = _unit_vector(axis)
        self._lower_limit = lower_limit
        self._upper_limit = upper_limit
        self._enable_limit = enable_limit
        self._target_motor_speed = target_motor_speed
        self._max_motor_force = max_motor_force
        self._enable_motor = enable_motor
        self._reference_angle = reference_angle
        self._enable_spring = enable_spring
        self._hertz = spring_hertz
        self._damping_ratio = spring_damping_ratio
        self._join(world)
        defn = lib.b2DefaultPrismaticJointDef()
        defn.base.bodyIdA = body_a._body_id
        defn.base.bodyIdB = body_b._body_id
        defn.base.collideConnected = collide_connected
        defn.base.localFrameA.p = self._local_anchor_a.b2Vec2[0]
        defn.base.localFrameB.p = self._local_anchor_b.b2Vec2[0]
        # 3.2 removed localAxisA and referenceAngle. The axis is frame A's
        # rotation, and the joint holds the two frames at the same rotation in
        # the world, so body_b rests turned from body_a by frame A's angle less
        # frame B's. Turning frame B back from the axis by the reference angle
        # makes that difference the reference angle, leaving the axis alone.
        axis = self._local_axis_a
        axis_rotation = Rot.from_sincos(axis.y, axis.x)
        frame_b_rotation = axis_rotation
        if self._reference_angle:
            frame_b_rotation = Rot(math.atan2(axis.y, axis.x) - self._reference_angle)
        defn.base.localFrameA.q = axis_rotation.b2Rot[0]
        defn.base.localFrameB.q = frame_b_rotation.b2Rot[0]
        if self._enable_limit is not None:
            defn.enableLimit = self._enable_limit
        if self._lower_limit is not None:
            defn.lowerTranslation = self._lower_limit
        if self._upper_limit is not None:
            defn.upperTranslation = self._upper_limit
        _ordered(
            defn.lowerTranslation, defn.upperTranslation, f"prismatic {_UNSET_LIMITS}"
        )
        if self._enable_motor is not None:
            defn.enableMotor = self._enable_motor
        if self._target_motor_speed is not None:
            defn.motorSpeed = self._target_motor_speed
        if self._max_motor_force is not None:
            defn.maxMotorForce = self._max_motor_force
        if self._enable_spring is not None:
            defn.enableSpring = self._enable_spring
        if self._hertz is not None:
            defn.hertz = self._hertz
        if self._damping_ratio is not None:
            defn.dampingRatio = self._damping_ratio
        if target_translation is not None:
            defn.targetTranslation = target_translation

        self._def = defn

        self._joint_id = lib.b2CreatePrismaticJoint(
            self.world._world_id, ffi.addressof(self._def)
        )
        self._register()

    current_translation: B2Accessor[float, float] = b2_float(
        lib.b2PrismaticJoint_GetCurrentTranslation,
        doc="How far along the axis the joint is right now, in metres.",
    )
    current_speed: B2Accessor[float, float] = b2_float(
        lib.b2PrismaticJoint_GetCurrentSpeed,
        doc="""How fast the joint is sliding right now, in metres per second.

        Compare target_motor_speed, which is only the speed the motor is
        driving towards.
        """,
    )
    enable_limit: B2Accessor[bool, bool] = b2_bool(
        lib.b2PrismaticJoint_IsLimitEnabled,
        lib.b2PrismaticJoint_EnableLimit,
        doc="Check if the joint limit is enabled.",
    )

    @property
    def lower_limit(self) -> float:
        """The lower translation limit. Cannot be set above the upper."""
        return lib.b2PrismaticJoint_GetLowerLimit(self._joint_id)

    @lower_limit.setter
    def lower_limit(self, lower: float) -> None:
        self.set_limits(lower, self.upper_limit)

    @property
    def upper_limit(self) -> float:
        """The upper translation limit. Cannot be set below the lower."""
        return lib.b2PrismaticJoint_GetUpperLimit(self._joint_id)

    @upper_limit.setter
    def upper_limit(self, upper: float) -> None:
        self.set_limits(self.lower_limit, upper)

    def set_limits(self, lower: float, upper: float) -> None:
        """Set the joint limits.

        Args:
            lower (float): Lower translation limit
            upper (float): Upper translation limit

        Raises:
            ValueError: If lower is above upper.
        """
        lower, upper = _ordered(lower, upper, "prismatic joint limits")
        lib.b2PrismaticJoint_SetLimits(self._joint_id, lower, upper)

    enable_motor: B2Accessor[bool, bool] = b2_bool(
        lib.b2PrismaticJoint_IsMotorEnabled,
        lib.b2PrismaticJoint_EnableMotor,
        doc="Check if the joint motor is enabled.",
    )
    target_motor_speed: B2Accessor[float, float] = b2_float(
        lib.b2PrismaticJoint_GetTargetMotorSpeed,
        lib.b2PrismaticJoint_SetTargetMotorSpeed,
        doc="""The speed the motor drives the joint towards, in metres per second.

        A setting, not a measurement: the motor only gets there if
        max_motor_force allows. current_speed is how fast the joint is
        actually sliding.
        """,
    )
    max_motor_force: B2Accessor[float, float] = b2_float(
        lib.b2PrismaticJoint_GetMaxMotorForce,
        lib.b2PrismaticJoint_SetMaxMotorForce,
        doc="Get maximum motor force in newtons.",
    )
    current_motor_force: B2Accessor[float, float] = b2_float(
        lib.b2PrismaticJoint_GetCurrentMotorForce,
        doc="The force the motor applied in the last step, in newtons.",
    )
    enable_spring: B2Accessor[bool, bool] = b2_bool(
        lib.b2PrismaticJoint_IsSpringEnabled,
        lib.b2PrismaticJoint_EnableSpring,
        doc="Check if spring behavior is enabled.",
    )
    spring_hertz: B2Accessor[float, float] = b2_float(
        lib.b2PrismaticJoint_GetSpringHertz,
        lib.b2PrismaticJoint_SetSpringHertz,
        doc="Get spring frequency in Hertz.",
    )
    target_translation: B2Accessor[float, float] = b2_float(
        lib.b2PrismaticJoint_GetTargetTranslation,
        lib.b2PrismaticJoint_SetTargetTranslation,
        doc="""Where along the axis the spring pulls towards, in metres.

        Only meaningful with the spring enabled: the joint behaves as a
        linear servo, driving the translation towards this value at the
        stiffness set by spring_hertz.
        """,
    )

    spring_damping_ratio: B2Accessor[float, float] = b2_float(
        lib.b2PrismaticJoint_GetSpringDampingRatio,
        lib.b2PrismaticJoint_SetSpringDampingRatio,
        doc="Get spring damping ratio.",
    )


class WheelJoint(Joint):
    """A wheel joint constrains a point on one body to translate along an axis fixed
    on another body. This is similar to a prismatic joint but with rotation.
    A rotational motor can be added to drive the relative rotation.
    This joint is designed for vehicle suspensions.
    """

    def __init__(
        self,
        world: "World",
        body_a: "Body",
        body_b: "Body",
        local_anchor_a: VectorLike,
        local_anchor_b: VectorLike,
        axis: VectorLike,
        collide_connected: bool = False,
        enable_limit: Optional[bool] = None,
        lower_limit: Optional[float] = None,
        upper_limit: Optional[float] = None,
        enable_motor: Optional[bool] = None,
        target_motor_speed: Optional[float] = None,
        max_motor_torque: Optional[float] = None,
        enable_spring: Optional[bool] = None,
        spring_hertz: Optional[float] = None,
        spring_damping_ratio: Optional[float] = None,
    ) -> None:
        """Initialize a wheel joint.

        An argument left None takes Box2D's default, as in
        ``b2DefaultWheelJointDef``: the suspension spring is on, at 1 Hz and a
        damping ratio of 0.7, and the limit and motor are off.

        Args:
            world: The physics world instance
            body_a: First body to connect
            body_b: Second body to connect
            local_anchor_a (tuple): Local anchor point on body A (x,y)
            local_anchor_b (tuple): Local anchor point on body B (x,y)
            axis (tuple): The axis defining translation in body A's frame (x,y)
            collide_connected (bool): Whether bodies can collide
            enable_limit (bool): Enable joint translation limits
            lower_limit (float): Lower translation limit
            upper_limit (float): Upper translation limit
            enable_motor (bool): Enable the joint motor
            target_motor_speed (float): Motor speed in radians/second
            max_motor_torque (float): Maximum motor torque in newton-metres
            enable_spring (bool): Enable spring behavior. On by default.
                Turned off, nothing holds the wheel along the axis but the
                limits.
            spring_hertz (float): Spring frequency in Hz. 1 by default.
            spring_damping_ratio (float): Spring damping ratio. 0.7 by default.

        Raises:
            ValueError: If lower_limit is above upper_limit.
        """
        self._local_anchor_a = Vec2(local_anchor_a)
        self._local_anchor_b = Vec2(local_anchor_b)
        self._local_axis_a = _unit_vector(axis)
        self._join(world)

        defn = lib.b2DefaultWheelJointDef()
        defn.base.bodyIdA = body_a._body_id
        defn.base.bodyIdB = body_b._body_id
        defn.base.collideConnected = collide_connected
        defn.base.localFrameA.p = self._local_anchor_a.b2Vec2[0]
        defn.base.localFrameB.p = self._local_anchor_b.b2Vec2[0]
        # 3.2 removed localAxisA: the axis is the rotation of the local frames.
        axis = self._local_axis_a
        axis_rotation = Rot.from_sincos(axis.y, axis.x).b2Rot[0]
        defn.base.localFrameA.q = axis_rotation
        defn.base.localFrameB.q = axis_rotation
        # A setting left None keeps Box2D's default, as the other joints do.
        for field, value in (
            ("enableLimit", enable_limit),
            ("lowerTranslation", lower_limit),
            ("upperTranslation", upper_limit),
            ("enableMotor", enable_motor),
            ("motorSpeed", target_motor_speed),
            ("maxMotorTorque", max_motor_torque),
            ("enableSpring", enable_spring),
            ("hertz", spring_hertz),
            ("dampingRatio", spring_damping_ratio),
        ):
            if value is not None:
                setattr(defn, field, value)
        _ordered(defn.lowerTranslation, defn.upperTranslation, f"wheel {_UNSET_LIMITS}")
        self._def = defn
        self._joint_id = lib.b2CreateWheelJoint(
            self.world._world_id, ffi.addressof(self._def)
        )
        self._register()

    enable_spring: B2Accessor[bool, bool] = b2_bool(
        lib.b2WheelJoint_IsSpringEnabled,
        lib.b2WheelJoint_EnableSpring,
        doc="Check if spring behavior is enabled.",
    )
    spring_hertz: B2Accessor[float, float] = b2_float(
        lib.b2WheelJoint_GetSpringHertz,
        lib.b2WheelJoint_SetSpringHertz,
        doc="Get spring frequency in Hertz.",
    )
    spring_damping_ratio: B2Accessor[float, float] = b2_float(
        lib.b2WheelJoint_GetSpringDampingRatio,
        lib.b2WheelJoint_SetSpringDampingRatio,
        doc="Get spring damping ratio (non-dimensional).",
    )
    enable_limit: B2Accessor[bool, bool] = b2_bool(
        lib.b2WheelJoint_IsLimitEnabled,
        lib.b2WheelJoint_EnableLimit,
        doc="Check if translation limits are enabled.",
    )

    @property
    def lower_limit(self) -> float:
        """The lower translation limit. Cannot be set above the upper."""
        return lib.b2WheelJoint_GetLowerLimit(self._joint_id)

    @lower_limit.setter
    def lower_limit(self, lower: float) -> None:
        self.set_limits(lower, self.upper_limit)

    @property
    def upper_limit(self) -> float:
        """The upper translation limit. Cannot be set below the lower."""
        return lib.b2WheelJoint_GetUpperLimit(self._joint_id)

    @upper_limit.setter
    def upper_limit(self, upper: float) -> None:
        self.set_limits(self.lower_limit, upper)

    def set_limits(self, lower: float, upper: float) -> None:
        """Set the translation limits.

        Args:
            lower (float): Lower translation limit
            upper (float): Upper translation limit

        Raises:
            ValueError: If lower is above upper.
        """
        lower, upper = _ordered(lower, upper, "wheel joint limits")
        lib.b2WheelJoint_SetLimits(self._joint_id, lower, upper)

    enable_motor: B2Accessor[bool, bool] = b2_bool(
        lib.b2WheelJoint_IsMotorEnabled,
        lib.b2WheelJoint_EnableMotor,
        doc="Check if joint motor is enabled.",
    )
    target_motor_speed: B2Accessor[float, float] = b2_float(
        lib.b2WheelJoint_GetTargetMotorSpeed,
        lib.b2WheelJoint_SetTargetMotorSpeed,
        doc="""The speed the motor spins the wheel towards, in radians per second.

        A setting, not a measurement: the motor only gets there if
        max_motor_torque allows.
        """,
    )
    max_motor_torque: B2Accessor[float, float] = b2_float(
        lib.b2WheelJoint_GetMaxMotorTorque,
        lib.b2WheelJoint_SetMaxMotorTorque,
        doc="Get maximum motor torque in newton-metres.",
    )
    current_motor_torque: B2Accessor[float, float] = b2_float(
        lib.b2WheelJoint_GetCurrentMotorTorque,
        doc="The torque the motor applied in the last step, in newton-metres.",
    )


class DistanceJoint(Joint):
    """A distance joint constrains two points on two bodies to maintain a constant distance.

    A distance joint connects two points on two bodies with a massless rod or a spring.
    The distance can be static (like a rod) or behave like a spring that can stretch.
    When spring is enabled, it can optionally have a motor to actively change its length.

    Features:
    - Optional spring behavior with configurable stiffness and damping
    - Optional length limits to restrict stretching
    - Optional motor to actively change the distance
    """

    def __init__(
        self,
        world: "World",
        body_a: "Body",
        body_b: "Body",
        local_anchor_a: VectorLike,
        local_anchor_b: VectorLike,
        collide_connected: bool = False,
        rest_length: Optional[float] = None,
        lower_limit: Optional[float] = None,
        upper_limit: Optional[float] = None,
        enable_limit: bool = False,
        enable_spring: bool = False,
        spring_hertz: Optional[float] = None,
        spring_damping_ratio: Optional[float] = None,
        enable_motor: bool = False,
        target_motor_speed: Optional[float] = None,
        max_motor_force: Optional[float] = None,
        lower_spring_force: Optional[float] = None,
        upper_spring_force: Optional[float] = None,
    ) -> None:
        """Initialize a distance joint between two bodies.

        Args:
            world: The physics world instance
            body_a: First body to connect
            body_b: Second body to connect
            local_anchor_a (tuple): Local anchor point on body A (x,y)
            local_anchor_b (tuple): Local anchor point on body B (x,y)
            collide_connected (bool): Whether bodies can collide
            rest_length (float): Rest length. If None, the distance between
                the two anchors in world space as the joint is made, so the
                joint holds the bodies where they are. Box2D's own default is
                1 m, wherever the anchors are.
            lower_limit (float): Shortest allowed length when using limits
            upper_limit (float): Longest allowed length when using limits
            enable_limit (bool): Whether to enable length limits
            enable_spring (bool): Enable spring behavior
            spring_hertz (float): Spring oscillation frequency in Hz when enabled
            spring_damping_ratio (float): Spring damping ratio [0,1] when enabled
            enable_motor (bool): Enable the joint motor
            target_motor_speed (float): Desired motor speed in metres per second
            max_motor_force (float): Maximum motor force in newtons
            lower_spring_force (float): Most the spring may pull, as a
                negative force in newtons. At zero it only pushes, like a strut.
            upper_spring_force (float): Most the spring may push, in newtons.
                At zero it only pulls, like a rope.

        Raises:
            ValueError: If lower_limit is above upper_limit, or
                lower_spring_force above upper_spring_force.
        """
        self._local_anchor_a = Vec2(local_anchor_a)
        self._local_anchor_b = Vec2(local_anchor_b)
        self._rest_length = rest_length
        self._lower_limit = lower_limit
        self._upper_limit = upper_limit
        self._enable_limit = enable_limit
        self._enable_spring = enable_spring
        self._hertz = spring_hertz
        self._damping_ratio = spring_damping_ratio
        self._enable_motor = enable_motor
        self._target_motor_speed = target_motor_speed
        self._max_motor_force = max_motor_force
        self._join(world)

        defn = lib.b2DefaultDistanceJointDef()
        defn.base.bodyIdA = body_a._body_id
        defn.base.bodyIdB = body_b._body_id
        defn.base.collideConnected = collide_connected
        defn.base.localFrameA.p = self._local_anchor_a.b2Vec2[0]
        defn.base.localFrameB.p = self._local_anchor_b.b2Vec2[0]

        # Not Box2D's default of 1 m: a joint made between bodies set out
        # where they should be is meant to keep them there, not to pull them
        # to 1 m apart on the first step.
        defn.length = (
            _anchor_distance(body_a, self._local_anchor_a, body_b, self._local_anchor_b)
            if self._rest_length is None
            else self._rest_length
        )
        if self._lower_limit is not None:
            defn.minLength = self._lower_limit
        if self._upper_limit is not None:
            defn.maxLength = self._upper_limit
        defn.minLength, defn.maxLength = _distance_limits(
            defn.minLength, defn.maxLength
        )

        defn.enableLimit = self._enable_limit
        defn.enableSpring = self._enable_spring
        if self._hertz is not None:
            defn.hertz = self._hertz
        if self._damping_ratio is not None:
            defn.dampingRatio = self._damping_ratio
        defn.enableMotor = self._enable_motor
        if self._target_motor_speed is not None:
            defn.motorSpeed = self._target_motor_speed
        if self._max_motor_force is not None:
            defn.maxMotorForce = self._max_motor_force

        self._def = defn
        # Clamping the spring's force range is what turns it into a rope or a
        # strut; unbounded in both directions by default.
        if lower_spring_force is not None:
            defn.lowerSpringForce = lower_spring_force
        if upper_spring_force is not None:
            defn.upperSpringForce = upper_spring_force
        _ordered(
            defn.lowerSpringForce, defn.upperSpringForce, "distance joint spring force"
        )

        self._joint_id = lib.b2CreateDistanceJoint(
            self.world._world_id, ffi.addressof(self._def)
        )
        self._register()

    rest_length: B2Accessor[float, float] = b2_float(
        lib.b2DistanceJoint_GetRestLength,
        lib.b2DistanceJoint_SetRestLength,
        doc="""The length the joint holds, or its spring settles at, in metres.

        current_length is how far apart the anchors actually are.
        """,
    )
    current_length: B2Accessor[float, float] = b2_float(
        lib.b2DistanceJoint_GetCurrentLength,
        doc="Get the current distance between anchor points.",
    )
    enable_spring: B2Accessor[bool, bool] = b2_bool(
        lib.b2DistanceJoint_IsSpringEnabled,
        lib.b2DistanceJoint_EnableSpring,
        doc="Check if spring behavior is enabled.",
    )
    spring_hertz: B2Accessor[float, float] = b2_float(
        lib.b2DistanceJoint_GetSpringHertz,
        lib.b2DistanceJoint_SetSpringHertz,
        doc="Get spring frequency in Hertz.",
    )
    spring_damping_ratio: B2Accessor[float, float] = b2_float(
        lib.b2DistanceJoint_GetSpringDampingRatio,
        lib.b2DistanceJoint_SetSpringDampingRatio,
        doc="Get spring damping ratio.",
    )
    spring_force: B2Accessor[float, float] = b2_float(
        lib.b2DistanceJoint_GetSpringForce,
        doc="""The force the spring is exerting right now, in newtons.

        Positive pushes the bodies apart, negative pulls them together. Zero
        when the spring is disabled.
        """,
    )
    enable_limit: B2Accessor[bool, bool] = b2_bool(
        lib.b2DistanceJoint_IsLimitEnabled,
        lib.b2DistanceJoint_EnableLimit,
        doc="Check if length limits are enabled.",
    )

    def _spring_force_range(self):
        lower = ffi.new("float*")
        upper = ffi.new("float*")
        lib.b2DistanceJoint_GetSpringForceRange(self._joint_id, lower, upper)
        return lower[0], upper[0]

    def _set_spring_force_range(self, lower, upper) -> None:
        lower, upper = _ordered(lower, upper, "distance joint spring force")
        lib.b2DistanceJoint_SetSpringForceRange(self._joint_id, lower, upper)

    @property
    def lower_spring_force(self) -> float:
        """The most the spring may pull, as a negative force in newtons.

        Clamping it is what turns a spring into a strut: at zero the spring
        cannot pull, so it only pushes. Unbounded by default. Box2D calls this
        the tension the spring can sustain. Cannot be set above the upper.
        """
        return self._spring_force_range()[0]

    @lower_spring_force.setter
    def lower_spring_force(self, value: float) -> None:
        self._set_spring_force_range(value, self.upper_spring_force)

    @property
    def upper_spring_force(self) -> float:
        """The most the spring may push, in newtons.

        At zero the spring cannot push, so it only pulls, like a rope.
        Unbounded by default. Box2D calls this the compression the spring can
        sustain. Cannot be set below the lower.
        """
        return self._spring_force_range()[1]

    @upper_spring_force.setter
    def upper_spring_force(self, value: float) -> None:
        self._set_spring_force_range(self.lower_spring_force, value)

    @property
    def lower_limit(self) -> float:
        """The shortest the joint may get, in metres, when the limit is enabled.

        At least 0.005 m (Box2D's linear slop), which is also the default; a
        smaller value is raised to it. Cannot be set above the upper.
        """
        return lib.b2DistanceJoint_GetLowerLimit(self._joint_id)

    @lower_limit.setter
    def lower_limit(self, value: float) -> None:
        self.set_limits(value, self.upper_limit)

    @property
    def upper_limit(self) -> float:
        """The longest the joint may get, in metres, when the limit is enabled.

        Between 0.005 m (Box2D's linear slop) and 100 km, which is also the
        default; a value outside that is moved to the nearer end. Cannot be
        set below the lower.
        """
        return lib.b2DistanceJoint_GetUpperLimit(self._joint_id)

    @upper_limit.setter
    def upper_limit(self, value: float) -> None:
        self.set_limits(self.lower_limit, value)

    def set_limits(self, lower: float, upper: float) -> None:
        """Set the shortest and longest the joint may get, in metres.

        Box2D holds both between 0.005 m (its linear slop) and 100 km, and
        so does the check that lower is not above upper: an upper below
        0.005 m is raised to it rather than refused.

        Args:
            lower (float): Lower length limit
            upper (float): Upper length limit

        Raises:
            ValueError: If lower is above upper.
        """
        lower, upper = _distance_limits(lower, upper)
        lib.b2DistanceJoint_SetLimits(self._joint_id, lower, upper)

    enable_motor: B2Accessor[bool, bool] = b2_bool(
        lib.b2DistanceJoint_IsMotorEnabled,
        lib.b2DistanceJoint_EnableMotor,
        doc="Check if the joint motor is enabled.",
    )
    target_motor_speed: B2Accessor[float, float] = b2_float(
        lib.b2DistanceJoint_GetTargetMotorSpeed,
        lib.b2DistanceJoint_SetTargetMotorSpeed,
        doc="""The speed the motor drives the length towards, in metres per second.

        A setting, not a measurement: the motor only gets there if
        max_motor_force allows.
        """,
    )
    max_motor_force: B2Accessor[float, float] = b2_float(
        lib.b2DistanceJoint_GetMaxMotorForce,
        lib.b2DistanceJoint_SetMaxMotorForce,
        doc="Get maximum motor force in newtons.",
    )
    current_motor_force: B2Accessor[float, float] = b2_float(
        lib.b2DistanceJoint_GetCurrentMotorForce,
        doc="The force the motor applied in the last step, in newtons.",
    )


class MotorJoint(Joint):
    """Drives the relative motion between two bodies.

    Box2D 3.2 rewrote this joint. It no longer takes a target offset and a
    correction factor; it drives a relative *velocity* capped by a maximum
    force, optionally with a spring pulling the bodies toward the joint's rest
    configuration. For the old "pull a body toward a world point" behaviour,
    use :class:`MouseJoint`, which is built on this joint.

    Features:
    - Drive a relative linear and angular velocity
    - Separate force and torque caps for the velocity drive
    - Optional linear and angular springs with their own force caps
    """

    def __init__(
        self,
        world: "World",
        body_a: "Body",
        body_b: "Body",
        linear_velocity: Optional[VectorLike] = None,
        angular_velocity: Optional[float] = None,
        max_velocity_force: Optional[float] = None,
        max_velocity_torque: Optional[float] = None,
        linear_hertz: Optional[float] = None,
        linear_damping_ratio: Optional[float] = None,
        max_spring_force: Optional[float] = None,
        angular_hertz: Optional[float] = None,
        angular_damping_ratio: Optional[float] = None,
        max_spring_torque: Optional[float] = None,
        collide_connected: bool = False,
    ) -> None:
        """Initialize a motor joint.

        Args:
            world: The physics world instance
            body_a: First body to connect
            body_b: Second body to connect
            linear_velocity (vector-like): Desired relative linear velocity
            angular_velocity (float): Desired relative angular velocity, rad/s
            max_velocity_force (float): Force cap for the linear velocity drive
            max_velocity_torque (float): Torque cap for the angular velocity drive
            linear_hertz (float): Linear spring frequency; 0 disables the spring
            linear_damping_ratio (float): Linear spring damping ratio
            max_spring_force (float): Force cap for the linear spring
            angular_hertz (float): Angular spring frequency; 0 disables the spring
            angular_damping_ratio (float): Angular spring damping ratio
            max_spring_torque (float): Torque cap for the angular spring
            collide_connected (bool): Whether connected bodies can collide
        """
        self._join(world)

        defn = lib.b2DefaultMotorJointDef()
        defn.base.bodyIdA = body_a._body_id
        defn.base.bodyIdB = body_b._body_id
        defn.base.collideConnected = collide_connected
        if linear_velocity is not None:
            defn.linearVelocity = Vec2(linear_velocity).b2Vec2[0]
        if angular_velocity is not None:
            defn.angularVelocity = angular_velocity
        if max_velocity_force is not None:
            defn.maxVelocityForce = max_velocity_force
        if max_velocity_torque is not None:
            defn.maxVelocityTorque = max_velocity_torque
        if linear_hertz is not None:
            defn.linearHertz = linear_hertz
        if linear_damping_ratio is not None:
            defn.linearDampingRatio = linear_damping_ratio
        if max_spring_force is not None:
            defn.maxSpringForce = max_spring_force
        if angular_hertz is not None:
            defn.angularHertz = angular_hertz
        if angular_damping_ratio is not None:
            defn.angularDampingRatio = angular_damping_ratio
        if max_spring_torque is not None:
            defn.maxSpringTorque = max_spring_torque

        self._def = defn
        self._joint_id = lib.b2CreateMotorJoint(
            self.world._world_id, ffi.addressof(self._def)
        )
        self._register()

    @property
    def linear_velocity(self) -> Vec2:
        """Get or set the desired relative linear velocity."""
        return Vec2.from_b2Vec2(lib.b2MotorJoint_GetLinearVelocity(self._joint_id))

    @linear_velocity.setter
    def linear_velocity(self, value: VectorLike) -> None:
        lib.b2MotorJoint_SetLinearVelocity(self._joint_id, Vec2(value).b2Vec2[0])

    angular_velocity: B2Accessor[float, float] = b2_float(
        lib.b2MotorJoint_GetAngularVelocity,
        lib.b2MotorJoint_SetAngularVelocity,
        doc="Get or set the desired relative angular velocity in radians per second.",
    )
    max_velocity_force: B2Accessor[float, float] = b2_float(
        lib.b2MotorJoint_GetMaxVelocityForce,
        lib.b2MotorJoint_SetMaxVelocityForce,
        doc="Get or set the force cap for the linear velocity drive.",
    )
    max_velocity_torque: B2Accessor[float, float] = b2_float(
        lib.b2MotorJoint_GetMaxVelocityTorque,
        lib.b2MotorJoint_SetMaxVelocityTorque,
        doc="Get or set the torque cap for the angular velocity drive.",
    )
    linear_hertz: B2Accessor[float, float] = b2_float(
        lib.b2MotorJoint_GetLinearHertz,
        lib.b2MotorJoint_SetLinearHertz,
        doc="Get or set the linear spring frequency. Zero disables the spring.",
    )
    linear_damping_ratio: B2Accessor[float, float] = b2_float(
        lib.b2MotorJoint_GetLinearDampingRatio,
        lib.b2MotorJoint_SetLinearDampingRatio,
        doc="Get or set the linear spring damping ratio.",
    )
    max_spring_force: B2Accessor[float, float] = b2_float(
        lib.b2MotorJoint_GetMaxSpringForce,
        lib.b2MotorJoint_SetMaxSpringForce,
        doc="Get or set the force cap for the linear spring.",
    )
    angular_hertz: B2Accessor[float, float] = b2_float(
        lib.b2MotorJoint_GetAngularHertz,
        lib.b2MotorJoint_SetAngularHertz,
        doc="Get or set the angular spring frequency. Zero disables the spring.",
    )
    angular_damping_ratio: B2Accessor[float, float] = b2_float(
        lib.b2MotorJoint_GetAngularDampingRatio,
        lib.b2MotorJoint_SetAngularDampingRatio,
        doc="Get or set the angular spring damping ratio.",
    )
    max_spring_torque: B2Accessor[float, float] = b2_float(
        lib.b2MotorJoint_GetMaxSpringTorque,
        lib.b2MotorJoint_SetMaxSpringTorque,
        doc="Get or set the torque cap for the angular spring.",
    )


class MoverJoint(Joint):
    """Drives a dynamic character body at a commanded velocity.

    Built for physics-driven characters: each step the character sets the
    velocity it wants, and this joint applies up to ``max_velocity_force`` to
    reach it. The x and y axes are capped separately -- a character usually
    gets ground force on x and none on y, so gravity and jumps stay its own.
    Rotation is left alone; set the body's fixed_rotation instead.

    body_a is the reference the velocity is relative to, normally a static
    body; body_b is the character.
    """

    def __init__(
        self,
        world: "World",
        body_a: "Body",
        body_b: "Body",
        linear_velocity: Optional[VectorLike] = None,
        max_velocity_force: Optional[VectorLike] = None,
        collide_connected: bool = False,
    ) -> None:
        """Initialize a mover joint.

        Args:
            world: The physics world instance
            body_a: The reference body, usually static
            body_b: The character body
            linear_velocity (vector-like): Desired velocity of body_b relative
                to body_a
            max_velocity_force (vector-like): Force cap for each axis, in
                newtons. An axis with zero force is not driven.
            collide_connected (bool): Whether connected bodies can collide
        """
        self._join(world)

        defn = lib.b2DefaultMoverJointDef()
        defn.base.bodyIdA = body_a._body_id
        defn.base.bodyIdB = body_b._body_id
        defn.base.collideConnected = collide_connected
        if linear_velocity is not None:
            defn.linearVelocity = Vec2(linear_velocity).b2Vec2[0]
        if max_velocity_force is not None:
            defn.maxVelocityForce = Vec2(max_velocity_force).b2Vec2[0]

        self._def = defn
        self._joint_id = lib.b2CreateMoverJoint(
            self.world._world_id, ffi.addressof(self._def)
        )
        self._register()

    @property
    def linear_velocity(self) -> Vec2:
        """Get or set the desired velocity of body_b relative to body_a."""
        return Vec2.from_b2Vec2(lib.b2MoverJoint_GetLinearVelocity(self._joint_id))

    @linear_velocity.setter
    def linear_velocity(self, value: VectorLike) -> None:
        lib.b2MoverJoint_SetLinearVelocity(self._joint_id, Vec2(value).b2Vec2[0])

    @property
    def max_velocity_force(self) -> Vec2:
        """Get or set the force cap on each axis, in newtons."""
        return Vec2.from_b2Vec2(lib.b2MoverJoint_GetMaxVelocityForce(self._joint_id))

    @max_velocity_force.setter
    def max_velocity_force(self, value: VectorLike) -> None:
        lib.b2MoverJoint_SetMaxVelocityForce(self._joint_id, Vec2(value).b2Vec2[0])


class PogoJoint(Joint):
    """A one-dimensional spring holding a character up off the ground.

    The companion of :class:`MoverJoint`: a dynamic character floats on this
    spring rather than resting its shape on the ground, which is what lets it
    glide over steps and bumps. The spring runs along body_b's local y axis
    (rotated by its local frame), pushing along the ground ``normal``.

    A pogo is meant to be rebuilt every step, since the character may land on
    a different body each time: ray cast down, destroy last step's pogo, and
    create a new one attached where the ray hit. Pass the old joint's
    :attr:`impulse` and :attr:`current_speed` to the new one, as its
    ``impulse`` and ``velocity``, so the spring carries on smoothly instead of
    starting over.

    body_a is the ground that was hit; body_b is the character.
    """

    def __init__(
        self,
        world: "World",
        body_a: "Body",
        body_b: "Body",
        local_anchor_a: VectorLike = (0, 0),
        local_anchor_b: VectorLike = (0, 0),
        normal: VectorLike = (0, 1),
        spring_hertz: Optional[float] = None,
        spring_damping_ratio: Optional[float] = None,
        rest_length: Optional[float] = None,
        max_tension_force: Optional[float] = None,
        max_compression_force: Optional[float] = None,
        impulse: Optional[float] = None,
        velocity: Optional[float] = None,
        collide_connected: bool = False,
    ) -> None:
        """Initialize a pogo joint.

        Args:
            world: The physics world instance
            body_a: The ground body
            body_b: The character body
            local_anchor_a (vector-like): Where the spring touches the ground,
                in body_a's local coordinates
            local_anchor_b (vector-like): Where the spring attaches to the
                character, in body_b's local coordinates
            normal (vector-like): The ground normal at the contact, in world
                coordinates. The spring pushes along it. Normalized here.
                Straight up, (0, 1), by default, where Box2D's is (0, 0): the
                spring pushes along the normal, so along a zero one it would
                do nothing.
            spring_hertz (float): Spring frequency
            spring_damping_ratio (float): Spring damping ratio
            rest_length (float): Length the spring settles at
            max_tension_force (float): How hard the spring may pull the
                character down to the ground. Zero while jumping.
            max_compression_force (float): How hard the spring may push the
                character up
            impulse (float): Starting impulse, from the previous pogo
            velocity (float): Starting spring velocity, from the previous pogo
            collide_connected (bool): Whether connected bodies can collide
        """
        self._join(world)

        defn = lib.b2DefaultPogoJointDef()
        defn.base.bodyIdA = body_a._body_id
        defn.base.bodyIdB = body_b._body_id
        defn.base.localFrameA.p = Vec2(local_anchor_a).b2Vec2[0]
        defn.base.localFrameB.p = Vec2(local_anchor_b).b2Vec2[0]
        defn.base.collideConnected = collide_connected
        # Not Box2D's default normal, (0, 0): the spring's force is its
        # impulse along the normal, so a zero one makes a joint that does
        # nothing. Straight up is the normal of level ground.
        defn.normal = _unit_vector(normal, "a pogo normal").b2Vec2[0]
        for field, value in (
            ("hertz", spring_hertz),
            ("dampingRatio", spring_damping_ratio),
            ("restLength", rest_length),
            ("maxTensionForce", max_tension_force),
            ("maxCompressionForce", max_compression_force),
            ("impulse", impulse),
            ("velocity", velocity),
        ):
            if value is not None:
                setattr(defn, field, value)

        self._def = defn
        self._joint_id = lib.b2CreatePogoJoint(
            self.world._world_id, ffi.addressof(self._def)
        )
        self._register()

    rest_length: B2Accessor[float, float] = b2_float(
        lib.b2PogoJoint_GetRestLength,
        lib.b2PogoJoint_SetRestLength,
        doc="Get or set the length the spring settles at.",
    )
    spring_hertz: B2Accessor[float, float] = b2_float(
        lib.b2PogoJoint_GetSpringHertz,
        lib.b2PogoJoint_SetSpringHertz,
        doc="Get or set the spring frequency in Hertz.",
    )
    spring_damping_ratio: B2Accessor[float, float] = b2_float(
        lib.b2PogoJoint_GetSpringDampingRatio,
        lib.b2PogoJoint_SetSpringDampingRatio,
        doc="Get or set the spring damping ratio.",
    )
    current_length: B2Accessor[float, float] = b2_float(
        lib.b2PogoJoint_GetCurrentLength,
        doc="The spring's current length, along the character's pogo axis.",
    )
    current_speed: B2Accessor[float, float] = b2_float(
        lib.b2PogoJoint_GetCurrentSpeed,
        doc="""The spring's internal velocity.

        Pass it to the next pogo as PogoJointDef's velocity.
        """,
    )
    impulse: B2Accessor[float, float] = b2_float(
        lib.b2PogoJoint_GetImpulse,
        doc="""The spring's internal impulse. Pass it to the next pogo.

        Per solver substep, so the force it represents is this divided by the
        substep time: ``dt / sub_steps``.
        """,
    )
