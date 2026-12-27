"""Putting particles back exactly as they were read, and spawn previews."""

import array
import math

import pytest

from fluidfun import (
    AABB,
    BoxDef,
    FluidParticles,
    FluidSprings,
    InvalidInputError,
    LiquidDef,
    World,
)


def make(liquid_def=None, **options):
    """A world with a floor, its fluid, and one liquid."""
    world = World()
    world.new_body().static().box(20, 0.2).position(0, -0.1).build()
    fluid = world.create_fluid(**options)
    return world, fluid, fluid.create_liquid(liquid_def)


def run(world, steps):
    for _ in range(steps):
        world.step(1 / 60, 4)


def pairs(springs, particles):
    """The springs by where their ends are, which survives new ids."""
    at = {name: i for i, name in enumerate(particles.ids)}
    places = [tuple(particles.position(i)) for i in range(particles.count)]
    return {
        (*sorted((places[at[a]], places[at[b]])), rest)
        for a, b, rest in zip(springs.ids_a, springs.ids_b, springs.rest_lengths)
        if a in at and b in at
    }


# -- as it was read ------------------------------------------------------------


def test_water_comes_back_as_it_was():
    world, fluid, water = make()
    water.spawn_box((0, 0), (1, 1), velocity=(1, 0))
    run(world, 20)
    saved = fluid.read_particles()
    _, other, again = make()
    assert again.spawn_particles(saved) == saved.count
    back = other.read_particles()
    for name in ("positions", "velocities_x", "velocities_y", "sizes"):
        assert getattr(back, name) == getattr(saved, name)


def test_jelly_comes_back_with_its_springs():
    world, fluid, jelly = make(LiquidDef.jelly())
    jelly.spawn_box((0, 0), (1, 1))
    assert fluid.read_springs() == FluidSprings()
    run(world, 30)
    saved, springs = fluid.read_particles(), fluid.read_springs()
    assert springs.count > saved.count
    assert len(springs.ids_b) == len(springs.rest_lengths) == springs.count
    assert set(springs.ids_a) | set(springs.ids_b) <= set(saved.ids)
    assert set(saved.springs_formed) == {1}

    _, other, again = make(LiquidDef.jelly())
    again.spawn_particles(saved, springs)
    back = other.read_particles()
    assert pairs(other.read_springs(), back) == pairs(springs, saved)
    assert back.springs_formed == saved.springs_formed


def test_jelly_without_its_springs_makes_new_ones():
    world, fluid, jelly = make(LiquidDef.jelly())
    jelly.spawn_box((0, 0), (1, 1))
    run(world, 5)
    saved = fluid.read_particles()

    def after(*springs):
        other_world, other, again = make(LiquidDef.jelly())
        again.spawn_particles(saved, *springs)
        run(other_world, 1)
        return other.read_springs().count

    assert after() > saved.count
    assert after(FluidSprings()) == 0  # told that there are none


def test_a_heap_of_sand_stays_settled_with_its_stress():
    world, fluid, sand = make(LiquidDef.sand(), enable_sleep=False)
    sand.spawn_box((-0.5, 0), (0.5, 1))
    run(world, 240)
    saved = fluid.read_particles()
    assert len(saved.shear_stresses) == 2 * saved.count
    assert any(saved.shear_stresses)
    _, other, again = make(LiquidDef.sand(), enable_sleep=False)
    again.spawn_particles(saved)
    assert other.read_particles().shear_stresses == saved.shear_stresses


def test_soaked_sand_comes_back_wet():
    _, fluid, sand = make(LiquidDef.sand())
    damp = fluid.create_liquid(LiquidDef.sand(), porosity=0.4, wetness=0.4)
    damp.spawn_circle((0, 1), 0.3)
    saved = fluid.read_particles()
    assert saved.wetness[0] == pytest.approx(0.4)
    fluid.remove(AABB((-9, -9), (9, 9)))
    damp.spawn_particles(saved)
    assert fluid.read_particles().wetness == saved.wetness


def test_each_liquid_takes_its_own():
    world, fluid, water = make()
    oil = fluid.create_liquid(LiquidDef.oil())
    water.spawn_box((0, 0), (1, 1))
    oil.spawn_box((2, 0), (3, 1))
    run(world, 3)
    saved = fluid.read_particles()
    parts = [saved.of_liquid(each.index) for each in (water, oil)]
    assert sum(part.count for part in parts) == saved.count
    assert set(parts[1].liquids) == {oil.index}
    assert min(parts[1].positions[::2]) > 1.5
    assert len(parts[1].positions) == 2 * parts[1].count
    assert parts[0].wetness == saved.wetness == array.array("f")
    assert oil.spawn_particles(parts[0]) == parts[0].count
    with pytest.raises(ValueError, match="without their liquids"):
        fluid.read_particles(fields=("positions",)).of_liquid(0)


def test_a_reused_readout_drops_what_the_new_fluid_lacks():
    world, fluid, jelly = make(LiquidDef.jelly())
    jelly.spawn_box((0, 0), (1, 1))
    out = fluid.read_particles()
    assert len(out.springs_formed) == out.count
    _, other, water = make()
    water.spawn_circle((0, 1), 0.2)
    assert len(other.read_particles(out).springs_formed) == 0


# -- made by hand --------------------------------------------------------------


def test_points_become_particles_at_rest():
    _, fluid, water = make()
    assert water.spawn_particles([(0, 1), (0.5, 1), (1, 1)]) == 3
    back = fluid.read_particles()
    assert [tuple(back.position(i)) for i in range(3)] == [(0, 1), (0.5, 1), (1, 1)]
    assert set(back.velocities_x) == {0.0}
    assert list(back.sizes) == pytest.approx([fluid.particle_spacing] * 3)
    assert water.spawn_particles([]) == 0


def test_a_preview_can_be_spawned():
    _, fluid, water = make()
    ghost = FluidParticles(positions=water.preview_circle((0, 1), 0.5))
    assert water.spawn_particles(ghost) == fluid.particle_count > 50


def test_numpy_arrays_will_do():
    np = pytest.importorskip("numpy")
    _, fluid, water = make()
    points = np.array([[0, 1], [1, 1]], np.float32)
    assert water.spawn_particles(FluidParticles(positions=points)) == 2
    with pytest.raises(TypeError, match="positions"):
        water.spawn_particles(FluidParticles(positions=points.astype(np.float64)))
    assert fluid.particle_count == 2


def test_a_full_fluid_takes_the_first_ones():
    _, fluid, water = make(capacity=2, max_capacity=2)
    assert water.spawn_particles([(0, 1), (1, 1), (2, 1)]) == 2
    assert fluid.particle_count == 2


def floats(*values):
    return array.array("f", values)


@pytest.mark.parametrize(
    "fields, field",
    [
        ({"positions": floats(math.nan, 0, 1, 1)}, "positions"),
        ({"velocities_x": floats(0, math.inf)}, "velocities_x"),
        ({"velocities_y": floats(0, math.inf)}, "velocities_y"),
        ({"sizes": floats(1, 99)}, "sizes"),
        ({"wetness": floats(0, 2)}, "wetness"),
        ({"shear_stresses": floats(0, 0, 0, math.nan)}, "shear_stresses"),
        ({"ids": array.array("i", [4, 4])}, "ids"),
    ],
)
def test_a_bad_value_is_named_and_adds_nothing(fields, field):
    _, fluid, water = make()
    fields = {"positions": floats(0, 1, 1, 1), **fields}
    with pytest.raises(InvalidInputError) as caught:
        water.spawn_particles(FluidParticles(**fields), FluidSprings())
    assert caught.value.field == field
    assert fluid.particle_count == 0


@pytest.mark.parametrize("ends", [([1], [1]), ([1, 2], [2, 1])])
def test_bad_springs_are_named(ends):
    _, fluid, jelly = make(LiquidDef.jelly())
    particles = FluidParticles(
        positions=floats(0, 1, 0.05, 1), ids=array.array("i", [1, 2])
    )
    a, b = (array.array("i", each) for each in ends)
    springs = FluidSprings(a, b, floats(*[0.05] * len(a)))
    with pytest.raises(InvalidInputError) as caught:
        jelly.spawn_particles(particles, springs)
    assert caught.value.field == "springs"
    assert fluid.particle_count == 0


def test_arrays_c_would_read_past_are_refused():
    _, fluid, water = make()
    two = floats(0, 1, 1, 1)
    with pytest.raises(ValueError, match="1 sizes for 2 positions"):
        water.spawn_particles(FluidParticles(positions=two, sizes=floats(0.08)))
    with pytest.raises(ValueError, match="2 values a particle"):
        water.spawn_particles(FluidParticles(positions=floats(1, 2, 3)))
    ids = array.array("i", [1, 2])
    with pytest.raises(ValueError, match="one length"):
        water.spawn_particles(
            FluidParticles(positions=two, ids=ids), FluidSprings(ids, ids, floats(1))
        )
    with pytest.raises(TypeError, match="ids"):
        water.spawn_particles(FluidParticles(positions=two, ids=two), FluidSprings())
    assert fluid.particle_count == 0


# -- previews ------------------------------------------------------------------

SHAPES = {
    "box": ((-1, 0), (1, 1)),
    "circle": ((0, 1), 0.5),
    "capsule": ((0, 1), (1, 1), 0.3),
    "polygon": (BoxDef(1, 1), (0, 1), 0.5),
}


@pytest.mark.parametrize("shape", SHAPES)
def test_a_preview_is_what_the_spawn_adds(shape):
    world, fluid, water = make()
    # In the way, so there is a gap to preview.
    world.new_body().static().circle(0.2).position(0.2, 1).build()
    ghost = getattr(water, f"preview_{shape}")(*SHAPES[shape])
    assert fluid.particle_count == 0
    added = getattr(water, f"spawn_{shape}")(*SHAPES[shape])
    assert len(ghost) == 2 * added > 0
    assert fluid.read_particles().positions == ghost


def test_an_empty_preview():
    _, _, water = make()
    assert len(water.preview_circle((0, -0.1), 0.01)) == 0


@pytest.mark.parametrize(
    "preview, field",
    [
        (lambda w: w.preview_box((1, 1), (0, 0)), "lower_bound"),
        (lambda w: w.preview_circle((0, 0), -1), "radius"),
        (lambda w: w.preview_capsule((0, 0), (math.inf, 0), 1), "center2"),
        (lambda w: w.preview_polygon(BoxDef(1, 1), (math.nan, 0)), "origin"),
    ],
)
def test_a_bad_preview_says_what_is_wrong(preview, field):
    _, _, water = make()
    with pytest.raises(InvalidInputError) as caught:
        preview(water)
    assert caught.value.field == field
