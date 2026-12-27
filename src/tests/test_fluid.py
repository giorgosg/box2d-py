"""A world's fluid and its liquids: fluidfun's particle liquids."""

import array
import dataclasses
import math
import pathlib
import re

import pytest

from fluidfun import (
    MAX_LIQUIDS,
    PARTICLE_FIELDS,
    BoxDef,
    DestroyedError,
    FluidDef,
    FluidParticles,
    InvalidInputError,
    LiquidDef,
    PolygonDef,
    World,
)
from fluidfun._box2d import ffi, lib
from fluidfun.fluid import _PRESETS

HEADER = (
    pathlib.Path(__file__).parents[2] / "box2d" / "include" / "box2d" / "fluidfun.h"
)


@pytest.fixture
def world():
    made = World()
    yield made
    if made.is_valid:
        made.destroy()


def pool(world, width=2.0, depth=1.0):
    """A floor, walls and a liquid of water filling between them."""
    ground = world.new_body().static().build()
    ground.add_segment((-width, 0), (width, 0))
    ground.add_segment((-width, 0), (-width, 3 * depth))
    ground.add_segment((width, 0), (width, 3 * depth))
    fluid = world.create_fluid()
    water = fluid.create_liquid()
    water.spawn_box((-width, 0), (width, depth))
    return fluid, water


# -- definitions -------------------------------------------------------------------


def test_the_defaults_are_fluidfuns():
    assert FluidDef() == FluidDef.from_dict(FluidDef().to_dict(full=True))
    c_fluid = lib.b2DefaultFluidDef()
    assert FluidDef().capacity == c_fluid.capacity
    assert FluidDef().max_capacity == c_fluid.maxCapacity
    assert FluidDef().enable_sleep == c_fluid.enableSleep
    assert FluidDef().particle_spacing == pytest.approx(c_fluid.particleSpacing)
    assert LiquidDef() == LiquidDef.from_b2LiquidDef(lib.b2DefaultLiquidDef())


@pytest.mark.parametrize("name", sorted(_PRESETS))
def test_each_preset_is_fluidfuns(name):
    preset = getattr(LiquidDef, name)()
    assert preset == LiquidDef.from_b2LiquidDef(_PRESETS[name]())
    assert preset != LiquidDef()


def test_a_liquid_def_survives_c_and_back():
    honey = LiquidDef.honey()
    changed = LiquidDef(density=2.5, stiffness=0.05, mask_bits=0x5, adaptive_ratio=1.0)
    for each in (honey, changed):
        c_def = each.b2LiquidDef
        assert LiquidDef.from_b2LiquidDef(c_def) == each
    assert changed.b2LiquidDef.tuning.stiffness == pytest.approx(0.05)
    assert changed.b2LiquidDef.maskBits == 0x5


def test_a_liquid_def_is_data():
    oil = LiquidDef.oil()
    assert LiquidDef.from_dict(oil.to_dict()) == oil
    assert eval(repr(oil), {"LiquidDef": LiquidDef}) == oil
    assert "near_stiffness" in {field.name for field in LiquidDef.fields()}
    density = {field.name: field for field in LiquidDef.fields()}["density"]
    assert density.c_name == "density"
    stiffness = {field.name: field for field in LiquidDef.fields()}["stiffness"]
    assert stiffness.c_name == "tuning.stiffness"


def test_every_c_field_has_a_python_one():
    def leaves(cname, prefix=""):
        found = set()
        for name, field in ffi.typeof(cname).fields:
            if name == "internalValue":
                continue
            if field.type.kind == "struct":
                found |= leaves(field.type.cname, f"{prefix}{name}.")
            else:
                found.add(prefix + name)
        return found

    for cls, cname in ((FluidDef, "b2FluidDef"), (LiquidDef, "b2LiquidDef")):
        assert leaves(cname) == {field.c_name for field in cls.fields()}


def test_fluidfun_version_is_box2ds_and_then_the_headers():
    import fluidfun

    found = re.search(
        r"#define B2_FLUIDFUN_VERSION (\d+)", HEADER.read_text(encoding="utf-8")
    )
    assert found
    assert fluidfun.FLUIDFUN_VERSION == (*fluidfun.BOX2D_VERSION, int(found[1]))
    assert all(type(part) is int for part in fluidfun.FLUIDFUN_VERSION)


def test_max_liquids_is_the_headers():
    found = re.search(
        r"#define B2_MAX_LIQUIDS (\d+)", HEADER.read_text(encoding="utf-8")
    )
    assert found and int(found[1]) == MAX_LIQUIDS


# -- the fluid ---------------------------------------------------------------------


def test_a_world_starts_with_no_fluid_and_holds_one(world):
    assert world.fluid is None
    fluid = world.create_fluid(particle_spacing=0.1)
    assert world.fluid is fluid
    assert fluid.world is world
    assert fluid.particle_spacing == pytest.approx(0.1)
    assert fluid.liquid_count == 0 and fluid.particle_count == 0
    with pytest.raises(ValueError, match="at most one"):
        world.create_fluid()


def test_fluid_settings_read_back(world):
    fluid = world.create_fluid(FluidDef(capacity=100, max_capacity=5000))
    assert fluid.capacity == 100
    assert fluid.max_capacity == 5000
    fluid.adaptive_depth = 3.0
    fluid.adaptive_full_box = 0.5
    fluid.adaptive_steps = 8
    fluid.search_sub_steps = 1
    fluid.enable_sleep = False
    fluid.max_capacity = 20000
    assert fluid.adaptive_depth == pytest.approx(3.0)
    assert fluid.adaptive_full_box == pytest.approx(0.5)
    assert fluid.adaptive_steps == 8
    assert fluid.search_sub_steps == 1
    assert fluid.enable_sleep is False
    assert fluid.max_capacity == 20000


@pytest.mark.parametrize("name", ["adaptive_steps", "search_sub_steps"])
def test_steps_between_passes_are_at_least_one(world, name):
    fluid = world.create_fluid()
    before = getattr(fluid, name)
    with pytest.raises(InvalidInputError) as info:
        setattr(fluid, name, 0)
    assert (info.value.field, info.value.value) == (name, 0)
    assert getattr(fluid, name) == before


def test_the_change_count_stands_still_while_the_liquid_sleeps(world):
    fluid, water = pool(world, width=0.5, depth=0.3)
    before = fluid.change_count
    world.step(1 / 60, 4)
    assert fluid.change_count > before
    for _ in range(1200):
        world.step(1 / 60, 4)
        if all(fluid.read_particles(fields=("asleep",)).asleep):
            break
    else:
        pytest.fail("the pool never fell asleep")
    world.step(1 / 60, 4)
    asleep = fluid.change_count
    world.step(1 / 60, 4)
    assert fluid.change_count == asleep
    water.spawn_circle((0, 0.8), 0.1)
    assert fluid.change_count > asleep


def test_an_unknown_attribute_is_refused(world):
    fluid = world.create_fluid()
    with pytest.raises(AttributeError):
        fluid.particle_count_typo = 3
    fluid.user_data = "mine"
    assert fluid.user_data == "mine"


def test_destroying_the_fluid_takes_its_liquids(world):
    fluid, water = pool(world)
    fluid.destroy()
    assert not fluid.is_valid and not water.is_valid
    assert world.fluid is None
    with pytest.raises(DestroyedError):
        water.spawn_circle((0, 1), 0.5)
    with pytest.raises(DestroyedError):
        fluid.read_particles()
    fluid.destroy()  # again: nothing

    # A new fluid in the same world: the old wrappers stay dead.
    again = world.create_fluid()
    fresh = again.create_liquid()
    assert fresh.is_valid and not water.is_valid and not fluid.is_valid


def test_destroying_the_world_takes_the_fluid(world):
    fluid, water = pool(world)
    world.destroy()
    assert not fluid.is_valid and not water.is_valid
    with pytest.raises(DestroyedError):
        fluid.particle_count
    with pytest.raises(DestroyedError):
        water.index


def test_the_fluid_cannot_be_made_or_destroyed_mid_step(world):
    fluid, _ = pool(world)
    # Away from the pool, on a floor of its own, so it touches at once.
    world.new_body().static().position(20, 0).box(2, 0.2).build()
    body = world.new_body().dynamic().position(20, 0.5).box(0.2, 0.2).build()
    body.shapes[0].enable_pre_solve_events = True
    seen = []

    def pre_solve(shape_a, shape_b, manifold):
        for attempt in (fluid.destroy, fluid.create_liquid):
            try:
                attempt()
            except RuntimeError as error:
                seen.append(str(error))
        return True

    world.pre_solve = pre_solve
    for _ in range(90):
        world.step(1 / 60, 4)
        if seen:
            break
    assert seen and all("during a world callback" in each for each in seen)
    assert fluid.is_valid


def test_the_profile_times_the_fluids_step(world):
    fluid, _ = pool(world)
    world.step(1 / 60, 4)
    assert fluid.profile.total > 0
    assert world.profile.fluid > 0


# -- liquids -----------------------------------------------------------------------


def test_liquids_are_numbered_and_listed(world):
    fluid = world.create_fluid()
    water = fluid.create_liquid()
    oil = fluid.create_liquid(LiquidDef.oil())
    assert fluid.liquids == [water, oil]
    assert {water.index, oil.index} == {0, 1}
    assert fluid.liquid_of(oil.index) is oil
    assert fluid.liquid_of(99) is None
    assert oil.fluid is fluid


def test_a_fluid_holds_at_most_max_liquids(world):
    fluid = world.create_fluid()
    for _ in range(MAX_LIQUIDS):
        fluid.create_liquid()
    with pytest.raises(ValueError, match=str(MAX_LIQUIDS)):
        fluid.create_liquid()
    assert fluid.liquid_count == MAX_LIQUIDS


def test_a_liquids_settings_change(world):
    fluid = world.create_fluid()
    liquid = fluid.create_liquid(viscosity=0.5)
    assert liquid.to_def().viscosity == pytest.approx(0.5)
    liquid.set_def(LiquidDef.honey())
    assert liquid.to_def() == LiquidDef.honey()


def test_destroying_a_liquid_removes_its_particles(world):
    fluid = world.create_fluid()
    water = fluid.create_liquid()
    oil = fluid.create_liquid(LiquidDef.oil())
    kept = water.spawn_box((-1, 0), (0, 1))
    oil.spawn_box((0, 0), (1, 1))
    oil.destroy()
    assert not oil.is_valid and water.is_valid
    assert fluid.liquids == [water]
    assert fluid.particle_count == kept
    oil.destroy()  # again: nothing


def test_cohesion_between_liquids_is_checked(world):
    fluid = world.create_fluid()
    water, oil = fluid.create_liquid(), fluid.create_liquid(LiquidDef.oil())
    water.set_cohesion_between(oil, 0.02)
    with pytest.raises(InvalidInputError) as info:
        water.set_cohesion_between(oil, -1)
    assert (info.value.field, info.value.value) == ("cohesion", -1.0)


def test_cohesion_between_liquids_reads_back_in_either_order(world):
    fluid = world.create_fluid()
    water, oil = fluid.create_liquid(), fluid.create_liquid(LiquidDef.oil())
    assert water.get_cohesion_between(oil) == 0.0
    water.set_cohesion_between(oil, 0.015)
    assert water.get_cohesion_between(oil) == 0.015
    assert oil.get_cohesion_between(water) == 0.015
    # A refused setting leaves the last one.
    with pytest.raises(InvalidInputError):
        oil.set_cohesion_between(water, -1)
    assert water.get_cohesion_between(oil) == 0.015


def test_cohesion_of_a_liquid_with_itself_is_its_own(world):
    water = world.create_fluid().create_liquid(cohesion=0.04)
    assert water.get_cohesion_between(water) == 0.04
    water.set_def(dataclasses.replace(water.to_def(), cohesion=0.05))
    assert water.get_cohesion_between(water) == 0.05


# -- sand --------------------------------------------------------------------------


def heap(world, liquid_def):
    """How wide a narrow column of a liquid ends up on a rough floor."""
    world.new_body().static().box(20, 0.2).position(0, -0.1).build()
    fluid = world.create_fluid()
    fluid.create_liquid(liquid_def).spawn_box((-0.4, 0), (0.4, 1.2))
    for _ in range(120):
        world.step(1 / 60, 4)
    xs = fluid.read_particles().positions[0::2]
    return max(xs) - min(xs)


def test_sand_heaps_where_water_runs_out(world):
    other = World()
    sand, water = heap(world, LiquidDef.sand()), heap(other, LiquidDef())
    other.destroy()
    assert sand < 0.6 * water


def wet_sand(world):
    """Dry, porous sand in a tray with water on it, and the two liquids."""
    tray = world.new_body().static().build()
    tray.add_chain([(-1, 2), (-1, 0), (1, 0), (1, 2)], loop=False)
    fluid = world.create_fluid()
    sand = fluid.create_liquid(LiquidDef.sand(), porosity=0.4)
    water = fluid.create_liquid()
    sand.spawn_box((-1, 0), (1, 0.5))
    water.spawn_box((-1, 0.55), (1, 0.8))
    return fluid, sand, water


def wettest(fluid, liquid):
    particles = fluid.read_particles(fields=("liquids", "wetness"))
    return max(
        wet
        for index, wet in zip(particles.liquids, particles.wetness)
        if index == liquid.index
    )


def test_water_soaks_into_sand_once_it_is_let(world):
    fluid, sand, water = wet_sand(world)
    assert sand.get_soaking(water) == 0.0
    for _ in range(30):
        world.step(1 / 60, 4)
    assert wettest(fluid, sand) == 0.0
    sand.set_soaking(water, 1.5)
    assert sand.get_soaking(water) == 1.5
    assert water.get_soaking(sand) == 0.0  # one way only
    for _ in range(30):
        world.step(1 / 60, 4)
    assert 0 < wettest(fluid, sand) <= 1


def test_new_sand_can_be_wet(world):
    fluid = world.create_fluid()
    sand = fluid.create_liquid(LiquidDef.sand(), porosity=0.4, wetness=0.4)
    count = sand.spawn_box((0, 0), (1, 1))
    assert list(fluid.read_particles().wetness) == pytest.approx([0.4] * count)


def test_a_bad_soaking_is_refused(world):
    fluid, sand, water = wet_sand(world)
    with pytest.raises(InvalidInputError) as info:
        sand.set_soaking(water, -1)
    assert (info.value.field, info.value.value) == ("speed", -1.0)
    other_world = World()
    elsewhere = other_world.create_fluid().create_liquid()
    with pytest.raises(ValueError, match="different fluids"):
        sand.set_soaking(elsewhere, 1)
    with pytest.raises(ValueError, match="different fluids"):
        sand.get_soaking(elsewhere)
    other_world.destroy()


def test_a_new_liquid_starts_apart_from_the_others(world):
    fluid = world.create_fluid()
    water, oil = fluid.create_liquid(), fluid.create_liquid()
    water.set_cohesion_between(oil, 0.02)
    oil.destroy()
    # The new liquid takes the freed slot, and none of what oil had.
    syrup = fluid.create_liquid()
    assert syrup.get_cohesion_between(water) == 0.0


def test_cohesion_between_liquids_of_two_worlds_is_refused(world):
    water = world.create_fluid().create_liquid()
    other_world = World()
    elsewhere = other_world.create_fluid().create_liquid()
    with pytest.raises(ValueError, match="different fluids"):
        water.get_cohesion_between(elsewhere)
    with pytest.raises(ValueError, match="different fluids"):
        water.set_cohesion_between(elsewhere, 0.02)
    other_world.destroy()


def test_cohesion_with_a_destroyed_liquid_raises(world):
    fluid = world.create_fluid()
    water, oil = fluid.create_liquid(), fluid.create_liquid()
    oil.destroy()
    with pytest.raises(DestroyedError):
        water.get_cohesion_between(oil)
    with pytest.raises(DestroyedError):
        oil.get_cohesion_between(water)


@pytest.mark.parametrize(
    "fields, field, value",
    [
        ({"density": 0.0}, "density", 0.0),
        ({"friction": 2.0}, "friction", 2.0),
        ({"stiffness": -1.0}, "stiffness", -1.0),
        ({"adaptive_limit": 0.5}, "adaptive_limit", 0.5),
        ({"kinematic_viscosity": -1.0}, "kinematic_viscosity", -1.0),
        ({"friction_angle": 2.0}, "friction_angle", 2.0),
        ({"shear_stiffness": -1.0}, "shear_stiffness", -1.0),
    ],
)
def test_a_bad_liquid_says_which_field(world, fields, field, value):
    fluid = world.create_fluid()
    with pytest.raises(InvalidInputError) as info:
        fluid.create_liquid(**fields)
    assert (info.value.field, info.value.value) == (field, value)
    assert fluid.liquid_count == 0


def test_a_bad_fluid_says_which_field(world):
    with pytest.raises(InvalidInputError) as info:
        world.create_fluid(particle_spacing=-1.0)
    assert (info.value.field, info.value.value) == ("particle_spacing", -1.0)
    assert world.fluid is None


# -- spawning ----------------------------------------------------------------------


def test_each_spawn_fills_its_shape(world):
    fluid = world.create_fluid()
    water = fluid.create_liquid()
    counts = [
        water.spawn_box((-1, 0), (1, 1)),
        water.spawn_circle((5, 0), 0.5, velocity=(1, 0)),
        water.spawn_capsule((10, 0), (11, 0), 0.3),
        water.spawn_polygon(BoxDef(1, 1), origin=(15, 0), rotation=0.5),
        water.spawn_polygon(PolygonDef([(0, 0), (1, 0), (0, 1)]), origin=(20, 0)),
    ]
    assert all(count > 0 for count in counts)
    assert fluid.particle_count == sum(counts)
    particles = fluid.read_particles()
    xs = particles.positions[0::2]
    box_count = counts[0]
    assert all(-1 <= x <= 1 for x in xs[:box_count])


@pytest.mark.parametrize(
    "spawn, field",
    [
        (lambda w: w.spawn_box((1, 1), (0, 0)), "lower_bound"),
        (lambda w: w.spawn_box((0, 0), (math.nan, 1)), "upper_bound"),
        (lambda w: w.spawn_circle((0, 0), -1), "radius"),
        (lambda w: w.spawn_capsule((0, 0), (math.inf, 0), 1), "center2"),
        (lambda w: w.spawn_capsule((0, 0), (1, 0), -1), "radius"),
        (lambda w: w.spawn_polygon(BoxDef(1, 1), (math.nan, 0)), "origin"),
        (lambda w: w.spawn_circle((0, 0), 1, (math.nan, 0)), "velocity"),
    ],
)
def test_a_bad_spawn_says_what_is_wrong_and_adds_nothing(world, spawn, field):
    fluid = world.create_fluid()
    water = fluid.create_liquid()
    with pytest.raises(InvalidInputError) as info:
        spawn(water)
    assert info.value.field == field
    assert fluid.particle_count == 0


def test_a_spawn_leaves_out_solid_shapes(world):
    fluid = world.create_fluid()
    water = fluid.create_liquid()
    empty = water.spawn_box((-1, -1), (1, 1))
    other = World().create_fluid().create_liquid()
    world.new_body().static().box(1, 1).build()
    assert water.spawn_box((-1, -1), (1, 1)) < empty
    assert other.is_valid


# -- reading particles -------------------------------------------------------------


def test_read_particles_copies_every_array(world):
    fluid, water = pool(world)
    world.step(1 / 60, 4)
    particles = fluid.read_particles()
    count = particles.count
    assert count == fluid.particle_count > 0
    assert len(particles.positions) == 2 * count
    for name in PARTICLE_FIELDS[1:]:
        # Nothing here has been sand or elastic, so the fluid keeps none of these.
        absent = name in ("wetness", "springs_formed", "shear_stresses")
        expected = 0 if absent else count
        assert len(getattr(particles, name)) == expected, name
    assert set(particles.liquids) == {water.index}
    assert len(set(particles.ids)) == count
    assert particles.rest_density > 0
    assert min(particles.sizes) == pytest.approx(fluid.particle_spacing)
    first = particles.position(0)
    assert (first.x, first.y) == (particles.positions[0], particles.positions[1])
    with pytest.raises(IndexError):
        particles.position(count)


def test_what_was_read_stays_as_it_was(world):
    fluid, _ = pool(world)
    before = fluid.read_particles()
    snapshot = bytes(before.positions)
    for _ in range(10):
        world.step(1 / 60, 4)
    fluid.create_liquid().spawn_circle((0, 2), 0.3)
    assert bytes(before.positions) == snapshot
    assert fluid.read_particles().positions != before.positions


def test_read_particles_reuses_its_arrays(world):
    fluid, water = pool(world)
    out = FluidParticles()
    positions = out.positions
    fluid.read_particles(out)
    first = out.count
    assert out.positions is positions and len(positions) == 2 * first
    water.spawn_circle((0, 2.5), 0.3)
    fluid.read_particles(out)
    assert out.positions is positions and out.count > first
    assert len(positions) == 2 * out.count
    water.destroy()
    fluid.read_particles(out)
    assert out.count == 0 and len(positions) == 0


def test_read_particles_can_skip_arrays(world):
    fluid, _ = pool(world)
    particles = fluid.read_particles(fields=("positions", "ids"))
    assert len(particles.ids) == particles.count > 0
    assert len(particles.densities) == 0
    with pytest.raises(ValueError, match="positionz"):
        fluid.read_particles(fields=("positionz",))


def test_ids_follow_particles_across_steps(world):
    fluid, _ = pool(world)
    fluid.read_particles()
    world.step(1 / 60, 4)
    first = fluid.read_particles()
    where = {first.ids[i]: first.position(i) for i in range(first.count)}
    world.step(1 / 60, 4)
    second = fluid.read_particles()
    moved = [
        (second.position(i) - where[second.ids[i]]).length
        for i in range(second.count)
        if second.ids[i] in where
    ]
    # Most particles last a step, and none jumps across the pool.
    assert len(moved) > second.count // 2
    assert max(moved) < 0.5


def test_the_arrays_have_the_buffer_protocol(world):
    fluid, _ = pool(world)
    particles = fluid.read_particles()
    assert isinstance(particles.positions, array.array)
    view = memoryview(particles.positions)
    assert view.format == particles.positions.typecode
    assert view.nbytes == 2 * particles.count * ffi.sizeof("b2Pos") // 2


# -- in motion ---------------------------------------------------------------------


def test_a_light_body_floats_up(world):
    fluid, _ = pool(world, width=1.5, depth=1.2)
    for _ in range(30):
        world.step(1 / 60, 4)
    crate = world.new_body().dynamic().position(0, 0.4).box(0.3, 0.3, density=0.3)
    crate = crate.build()
    start = crate.position.y
    for _ in range(120):
        world.step(1 / 60, 4)
    assert crate.position.y > start + 0.2


def test_shapes_pull_liquid_by_their_adhesion(world):
    wall = world.new_body().static().box(1, 1).build().shapes[0]
    crate = world.new_body().dynamic().box(1, 1).build().shapes[0]
    assert wall.liquid_adhesion == pytest.approx(1.0)
    assert crate.liquid_adhesion == pytest.approx(0.0)
    crate.liquid_adhesion = 0.5
    assert crate.liquid_adhesion == pytest.approx(0.5)
    with pytest.raises(InvalidInputError) as info:
        crate.liquid_adhesion = -1
    assert info.value.field == "liquid_adhesion"
