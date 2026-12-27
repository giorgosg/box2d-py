"""Particle liquids: a world's fluid and the liquids in it.

This is fluidfun's own part of the API, ``include/box2d/fluidfun.h``. A world
holds at most one :class:`Fluid`, made with :meth:`.World.create_fluid`, and
steps it with its bodies. A fluid holds up to :data:`MAX_LIQUIDS`
:class:`Liquid`\\ s, each with its own settings (a :class:`LiquidDef`), which
share the fluid's particle spacing (a :class:`FluidDef`).

.. code-block:: python

    >>> from fluidfun import LiquidDef, World
    >>> world = World()
    >>> fluid = world.create_fluid()
    >>> water = fluid.create_liquid()
    >>> oil = fluid.create_liquid(LiquidDef.oil())
    >>> water.spawn_box((-1, 0), (1, 1)) > 0
    True
    >>> world.step(1 / 60, 4)
    >>> particles = fluid.read_particles()
    >>> particles.count == fluid.particle_count
    True

Reading particles copies them out of the fluid in C, into arrays Python owns,
so what :meth:`Fluid.read_particles` returns stays as it was however the fluid
changes. Each array has the buffer protocol: ``numpy.frombuffer`` sees one
without copying.
"""

import array
import dataclasses
import math
from dataclasses import dataclass
from itertools import compress
from typing import TYPE_CHECKING, Any, Iterable, Optional, Union

from ._checked import ffi, lib, writable
from ._fixed_attributes import FixedAttributes
from .accessors import B2Accessor, b2_bool, b2_float, b2_int
from .defdata import NON_NEGATIVE, DefData, _f, _short_values
from .lifetime import IdRef, _IdTable, is_live, join_world, raw_id
from .body import Body
from .math import AABB, Rot, Vec2, VectorLike
from .query import ShapeProxy
from .records import DRAW_PARTICLE_RECORD
from .shape import Shape

if TYPE_CHECKING:
    from .shapedef import BoxDef, PolygonDef
    from .world import World

__all__ = [
    "MAX_EMITTERS",
    "MAX_LIQUIDS",
    "PARTICLE_FIELDS",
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
    "Fluid",
    "FluidDef",
    "FluidParticles",
    "FluidProfile",
    "Liquid",
    "LiquidDef",
]

#: The most liquids one fluid can hold, ``B2_MAX_LIQUIDS``. A macro, which
#: preprocessing the headers leaves out, so it is repeated here; a test reads
#: the header to keep the two the same.
MAX_LIQUIDS: int = 16

#: The most emitters one fluid can hold, ``B2_MAX_EMITTERS``; repeated here
#: for the same reason.
MAX_EMITTERS: int = 32

#: A box, a shape wherever it is now, or a shape proxy in world coordinates;
#: the place the region calls act on.
Region = Union[AABB, Shape, ShapeProxy]

#: All the liquid a region holds, for ``max_area``: C's ``FLT_MAX``.
_ALL = 3.4028234663852886e38

_default_fluid_def = lib.b2DefaultFluidDef()
_default_liquid_def = lib.b2DefaultLiquidDef()
_default_tuning = _short_values(_default_liquid_def.tuning)

#: An angle of friction, from flat to below a right angle.
_BELOW_UPRIGHT = (0.0, math.pi / 2)


# -- definitions ---------------------------------------------------------------------


def _to_c(definition: DefData, structure: Any) -> Any:
    """``structure`` with every field of ``definition``'s table written in."""
    for name, row in type(definition)._table.items():
        assert row is not None and row.c is not None
        target = structure
        *path, leaf = row.c.split(".")
        for part in path:
            target = getattr(target, part)
        setattr(target, leaf, getattr(definition, name))
    return structure


def _from_c(cls: Any, structure: Any) -> Any:
    """The definition of class ``cls`` holding ``structure``'s values."""
    values = {}
    for name, row in cls._table.items():
        value = structure
        for part in row.c.split("."):
            value = getattr(value, part)
        values[name] = _short_values(value)
    return cls(**values)


@dataclass(repr=False, eq=False)
class FluidDef(DefData):
    """What every liquid in a fluid shares, fluidfun's ``b2FluidDef``.

    The defaults are fluidfun's. Lengths are in Box2D's length units, and the
    defaults were scaled by its length units per metre when this module was
    imported, as Box2D's own are.

    Attributes:
        particle_spacing: How far apart particles of water-like liquid rest,
            away from the weight of deep liquid. The interaction radius is
            1.78 times this. It cannot change once the fluid is made.
        adaptive_depth: How far from anything that is not liquid particles
            reach the coarsest size: air, walls and bodies all count, other
            liquids do not. Above zero.
        adaptive_full_box: How full a box has to be, compared with liquid at
            rest, to count as full. Above zero.
        adaptive_steps: Steps from one change of the particles' sizes to the
            next, at least 1. With 2, one step measures the liquid and the
            other changes sizes, so the two cost about the same. With several
            short steps a frame, make it larger.
        search_sub_steps: Substeps from one search for the particles'
            neighbours to the next, within a step, at least 1. At 1 every
            substep searches, which takes about a quarter more time. Every
            substep does with springs, sand or thick liquid, whatever this
            says.
        capacity: How many particles the fluid makes room for at the start,
            over all its liquids. It doubles as needed, up to
            ``max_capacity``.
        max_capacity: The most particles the fluid will grow to hold. A
            spawn stops short there.
        enable_sleep: Let still liquid fall asleep, as bodies do. Needs the
            world's sleep on as well.
    """

    particle_spacing: float = _short_values(_default_fluid_def.particleSpacing)
    adaptive_depth: float = _short_values(_default_fluid_def.adaptiveDepth)
    adaptive_full_box: float = _short_values(_default_fluid_def.adaptiveFullBox)
    adaptive_steps: int = _short_values(_default_fluid_def.adaptiveSteps)
    search_sub_steps: int = _short_values(_default_fluid_def.searchSubSteps)
    capacity: int = _short_values(_default_fluid_def.capacity)
    max_capacity: int = _short_values(_default_fluid_def.maxCapacity)
    enable_sleep: bool = _short_values(_default_fluid_def.enableSleep)

    _c_struct = "b2FluidDef"
    _table = {
        "particle_spacing": _f("float", "m", NON_NEGATIVE, c="particleSpacing"),
        "adaptive_depth": _f("float", "m", NON_NEGATIVE, c="adaptiveDepth"),
        "adaptive_full_box": _f("float", range=NON_NEGATIVE, c="adaptiveFullBox"),
        "adaptive_steps": _f("int", c="adaptiveSteps"),
        "search_sub_steps": _f("int", c="searchSubSteps"),
        "capacity": _f("int", c="capacity"),
        "max_capacity": _f("int", c="maxCapacity"),
        "enable_sleep": _f("bool", c="enableSleep"),
    }

    @property
    def b2FluidDef(self) -> Any:
        """This definition as fluidfun's C structure."""
        return _to_c(self, lib.b2DefaultFluidDef())


#: The preset liquids, by the name of their LiquidDef class method.
_PRESETS = {
    "oil": lib.b2MakeOilDef,
    "honey": lib.b2MakeHoneyDef,
    "mercury": lib.b2MakeMercuryDef,
    "slime": lib.b2MakeSlimeDef,
    "jelly": lib.b2MakeJellyDef,
    "dough": lib.b2MakeDoughDef,
    "sand": lib.b2MakeSandDef,
}


@dataclass(repr=False, eq=False)
class LiquidDef(DefData):
    """One liquid's settings, fluidfun's ``b2LiquidDef``.

    ``LiquidDef()`` is water, fluidfun's default; :meth:`oil`, :meth:`honey`,
    :meth:`mercury`, :meth:`slime`, :meth:`jelly`, :meth:`dough` and
    :meth:`sand` are its presets. The solver's settings, which fluidfun keeps in a ``tuning``
    structure of their own, are fields here like the rest, from ``stiffness``
    on.

    Attributes:
        density: Mass per unit area of the liquid at rest, to compare with a
            shape's density: a body lighter than this floats. Above zero.
        viscosity: How strongly neighbours closing on each other are slowed,
            in proportion to their closing speed. It takes the bounce out of
            a splash but does not make a liquid thick.
        kinematic_viscosity: How thick the liquid is, in m²/s: neighbours
            drag on each other however they move, and on the shapes beside
            them. 0.1 is a thin syrup and 1 is honey. Zero turns it off. The
            liquid's step takes about twice as long with it, and it wants
            uniform sizes, an ``adaptive_ratio`` of 1.
        cohesion: Pull between neighbours of this liquid more than one
            spacing apart, and a push closer in. Between two liquids it is
            :meth:`Liquid.set_cohesion_between`.
        adhesion: Pull of shapes on the liquid, scaled by each shape's
            :attr:`~fluidfun.shape.Shape.liquid_adhesion`. Zero turns it off.
        friction: Share of a particle's sliding speed along a shape lost each
            substep it touches it, from 0, free slip, to 1, no slip; above
            0.98 is not supported. With a ``friction_angle`` it is Coulomb's
            coefficient instead.
        friction_angle: The angle of internal friction, in radians, which
            makes the liquid sand: it holds a slope up to about this steep.
            Zero is a liquid, dry sand about 0.6. Below a right angle.
        porosity: How much liquid a particle of sand can take in, as a share
            of its own area, from 0 to 1. :meth:`Liquid.set_soaking` says
            which liquids soak into it. With it, ``cohesion`` is that of damp
            sand, and dry or soaked sand has less.
        soaked_friction_angle: The ``friction_angle`` of sand with
            ``porosity`` once it is soaked, in radians.
        wetness: How full new particles of sand with ``porosity`` are, from
            0, dry, to 1, soaked. Damp sand, which holds best, is 0.4.
        gravity_scale: Scale on the world's gravity for this liquid. Zero
            makes it weightless.
        spring_stiffness: Springs between neighbouring particles, which make
            the liquid elastic, in 1/s². Zero turns springs off.
        plasticity: How fast a stretched spring's rest length follows its
            length, per second. Zero keeps every spring's rest length.
        yield_ratio: Stretch or squeeze a spring takes, as a share of its
            rest length, before plasticity changes its rest length.
        form_springs_after_spawn: Whether springs keep forming between any
            two particles that come close, for as long as the liquid lives,
            rather than only when a particle is first moved.
        category_bits: What this liquid is, as a shape filter's category.
        mask_bits: What it collides with, as a shape filter's mask. A shape
            and a liquid collide when each one's mask includes the other's
            category.
        stiffness: Displacement per substep per unit of density error, as a
            fraction of the interaction radius, at a substep of 1/240 s.
        near_stiffness: The same for near density, which keeps neighbours
            from clumping.
        tensile_pressure: Share of the pull pressure gives below rest
            density, from 0 to 1.
        quadratic_viscosity: Viscosity that grows with the square of the
            closing speed, which damps only fast impacts.
        buoyancy_assist: Share of its buoyancy a body is made up to where
            the particles' push falls short of it. Zero turns it off.
        added_mass: Share of the liquid within reach of a body that moves
            with it when the body speeds up or slows down, from 0 to 1.
        adaptive_ratio: Spacing of the coarsest particles over the finest.
            One keeps the liquid fine everywhere. At least 1.
        adaptive_speed: Particles moving at this speed stay fine. Zero turns
            this off.
        adaptive_tolerance: A particle within this fraction of its target
            mass is left alone. From 0, below 1.
        adaptive_limit: A particle splits above this many times its target
            mass, and merges below one over it. Above 1.
        adaptive_rate: Most mass a particle passes to its neighbours per
            second, as a fraction of its target. The more one change of sizes
            may move, the coarser the liquid settles.
        spawn_spacing: How far apart a spawn lays its particles, and an
            emitter its rows, in units of the solver's lattice. Above zero.
        shear_stiffness: How fast shear stress builds up in a liquid with a
            ``friction_angle``. Too low, a pile sags before it holds; too
            high, it shakes.
    """

    density: float = _short_values(_default_liquid_def.density)
    viscosity: float = _short_values(_default_liquid_def.viscosity)
    kinematic_viscosity: float = _short_values(_default_liquid_def.kinematicViscosity)
    cohesion: float = _short_values(_default_liquid_def.cohesion)
    adhesion: float = _short_values(_default_liquid_def.adhesion)
    friction: float = _short_values(_default_liquid_def.friction)
    friction_angle: float = _short_values(_default_liquid_def.frictionAngle)
    porosity: float = _short_values(_default_liquid_def.porosity)
    soaked_friction_angle: float = _short_values(
        _default_liquid_def.soakedFrictionAngle
    )
    wetness: float = _short_values(_default_liquid_def.wetness)
    gravity_scale: float = _short_values(_default_liquid_def.gravityScale)
    spring_stiffness: float = _short_values(_default_liquid_def.springStiffness)
    plasticity: float = _short_values(_default_liquid_def.plasticity)
    yield_ratio: float = _short_values(_default_liquid_def.yieldRatio)
    form_springs_after_spawn: bool = _short_values(
        _default_liquid_def.formSpringsAfterSpawn
    )
    category_bits: int = _short_values(_default_liquid_def.categoryBits)
    mask_bits: int = _short_values(_default_liquid_def.maskBits)
    stiffness: float = _short_values(_default_tuning.stiffness)
    near_stiffness: float = _short_values(_default_tuning.nearStiffness)
    tensile_pressure: float = _short_values(_default_tuning.tensilePressure)
    quadratic_viscosity: float = _short_values(_default_tuning.quadraticViscosity)
    buoyancy_assist: float = _short_values(_default_tuning.buoyancyAssist)
    added_mass: float = _short_values(_default_tuning.addedMass)
    adaptive_ratio: float = _short_values(_default_tuning.adaptiveRatio)
    adaptive_speed: float = _short_values(_default_tuning.adaptiveSpeed)
    adaptive_tolerance: float = _short_values(_default_tuning.adaptiveTolerance)
    adaptive_limit: float = _short_values(_default_tuning.adaptiveLimit)
    adaptive_rate: float = _short_values(_default_tuning.adaptiveRate)
    spawn_spacing: float = _short_values(_default_tuning.spawnSpacing)
    shear_stiffness: float = _short_values(_default_tuning.shearStiffness)

    _c_struct = "b2LiquidDef"
    _table = {
        "density": _f("float", "kg/m²", NON_NEGATIVE, c="density"),
        "viscosity": _f("float", range=NON_NEGATIVE, c="viscosity"),
        "kinematic_viscosity": _f(
            "float", "m²/s", NON_NEGATIVE, c="kinematicViscosity"
        ),
        "cohesion": _f("float", range=NON_NEGATIVE, c="cohesion"),
        "adhesion": _f("float", range=NON_NEGATIVE, c="adhesion"),
        "friction": _f("float", range=(0.0, 1.0), c="friction"),
        "friction_angle": _f("float", "rad", _BELOW_UPRIGHT, c="frictionAngle"),
        "porosity": _f("float", range=(0.0, 1.0), c="porosity"),
        "soaked_friction_angle": _f(
            "float", "rad", _BELOW_UPRIGHT, c="soakedFrictionAngle"
        ),
        "wetness": _f("float", range=(0.0, 1.0), c="wetness"),
        "gravity_scale": _f("float", c="gravityScale"),
        "spring_stiffness": _f("float", "1/s²", NON_NEGATIVE, c="springStiffness"),
        "plasticity": _f("float", "1/s", NON_NEGATIVE, c="plasticity"),
        "yield_ratio": _f("float", range=NON_NEGATIVE, c="yieldRatio"),
        "form_springs_after_spawn": _f("bool", c="formSpringsAfterSpawn"),
        "category_bits": _f("int", c="categoryBits"),
        "mask_bits": _f("int", c="maskBits"),
        "stiffness": _f("float", range=NON_NEGATIVE, c="tuning.stiffness"),
        "near_stiffness": _f("float", range=NON_NEGATIVE, c="tuning.nearStiffness"),
        "tensile_pressure": _f("float", range=(0.0, 1.0), c="tuning.tensilePressure"),
        "quadratic_viscosity": _f(
            "float", range=NON_NEGATIVE, c="tuning.quadraticViscosity"
        ),
        "buoyancy_assist": _f("float", range=NON_NEGATIVE, c="tuning.buoyancyAssist"),
        "added_mass": _f("float", range=(0.0, 1.0), c="tuning.addedMass"),
        "adaptive_ratio": _f(
            "float", range=(1.0, float("inf")), c="tuning.adaptiveRatio"
        ),
        "adaptive_speed": _f("float", "m/s", NON_NEGATIVE, c="tuning.adaptiveSpeed"),
        "adaptive_tolerance": _f(
            "float", range=(0.0, 1.0), c="tuning.adaptiveTolerance"
        ),
        "adaptive_limit": _f(
            "float", range=(1.0, float("inf")), c="tuning.adaptiveLimit"
        ),
        "adaptive_rate": _f("float", "1/s", NON_NEGATIVE, c="tuning.adaptiveRate"),
        "spawn_spacing": _f("float", range=NON_NEGATIVE, c="tuning.spawnSpacing"),
        "shear_stiffness": _f("float", range=NON_NEGATIVE, c="tuning.shearStiffness"),
    }

    @property
    def b2LiquidDef(self) -> Any:
        """This definition as fluidfun's C structure."""
        return _to_c(self, lib.b2DefaultLiquidDef())

    @classmethod
    def from_b2LiquidDef(cls, liquid_def: Any) -> "LiquidDef":
        """Build one from fluidfun's C structure."""
        return _from_c(cls, liquid_def)

    @classmethod
    def oil(cls) -> "LiquidDef":
        """Lighter than water, so it floats on it."""
        return cls.from_b2LiquidDef(_PRESETS["oil"]())

    @classmethod
    def honey(cls) -> "LiquidDef":
        """Heavier than water, thick and slow: it pours as one thread, folds
        where it lands and then levels out slowly. Its sizes are uniform, so
        a large pool of it costs more than one of water."""
        return cls.from_b2LiquidDef(_PRESETS["honey"]())

    @classmethod
    def mercury(cls) -> "LiquidDef":
        """13.6 times as dense as water, and it beads up."""
        return cls.from_b2LiquidDef(_PRESETS["mercury"]())

    @classmethod
    def slime(cls) -> "LiquidDef":
        """Thick, sticky and slow."""
        return cls.from_b2LiquidDef(_PRESETS["slime"]())

    @classmethod
    def jelly(cls) -> "LiquidDef":
        """Springs back to the shape it was spawned in, with uniform sizes."""
        return cls.from_b2LiquidDef(_PRESETS["jelly"]())

    @classmethod
    def dough(cls) -> "LiquidDef":
        """Gives way when pushed and keeps its new shape."""
        return cls.from_b2LiquidDef(_PRESETS["dough"]())

    @classmethod
    def sand(cls) -> "LiquidDef":
        """Dry sand: it piles up, carries bodies heavier than itself and flows
        when tipped. A ``cohesion`` of 0.1 makes it damp."""
        return cls.from_b2LiquidDef(_PRESETS["sand"]())


_default_emitter_def = lib.b2DefaultEmitterDef()


@dataclass(repr=False, eq=False)
class EmitterDef(DefData):
    """A mouth liquid comes out of, fluidfun's ``b2EmitterDef``.

    The default is a mouth fixed in the world from the origin to one metre
    along x, emitting nothing until given a velocity.

    Attributes:
        body: The body the mouth rides, or None for one fixed in the world.
            With a body, the points and velocity are in its frame, so the
            mouth moves and turns with it, and the liquid leaves with the
            body's own velocity added. The emitter ends when its body is
            destroyed.
        point1: One end of the mouth; liquid comes out across the segment.
        point2: The other end.
        velocity: Velocity of the liquid as it leaves, relative to the
            mouth. Only the part across the mouth carries liquid out: the
            flow is that speed times the mouth's length.
        enabled: An emitter not enabled adds nothing and keeps its place in
            the stream.
        area: The liquid it has left to pour, as area at rest in m². It falls
            as the emitter pours, which stops when less than a particle is
            left. The default, C's ``FLT_MAX``, never runs out. See
            :attr:`Emitter.area` for a pump.
    """

    body: Optional[Body] = None
    point1: VectorLike = Vec2.from_b2Vec2(_default_emitter_def.point1)
    point2: VectorLike = Vec2.from_b2Vec2(_default_emitter_def.point2)
    velocity: VectorLike = Vec2.from_b2Vec2(_default_emitter_def.velocity)
    enabled: bool = _default_emitter_def.enabled
    area: float = _short_values(_default_emitter_def.area)

    _c_struct = "b2EmitterDef"
    _table = {
        "body": _f("body", live=None, c="bodyId"),
        "point1": _f("vec2", "m", c="point1"),
        "point2": _f("vec2", "m", c="point2"),
        "velocity": _f("vec2", "m/s", c="velocity"),
        "enabled": _f("bool", c="enabled"),
        "area": _f("float", "m²", NON_NEGATIVE, c="area"),
    }

    def __post_init__(self) -> None:
        self.point1 = Vec2(self.point1)
        self.point2 = Vec2(self.point2)
        self.velocity = Vec2(self.velocity)

    @property
    def b2EmitterDef(self) -> Any:
        """This definition as fluidfun's C structure."""
        emitter_def = lib.b2DefaultEmitterDef()
        if self.body is not None:
            emitter_def.bodyId = self.body._body_id
        emitter_def.point1 = _pos(self.point1)
        emitter_def.point2 = _pos(self.point2)
        emitter_def.velocity = _vec(self.velocity)
        emitter_def.enabled = bool(self.enabled)
        emitter_def.area = float(self.area)
        return emitter_def


# -- what a fluid reports --------------------------------------------------------------

#: Typecodes for array.array, by C element size.
_FLOAT_CODES = {4: "f", 8: "d"}
_INT_CODES = {4: "i", 8: "q"}


def _empty(code: str) -> "array.array[Any]":
    return array.array(code)


@dataclass
class FluidParticles:
    """Every particle of a fluid, copied out of it by
    :meth:`Fluid.read_particles`.

    Each array holds one value per particle, at the same index in every
    array, except for those that hold two: ``positions``, x and y in turn, and
    ``shear_stresses``. Some are empty in a fluid with nothing to put in
    them, such as ``wetness`` in one without sand. Particles
    change order every step, so an index names a particle only in one read;
    ``ids`` follow a particle across steps.

    The arrays are ``array.array``\\ s, which ``numpy.frombuffer`` reads
    without copying, e.g. ``numpy.frombuffer(p.positions,
    numpy.float32).reshape(-1, 2)``.

    Attributes:
        count: How many particles there are.
        positions: World positions, x and y in turn: 32-bit floats, or 64-bit
            when Box2D is built for large worlds.
        velocities_x: Velocities along x.
        velocities_y: Velocities along y, kept apart as the solver keeps them.
        sizes: Each particle's spacing, a length: the fluid's
            :attr:`~Fluid.particle_spacing` at the finest size, more for
            coarser ones. Mass grows with its square.
        liquids: The liquid of each, as :attr:`Liquid.index` numbers them.
        densities: Kernel density from the last substep, in units of
            ``rest_density``.
        ids: A number for each particle, unique within the fluid and kept
            for as long as the particle lasts.
        asleep: Nonzero for each particle that is asleep, which holds still
            and reads a velocity of zero.
        wetness: How wet each particle is, from 0 to 1. For sand with
            :attr:`LiquidDef.porosity` it is how full it is; for liquid
            soaking into sand, how much of the particle has gone, which its
            size does not show. Empty while no liquid of the fluid has been
            sand.
        springs_formed: Nonzero for each particle that has formed its springs,
            which it does in its first substep. Empty while no liquid of the
            fluid has had any.
        shear_stresses: The shear stress each particle of sand holds, which
            keeps a slope up, two values each: half of what the push along x
            is over that along y, and the shear between them. Zero for other
            liquids, and empty while none has been sand.
        rest_density: Kernel density of liquid at rest.
    """

    count: int = 0
    positions: "array.array[float]" = dataclasses.field(
        default_factory=lambda: _empty(_FLOAT_CODES[ffi.sizeof("b2Pos") // 2])
    )
    velocities_x: "array.array[float]" = dataclasses.field(
        default_factory=lambda: _empty("f")
    )
    velocities_y: "array.array[float]" = dataclasses.field(
        default_factory=lambda: _empty("f")
    )
    sizes: "array.array[float]" = dataclasses.field(default_factory=lambda: _empty("f"))
    liquids: "array.array[int]" = dataclasses.field(default_factory=lambda: _empty("B"))
    densities: "array.array[float]" = dataclasses.field(
        default_factory=lambda: _empty("f")
    )
    ids: "array.array[int]" = dataclasses.field(
        default_factory=lambda: _empty(_INT_CODES[ffi.sizeof("int")])
    )
    asleep: "array.array[int]" = dataclasses.field(default_factory=lambda: _empty("B"))
    wetness: "array.array[float]" = dataclasses.field(
        default_factory=lambda: _empty("f")
    )
    rest_density: float = 0.0
    springs_formed: "array.array[int]" = dataclasses.field(
        default_factory=lambda: _empty("B")
    )
    shear_stresses: "array.array[float]" = dataclasses.field(
        default_factory=lambda: _empty("f")
    )

    def of_liquid(self, index: int) -> "FluidParticles":
        """The particles of the liquid ``liquids`` numbers ``index``, as a
        FluidParticles of their own, for :meth:`Liquid.spawn_particles`. It
        needs ``liquids``; an array that is empty here is empty there."""
        if len(self.liquids) != self.count:
            raise ValueError("these particles were read without their liquids")
        mask = [each == index for each in self.liquids]
        made = FluidParticles(count=sum(mask), rest_density=self.rest_density)
        for name, _, per in _PARTICLE_ARRAYS:
            values = getattr(self, name)
            wanted = mask if per == 1 else [each for each in mask for _ in range(per)]
            setattr(made, name, array.array(values.typecode, compress(values, wanted)))
        return made

    def position(self, index: int) -> Vec2:
        """The position of the particle at ``index``, as a :class:`.Vec2`."""
        if not 0 <= index < self.count:
            raise IndexError(f"particle index {index} out of range 0..{self.count}")
        return Vec2(self.positions[2 * index], self.positions[2 * index + 1])

    def velocity(self, index: int) -> Vec2:
        """The velocity of the particle at ``index``, as a :class:`.Vec2`."""
        if not 0 <= index < self.count:
            raise IndexError(f"particle index {index} out of range 0..{self.count}")
        return Vec2(self.velocities_x[index], self.velocities_y[index])


#: Each FluidParticles array, with the b2FluidParticles field it is copied
#: from and how many values a particle has in it.
_PARTICLE_ARRAYS = (
    ("positions", "positions", 2),
    ("velocities_x", "velocitiesX", 1),
    ("velocities_y", "velocitiesY", 1),
    ("sizes", "sizes", 1),
    ("liquids", "liquids", 1),
    ("densities", "densities", 1),
    ("ids", "ids", 1),
    ("asleep", "asleep", 1),
    ("wetness", "wetness", 1),
    ("springs_formed", "springsFormed", 1),
    ("shear_stresses", "shearStresses", 2),
)

#: Those a spawn takes besides the positions: b2ParticleSpawnDef names them
#: the same.
_SPAWN_ARRAYS = tuple(
    row
    for row in _PARTICLE_ARRAYS
    if row[0] not in ("positions", "liquids", "densities", "asleep")
)

#: The arrays read_particles can be asked for.
PARTICLE_FIELDS = tuple(name for name, _, _ in _PARTICLE_ARRAYS)


def _numbers(particles: FluidParticles, name: str) -> memoryview:
    """An array of ``particles``, once it is sure to be what C will read it as."""
    view = memoryview(getattr(particles, name))
    like = getattr(_NO_PARTICLES, name)
    real = view.format in ("f", "d")
    if view.itemsize != like.itemsize or real != (like.typecode in "fd"):
        raise TypeError(
            f"{name} holds {view.format!r} values, not {like.typecode!r} ones"
        )
    return view.cast("B").cast(like.typecode)


_NO_PARTICLES = FluidParticles()


@dataclass
class FluidSprings:
    """Every spring of a fluid's elastic liquids, copied out of it by
    :meth:`Fluid.read_springs`.

    Each array holds one value per spring, at the same index.

    Attributes:
        ids_a: The particle at one end, by its number in
            :attr:`FluidParticles.ids`. A spring outlasts a particle that was
            removed until the next step, so it may be of none.
        ids_b: The particle at the other end. Which is which means nothing.
        rest_lengths: The length each spring pulls its ends back to.
    """

    ids_a: "array.array[int]" = dataclasses.field(
        default_factory=lambda: _empty(_INT_CODES[ffi.sizeof("int")])
    )
    ids_b: "array.array[int]" = dataclasses.field(
        default_factory=lambda: _empty(_INT_CODES[ffi.sizeof("int")])
    )
    rest_lengths: "array.array[float]" = dataclasses.field(
        default_factory=lambda: _empty("f")
    )

    @property
    def count(self) -> int:
        """How many springs there are."""
        return len(self.ids_a)

    @classmethod
    def _unpacked(cls, packed: bytes) -> "FluidSprings":
        """The springs in C's records: two ids and a rest length each."""
        made = cls()
        ids = array.array(made.ids_a.typecode, packed)
        made.ids_a, made.ids_b = ids[0::3], ids[1::3]
        made.rest_lengths = array.array("f", packed)[2::3]
        return made

    def _packed(self) -> bytes:
        """These springs as C's records."""
        if not self.count == len(self.ids_b) == len(self.rest_lengths):
            raise ValueError("the springs' arrays are not all of one length")
        lengths = array.array("f", bytes(ffi.sizeof("b2FluidSpring") * self.count))
        lengths[2::3] = array.array("f", self.rest_lengths)
        packed = array.array(_INT_CODES[ffi.sizeof("int")], lengths.tobytes())
        packed[0::3] = array.array(packed.typecode, self.ids_a)
        packed[1::3] = array.array(packed.typecode, self.ids_b)
        return packed.tobytes()


def _copy_into(target: "array.array[Any]", source: Any, length: int) -> None:
    """Make ``target`` the ``length`` values at ``source``, in the memory it
    has if that is enough."""
    if length == 0 or source == ffi.NULL:
        del target[:]
        return
    if len(target) > length:
        del target[length:]
    elif len(target) < length:
        target.frombytes(bytes(target.itemsize * (length - len(target))))
    ffi.memmove(ffi.from_buffer(target), source, length * target.itemsize)


@dataclass
class FluidSurfacePart:
    """One liquid's part of a :class:`FluidSurface`.

    Attributes:
        liquid: The liquid.
        first_vertex: The first corner of its triangles.
        vertex_count: How many corners they have, three each.
        first_loop: Its first outline.
        loop_count: How many outlines it has.
    """

    liquid: "Liquid"
    first_vertex: int
    vertex_count: int
    first_loop: int
    loop_count: int


@dataclass
class FluidSurface:
    """The liquids as filled shapes, copied out of the fluid by
    :meth:`Fluid.build_surface`.

    The arrays are ``array.array``\\ s that Python owns, points as x and y in
    turn, relative to the origin asked for: ``numpy.frombuffer(s.vertices,
    numpy.float32).reshape(-1, 2)`` sees them without copying.

    Attributes:
        parts: Each liquid that has any surface, by :attr:`Liquid.index`.
        vertices: The corners of every liquid's triangles, three each,
            counter-clockwise.
        loops: The outlines: for each its first point and how many it has, in
            turn. See :meth:`outline`.
        points: The outlines' points.
        cell_size: The side of the grid's cells it was cut along.
    """

    parts: list[FluidSurfacePart] = dataclasses.field(default_factory=list)
    vertices: "array.array[float]" = dataclasses.field(
        default_factory=lambda: _empty("f")
    )
    loops: "array.array[int]" = dataclasses.field(
        default_factory=lambda: _empty(_INT_CODES[ffi.sizeof("int")])
    )
    points: "array.array[float]" = dataclasses.field(
        default_factory=lambda: _empty("f")
    )
    cell_size: float = 0.0

    @property
    def vertex_count(self) -> int:
        """How many corners the triangles have, over every liquid."""
        return len(self.vertices) // 2

    @property
    def loop_count(self) -> int:
        """How many outlines there are, over every liquid."""
        return len(self.loops) // 2

    def outline(self, index: int) -> list[Vec2]:
        """The points of the outline at ``index``, which closes from the last
        to the first. The liquid is on its left: it goes counter-clockwise
        around liquid, and clockwise around a hole in it."""
        if not 0 <= index < self.loop_count:
            raise IndexError(f"outline {index} out of range 0..{self.loop_count}")
        first, count = self.loops[2 * index], self.loops[2 * index + 1]
        xy = self.points[2 * first : 2 * (first + count)]
        return [Vec2(x, y) for x, y in zip(xy[::2], xy[1::2])]


@dataclass
class FluidBodyState:
    """What the liquid did to a body over the last step, fluidfun's
    ``b2FluidBodyState``. Good until the next step.

    Only bodies the solver moves feel the liquid: dynamic bodies, and awake
    kinematic ones. Static and sleeping kinematic bodies read as not in
    liquid, with everything zero.

    Attributes:
        in_liquid: Whether liquid that collides with the body's shapes has
            been within reach of it. It turns true in the step liquid comes
            in reach and false in the step none is left.
        submerged: Share of the body's area under the liquid's surface, 0 to
            1, averaged over the substeps. Zero without gravity unless liquid
            is all round.
        force: The liquid's push on the body over the last step, as a force.
        torque: That push's turning effect about the centre of mass.
        liquid: The liquid most of what is in reach of the body is, or None
            if it has not been in liquid.
    """

    in_liquid: bool = False
    submerged: float = 0.0
    force: Vec2 = dataclasses.field(default_factory=lambda: Vec2(0, 0))
    torque: float = 0.0
    liquid: Optional["Liquid"] = None


@dataclass
class FluidBodyEvent:
    """A body came into liquid (``begin``) or left it, in the last step.

    ``body`` is None once the body has been destroyed, which also ends it.
    ``liquid`` is the liquid most of what is in reach is, for a begin, and
    None for an end.
    """

    body: Optional["Body"]
    begin: bool
    liquid: Optional["Liquid"] = None


@dataclass
class FluidSensorEvent:
    """A sensor shape began to hold a liquid (``begin``) or holds none of it
    after the last step. Each liquid begins and ends by itself.

    ``sensor`` is None once the shape has been destroyed, and ``liquid`` once
    the liquid has, either of which also ends it.
    """

    sensor: Optional["Shape"]
    begin: bool
    liquid: Optional["Liquid"] = None


@dataclass
class FluidEvents:
    """What changed with the liquid in the last step. See
    :meth:`Fluid.get_events`."""

    body_begin: list[FluidBodyEvent]
    body_end: list[FluidBodyEvent]
    sensor_begin: list[FluidSensorEvent]
    sensor_end: list[FluidSensorEvent]


@dataclass
class FluidAmount:
    """An amount of liquid, fluidfun's ``b2FluidAmount``.

    Attributes:
        count: Particles.
        area: The area they fill at rest, in square metres: 0.866 s² for a
            particle of size s.
        mass: That area times each particle's liquid's density.
    """

    count: int = 0
    area: float = 0.0
    mass: float = 0.0


@dataclass
class FluidProfile:
    """How long the fluid's last step took, in milliseconds, fluidfun's
    ``b2FluidProfile``.

    Attributes:
        prepare: Before the substeps: spawns, emitters, gathering shapes.
        sort: Sorting particles into the grid.
        density: Density relaxation and viscosity.
        collide: Collision with shapes and the velocity update.
        sleep: Deciding what sleeps and wakes.
        sizes: Measuring the liquid and changing sizes, zero in steps that do
            neither (:attr:`FluidDef.adaptive_steps`).
        measure: The part of ``sizes`` spent measuring depth and flow.
        total: The fluid's whole step.
        size_changes: Splits, merges and mass shares at the end of the step.
    """

    prepare: float = 0.0
    sort: float = 0.0
    density: float = 0.0
    collide: float = 0.0
    sleep: float = 0.0
    sizes: float = 0.0
    measure: float = 0.0
    total: float = 0.0
    size_changes: int = 0

    @classmethod
    def from_b2FluidProfile(cls, profile: Any) -> "FluidProfile":
        """Build one from fluidfun's C structure."""
        return cls(
            prepare=profile.prepare,
            sort=profile.sort,
            density=profile.density,
            collide=profile.collide,
            sleep=profile.sleep,
            sizes=profile.sizes,
            measure=profile.measure,
            total=profile.total,
            size_changes=profile.sizeChanges,
        )


# -- the fluid and its liquids ---------------------------------------------------------


def _pos(value: VectorLike) -> Any:
    """``value`` as a ``b2Pos``, which is a ``b2Vec2`` unless Box2D is built
    for large worlds."""
    x, y = Vec2(value)
    return ffi.new("b2Pos*", (x, y))[0]


def _vec(value: VectorLike) -> Any:
    return Vec2(value).b2Vec2[0]


def _region(region: Region) -> Any:
    """``region`` as fluidfun's ``b2FluidRegion``."""
    if isinstance(region, AABB):
        return lib.b2MakeBoxRegion(_pos(region.lower), _pos(region.upper))
    if isinstance(region, Shape):
        return lib.b2MakeShapeRegion(region._shape_id)
    if isinstance(region, ShapeProxy):
        return lib.b2MakeProxyRegion(_pos((0, 0)), region.b2ShapeProxy)
    raise TypeError(
        f"a region is an AABB, a Shape or a ShapeProxy, not {type(region).__name__}"
    )


def _placed(polygon: Any, origin: VectorLike, rotation: Union[Rot, float]) -> Any:
    """A polygon and where it is, as the spawn and its preview take them."""
    rot = rotation if isinstance(rotation, Rot) else Rot(rotation)
    return _pos(origin), rot.b2Rot[0], ffi.new("b2Polygon*", polygon.b2Polygon)


def _liquid_id(liquid: Optional["Liquid"]) -> Any:
    """A liquid's id, or the null id for every liquid."""
    if liquid is None:
        return ffi.new("b2LiquidId*")[0]
    return liquid._liquid_id


class Fluid(FixedAttributes):
    """A world's fluid, which holds its liquids. Made by
    :meth:`.World.create_fluid`; a world has at most one.

    Every liquid in it shares its particle spacing and grid. Destroying the
    fluid, or its world, removes every particle and liquid in it.
    """

    #: Any Python object the application wants kept with this fluid.
    user_data = None

    _fluid_id = IdRef(lib.b2Fluid_IsValid, "fluid")

    def __init__(self, world: "World", fluid_id: Any) -> None:
        """Wrap a fluid Box2D has made. Use :meth:`.World.create_fluid`.

        A subclass named in the world's class map is made with these same
        arguments, and passes them on to this.
        """
        self._world = world
        join_world(self, world)
        self._fluid_id = fluid_id
        self._liquids = _IdTable("liquid")
        world._fluid = self

    @property
    def world(self) -> "World":
        """The world this fluid belongs to."""
        return self._world

    @property
    def is_valid(self) -> bool:
        """Whether this fluid still exists."""
        return is_live(self, "_fluid_id", lib.b2Fluid_IsValid)

    def destroy(self) -> None:
        """Remove this fluid and every liquid and particle in it.

        Destroying a fluid already gone does nothing. Its emitters, then its
        liquids, then the fluid are reported to
        :meth:`.World.object_destroyed`.

        Raises:
            RuntimeError: If called from a world callback during a step.
        """
        raw = raw_id(self, "_fluid_id")
        if raw is None:
            return
        self._world._destroy(self, "fluid", lambda: lib.b2DestroyFluid(raw))

    adaptive_depth: B2Accessor[float, float] = b2_float(
        lib.b2Fluid_GetAdaptiveDepth,
        lib.b2Fluid_SetAdaptiveDepth,
        doc="How far from anything not liquid particles reach the coarsest "
        "size, as :attr:`FluidDef.adaptive_depth`. Takes effect at the next step.",
    )

    adaptive_full_box: B2Accessor[float, float] = b2_float(
        lib.b2Fluid_GetAdaptiveFullBox,
        lib.b2Fluid_SetAdaptiveFullBox,
        doc="How full a box has to be to count as full, as "
        ":attr:`FluidDef.adaptive_full_box`. Takes effect at the next step.",
    )

    adaptive_steps: B2Accessor[int, int] = b2_int(
        lib.b2Fluid_GetAdaptiveSteps,
        lib.b2Fluid_SetAdaptiveSteps,
        doc="Steps from one change of the particles' sizes to the next, as "
        ":attr:`FluidDef.adaptive_steps`. Takes effect at the next step.",
    )

    search_sub_steps: B2Accessor[int, int] = b2_int(
        lib.b2Fluid_GetSearchSubSteps,
        lib.b2Fluid_SetSearchSubSteps,
        doc="Substeps from one search for neighbours to the next, as "
        ":attr:`FluidDef.search_sub_steps`. Takes effect at the next step.",
    )

    enable_sleep: B2Accessor[bool, bool] = b2_bool(
        lib.b2Fluid_IsSleepEnabled,
        lib.b2Fluid_EnableSleep,
        doc="Whether still liquid may fall asleep. Turning it off wakes every "
        "particle. Particles sleep only while the world's sleep is on too.",
    )

    max_capacity: B2Accessor[int, int] = b2_int(
        lib.b2Fluid_GetMaxCapacity,
        lib.b2Fluid_SetMaxCapacity,
        doc="The most particles the fluid will grow to hold. It cannot go "
        "below the room the fluid already has.",
    )

    particle_spacing: B2Accessor[float, float] = b2_float(
        lib.b2Fluid_GetParticleSpacing,
        doc="The spacing the fluid was made with, :attr:`FluidDef.particle_spacing`.",
    )

    capacity: B2Accessor[int, int] = b2_int(
        lib.b2Fluid_GetCapacity,
        doc="How many particles the fluid has room for now. It doubles as "
        "needed, up to :attr:`max_capacity`.",
    )

    particle_count: B2Accessor[int, int] = b2_int(
        lib.b2Fluid_GetParticleCount,
        doc="How many particles the fluid holds, over all its liquids.",
    )

    liquid_count: B2Accessor[int, int] = b2_int(
        lib.b2Fluid_GetLiquidCount,
        doc="How many liquids the fluid holds.",
    )

    change_count: B2Accessor[int, int] = b2_int(
        lib.b2Fluid_GetChangeCount,
        doc="A number that goes up whenever a particle may have moved, changed "
        "size or wetness, come or gone, and stays the same while all the liquid "
        "sleeps. While it is what it was, what was last read or drawn still "
        "holds. Compare it only with others of the same world.",
    )

    @property
    def liquids(self) -> list["Liquid"]:
        """The fluid's liquids, in the order they were made."""
        _ = self._fluid_id  # raises once the fluid is gone
        return list(self._liquids.values())

    def create_liquid(
        self, liquid_def: Optional[LiquidDef] = None, **fields: Any
    ) -> "Liquid":
        """Add a liquid. The fluid starts with none.

        This wakes all the fluid's liquid, as do destroying a liquid and
        changing its settings. In a large world that is mostly asleep, make
        every liquid at the start: one without particles costs next to
        nothing.

        Args:
            liquid_def: Its settings; water when not given.
            **fields: :class:`LiquidDef` fields, set over ``liquid_def``.

        Raises:
            ValueError: If the fluid already holds :data:`MAX_LIQUIDS`.
            InvalidInputError: If a setting is out of range.
            RuntimeError: If called from a world callback during a step.

        Example:
            >>> from fluidfun import World
            >>> fluid = World().create_fluid()
            >>> syrup = fluid.create_liquid(viscosity=2.0)
            >>> syrup.to_def().viscosity
            2.0
        """
        if liquid_def is None:
            liquid_def = LiquidDef()
        if fields:
            liquid_def = dataclasses.replace(liquid_def, **fields)
        world = self._world
        world._refuse_while_locked("liquid", "create")
        world._refuse_dying(self)
        c_def = ffi.new("b2LiquidDef*", liquid_def.b2LiquidDef)
        liquid_id = lib.b2CreateLiquid(self._fluid_id, c_def)
        if liquid_id.index1 == 0:  # b2_nullLiquidId
            raise ValueError(f"a fluid holds at most {MAX_LIQUIDS} liquids")
        try:
            return world._make(Liquid, self, liquid_id)
        except BaseException:
            # A class whose __init__ raised before wrapping it: Box2D would
            # keep a liquid nothing can reach.
            if self._liquids.find(liquid_id) is None:
                lib.b2DestroyLiquid(liquid_id)
            raise

    def liquid_of(self, index: int) -> Optional["Liquid"]:
        """The liquid :attr:`FluidParticles.liquids` numbers ``index``, or
        None if no liquid has it."""
        for liquid in self.liquids:
            if liquid.index == index:
                return liquid
        return None

    def read_particles(
        self,
        out: Optional[FluidParticles] = None,
        fields: Optional[tuple[str, ...]] = None,
    ) -> FluidParticles:
        """Every particle, copied out of the fluid into arrays Python owns.

        The copy is made in C, array by array, as soon as the fluid hands its
        arrays over, so the result stays as it was however the fluid changes.

        Args:
            out: A :class:`FluidParticles` to copy into, whose arrays are
                resized and reused rather than made anew: what a renderer
                reading every frame wants.
            fields: The arrays to copy, from :data:`PARTICLE_FIELDS`; all of
                them when not given. Arrays left out are emptied.

        Returns:
            FluidParticles: ``out``, or a new one.

        Raises:
            ValueError: For a field name that is not one.
        """
        wanted = PARTICLE_FIELDS if fields is None else tuple(fields)
        unknown = set(wanted) - set(PARTICLE_FIELDS)
        if unknown:
            raise ValueError(
                f"no particle fields {sorted(unknown)}; they are {PARTICLE_FIELDS}"
            )
        result = out if out is not None else FluidParticles()
        particles = lib.b2Fluid_GetParticles(self._fluid_id)
        count = particles.count
        result.count = count
        result.rest_density = particles.restDensity
        for name, c_name, per in _PARTICLE_ARRAYS:
            target = getattr(result, name)
            # Null for what no liquid of the fluid has had, as wetness.
            source = getattr(particles, c_name)
            _copy_into(target, source, count * per if name in wanted else 0)
        return result

    def read_springs(self) -> FluidSprings:
        """Every spring of the fluid's elastic liquids, copied out of it.

        With :meth:`read_particles` it is all such a liquid needs to be made
        again by :meth:`Liquid.spawn_particles`.
        """
        springs = lib.b2Fluid_GetSprings(self._fluid_id)
        if springs.count == 0:
            return FluidSprings()
        size = springs.count * ffi.sizeof("b2FluidSpring")
        return FluidSprings._unpacked(ffi.buffer(springs.springs, size)[:])

    # -- drawing -------------------------------------------------------------------

    def write_draw_particles(
        self,
        buffer: Any,
        *,
        origin: VectorLike = (0, 0),
        view: Optional[AABB] = None,
        liquids: Optional[Iterable["Liquid"]] = None,
        full_speed: Optional[float] = None,
    ) -> int:
        """Write what drawing each particle needs into ``buffer``, as packed
        records ready for the GPU.

        Each is a :data:`~fluidfun.records.DRAW_PARTICLE_RECORD`, 16 bytes: an
        instance of a quad, or a point. Sand looks best drawn this way, grain
        by grain; for liquid as a smooth shape see :meth:`build_surface`.

        Args:
            buffer: Anything writable with the buffer protocol: a
                ``bytearray``, a mapped GPU buffer, a numpy array of
                ``np.dtype(DRAW_PARTICLE_RECORD.numpy)``.
            origin: The point of the world that positions are relative to,
                such as the camera's in a large world.
            view: The part of the world to draw, relative to ``origin``;
                everything when None.
            liquids: The liquids to draw; every one when None, and none if
                it is empty.
            full_speed: The speed that is 255 in a record's ``speed``, 8 m/s
                when None.

        Returns:
            int: How many records were written, in no order to rely on. The
            particles that do not fit are left out: room for
            :attr:`particle_count` is always enough.

        Raises:
            InvalidInputError: If ``view`` is not a valid box, or
                ``full_speed`` is not above zero.
            BufferError: If ``buffer`` is read-only.
            ValueError: If ``buffer`` is not contiguous, or one of ``liquids``
                belongs to another fluid.

        Example:
            >>> import struct
            >>> from fluidfun import DRAW_PARTICLE_RECORD, World
            >>> fluid = World().create_fluid()
            >>> _ = fluid.create_liquid().spawn_box((0, 0), (1, 1))
            >>> buffer = bytearray(DRAW_PARTICLE_RECORD.itemsize * fluid.particle_count)
            >>> fluid.write_draw_particles(buffer) == fluid.particle_count
            True
            >>> record = struct.unpack_from(DRAW_PARTICLE_RECORD.struct, buffer)
            >>> x, y, size, liquid, wetness, speed, grain = record
            >>> liquid, wetness, speed
            (0, 0, 0)
        """
        fluid_id = self._fluid_id
        draw_def = ffi.new("b2FluidDrawDef*", lib.b2DefaultFluidDrawDef())
        ids = self._choose(draw_def, origin, view, liquids)
        if full_speed is not None:
            draw_def.fullSpeed = full_speed
        with writable(buffer) as room:
            capacity = len(room) // DRAW_PARTICLE_RECORD.itemsize
            if ids is not None and len(ids) == 0:
                capacity = 0  # C would take no liquids for every liquid
            records = ffi.cast("b2FluidDrawParticle*", room)
            return lib.b2Fluid_GetDrawParticles(fluid_id, draw_def, records, capacity)

    def build_surface(
        self,
        out: Optional[FluidSurface] = None,
        *,
        origin: VectorLike = (0, 0),
        view: Optional[AABB] = None,
        liquids: Optional[Iterable["Liquid"]] = None,
        cell_size: Optional[float] = None,
        threshold: Optional[float] = None,
        triangles: bool = True,
        outlines: bool = True,
    ) -> FluidSurface:
        """The liquids as they are now, joined into smooth shapes: triangles
        to fill them with, and outlines to draw a line along.

        Call it between steps, once a frame; while :attr:`change_count` stays
        the same the last one still holds. It takes time by how much liquid is
        in the view.

        Args:
            out: A :class:`FluidSurface` to copy into, reusing its arrays,
                which is what a renderer wants.
            origin: The point of the world that everything in the result is
                relative to, such as the camera's in a large world.
            view: The part of the world to draw, relative to ``origin``.
                Liquid out of reach of it is left out, which saves its time.
                Everything when None.
            liquids: The liquids to draw; every one when None, and none if
                it is empty. Those drawn together share their edges where they
                meet. Leave out sand, which looks better as grains (see
                :meth:`write_draw_particles`), and draw liquids that should
                lie over each other in a call each.
            cell_size: The side of the grid's cells it is cut along: smaller
                is smoother and takes longer, by the square of it. Half of
                :attr:`particle_spacing` when None, and never less than a
                sixteenth of that.
            threshold: How much liquid counts as inside, with 1 in the middle
                of liquid at rest. Lower is fatter and joins drops sooner.
                0.35 when None.
            triangles: Whether to work out the triangles.
            outlines: Whether to work out the outlines.

        Returns:
            FluidSurface: ``out``, or a new one.

        Raises:
            InvalidInputError: If ``view`` is not a valid box, ``cell_size``
                is negative or ``threshold`` is not above zero.
            ValueError: If one of ``liquids`` belongs to another fluid.

        Example:
            >>> from fluidfun import World
            >>> fluid = World().create_fluid()
            >>> water = fluid.create_liquid()
            >>> _ = water.spawn_box((0, 0), (1, 1))
            >>> surface = fluid.build_surface()
            >>> [part.liquid is water for part in surface.parts]
            [True]
            >>> surface.vertex_count > 0, surface.loop_count
            (True, 1)
        """
        fluid_id = self._fluid_id
        surface_def = ffi.new("b2FluidSurfaceDef*", lib.b2DefaultFluidSurfaceDef())
        ids = self._choose(surface_def, origin, view, liquids)
        if cell_size is not None:
            surface_def.cellSize = cell_size
        if threshold is not None:
            surface_def.threshold = threshold
        # C would take no liquids for every liquid. It is called all the same,
        # with nothing to work out, to check the rest.
        some = ids is None or len(ids) > 0
        surface_def.triangles = triangles and some
        surface_def.outlines = outlines and some
        surface = lib.b2Fluid_BuildSurface(fluid_id, surface_def)
        result = out if out is not None else FluidSurface()
        result.cell_size = surface.cellSize
        result.parts = (
            [
                FluidSurfacePart(
                    self._liquids.find(part.liquidId),
                    part.firstVertex,
                    part.vertexCount,
                    part.firstLoop,
                    part.loopCount,
                )
                for part in ffi.unpack(surface.parts, surface.partCount)
            ]
            if surface.partCount
            else []
        )
        _copy_into(result.vertices, surface.vertices, 2 * surface.vertexCount)
        _copy_into(result.loops, surface.loops, 2 * surface.loopCount)
        _copy_into(result.points, surface.points, 2 * surface.pointCount)
        return result

    def _choose(
        self,
        draw_def: Any,
        origin: VectorLike,
        view: Optional[AABB],
        liquids: Optional[Iterable["Liquid"]],
    ) -> Any:
        """Write what the two drawing calls share into their definition.

        Returns the array of ``liquids``' ids, None for every liquid. The
        definition only points at it, so the caller keeps it until the call
        is made."""
        draw_def.origin = _pos(origin)
        if view is not None:
            draw_def.view = view.b2AABB[0]
        if liquids is None:
            return None
        ids = []
        for liquid in liquids:
            ids.append(liquid._liquid_id)  # raises once the liquid is gone
            if liquid._fluid is not self:
                raise ValueError(f"{liquid!r} belongs to another fluid")
        array_of_ids = ffi.new("b2LiquidId[]", ids)
        draw_def.liquids = array_of_ids
        draw_def.liquidCount = len(ids)
        return array_of_ids

    # -- acting on a region ------------------------------------------------------
    #
    # Each acts once, between steps, on the particles whose centres are in the
    # region, of one liquid or of all of them, and returns how much it acted
    # on. There is no lasting force: a fan or a current is a call made before
    # every step, often on a sensor shape.

    def remove(
        self,
        region: Region,
        liquid: Optional["Liquid"] = None,
        max_area: Optional[float] = None,
    ) -> FluidAmount:
        """Remove the particles inside ``region``.

        A drain is a sensor shape emptied before every step. When there is
        more than ``max_area``, the first in the fluid's own order go, row by
        row up the y axis, up to the first particle that would take it past.
        Particles get coarser with depth, so a small ``max_area`` may take
        nothing: to drain at a rate, carry what was not taken over to the
        next step::

            owed += rate * dt
            owed -= fluid.remove(drain, max_area=owed).area

        For a pump, which puts back what it takes, see :attr:`Emitter.area`.

        Args:
            region: An :class:`.AABB`, a :class:`.Shape` (wherever it is
                now; a circle, capsule or polygon, which may be a sensor) or
                a :class:`.ShapeProxy` in world coordinates.
            liquid: Only this liquid's particles; every liquid's when None.
            max_area: At most this much liquid, as area at rest in square
                metres, and none at zero or below; all of it when None.

        Returns:
            FluidAmount: What went. The others keep their ids.

        Raises:
            InvalidInputError: If ``max_area`` is not finite.
        """
        most = _ALL if max_area is None else float(max_area)
        removed = lib.b2Fluid_Remove(
            self._fluid_id, _liquid_id(liquid), _region(region), most
        )
        return FluidAmount(removed.count, removed.area, removed.mass)

    def accelerate(
        self,
        region: Region,
        velocity_change: VectorLike,
        liquid: Optional["Liquid"] = None,
    ) -> int:
        """Add ``velocity_change`` to every particle inside ``region``.

        Called once it is an impulse; called every step with an acceleration
        times the step's time it is a steady force, such as wind. It pushes
        particles only: a body moves only through the liquid that reaches it.

        Returns:
            int: How many particles it changed.
        """
        return lib.b2Fluid_Accelerate(
            self._fluid_id, _liquid_id(liquid), _region(region), _vec(velocity_change)
        )

    def blend_velocity(
        self,
        region: Region,
        velocity: VectorLike,
        share: float,
        liquid: Optional["Liquid"] = None,
    ) -> int:
        """Move the velocity of every particle inside ``region`` toward
        ``velocity``, by ``share``: 0 changes nothing, 1 sets it.

        A share below 1 called every step is a drag toward that velocity: a
        current, or still air. The share is per call, so the same share at a
        different step time drags at a different rate.

        Returns:
            int: How many particles it changed.
        """
        return lib.b2Fluid_BlendVelocity(
            self._fluid_id,
            _liquid_id(liquid),
            _region(region),
            _vec(velocity),
            float(share),
        )

    def explode(
        self,
        position: VectorLike,
        radius: float,
        impulse_per_length: float,
        falloff: Optional[float] = None,
        mask: Optional[int] = None,
    ) -> int:
        """Throw the liquid, and only the liquid, away from ``position``.

        :meth:`.World.explode` throws the liquid as well as bodies; this
        leaves the bodies alone. Particles within ``radius`` get the full
        push, fading to nothing over ``falloff``. Liquid casts no shadow, so
        particles deep in a pool are pushed as hard as those facing the
        blast.

        Args:
            position: Centre of the explosion.
            radius: Where the push starts to fade.
            impulse_per_length: As for :meth:`.World.explode`: liquid as wide
                as the blast is thrown as hard as a body as wide would be.
            falloff: Distance the push fades over past ``radius``; Box2D's
                default when None.
            mask: Only liquids whose ``category_bits`` this includes are
                thrown; all of them when None.

        Returns:
            int: How many particles it pushed.
        """
        explosion = ffi.new("b2ExplosionDef*", lib.b2DefaultExplosionDef())
        explosion.position = _pos(position)
        explosion.radius = float(radius)
        explosion.impulsePerLength = float(impulse_per_length)
        if falloff is not None:
            explosion.falloff = float(falloff)
        if mask is not None:
            explosion.maskBits = int(mask)
        return lib.b2Fluid_Explode(self._fluid_id, explosion)

    # -- what the liquid did, and where it is --------------------------------

    def get_body_state(self, body: Body) -> FluidBodyState:
        """What the liquid did to ``body`` over the last step.

        A body that has not been near liquid, or that is gone, reads as not
        in liquid with everything zero.

        Example:
            >>> from fluidfun import World
            >>> world = World()
            >>> fluid = world.create_fluid()
            >>> _ = fluid.create_liquid().spawn_box((-1, 0), (1, 1))
            >>> ball = world.new_body().dynamic().position(0, 0.5).build()
            >>> _ = ball.add_circle(radius=0.2, density=0.5)
            >>> world.step(1 / 60, 4)
            >>> fluid.get_body_state(ball).in_liquid
            True
        """
        state = lib.b2Fluid_GetBodyState(self._fluid_id, body._body_id)
        return FluidBodyState(
            in_liquid=bool(state.inLiquid),
            submerged=state.submerged,
            force=Vec2(state.force.x, state.force.y),
            torque=state.torque,
            liquid=self._liquids.find(state.liquidId),
        )

    def get_events(self) -> FluidEvents:
        """Bodies that came into or left the liquid, and sensor shapes that
        began or stopped holding any, in the last step.

        A body comes into liquid once liquid is within reach of it. A sensor
        holds a liquid when a particle's centre is inside its outline, of a
        liquid it would collide with were it not a sensor. Each liquid begins
        and ends by itself, and one drop passing through does both.
        """
        events = lib.b2Fluid_GetEvents(self._fluid_id)
        world = self.world
        body = world._bodies.find
        shape = world._shapes.find
        liquid = self._liquids.find
        return FluidEvents(
            body_begin=[
                FluidBodyEvent(body(event.bodyId), True, liquid(event.liquidId))
                for event in events.bodyBeginEvents[0 : events.bodyBeginCount]
            ],
            body_end=[
                FluidBodyEvent(body(event.bodyId), False)
                for event in events.bodyEndEvents[0 : events.bodyEndCount]
            ],
            sensor_begin=[
                FluidSensorEvent(
                    shape(event.sensorShapeId), True, liquid(event.liquidId)
                )
                for event in events.sensorBeginEvents[0 : events.sensorBeginCount]
            ],
            sensor_end=[
                FluidSensorEvent(
                    shape(event.sensorShapeId), False, liquid(event.liquidId)
                )
                for event in events.sensorEndEvents[0 : events.sensorEndCount]
            ],
        )

    def get_sensor_area(
        self, sensor: Shape, liquid: Optional["Liquid"] = None
    ) -> float:
        """How much liquid the sensor shape ``sensor`` held after the last
        step, as the area it fills at rest, in square metres: of one liquid,
        or of all of them.

        Zero for a shape that is not a sensor or is far from the liquid. A
        sensor under liquid reads near its own area but not on it, and
        particles crossing its edges make it vary from step to step.
        """
        return lib.b2Fluid_GetSensorArea(
            self._fluid_id, sensor._shape_id, _liquid_id(liquid)
        )

    def measure(self, region: Region, liquid: Optional["Liquid"] = None) -> FluidAmount:
        """The liquid inside ``region`` now, of one liquid or of all of them.

        It loops over every particle. Call it between steps.
        """
        amount = lib.b2Fluid_Measure(
            self._fluid_id, _liquid_id(liquid), _region(region)
        )
        return FluidAmount(amount.count, amount.area, amount.mass)

    def get_surface_height(self, point: VectorLike) -> Optional[Vec2]:
        """The top of the liquid in the column through ``point``, along
        gravity, or None if no liquid is there.

        It is the highest particle near that line that is not spray, plus
        half its size, so over liquid on a shelf above a pool it finds the
        top of that on the shelf. With no gravity, up is +y. It loops over
        every particle. Call it between steps.
        """
        surface = ffi.new("b2Pos*")
        if not lib.b2Fluid_GetSurfaceHeight(self._fluid_id, _pos(point), surface):
            return None
        return Vec2(surface.x, surface.y)

    @property
    def profile(self) -> FluidProfile:
        """How long the fluid's last step took, part by part."""
        return FluidProfile.from_b2FluidProfile(lib.b2Fluid_GetProfile(self._fluid_id))


class Liquid(FixedAttributes):
    """One liquid of a fluid. Made by :meth:`Fluid.create_liquid`.

    Destroying it removes every particle of it. Destroying its fluid or its
    world destroys it too.
    """

    #: Any Python object the application wants kept with this liquid.
    user_data = None

    _liquid_id = IdRef(lib.b2Liquid_IsValid, "liquid")

    def __init__(self, fluid: Fluid, liquid_id: Any) -> None:
        """Wrap a liquid Box2D has made. Use :meth:`Fluid.create_liquid`.

        A subclass named in the world's class map is made with these same
        arguments, and passes them on to this.
        """
        self._fluid = fluid
        join_world(self, fluid.world)
        self._liquid_id = liquid_id
        self._emitters = _IdTable("emitter")
        fluid._liquids.add(liquid_id, self)

    @property
    def fluid(self) -> Fluid:
        """The fluid this liquid belongs to."""
        return self._fluid

    @property
    def is_valid(self) -> bool:
        """Whether this liquid still exists."""
        return is_live(self, "_liquid_id", lib.b2Liquid_IsValid)

    def destroy(self) -> None:
        """Remove this liquid and every particle of it.

        Destroying a liquid already gone does nothing. Its emitters, then
        the liquid, are reported to :meth:`.World.object_destroyed`.

        Raises:
            RuntimeError: If called from a world callback during a step.
        """
        raw = raw_id(self, "_liquid_id")
        if raw is None:
            return
        self._fluid.world._destroy(self, "liquid", lambda: lib.b2DestroyLiquid(raw))

    index: B2Accessor[int, int] = b2_int(
        lib.b2Liquid_GetIndex,
        doc="The number :attr:`FluidParticles.liquids` gives this liquid's particles.",
    )

    def to_def(self) -> LiquidDef:
        """This liquid's settings, as a :class:`LiquidDef`."""
        return LiquidDef.from_b2LiquidDef(lib.b2Liquid_GetDef(self._liquid_id))

    def set_def(self, liquid_def: LiquidDef) -> None:
        """Change this liquid's settings, between steps.

        A change of ``adaptive_ratio`` regrades liquid already there all at
        once, and a settled pool bounces for many seconds; for a clean
        change, make the liquid again. Every call wakes all the fluid's
        liquid, also with the same settings.

        Raises:
            InvalidInputError: If a setting is out of range.
        """
        c_def = ffi.new("b2LiquidDef*", liquid_def.b2LiquidDef)
        lib.b2Liquid_SetDef(self._liquid_id, c_def)

    def set_cohesion_between(self, other: "Liquid", cohesion: float) -> None:
        """Set the pull between this liquid and ``other``, in the units of
        :attr:`LiquidDef.cohesion`. It starts at zero, so liquids keep apart.

        Raises:
            InvalidInputError: If ``cohesion`` is negative or not finite.
            ValueError: If ``other`` is a liquid of another fluid.
        """
        self._same_fluid(other)
        lib.b2Liquid_SetCohesionBetween(
            self._liquid_id, other._liquid_id, float(cohesion)
        )

    def get_cohesion_between(self, other: "Liquid") -> float:
        """The pull between this liquid and ``other``, as
        :meth:`set_cohesion_between` last set it, in either order. Zero until
        it is set; with itself, the liquid's own :attr:`LiquidDef.cohesion`.

        Raises:
            ValueError: If ``other`` is a liquid of another fluid.

        Example:
            >>> from fluidfun import World
            >>> fluid = World().create_fluid()
            >>> water, oil = fluid.create_liquid(), fluid.create_liquid()
            >>> water.get_cohesion_between(oil)
            0.0
            >>> oil.set_cohesion_between(water, 0.01)
            >>> water.get_cohesion_between(oil)
            0.01
        """
        self._same_fluid(other)
        return _short_values(
            lib.b2Liquid_GetCohesionBetween(self._liquid_id, other._liquid_id)
        )

    def set_soaking(self, liquid: "Liquid", speed: float) -> None:
        """Let ``liquid`` soak into this one, which is sand with
        :attr:`LiquidDef.porosity`.

        ``speed`` is how fast it sinks through the sand, in metres per second:
        1 suits water. It starts at zero, which keeps the liquid out. Sand
        gets heavier by what it takes in, and does not give it back. The two
        have to collide, and sand does not soak into sand.

        Raises:
            InvalidInputError: If ``speed`` is negative or not finite.
            ValueError: If ``liquid`` is a liquid of another fluid.

        Example:
            >>> from fluidfun import LiquidDef, World
            >>> fluid = World().create_fluid()
            >>> water = fluid.create_liquid()
            >>> sand = fluid.create_liquid(LiquidDef.sand(), porosity=0.4)
            >>> sand.set_soaking(water, 1.0)
            >>> sand.get_soaking(water)
            1.0
        """
        self._same_fluid(liquid)
        lib.b2Liquid_SetSoaking(self._liquid_id, liquid._liquid_id, float(speed))

    def get_soaking(self, liquid: "Liquid") -> float:
        """How fast ``liquid`` soaks into this one, as :meth:`set_soaking` last
        set it. Zero until it is set.

        Raises:
            ValueError: If ``liquid`` is a liquid of another fluid.
        """
        self._same_fluid(liquid)
        return _short_values(
            lib.b2Liquid_GetSoaking(self._liquid_id, liquid._liquid_id)
        )

    def _same_fluid(self, other: "Liquid") -> None:
        # Box2D only asserts this, which a release build leaves out: a liquid
        # of another world would read as zero, and take no setting.
        _ = other._liquid_id  # raises once the other liquid is gone
        if other._fluid is not self._fluid:
            raise ValueError("the two liquids belong to different fluids")

    # -- emitters -------------------------------------------------------------------

    def create_emitter(
        self, emitter_def: Optional[EmitterDef] = None, **fields: Any
    ) -> "Emitter":
        """Add a mouth this liquid comes out of.

        Before each step the world adds as many rows of particles across the
        mouth as the liquid has travelled since the last row, so the stream
        is as dense as a spawn at any step time and speed. It stops quietly
        while the fluid is full or its ``area`` has run out, and ends when
        this liquid or its body goes.

        Args:
            emitter_def: Where it is and how fast liquid leaves it.
            **fields: :class:`EmitterDef` fields, set over ``emitter_def``.

        Raises:
            ValueError: If the fluid already has :data:`MAX_EMITTERS`.
            InvalidInputError: If a point or the velocity is not finite, the
                area is negative, or the body is not of this world.
            RuntimeError: If called from a world callback during a step.

        Example:
            >>> from fluidfun import World
            >>> world = World()
            >>> water = world.create_fluid().create_liquid()
            >>> tap = water.create_emitter(
            ...     point1=(0, 2), point2=(0.5, 2), velocity=(0, -2))
            >>> for _ in range(30):
            ...     world.step(1 / 60, 4)
            >>> world.fluid.particle_count > 0
            True
        """
        if emitter_def is None:
            emitter_def = EmitterDef()
        if fields:
            emitter_def = dataclasses.replace(emitter_def, **fields)
        world = self._fluid.world
        world._refuse_while_locked("emitter", "create")
        world._refuse_dying(self, emitter_def.body)
        c_def = ffi.new("b2EmitterDef*", emitter_def.b2EmitterDef)
        emitter_id = lib.b2CreateEmitter(self._liquid_id, c_def)
        if emitter_id.index1 == 0:  # b2_nullEmitterId
            raise ValueError(f"a fluid holds at most {MAX_EMITTERS} emitters")
        try:
            return world._make(Emitter, self, emitter_id)
        except BaseException:
            # As for a liquid: nothing would reach the emitter Box2D made.
            if self._emitters.find(emitter_id) is None:
                lib.b2DestroyEmitter(emitter_id)
            raise

    @property
    def emitters(self) -> list["Emitter"]:
        """This liquid's emitters that still exist, in the order made."""
        _ = self._liquid_id  # raises once the liquid is gone
        for key, emitter in list(self._emitters.items()):
            if not emitter.is_valid:
                del self._emitters[key]
        return list(self._emitters.values())

    # -- spawning ------------------------------------------------------------------
    #
    # Each fills a shape with new particles on a triangular lattice, all moving
    # at ``velocity``, and returns how many it added. Lattice points inside a
    # shape the liquid collides with, or close to one, are left out. A spawn
    # does not look at liquid already there. Call between steps. A box upside
    # down, a negative radius or anything not finite is refused.

    def spawn_box(
        self,
        lower_bound: VectorLike,
        upper_bound: VectorLike,
        velocity: VectorLike = (0, 0),
    ) -> int:
        """Fill the box between two corners. Returns how many particles it
        added."""
        return lib.b2Liquid_SpawnBox(
            self._liquid_id, _pos(lower_bound), _pos(upper_bound), _vec(velocity)
        )

    def spawn_circle(
        self, center: VectorLike, radius: float, velocity: VectorLike = (0, 0)
    ) -> int:
        """Fill a circle. Returns how many particles it added."""
        return lib.b2Liquid_SpawnCircle(
            self._liquid_id, _pos(center), float(radius), _vec(velocity)
        )

    def spawn_capsule(
        self,
        center1: VectorLike,
        center2: VectorLike,
        radius: float,
        velocity: VectorLike = (0, 0),
    ) -> int:
        """Fill the points within ``radius`` of the segment between two
        centres. Returns how many particles it added."""
        return lib.b2Liquid_SpawnCapsule(
            self._liquid_id, _pos(center1), _pos(center2), float(radius), _vec(velocity)
        )

    def spawn_polygon(
        self,
        polygon: Union["PolygonDef", "BoxDef"],
        origin: VectorLike = (0, 0),
        rotation: Union[Rot, float] = 0.0,
        velocity: VectorLike = (0, 0),
    ) -> int:
        """Fill a convex polygon placed at ``origin`` with ``rotation``. Its
        radius rounds it. Returns how many particles it added.

        Args:
            polygon: A :class:`.PolygonDef` or :class:`.BoxDef`.
        """
        return lib.b2Liquid_SpawnPolygon(
            self._liquid_id, *_placed(polygon, origin, rotation), _vec(velocity)
        )

    def spawn_particles(
        self,
        particles: Union[FluidParticles, Iterable[VectorLike]],
        springs: Optional[FluidSprings] = None,
    ) -> int:
        """Add particles exactly where given: liquid read earlier, from this
        fluid or another, or a list of points.

        They keep their velocities, sizes, wetness and, for sand, the stresses
        that hold a slope up, so a settled pool or heap comes back settled.
        The fluid needs the same :attr:`~Fluid.particle_spacing`, and the
        liquid the same settings, as when they were read. They start awake and
        get new ids. None is left out inside a shape or other liquid, though
        the next step pushes them out.

        Every particle given joins this liquid, whatever its ``liquids`` says:
        with several, spawn :meth:`FluidParticles.of_liquid` of each. A
        :meth:`.World.snapshot` keeps a whole world, liquid included, but can
        only go back into that world.

        Args:
            particles: What :meth:`Fluid.read_particles` gave, or one made by
                hand, of which only ``positions`` is needed: an array left
                empty takes C's default, at rest and at the finest size. Or
                just the points.
            springs: For an elastic liquid, what :meth:`Fluid.read_springs`
                gave: the particles have those of its springs whose ends are
                both among them, found by ``ids``, and pull back to the shape
                they had. Without it they form springs as after any spawn, and
                the shape they are given is their rest shape.

        Returns:
            int: How many it added: the first ones, if
            :attr:`FluidDef.max_capacity` leaves no room for all.

        Raises:
            InvalidInputError: If a value is not finite, a size is one this
                liquid's particles cannot have, or two particles have one id.
            TypeError: If an array does not hold the type of number it should.
            ValueError: If the arrays are not all of one length.

        Example:
            >>> from fluidfun import LiquidDef, World
            >>> world = World()
            >>> fluid = world.create_fluid()
            >>> jelly = fluid.create_liquid(LiquidDef.jelly())
            >>> _ = jelly.spawn_box((0, 0), (1, 1))
            >>> world.step(1 / 60, 4)
            >>> saved = fluid.read_particles(), fluid.read_springs()
            >>> other = World().create_fluid().create_liquid(LiquidDef.jelly())
            >>> other.spawn_particles(*saved) == saved[0].count
            True
        """
        liquid_id = self._liquid_id
        if not isinstance(particles, FluidParticles):
            points = [Vec2(point) for point in particles]
            particles = FluidParticles()
            particles.positions.extend(xy for point in points for xy in point)
        spawn_def = ffi.new("b2ParticleSpawnDef*", lib.b2DefaultParticleSpawnDef())
        # The definition only points at the arrays: these keep them in place.
        held = []

        def give(name: str, c_name: str, per: int) -> int:
            view = _numbers(particles, name)
            if len(view) % per:
                raise ValueError(f"{name} holds {per} values a particle")
            if len(view):
                held.append(ffi.from_buffer(view))
                pointer = ffi.typeof(getattr(spawn_def, c_name))
                setattr(spawn_def, c_name, ffi.cast(pointer, held[-1]))
            return len(view) // per

        count = give("positions", "positions", 2)
        for name, c_name, per in _SPAWN_ARRAYS:
            # Without springs to go with them, ids would leave none at all.
            if springs is None and name in ("ids", "springs_formed"):
                continue
            length = give(name, c_name, per)
            if length not in (0, count):
                raise ValueError(f"{length} {name} for {count} positions")
        spawn_def.count = count
        if springs is not None and springs.count and count:
            packed = springs._packed()
            held.append(ffi.from_buffer("b2FluidSpring[]", packed))
            spawn_def.springs = held[-1]
            spawn_def.springCount = len(held[-1])
        return lib.b2Liquid_SpawnParticles(liquid_id, spawn_def)

    # Each preview takes its spawn's shape and says where the particles would
    # go. Nothing changes: no liquid wakes, and the fluid does not grow.

    def preview_box(
        self, lower_bound: VectorLike, upper_bound: VectorLike
    ) -> "array.array[float]":
        """Where :meth:`spawn_box` would put particles, changing nothing.

        Returns:
            array.array: The positions, x and y in turn, as
            :attr:`FluidParticles.positions` has them: with the gaps round
            solid shapes, and stopping at :attr:`FluidDef.max_capacity`, but
            without a look at liquid already there. Sizes are those a spawn
            starts with; the next step merges many particles into fewer.

        Raises:
            InvalidInputError: If the spawn would refuse the shape.

        Example:
            >>> from fluidfun import World
            >>> water = World().create_fluid().create_liquid()
            >>> ghost = water.preview_box((0, 0), (1, 1))
            >>> water.fluid.particle_count
            0
            >>> water.spawn_box((0, 0), (1, 1)) == len(ghost) // 2
            True
        """
        shape = _pos(lower_bound), _pos(upper_bound)
        return self._preview(lib.b2Liquid_PreviewBox, *shape)

    def preview_circle(self, center: VectorLike, radius: float) -> "array.array[float]":
        """Where :meth:`spawn_circle` would put particles, as
        :meth:`preview_box` gives them."""
        return self._preview(lib.b2Liquid_PreviewCircle, _pos(center), float(radius))

    def preview_capsule(
        self, center1: VectorLike, center2: VectorLike, radius: float
    ) -> "array.array[float]":
        """Where :meth:`spawn_capsule` would put particles, as
        :meth:`preview_box` gives them."""
        shape = _pos(center1), _pos(center2), float(radius)
        return self._preview(lib.b2Liquid_PreviewCapsule, *shape)

    def preview_polygon(
        self,
        polygon: Union["PolygonDef", "BoxDef"],
        origin: VectorLike = (0, 0),
        rotation: Union[Rot, float] = 0.0,
    ) -> "array.array[float]":
        """Where :meth:`spawn_polygon` would put particles, as
        :meth:`preview_box` gives them."""
        shape = _placed(polygon, origin, rotation)
        return self._preview(lib.b2Liquid_PreviewPolygon, *shape)

    def _preview(self, call: Any, *shape: Any) -> "array.array[float]":
        liquid_id = self._liquid_id
        positions = FluidParticles().positions
        count = call(liquid_id, *shape, ffi.NULL, 0)
        if count:
            positions.frombytes(bytes(2 * count * positions.itemsize))
            with ffi.from_buffer(positions) as room:
                call(liquid_id, *shape, ffi.cast("b2Pos*", room), count)
        return positions


class Emitter(FixedAttributes):
    """A mouth a liquid comes out of. Made by :meth:`Liquid.create_emitter`.

    It ends when its liquid, its fluid, its body or its world is destroyed.
    """

    #: Any Python object the application wants kept with this emitter.
    user_data = None

    _emitter_id = IdRef(lib.b2Emitter_IsValid, "emitter")

    def __init__(self, liquid: Liquid, emitter_id: Any) -> None:
        """Wrap an emitter Box2D has made. Use :meth:`Liquid.create_emitter`.

        A subclass named in the world's class map is made with these same
        arguments, and passes them on to this.
        """
        self._liquid = liquid
        join_world(self, liquid.fluid.world)
        self._emitter_id = emitter_id
        liquid._emitters.add(emitter_id, self)

    @property
    def liquid(self) -> Liquid:
        """The liquid that comes out of it."""
        return self._liquid

    @property
    def is_valid(self) -> bool:
        """Whether this emitter still exists."""
        return is_live(self, "_emitter_id", lib.b2Emitter_IsValid)

    def destroy(self) -> None:
        """Remove this emitter. Its liquid stays. Destroying one already
        gone does nothing.

        Raises:
            RuntimeError: If called from a world callback during a step.
        """
        raw = raw_id(self, "_emitter_id")
        if raw is None:
            return
        self._liquid.fluid.world._destroy(
            self, "emitter", lambda: lib.b2DestroyEmitter(raw)
        )

    def to_def(self) -> EmitterDef:
        """Its settings now, as an :class:`EmitterDef`."""
        c_def = lib.b2Emitter_GetDef(self._emitter_id)
        body = None
        if c_def.bodyId.index1 != 0:
            body = self._liquid.fluid.world._bodies.find(c_def.bodyId)
        return EmitterDef(
            body=body,
            point1=_short_values(Vec2(c_def.point1.x, c_def.point1.y)),
            point2=_short_values(Vec2(c_def.point2.x, c_def.point2.y)),
            velocity=_short_values(Vec2(c_def.velocity.x, c_def.velocity.y)),
            enabled=bool(c_def.enabled),
            area=_short_values(c_def.area),
        )

    def set_def(self, emitter_def: EmitterDef) -> None:
        """Change it between steps, its body included. It keeps how far the
        liquid has gone since its last row. Start from :meth:`to_def`: the
        ``area`` falls as it pours, and an older definition would put it back.

        Raises:
            InvalidInputError: As :meth:`Liquid.create_emitter`.
        """
        c_def = ffi.new("b2EmitterDef*", emitter_def.b2EmitterDef)
        lib.b2Emitter_SetDef(self._emitter_id, c_def)

    @property
    def enabled(self) -> bool:
        """Whether it emits. One not enabled keeps its place in the stream."""
        return bool(lib.b2Emitter_GetDef(self._emitter_id).enabled)

    @enabled.setter
    def enabled(self, value: bool) -> None:
        c_def = ffi.new("b2EmitterDef*", lib.b2Emitter_GetDef(self._emitter_id))
        c_def.enabled = bool(value)
        lib.b2Emitter_SetDef(self._emitter_id, c_def)

    @property
    def area(self) -> float:
        """The liquid it has left to pour, as :attr:`EmitterDef.area`. Add to
        it to pour more.

        A pump is a drain that fills what an emitter pours from. Before each
        step, top the emitter up from the sump, where ``pipe`` is how much the
        pump holds, more than the coarsest particle in the sump and a step's
        pouring together::

            outlet.area += fluid.remove(sump, water, pipe - outlet.area).area
        """
        return lib.b2Emitter_GetDef(self._emitter_id).area

    @area.setter
    def area(self, value: float) -> None:
        c_def = ffi.new("b2EmitterDef*", lib.b2Emitter_GetDef(self._emitter_id))
        c_def.area = float(value)
        lib.b2Emitter_SetDef(self._emitter_id, c_def)
