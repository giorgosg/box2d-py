# debug_draw.py
from typing import Any, Iterator, Optional, Self, overload

from ._checked import ffi, lib
from .math import Vec2, Transform, AABB


class Color:
    """An RGBA colour with 0-255 components, as debug draw callbacks receive it.

    Box2D passes colours as ``b2HexColor``, a 0xRRGGBB integer with no alpha,
    so a colour that came from Box2D is always opaque.

    Args:
        r: Red, 0-255.
        g: Green, 0-255.
        b: Blue, 0-255.
        a: Alpha, 0-255. Defaults to opaque.

    Example:
        >>> Color.from_b2HexColor(0xFF8000)
        Color(r=255, g=128, b=0, a=255)
        >>> hex(Color(255, 128, 0).hex)
        '0xff8000'
    """

    #: Red, 0-255.
    r: int
    #: Green, 0-255.
    g: int
    #: Blue, 0-255.
    b: int
    #: Alpha, 0-255.
    a: int
    hexcolor: Optional[int]

    def __init__(self, r: int, g: int, b: int, a: int = 0xFF) -> None:
        self.r, self.g, self.b, self.a = r, g, b, a
        self.hexcolor = None

    @classmethod
    def from_b2HexColor(cls, hex_color: int) -> "Color":
        """Make an opaque Color from a 0xRRGGBB integer, such as a b2HexColor."""
        r = (hex_color >> 16) & 0xFF
        g = (hex_color >> 8) & 0xFF
        b = hex_color & 0xFF
        a = 0xFF  # Alpha not part of b2HexColor, default opaque
        color = cls(r, g, b, a)
        return color

    @property
    def b2HexColor(self) -> int:
        """The colour as a 0xRRGGBB integer, Box2D's b2HexColor. Alpha is dropped."""
        hexcolor = (self.r << 16) | (self.g << 8) | self.b
        return hexcolor

    hex = b2HexColor

    @property
    def as_float(self) -> tuple[float, float, float, float]:
        """Return the RGBA color as a tuple of floats scaled 0 to 1."""
        return (self.r / 255, self.g / 255, self.b / 255, self.a / 255)

    def changed(
        self,
        r: Optional[int] = None,
        g: Optional[int] = None,
        b: Optional[int] = None,
        a: Optional[int] = None,
    ) -> "Color":
        """
        Return a new Color instance with the specified components changed.

        Args:
            r: New red component (0-255). If None, retains current value.
            g: New green component (0-255). If None, retains current value.
            b: New blue component (0-255). If None, retains current value.
            a: New alpha component (0-255). If None, retains current value.

        Returns:
            A new instance of Color with updated color components.
        """
        new_r = r if r is not None else self.r
        new_g = g if g is not None else self.g
        new_b = b if b is not None else self.b
        new_a = a if a is not None else self.a
        new_color = Color(new_r, new_g, new_b, new_a)
        return new_color

    def __iter__(self) -> Iterator[int]:
        return iter((self.r, self.g, self.b, self.a))

    def __repr__(self) -> str:
        return f"Color(r={self.r}, g={self.g}, b={self.b}, a={self.a})"

    def __eq__(self, other: object) -> bool:
        """Check equality with another Color instance.

        Two Color objects are considered equal if their red, green, blue,
        and alpha components are all equal.
        """
        if not isinstance(other, Color):
            return NotImplemented
        return (
            self.r == other.r
            and self.g == other.g
            and self.b == other.b
            and self.a == other.a
        )

    def __hash__(self) -> int:
        """Return the hash based on the color's RGBA components."""
        return hash((self.r, self.g, self.b, self.a))


# Define callback wrappers with cffi.callback and conversion logic
@ffi.callback("void(b2Transform, b2Vec2*, int, b2HexColor, void*)")
def draw_polygon(transform, vertices: list[Vec2], count, color, context) -> None:
    instance = ffi.from_handle(context)
    py_transform = Transform.from_b2Transform(transform)
    py_vertices = [Vec2.from_b2Vec2(vertices[i]) for i in range(count)]
    instance.draw_polygon(py_transform, py_vertices, Color.from_b2HexColor(color))


@ffi.callback("void(b2Transform, b2Vec2*, int, float, b2HexColor, void*)")
def draw_solid_polygon(
    transform, vertices: list[Vec2], count, radius, color, context
) -> None:
    instance = ffi.from_handle(context)
    py_transform = Transform.from_b2Transform(transform)
    py_vertices = [Vec2.from_b2Vec2(vertices[i]) for i in range(count)]
    instance.draw_solid_polygon(
        py_transform, py_vertices, radius, Color.from_b2HexColor(color)
    )


@ffi.callback("void(b2Vec2, float, b2HexColor, void*)")
def draw_circle(center: Vec2, radius, color, context) -> None:
    instance = ffi.from_handle(context)
    py_center = Vec2.from_b2Vec2(center)
    instance.draw_circle(py_center, radius, Color.from_b2HexColor(color))


@ffi.callback("void(b2Vec2, b2Vec2, b2HexColor, void*)")
def draw_segment(p1, p2, color, context) -> None:
    instance = ffi.from_handle(context)
    py_p1 = Vec2.from_b2Vec2(p1)
    py_p2 = Vec2.from_b2Vec2(p2)
    instance.draw_segment(py_p1, py_p2, Color.from_b2HexColor(color))


@ffi.callback("void(b2Vec2, float, b2HexColor, void*)")
def draw_point(p, size, color, context) -> None:
    instance = ffi.from_handle(context)
    py_p = Vec2.from_b2Vec2(p)
    instance.draw_point(py_p, size, Color.from_b2HexColor(color))


@ffi.callback("void(b2AABB, b2HexColor, void*)")
def draw_bounds(aabb, color, context) -> None:
    instance = ffi.from_handle(context)
    py_aabb = AABB(
        lower=Vec2(aabb.lowerBound.x, aabb.lowerBound.y),
        upper=Vec2(aabb.upperBound.x, aabb.upperBound.y),
    )
    instance.draw_bounds(py_aabb, Color.from_b2HexColor(color))


@ffi.callback("void(b2Vec2, const char*, b2HexColor, void*)")
def draw_string(p, s, color, context) -> None:
    instance = ffi.from_handle(context)
    py_p = Vec2.from_b2Vec2(p)
    py_str = ffi.string(s).decode("utf-8")
    instance.draw_string(py_p, py_str, Color.from_b2HexColor(color))


@ffi.callback("void(b2Vec2, b2Vec2, float, b2HexColor, void*)")
def draw_solid_capsule(p1, p2, radius, color, context) -> None:
    instance = ffi.from_handle(context)
    py_p1 = Vec2.from_b2Vec2(p1)
    py_p2 = Vec2.from_b2Vec2(p2)
    instance.draw_solid_capsule(py_p1, py_p2, radius, Color.from_b2HexColor(color))


@ffi.callback("void(b2Transform, b2Vec2, float, b2HexColor, void*)")
def draw_solid_circle(transform, center: Vec2, radius, color, context) -> None:
    instance = ffi.from_handle(context)
    py_transform = Transform.from_b2Transform(transform)
    py_center = Vec2.from_b2Vec2(center)
    instance.draw_solid_circle(
        py_transform, py_center, radius, Color.from_b2HexColor(color)
    )


@ffi.callback("void(b2Transform, void*)")
def draw_transform(transform, context) -> None:
    instance = ffi.from_handle(context)
    py_transform = Transform.from_b2Transform(transform)
    instance.draw_transform(py_transform)


class _DrawFlag:
    """One of Box2D's debug-draw flags, as a property on the owning DebugDraw.

    Args:
        field: The b2DebugDraw struct field this flag lives in.
        doc: What turning it on shows.
    """

    def __init__(self, field: str, doc: str) -> None:
        self._field = field
        self.__doc__ = doc

    @overload
    def __get__(self, instance: None, owner: Optional[type] = None) -> Self: ...

    @overload
    def __get__(self, instance: object, owner: Optional[type] = None) -> bool: ...

    def __get__(self, instance: Any, owner: Optional[type] = None) -> "bool | Self":
        if instance is None:
            return self
        return bool(getattr(instance._debug_draw, self._field))

    def __set__(self, instance: Any, value: bool) -> None:
        setattr(instance._debug_draw, self._field, bool(value))


class DebugDraw:
    """Abstract base class for custom debug rendering of Box2D simulations.

    Subclass this and override methods to implement debug visualization of:
    - Shape outlines and solids
    - Joints, AABBs, contact points
    - Physics metrics like mass centers and impulses

    Set boolean flags (draw_shapes, draw_aabbs etc.) to control which elements are rendered.
    Uses Box2D's b2DebugDraw callbacks internally.

    Each callback receives Python values -- :class:`.Vec2`, :class:`.Transform`,
    :class:`Color` -- and does nothing unless overridden.

    Example:
        >>> from fluidfun import World
        >>> class MyDebugDraw(DebugDraw):
        ...     def __init__(self):
        ...         super().__init__()
        ...         self.polygons = []
        ...
        ...     def draw_solid_polygon(self, transform, vertices, radius, color):
        ...         # Draw with your graphics API. The vertices are local to
        ...         # the transform, so apply it to get world coordinates.
        ...         self.polygons.append([transform(v) for v in vertices])
        >>> world = World()
        >>> ground = world.new_body().position(0, 0).box(2, 2).build()
        >>> draw = MyDebugDraw()
        >>> draw.draw_shapes = True
        >>> world.draw(draw)
        >>> draw.polygons
        [[Vec2(-1.0, -1.0), Vec2(1.0, -1.0), Vec2(1.0, 1.0), Vec2(-1.0, 1.0)]]
    """

    def __init__(self) -> None:
        # Create a C b2DebugDraw instance
        self._debug_draw = lib.b2DefaultDebugDraw()

        # Assign decorated callbacks
        self._debug_draw.DrawPolygonFcn = draw_polygon
        self._debug_draw.DrawSolidPolygonFcn = draw_solid_polygon
        self._debug_draw.DrawCircleFcn = draw_circle
        self._debug_draw.DrawLineFcn = draw_segment
        self._debug_draw.DrawPointFcn = draw_point
        self._debug_draw.DrawStringFcn = draw_string
        self._debug_draw.DrawSolidCapsuleFcn = draw_solid_capsule
        self._debug_draw.DrawSolidCircleFcn = draw_solid_circle
        self._debug_draw.DrawTransformFcn = draw_transform
        self._debug_draw.DrawBoundsFcn = draw_bounds

        # Box2D hands the context to every callback, which is how they find
        # this object again. The handle is kept here, as the struct's pointer
        # does not keep it alive.
        self._context_handle = ffi.new_handle(self)
        self._debug_draw.context = self._context_handle

    # Box2D's fifteen debug-draw flags. Each is a plain bool on the C struct,
    # so a descriptor declares them rather than fifteen copies of the same
    # property pair. Python names differ from the C ones where Box2D's own
    # wording changed (drawBounds is the AABB flag; forces were impulses).
    draw_shapes: _DrawFlag = _DrawFlag("drawShapes", "Shape outlines and fills.")
    draw_aabbs: _DrawFlag = _DrawFlag(
        "drawBounds", "Each shape's axis-aligned bounding box."
    )
    draw_joints: _DrawFlag = _DrawFlag("drawJoints", "Joint connections and anchors.")
    draw_joint_extras: _DrawFlag = _DrawFlag(
        "drawJointExtras", "Joint limits, motors and reference angles."
    )
    draw_contacts: _DrawFlag = _DrawFlag(
        "drawContacts", "Contact points between touching shapes."
    )
    draw_contact_normals: _DrawFlag = _DrawFlag(
        "drawContactNormals", "The normal at each contact point."
    )
    draw_contact_impulses: _DrawFlag = _DrawFlag(
        "drawContactForces", "How hard each contact is pushing."
    )
    draw_friction_impulses: _DrawFlag = _DrawFlag(
        "drawFrictionForces", "The friction impulse at each contact."
    )
    draw_mass: _DrawFlag = _DrawFlag(
        "drawMass", "Each body's centre of mass and its frame."
    )
    draw_contact_features: _DrawFlag = _DrawFlag(
        "drawContactFeatures",
        """The feature ids identifying each contact point.

        A contact point keeps its id between steps while it persists, which is
        what lets the solver carry impulses over. Seeing the ids flicker means
        the contact is being rebuilt rather than reused.
        """,
    )
    draw_islands: _DrawFlag = _DrawFlag(
        "drawIslands",
        """The bounding box of each simulation island.

        An island is a group of bodies solved together. Two piles that touch
        merge into one island and are solved as a unit, which is why one heavy
        stack can slow down a scene that looks otherwise idle.
        """,
    )
    draw_graph_colors: _DrawFlag = _DrawFlag(
        "drawGraphColors",
        """Constraints coloured by their solver graph colour.

        Constraints sharing a colour touch no common body, so they are solved
        in parallel. This is the visual form of Counters.color_counts: an even
        spread of colours parallelises, everything in one colour does not.
        """,
    )
    draw_body_names: _DrawFlag = _DrawFlag(
        "drawBodyNames", "The name given to each body, for picking one out of a crowd."
    )
    draw_chain_normals: _DrawFlag = _DrawFlag(
        "drawChainNormals",
        """The outward normal of each chain segment.

        A chain collides on one side only, decided by its winding order, and
        this shows which side that is -- the quickest way to find a chain
        things fall straight through.
        """,
    )
    draw_anchor_a: _DrawFlag = _DrawFlag(
        "drawAnchorA", "Each joint's anchor frame on body A rather than both."
    )

    # Internal callback handlers (override these in subclasses)
    def draw_polygon(
        self, transform: Transform, vertices: list[Vec2], color: Color
    ) -> None:
        """Draw a polygon outline.

        The world calls this for weld joints when draw_joints is on, as a small
        box at each joint frame. Shapes are drawn through
        :meth:`draw_solid_polygon`, and bounding boxes through
        :meth:`draw_bounds`. The vertices are local to the transform.

        Args:
            transform: Position and rotation the vertices are relative to
            vertices: Polygon vertex coordinates in Counter-Clockwise order
            color: RGB color with alpha
        """
        pass  # Override in subclass

    def draw_solid_polygon(
        self, transform: Transform, vertices: list[Vec2], radius: float, color: Color
    ) -> None:
        """Draw filled convex polygons with optional rounded corners (triggered by draw_shapes flag).

        Args:
            transform: Position and rotation of the polygon
            vertices: Polygon vertices in CCW order
            radius: Radius for rounded corners (0 for sharp edges)
            color: Fill color with transparency
        """
        pass

    @property
    def drawing_bounds(self) -> AABB:
        """The region worth drawing, in world coordinates.

        b2World_Draw queries the broad-phase tree with this rather than
        walking every shape, so setting it to the visible region culls
        everything off screen in C, before a single callback fires.

        It defaults to the whole float range, which means no culling at all.
        On a scene of 7000 bodies, narrowing it to a 40x40 view took a draw
        from 57ms to 6.7ms, and a 10x10 view to 0.6ms -- the cost follows
        what is visible instead of what exists.
        """
        aabb = self._debug_draw.drawingBounds
        return AABB(
            lower=Vec2(aabb.lowerBound.x, aabb.lowerBound.y),
            upper=Vec2(aabb.upperBound.x, aabb.upperBound.y),
        )

    @drawing_bounds.setter
    def drawing_bounds(self, aabb: AABB) -> None:
        bounds = self._debug_draw.drawingBounds
        bounds.lowerBound.x, bounds.lowerBound.y = aabb.lower.x, aabb.lower.y
        bounds.upperBound.x, bounds.upperBound.y = aabb.upper.x, aabb.upper.y

    def draw_bounds(self, aabb: "AABB", color: Color) -> None:
        """Callback for drawing a shape's bounding box, enabled by draw_aabbs.

        Box2D 3.2 gave bounds their own callback rather than routing them
        through draw_polygon. Leaving it unset is silent rather than fatal,
        because b2DefaultDebugDraw installs a stub -- so the AABB toggle did
        nothing at all until this was bound.

        Args:
            aabb: The box, in world coordinates
            color: Line color
        """
        pass

    def draw_circle(self, center: Vec2, radius: float, color: Color) -> None:
        """Callback for drawing circle outlines.

        Args:
            center: World position of circle center
            radius: Radius in meters
            color: RGB color of the outline
        """
        pass

    def draw_segment(self, p1: Vec2, p2: Vec2, color: Color) -> None:
        """Draw line segments for joints/contact normals (requires draw_joints or draw_contact_normals).

        Args:
            p1: Starting point in world coordinates
            p2: Ending point in world coordinates
            color: Color of the line segment
        """

        pass

    def draw_point(self, p: Vec2, size: float, color: Color) -> None:
        """Visualize contact points (draw_contacts) or mass centers (draw_mass).

        Args:
            p: World coordinates of the point
            size: Diameter to render the point (screen pixels or meters)
            color: RGB color of the point

        Note:
            Used for contact points when draw_contacts flag is True
        """
        pass

    def draw_string(
        self, p: Vec2, s: str, color: Color = Color(255, 255, 255, 255)
    ) -> None:
        """Render debug text for impulse values (draw_contact_impulses/draw_friction_impulses).

        The colour has a default because 26 scenarios call this with just a
        position and a string. Both renderers defaulted it themselves, so it
        worked with either of them and broke against any other DebugDraw
        subclass -- which is exactly what a custom renderer is.

        Args:
            p: World position where text should be anchored
            s: Text string to display
            color: Color of the text

        Note:
            Coordinate system depends on your renderer's text handling
        """
        pass

    def draw_solid_capsule(
        self, p1: Vec2, p2: Vec2, radius: float, color: Color
    ) -> None:
        """Draw filled capsule shapes (triggered by draw_shapes for capsule shapes).

        Box2D draws capsules only this way: it has no capsule outline
        callback, so there is no ``draw_capsule`` to override.

        Args:
            p1: First endpoint of the capsule's axis
            p2: Second endpoint of the capsule's axis
            radius: Radial thickness of the capsule
            color: Fill color with transparency

        Note:
            Rendered as two half-circles connected by a rectangle
        """
        pass

    def draw_solid_circle(
        self, transform: Transform, center: Vec2, radius: float, color: Color
    ) -> None:
        """Draw filled circles with orientation marker (used for circle shapes when draw_shapes enabled).

        The center is relative to the transform.

        Args:
            transform: Position and rotation (rotation affects orientation line)
            center: Circle center relative to the transform
            radius: Circle radius in world units
            color: Fill color with alpha channel
        """
        pass

    def draw_transform(self, transform: Transform) -> None:
        """Draw a coordinate frame.

        The world calls this when draw_mass is on, at each dynamic body's
        centre of mass. No colour is passed; the renderer picks its own.

        Args:
            transform: Position and rotation of the frame
        """
        pass
