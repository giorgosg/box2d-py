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
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Optional, Union

from ._checked import ffi, lib
from ._fixed_attributes import FixedAttributes
from .accessors import B2Accessor, b2_bool, b2_float, b2_int
from .defdata import NON_NEGATIVE, DefData, _f, _short_values
from .lifetime import IdRef, _IdTable, is_live, join_world, raw_id
from .math import Rot, Vec2, VectorLike

if TYPE_CHECKING:
    from .shapedef import BoxDef, PolygonDef
    from .world import World

__all__ = [
    "MAX_LIQUIDS",
    "PARTICLE_FIELDS",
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

_default_fluid_def = lib.b2DefaultFluidDef()
_default_liquid_def = lib.b2DefaultLiquidDef()
_default_tuning = _short_values(_default_liquid_def.tuning)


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
    capacity: int = _short_values(_default_fluid_def.capacity)
    max_capacity: int = _short_values(_default_fluid_def.maxCapacity)
    enable_sleep: bool = _short_values(_default_fluid_def.enableSleep)

    _c_struct = "b2FluidDef"
    _table = {
        "particle_spacing": _f("float", "m", NON_NEGATIVE, c="particleSpacing"),
        "adaptive_depth": _f("float", "m", NON_NEGATIVE, c="adaptiveDepth"),
        "adaptive_full_box": _f("float", range=NON_NEGATIVE, c="adaptiveFullBox"),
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
}


@dataclass(repr=False, eq=False)
class LiquidDef(DefData):
    """One liquid's settings, fluidfun's ``b2LiquidDef``.

    ``LiquidDef()`` is water, fluidfun's default; :meth:`oil`, :meth:`honey`,
    :meth:`mercury`, :meth:`slime`, :meth:`jelly` and :meth:`dough` are its
    presets. The solver's settings, which fluidfun keeps in a ``tuning``
    structure of their own, are fields here like the rest, from ``stiffness``
    on.

    Attributes:
        density: Mass per unit area of the liquid at rest, to compare with a
            shape's density: a body lighter than this floats. Above zero.
        viscosity: How strongly neighbours closing on each other are slowed,
            in proportion to their closing speed.
        cohesion: Pull between neighbours of this liquid more than one
            spacing apart, and a push closer in. Between two liquids it is
            :meth:`Liquid.set_cohesion_between`.
        adhesion: Pull of shapes on the liquid, scaled by each shape's
            :attr:`~fluidfun.shape.Shape.liquid_adhesion`. Zero turns it off.
        friction: Share of a particle's sliding speed along a shape lost each
            substep it touches it, from 0, free slip, to 1, no slip; above
            0.98 is not supported.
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
            second, as a fraction of its target.
        spawn_spacing: How far apart a spawn lays its particles, and an
            emitter its rows, in units of the solver's lattice. Above zero.
    """

    density: float = _short_values(_default_liquid_def.density)
    viscosity: float = _short_values(_default_liquid_def.viscosity)
    cohesion: float = _short_values(_default_liquid_def.cohesion)
    adhesion: float = _short_values(_default_liquid_def.adhesion)
    friction: float = _short_values(_default_liquid_def.friction)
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

    _c_struct = "b2LiquidDef"
    _table = {
        "density": _f("float", "kg/m²", NON_NEGATIVE, c="density"),
        "viscosity": _f("float", range=NON_NEGATIVE, c="viscosity"),
        "cohesion": _f("float", range=NON_NEGATIVE, c="cohesion"),
        "adhesion": _f("float", range=NON_NEGATIVE, c="adhesion"),
        "friction": _f("float", range=(0.0, 1.0), c="friction"),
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
        """Heavier than water, thick and slow, and it clings to itself."""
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
    array, except ``positions``, which holds two: x and y, in turn. Particles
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
    rest_density: float = 0.0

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
)

#: The arrays read_particles can be asked for.
PARTICLE_FIELDS = tuple(name for name, _, _ in _PARTICLE_ARRAYS)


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
        sizes: After the substeps, changing sizes.
        measure: The part of ``sizes`` spent measuring depth, flow and
            distance to bodies.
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
        """Wrap a fluid Box2D has made. Use :meth:`.World.create_fluid`."""
        self._world = world
        join_world(self, world)
        self._fluid_id = fluid_id
        self._liquids = _IdTable("liquid")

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

        Destroying a fluid already gone does nothing.

        Raises:
            RuntimeError: If called from a world callback during a step.
        """
        if not self.is_valid:
            return
        self._world._refuse_while_locked("fluid")
        lib.b2DestroyFluid(self._fluid_id)
        self._world._fluid = None
        self._liquids.clear()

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

    @property
    def liquids(self) -> list["Liquid"]:
        """The fluid's liquids, in the order they were made."""
        _ = self._fluid_id  # raises once the fluid is gone
        return list(self._liquids.values())

    def create_liquid(
        self, liquid_def: Optional[LiquidDef] = None, **fields: Any
    ) -> "Liquid":
        """Add a liquid. The fluid starts with none.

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
        self._world._refuse_while_locked("liquid", "create")
        c_def = ffi.new("b2LiquidDef*", liquid_def.b2LiquidDef)
        liquid_id = lib.b2CreateLiquid(self._fluid_id, c_def)
        if liquid_id.index1 == 0:  # b2_nullLiquidId
            raise ValueError(f"a fluid holds at most {MAX_LIQUIDS} liquids")
        liquid = Liquid(self, liquid_id)
        self._liquids.add(liquid_id, liquid)
        return liquid

    def _forget_liquid(self, liquid: "Liquid") -> None:
        self._liquids.remove(raw_id(liquid, "_liquid_id"))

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
            if name not in wanted or count == 0:
                del target[:]
                continue
            length = count * per
            if len(target) > length:
                del target[length:]
            elif len(target) < length:
                target.frombytes(bytes(target.itemsize * (length - len(target))))
            source = getattr(particles, c_name)
            ffi.memmove(ffi.from_buffer(target), source, length * target.itemsize)
        return result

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
        """Wrap a liquid Box2D has made. Use :meth:`Fluid.create_liquid`."""
        self._fluid = fluid
        join_world(self, fluid.world)
        self._liquid_id = liquid_id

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

        Destroying a liquid already gone does nothing.

        Raises:
            RuntimeError: If called from a world callback during a step.
        """
        if not self.is_valid:
            return
        self._fluid.world._refuse_while_locked("liquid")
        lib.b2DestroyLiquid(self._liquid_id)
        self._fluid._forget_liquid(self)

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
        change, make the liquid again.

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
        """
        lib.b2Liquid_SetCohesionBetween(
            self._liquid_id, other._liquid_id, float(cohesion)
        )

    # -- spawning ------------------------------------------------------------------
    #
    # Each fills a shape with new particles on a triangular lattice, all moving
    # at ``velocity``, and returns how many it added. Lattice points inside a
    # shape the liquid collides with, or close to one, are left out. A spawn
    # does not look at liquid already there. Call between steps.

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
        rot = rotation if isinstance(rotation, Rot) else Rot(rotation)
        c_polygon = ffi.new("b2Polygon*", polygon.b2Polygon)
        return lib.b2Liquid_SpawnPolygon(
            self._liquid_id, _pos(origin), rot.b2Rot[0], c_polygon, _vec(velocity)
        )
