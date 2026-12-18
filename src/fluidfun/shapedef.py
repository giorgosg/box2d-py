"""
This module defines the ShapeDef class for configuring shapes in Box2D.
A shape definition is used to create shapes with specific properties.
"""

import math
from dataclasses import dataclass, field
from typing import ClassVar, Optional, Any, Iterable, Sequence
from ._checked import lib, ffi
from .material import SurfaceMaterial, _MATERIAL_FIELDS, _check_material, _with_fields
from .collision_filter import CollisionFilter
from .math import Vec2, VectorLike, Rot
from .defdata import BY_TO_DEF, NON_NEGATIVE, _UNSET, DefData, _alike, _f


def _geometry(
    codec: str,
    name: str,
    unit: Optional[str] = None,
    range: Optional[tuple[float, float]] = None,
    default: Any = _UNSET,
    c: Optional[str] = None,
) -> _f:
    """A row for a geometry field, read back from a live shape's geometry.
    ``c`` is its name in Box2D's structure, if not the same."""
    live = lambda shape: getattr(shape.geometry, name)  # noqa: E731
    return _f(codec, unit, range, live=live, default=default, c=c or name)


#: Every geometry definition's last field: the shape's own settings.
_SHAPE_ROW = _f("shape", live=BY_TO_DEF)

_default_shape_def = lib.b2DefaultShapeDef()
_default_chain_def = lib.b2DefaultChainDef()


@dataclass(repr=False, eq=False)
class ShapeDef(DefData):
    """
    A shape definition is used to create shapes with specific properties.

    Shape definitions are temporary objects that bundle creation parameters
    for shapes. You can safely reuse shape definitions to create multiple shapes.
    Shapes are added to bodies after the body is created.

    The fields are Box2D's ``b2ShapeDef``'s. As there, the surface -- friction,
    restitution, rolling resistance, tangent speed, material id and debug
    colour -- is the ``material``. The shape-making calls, such as
    ``body.add_box()``, take each material field as a keyword too
    (``friction=0.2``), which fills that field of the material. Given with
    ``material=``, a keyword overrides that one field, and the material passed
    is left unchanged; a material keyword given as None is ignored.

    Attributes:
        user_data: Application specific shape data, kept as the created shape's
            ``user_data``.
        material: The surface, as a :class:`.SurfaceMaterial`; None is the
            default. default=Box2D's default material, ``SurfaceMaterial()``
        density: The density in kg/m^2. default=1.0
        filter: Collision filtering data as a CollisionFilter object
        enable_custom_filtering: True to consult World.custom_filter for this shape's
            contacts. The callback runs only if at least one of the two shapes
            asks for it. default=False
        is_sensor: True if this shape is a sensor (generates events but no collision response). default=False
        enable_sensor_events: True if this shape takes part in sensor events. A sensor
            reports a shape only when both of them have it set, so a sensor sees
            only the shapes that opt in. default=False, as in Box2D
        enable_contact_events: True to enable contact events for this shape. default=False
        enable_hit_events: True to enable hit events for this shape. default=False
        enable_pre_solve_events: True to enable pre-solve events (expensive). default=False
        invoke_contact_creation: For a shape on a static body, True to look for contacts
            with existing shapes at the next step. Turning it off makes creating many
            static shapes cheaper. Ignored on dynamic and kinematic bodies, which always
            look. default=True
        update_body_mass: True if the body should update mass properties when this shape is created. default=True

    Example:
        >>> from fluidfun import ShapeDef, SurfaceMaterial
        >>> ShapeDef(material=SurfaceMaterial(friction=0.2)).material.friction
        0.2
    """

    user_data: Optional[Any] = None
    material: SurfaceMaterial = field(default_factory=SurfaceMaterial)
    density: float = _default_shape_def.density
    filter: Optional[CollisionFilter] = None
    enable_custom_filtering: bool = _default_shape_def.enableCustomFiltering
    is_sensor: bool = _default_shape_def.isSensor
    enable_sensor_events: bool = _default_shape_def.enableSensorEvents
    enable_contact_events: bool = _default_shape_def.enableContactEvents
    enable_hit_events: bool = _default_shape_def.enableHitEvents
    enable_pre_solve_events: bool = _default_shape_def.enablePreSolveEvents
    invoke_contact_creation: bool = _default_shape_def.invokeContactCreation
    update_body_mass: bool = _default_shape_def.updateBodyMass

    _c_struct = "b2ShapeDef"
    _table = {
        "material": _f("material", live="surface_material", c="material"),
        "density": _f("float", "kg/m^2", NON_NEGATIVE, c="density"),
        "filter": _f("filter", default=CollisionFilter, c="filter"),
        # Box2D has no function reading this flag, or the two last, back.
        "enable_custom_filtering": _f("bool", live=None, c="enableCustomFiltering"),
        "is_sensor": _f("bool", c="isSensor"),
        "enable_sensor_events": _f("bool", c="enableSensorEvents"),
        "enable_contact_events": _f("bool", c="enableContactEvents"),
        "enable_hit_events": _f("bool", c="enableHitEvents"),
        "enable_pre_solve_events": _f("bool", c="enablePreSolveEvents"),
        "invoke_contact_creation": _f("bool", live=None, c="invokeContactCreation"),
        "update_body_mass": _f("bool", live=None, c="updateBodyMass"),
    }

    def __post_init__(self) -> None:
        # None is Box2D's default material, as leaving it out is, so a caller
        # can pass material=None to mean "no particular material".
        if self.material is None:
            self.material = SurfaceMaterial()
        _check_material(self.material, "ShapeDef.material")

    @classmethod
    def _from_keywords(cls, **keywords) -> "ShapeDef":
        """The definition the shape-making calls make from their keywords.

        The keywords are ShapeDef's fields and SurfaceMaterial's. Each material
        keyword fills that field of ``material``, or of Box2D's default
        material when there is none, leaving the given material unchanged.
        """
        given = {
            name: keywords.pop(name) for name in _MATERIAL_FIELDS if name in keywords
        }
        shape_def = cls(**keywords)
        shape_def.material = _with_fields(shape_def.material, given)
        return shape_def

    @property
    def b2ShapeDef(self) -> Any:
        """
        Creates and returns the C structure for this shape definition.

        Returns:
            A b2ShapeDef C structure representing this shape definition
        """
        # Start with defaults
        shape_def = lib.b2DefaultShapeDef()

        # user_data is not written here: Box2D's userData is a void pointer,
        # which cannot hold a Python object by itself, so the shape keeps the
        # application's user_data instead.

        shape_def.material = self.material.b2SurfaceMaterial
        shape_def.density = self.density

        # Handle CollisionFilter
        if self.filter is not None:
            filter = self.filter.b2Filter[0]
            shape_def.filter.categoryBits = filter.categoryBits
            shape_def.filter.maskBits = filter.maskBits
            shape_def.filter.groupIndex = filter.groupIndex

        shape_def.enableCustomFiltering = self.enable_custom_filtering
        shape_def.isSensor = self.is_sensor
        shape_def.enableSensorEvents = self.enable_sensor_events
        shape_def.enableContactEvents = self.enable_contact_events
        shape_def.enableHitEvents = self.enable_hit_events
        shape_def.enablePreSolveEvents = self.enable_pre_solve_events
        shape_def.invokeContactCreation = self.invoke_contact_creation
        shape_def.updateBodyMass = self.update_body_mass

        return shape_def


@dataclass(repr=False, eq=False)
class CircleDef(DefData):
    """
    Definition for a circle shape.

    A circle is defined by its position relative to the body origin and its radius.

    Attributes:
        center: Position of the circle's center relative to the body origin
        radius: The radius of the circle
        shape: The shape's own settings, a :class:`ShapeDef`: density,
            material, filter and the rest. None is the defaults.
    """

    radius: float
    center: VectorLike = Vec2(0, 0)
    shape: Optional[ShapeDef] = None

    kind: ClassVar[Optional[str]] = "circle"
    _c_struct = "b2Circle"
    _table = {
        "radius": _geometry("float", "radius", "m", NON_NEGATIVE),
        "center": _geometry("vec2", "center", "m"),
        "shape": _SHAPE_ROW,
    }

    def __post_init__(self) -> None:
        """Convert center to Vec2 if it wasn't already"""
        self.center = Vec2(self.center)
        super().__post_init__() if hasattr(super(), "__post_init__") else None

    @property
    def b2Circle(self) -> Any:
        """
        Creates and returns the C structure for this circle.

        Returns:
            A b2Circle C structure representing this circle
        """
        circle = ffi.new("b2Circle*")
        circle.center = self.center.b2Vec2[0]
        circle.radius = self.radius
        return circle

    @classmethod
    def from_b2Circle(cls, circle: Any) -> "CircleDef":
        """
        Creates a CircleDef from a b2Circle C structure.

        Args:
            circle: A b2Circle C structure

        Returns:
            A CircleDef instance with properties from the b2Circle
        """
        return cls(radius=circle.radius, center=Vec2.from_b2Vec2(circle.center))


@dataclass(repr=False, eq=False)
class CapsuleDef(DefData):
    """
    Definition for a capsule shape.

    A capsule is a line segment with half-circles at each end. It is defined by
    two points (the centers of the half-circles) and a radius.

    Attributes:
        vertex1: The first endpoint of the capsule's axis
        vertex2: The second endpoint of the capsule's axis
        radius: The radius of the capsule's half-circles
        shape: The shape's own settings, a :class:`ShapeDef`: density,
            material, filter and the rest. None is the defaults.
    """

    vertex1: VectorLike
    vertex2: VectorLike
    radius: float
    shape: Optional[ShapeDef] = None

    kind: ClassVar[Optional[str]] = "capsule"
    _c_struct = "b2Capsule"
    _table = {
        "vertex1": _geometry("vec2", "vertex1", "m", c="center1"),
        "vertex2": _geometry("vec2", "vertex2", "m", c="center2"),
        "radius": _geometry("float", "radius", "m", NON_NEGATIVE),
        "shape": _SHAPE_ROW,
    }

    def __post_init__(self) -> None:
        """Convert vertices to Vec2 if they weren't already"""
        self.vertex1 = Vec2(self.vertex1)
        self.vertex2 = Vec2(self.vertex2)
        super().__post_init__() if hasattr(super(), "__post_init__") else None

    @property
    def b2Capsule(self) -> Any:
        """
        Creates and returns the C structure for this capsule.

        Returns:
            A b2Capsule C structure representing this capsule
        """
        capsule = ffi.new("b2Capsule*")
        capsule.center1 = self.vertex1.b2Vec2[0]
        capsule.center2 = self.vertex2.b2Vec2[0]
        capsule.radius = self.radius
        return capsule

    @classmethod
    def from_b2Capsule(cls, capsule: Any) -> "CapsuleDef":
        """
        Creates a CapsuleDef from a b2Capsule C structure.

        Args:
            capsule: A b2Capsule C structure

        Returns:
            A CapsuleDef instance with properties from the b2Capsule
        """
        return cls(
            vertex1=Vec2.from_b2Vec2(capsule.center1),
            vertex2=Vec2.from_b2Vec2(capsule.center2),
            radius=capsule.radius,
        )


@dataclass(repr=False, eq=False)
class SegmentDef(DefData):
    """
    Definition for a segment (line) shape.

    A segment is a line segment defined by two points. Unlike a capsule,
    a segment has no thickness.

    Attributes:
        vertex1: The first endpoint of the segment
        vertex2: The second endpoint of the segment
        shape: The shape's own settings, a :class:`ShapeDef`: density,
            material, filter and the rest. None is the defaults.
    """

    vertex1: VectorLike
    vertex2: VectorLike
    shape: Optional[ShapeDef] = None

    kind: ClassVar[Optional[str]] = "segment"
    _c_struct = "b2Segment"
    _table = {
        "vertex1": _geometry("vec2", "vertex1", "m", c="point1"),
        "vertex2": _geometry("vec2", "vertex2", "m", c="point2"),
        "shape": _SHAPE_ROW,
    }

    def __post_init__(self) -> None:
        """Convert vertices to Vec2 if they weren't already"""
        self.vertex1 = Vec2(self.vertex1)
        self.vertex2 = Vec2(self.vertex2)
        super().__post_init__() if hasattr(super(), "__post_init__") else None

    @property
    def b2Segment(self) -> Any:
        """
        Creates and returns the C structure for this segment.

        Returns:
            A b2Segment C structure representing this segment
        """
        segment = ffi.new("b2Segment*")
        segment.point1 = self.vertex1.b2Vec2[0]
        segment.point2 = self.vertex2.b2Vec2[0]
        return segment

    @classmethod
    def from_b2Segment(cls, segment: Any) -> "SegmentDef":
        """
        Creates a SegmentDef from a b2Segment C structure.

        Args:
            segment: A b2Segment C structure

        Returns:
            A SegmentDef instance with properties from the b2Segment
        """
        return cls(
            vertex1=Vec2.from_b2Vec2(segment.point1),
            vertex2=Vec2.from_b2Vec2(segment.point2),
        )


def _same_point(a: Any, b: Any) -> bool:
    """Whether two points are the same as Box2D stores them."""
    return _alike(list(map(float, Vec2(a))), list(map(float, Vec2(b))))


def _compute_hull(vertices: Sequence[VectorLike]):
    """
    Compute the convex hull of a set of points. Returns an empty hull if it fails.
    Some failure cases:
        - all points very close together
        - all points on a line
        - less than 3 points
        - more than B2_MAX_POLYGON_VERTICES points
        This welds close points and removes collinear points.
    """
    # No count check of our own: is_valid wants Box2D's empty hull for a bad
    # count, not an exception.
    count = len(vertices)
    b2_points = ffi.new("b2Vec2[]", count)
    for i, vertex in enumerate(vertices):
        b2_points[i].x, b2_points[i].y = Vec2(vertex)
    hull = lib.b2ComputeHull(b2_points, count)
    return hull


def _is_valid_polygon(polygon) -> bool:
    """The check b2CreatePolygonShape makes, b2IsValidPolygon.

    Box2D keeps that function static, so it is followed here using the
    validity checks Box2D does export. Its vertex count test is left out: a
    polygon only gets here from a hull, which has 3 to 8 points. The struct
    holds 32-bit floats, so a value too big for one is already infinite.
    """
    if not (lib.b2IsValidFloat(polygon.radius) and polygon.radius >= 0.0):
        return False
    if not lib.b2IsValidVec2(polygon.centroid):
        return False
    return all(
        lib.b2IsValidVec2(polygon.vertices[i]) and lib.b2IsValidVec2(polygon.normals[i])
        for i in range(polygon.count)
    )


@dataclass(repr=False, eq=False)
class BoxDef(DefData):
    """
    Definition for a box, the most common polygon.

    Box2D builds boxes directly rather than through a convex hull, which is both
    cheaper and, more importantly, has no minimum feature size. Routing a box
    through PolygonDef would reject anything thinner than Box2D's linear slop --
    a house of cards made from 1mm cards would fail to build at all.

    Attributes:
        width: Full width of the box
        height: Full height of the box
        radius: Radius of the rounded corners
        offset: Position of the box relative to the body origin
        rotation: Rotation of the box relative to the body, in radians or as
            a Rot. Box.create, Body.add_box and BodyBuilder.box take it as
            ``angle``.
        shape: The shape's own settings, a :class:`ShapeDef`: density,
            material, filter and the rest. None is the defaults.
    """

    width: float
    height: float
    radius: float = 0.0
    offset: VectorLike = Vec2(0, 0)
    rotation: Optional[float | Rot] = None
    shape: Optional[ShapeDef] = None

    kind: ClassVar[Optional[str]] = "box"
    # Box2D keeps a box as the polygon it makes, which Box.geometry reads
    # back; these are worked out from that, in shape.Box.to_def.
    _table = {
        "width": _f("float", "m", NON_NEGATIVE, live=BY_TO_DEF),
        "height": _f("float", "m", NON_NEGATIVE, live=BY_TO_DEF),
        "radius": _f("float", "m", NON_NEGATIVE, live=BY_TO_DEF),
        "offset": _f("vec2", "m", live=BY_TO_DEF),
        "rotation": _f("angle", "rad", live=BY_TO_DEF, default=0.0),
        "shape": _SHAPE_ROW,
    }

    @property
    def b2Polygon(self) -> Any:
        """
        Creates and returns the C structure for this box.

        Returns:
            A b2Polygon C structure representing this box
        """
        rotation = self.rotation if self.rotation is not None else Rot(0.0)
        if not isinstance(rotation, Rot):
            rotation = Rot(rotation)
        return lib.b2MakeOffsetRoundedBox(
            self.width / 2,
            self.height / 2,
            Vec2(self.offset).b2Vec2[0],
            rotation.b2Rot[0],
            self.radius or 0.0,
        )


@dataclass(repr=False, eq=False)
class PolygonDef(DefData):
    """
    Definition for a polygon shape.

    Box2D builds the polygon from the convex hull of the vertices, so they
    may come in any order and winding, and points inside the hull are
    dropped. Between 3 and 8 (B2_MAX_POLYGON_VERTICES) vertices are accepted.

    Attributes:
        vertices: List of points defining the polygon vertices
        radius: Rounding radius for the polygon corners (optional)
        offset: Local position of the polygon relative to the body origin (optional)
        rotation: Local rotation of the polygon relative to the body, in
            radians or as a Rot (optional). Polygon.create takes it as
            ``angle``.
        shape: The shape's own settings, a :class:`ShapeDef`: density,
            material, filter and the rest. None is the defaults.
    """

    vertices: Iterable[VectorLike]
    radius: Optional[float] = None
    offset: Optional[VectorLike] = None
    rotation: Optional[float | Rot] = None
    shape: Optional[ShapeDef] = None

    kind: ClassVar[Optional[str]] = "polygon"
    # Read back, a polygon's vertices are already placed: Box2D keeps no
    # offset or rotation apart from them.
    _c_struct = "b2Polygon"
    _table = {
        "vertices": _geometry("vec2_list", "vertices", "m"),
        "radius": _geometry("float", "radius", "m", NON_NEGATIVE, default=0.0),
        "offset": _f("vec2", "m", live=None, default=(0, 0)),
        "rotation": _f("angle", "rad", live=None, default=0.0),
        "shape": _SHAPE_ROW,
    }

    def __post_init__(self) -> None:
        """Convert all vertices to Vec2 objects"""
        self.vertices = [Vec2(v) for v in self.vertices]
        super().__post_init__() if hasattr(super(), "__post_init__") else None

    @property
    def is_valid(self) -> bool:
        """
        Whether Box2D can build a polygon from this definition.

        Box2D makes a polygon from the convex hull of the vertices, and there
        is no hull when there are too few or too many of them (at most
        B2_MAX_POLYGON_VERTICES), or when they are so nearly collinear, or so
        close together, that fewer than three corners survive Box2D merging
        points within its linear slop. The polygon it makes, once placed by
        the offset and rotation, must then pass the checks Box2D makes when
        creating the shape: a radius that is not negative, and a finite
        radius, centroid, vertices and normals, as the 32-bit floats Box2D
        stores. The hull is Box2D's own; the shape check follows
        b2IsValidPolygon, which Box2D does not export.

        Returns:
            bool: True if the polygon can be built, False if adding it to a
            body would raise :class:`ValueError`.

        Example:
            >>> PolygonDef([(0, 0), (1, 0), (0, 1)]).is_valid
            True
            >>> PolygonDef([(0, 0), (1, 0), (2, 0)]).is_valid
            False
        """
        # Making the polygon raises ValueError for, e.g., an infinite angle,
        # which Rot has no sine or cosine for. Adding the polygon would raise
        # the same, so that is False too.
        try:
            polygon = self._make_polygon()
        except ValueError:
            return False
        return polygon is not None and _is_valid_polygon(polygon)

    @property
    def b2Polygon(self) -> Any:
        """
        Creates and returns the C structure for this polygon.

        Returns:
            A b2Polygon C structure representing this polygon
        """
        count = len(self.vertices)
        if count < 3:
            raise ValueError("Polygon must have at least 3 vertices")

        if count > 8:  # B2_MAX_POLYGON_VERTICES
            raise ValueError(f"Polygon has too many vertices: {count}, maximum is 8")

        polygon = self._make_polygon()
        if polygon is None:
            raise ValueError("Failed to compute convex hull of polygon vertices")
        return polygon

    def _make_polygon(self):
        """The b2Polygon Box2D makes from this definition, or None if the
        vertices have no hull."""
        hull = _compute_hull(self.vertices)
        if hull.count == 0:
            return None

        radius = self.radius if self.radius is not None else 0.0
        offset = Vec2(self.offset) if self.offset is not None else Vec2(0, 0)
        rotation = self.rotation if self.rotation is not None else Rot(0.0)
        if not isinstance(rotation, Rot):
            rotation = Rot(rotation)
        return lib.b2MakeOffsetRoundedPolygon(
            ffi.addressof(hull), offset.b2Vec2[0], rotation.b2Rot[0], radius
        )

    @classmethod
    def from_b2Polygon(cls, polygon: Any) -> "PolygonDef":
        """
        Creates a PolygonDef from a b2Polygon C structure.

        Args:
            polygon: A b2Polygon C structure

        Returns:
            A PolygonDef instance with properties from the b2Polygon
        """
        vertices = []
        for i in range(polygon.count):
            vertices.append(Vec2.from_b2Vec2(polygon.vertices[i]))

        return cls(vertices=vertices, radius=polygon.radius)


@dataclass(repr=False, eq=False)
class ChainDef(DefData):
    """
    Definition for a chain shape.

    A chain shape is a sequence of points joined into line segments, built so
    that bodies slide across the joins without catching on them:

    - chains are one-sided
    - chains have a counter-clockwise winding order (the normal points to the
      right of the segment direction)
    - chains can be either a loop or open
    - an open chain needs at least 2 points and a loop at least 3
    - chains should not self-intersect

    Every point is a real vertex: an open chain of n points has n - 1
    segments, and a loop of n points has n. An open chain also has a *ghost*
    point beyond each end. Ghosts never collide; they tell Box2D which way the
    surface continues past the end, so a body crossing onto another chain or
    shape there does not catch on the corner. Overlapping two open chains'
    ghosts with each other's end points joins them smoothly.

    Attributes:
        vertices: The chain's points, in order.
        is_loop: True if the chain is closed by joining the last point back to
            the first.
        ghost1: The ghost before the first point of an open chain. Defaults to
            continuing the first segment straight on. Ignored for loops. This
            default is box2d-py's own: Box2D leaves the ghosts at infinity, a
            sentinel it refuses to build an open chain with.
        ghost2: The ghost after the last point of an open chain. Defaults to
            continuing the last segment straight on. Ignored for loops.
        materials: One SurfaceMaterial for the whole chain, or one per segment,
            in a sequence. default=None, Box2D's default material for the
            whole chain
        filter: Collision filtering data as a CollisionFilter object
        user_data: Application specific data, kept as the created chain's
            ``user_data``.
        enable_sensor_events: True if this chain takes part in sensor events. A
            sensor reports the chain only when both of them have it set: this
            flag on the chain, and the same flag on the sensor shape.
            default=False, as in Box2D
    """

    vertices: Sequence[VectorLike]
    is_loop: bool = False
    ghost1: Optional[VectorLike] = None
    ghost2: Optional[VectorLike] = None
    materials: Optional[Sequence[SurfaceMaterial]] = None
    filter: Optional[CollisionFilter] = None
    user_data: Optional[Any] = None
    enable_sensor_events: bool = _default_chain_def.enableSensorEvents

    kind: ClassVar[Optional[str]] = "chain"
    # Read back by Chain.to_def, from the chain's segments.
    _c_struct = "b2ChainDef"
    _table = {
        "vertices": _f("vec2_list", "m", live=BY_TO_DEF, c="points"),
        "is_loop": _f("bool", live=BY_TO_DEF, c="isLoop"),
        "ghost1": _f("vec2", "m", live=BY_TO_DEF, default=None, c="ghost1"),
        "ghost2": _f("vec2", "m", live=BY_TO_DEF, default=None, c="ghost2"),
        "materials": _f("materials", live=BY_TO_DEF, c="materials"),
        "filter": _f("filter", live=BY_TO_DEF, default=CollisionFilter, c="filter"),
        "enable_sensor_events": _f("bool", live=BY_TO_DEF, c="enableSensorEvents"),
    }

    def _data_values(self, full: bool = False) -> dict[str, Any]:
        # Ghosts that carry the end segments straight on are the default,
        # worked out from the points, so they are left out as defaults are.
        values = super()._data_values(full)
        if full and not self.is_loop:
            return values
        straight = ChainDef(self.vertices, self.is_loop)
        for ghost in ("ghost1", "ghost2"):
            if self.is_loop or _same_point(values[ghost], getattr(straight, ghost)):
                values[ghost] = None
        return values

    def __post_init__(self) -> None:
        self.vertices = [Vec2(v) for v in self.vertices]

        count = len(self.vertices)
        minimum = 3 if self.is_loop else 2
        if count < minimum:
            kind = "a loop" if self.is_loop else "an open chain"
            raise ValueError(f"{kind} needs at least {minimum} points, got {count}")

        # Box2D leaves the ghosts at infinity unless they are set, and refuses
        # to build an open chain with them there, so a default is always
        # chosen here: carry the end segment straight on, as if the surface
        # continued flat past the end.
        if self.ghost1 is None:
            first, second = self.vertices[0], self.vertices[1]
            self.ghost1 = first + (first - second)
        if self.ghost2 is None:
            last, before = self.vertices[-1], self.vertices[-2]
            self.ghost2 = last + (last - before)
        self.ghost1 = Vec2(self.ghost1)
        self.ghost2 = Vec2(self.ghost2)

        if self.materials is not None:
            if len(self.materials) > 1 and len(self.materials) != self.segment_count:
                raise ValueError(
                    f"a chain takes 1 material or one per segment "
                    f"({self.segment_count}), got {len(self.materials)}"
                )
            for material in self.materials:
                _check_material(material, "ChainDef.materials")

    @property
    def segment_count(self) -> int:
        """How many segments the chain will have."""
        count = len(self.vertices)
        return count if self.is_loop else count - 1

    @property
    def b2ChainDef(self) -> Any:
        """
        Creates and returns the C structure for this chain definition.

        Returns:
            A b2ChainDef C structure representing this chain definition
        """
        # Get the count of vertices
        count = len(self.vertices)

        # Create a new chain definition
        chain_def = lib.b2DefaultChainDef()

        # user_data is not written here either; the chain keeps it, as a
        # shape does.

        # Create an array for the vertices
        b2_vertices = ffi.new("b2Vec2[]", count)
        for i, vertex in enumerate(self.vertices):
            b2_vertices[i] = vertex.b2Vec2[0]
        self.b2_vertices = b2_vertices

        chain_def.points = b2_vertices
        chain_def.pointCount = count
        chain_def.ghost1 = self.ghost1.b2Vec2[0]
        chain_def.ghost2 = self.ghost2.b2Vec2[0]
        chain_def.isLoop = self.is_loop
        chain_def.enableSensorEvents = self.enable_sensor_events

        # Handle materials
        if self.materials is not None:
            material_count = len(self.materials)
            materials = ffi.new("b2SurfaceMaterial[]", material_count)
            self.b2_materials = materials

            for i, material in enumerate(self.materials):
                materials[i] = material.b2SurfaceMaterial
            chain_def.materials = materials
            chain_def.materialCount = material_count

        # Handle filter
        if self.filter is not None:
            chain_def.filter = self.filter.b2Filter[0]
        else:
            chain_def.filter = lib.b2DefaultFilter()

        return chain_def


#: What :func:`compute_chains` says of its loops, by Box2D's status.
_CHAIN_STATUS = {
    lib.b2_chainStatusSuccess: "success",
    lib.b2_chainStatusCornerTouch: "corner_touch",
    lib.b2_chainStatusOverlap: "overlap",
}


@dataclass(frozen=True)
class ChainResult:
    """The loops :func:`compute_chains` traced round some polygons.

    Attributes:
        chains: Each loop's points, in order, ready for
            ``body.add_chain(points, loop=True)``.
        status: ``"success"``; ``"corner_touch"`` when polygons meet at a
            single corner, a point the loop passes through twice; or
            ``"overlap"`` when polygons overlap, so an edge was found twice
            and the loops may not be what was meant.
    """

    chains: list[list[Vec2]]
    status: str


def compute_chains(polygons: Iterable[Any], weld_tolerance: float = 0.0) -> ChainResult:
    """Merge polygons into the chain loops round their outline.

    Points closer than ``weld_tolerance`` are welded into one, and an edge
    two polygons share drops out, so a row of boxes becomes one rectangle and
    a level built from tiles becomes terrain a body slides across without
    catching on the seams. Box2D welds at its linear slop (0.005 m) at the
    least, which the default asks for.

    Args:
        polygons: :class:`BoxDef` and :class:`PolygonDef`, or anything with
            a ``b2Polygon``, in the coordinates of the body the chains go on.
        weld_tolerance: How close two points must be to become one, in
            metres.

    Raises:
        ValueError: If ``weld_tolerance`` is not finite.

    Example:
        >>> from fluidfun import BoxDef, World, compute_chains
        >>> row = [BoxDef(1, 1, offset=(x, 0)) for x in range(3)]
        >>> result = compute_chains(row)
        >>> result.status, len(result.chains), len(result.chains[0])
        ('success', 1, 4)
        >>> ground = World().add_body()
        >>> _ = ground.add_chain(result.chains[0], loop=True)
    """
    if not math.isfinite(weld_tolerance):
        raise ValueError(f"weld_tolerance must be finite, not {weld_tolerance!r}")
    shapes = [polygon.b2Polygon for polygon in polygons]
    if not shapes:
        return ChainResult([], "success")
    result = ffi.new(
        "b2ChainResult*",
        lib.b2ComputeChains(
            ffi.new("b2Polygon[]", shapes), len(shapes), float(weld_tolerance)
        ),
    )
    try:
        chains = [
            [Vec2(chain.points[i].x, chain.points[i].y) for i in range(chain.count)]
            for chain in result.chains[0 : result.chainCount]
        ]
        return ChainResult(chains, _CHAIN_STATUS[result.status])
    finally:
        lib.b2FreeChains(result)
