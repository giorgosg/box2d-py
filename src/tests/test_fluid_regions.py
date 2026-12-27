"""Acting on the liquid: regions, removing, pushing, explosions and emitters."""

import math
import pathlib
import re

import pytest

from fluidfun import (
    AABB,
    MAX_EMITTERS,
    DestroyedError,
    EmitterDef,
    FluidAmount,
    InvalidInputError,
    LiquidDef,
    ShapeProxy,
    World,
)

HEADER = (
    pathlib.Path(__file__).parents[2] / "box2d" / "include" / "box2d" / "fluidfun.h"
)

BLOCK = AABB((-1, 0), (1, 1))
LEFT = AABB((-1, 0), (0, 1))


@pytest.fixture
def world():
    made = World(gravity=(0, 0))
    yield made
    if made.is_valid:
        made.destroy()


@pytest.fixture
def fluid(world):
    return world.create_fluid()


def block_of(fluid, liquid_def=None):
    """A liquid filling BLOCK, and how many particles it took."""
    liquid = fluid.create_liquid(liquid_def)
    return liquid, liquid.spawn_box(BLOCK.lower, BLOCK.upper)


def velocities(fluid):
    particles = fluid.read_particles()
    return [particles.velocity(i) for i in range(particles.count)], particles


# -- regions -----------------------------------------------------------------------


def test_each_kind_of_region_holds_the_particles_inside_it(world, fluid):
    _, count = block_of(fluid)
    assert fluid.accelerate(BLOCK, (0, 0)) == count
    left = fluid.accelerate(LEFT, (0, 0))
    assert 0 < left < count

    proxy = ShapeProxy.box(1, 1, center=(-0.5, 0.5))
    assert fluid.accelerate(proxy, (0, 0)) == pytest.approx(left, abs=count // 20)

    sensor = world.new_body().static().position(-0.5, 0.5)
    sensor = sensor.box(1, 1, is_sensor=True).build().shapes[0]
    assert fluid.accelerate(sensor, (0, 0)) == pytest.approx(left, abs=count // 20)


def test_a_shape_region_follows_its_shape(world, fluid):
    block_of(fluid)
    body = world.new_body().kinematic().position(-0.5, 0.5).build()
    shape = body.add_circle(radius=0.3, is_sensor=True)
    inside = fluid.accelerate(shape, (0, 0))
    body.position = (10, 10)
    assert inside > 0 and fluid.accelerate(shape, (0, 0)) == 0


def test_a_region_is_an_aabb_a_shape_or_a_proxy(fluid):
    with pytest.raises(TypeError, match="AABB, a Shape or a ShapeProxy"):
        fluid.remove(((-1, 0), (1, 1)))


# -- removing ----------------------------------------------------------------------


def test_remove_takes_the_particles_inside(fluid):
    _, count = block_of(fluid)
    held = fluid.measure(LEFT)
    gone = fluid.remove(LEFT)
    assert gone == held and 0 < gone.count < count
    assert fluid.particle_count == count - gone.count
    assert fluid.remove(LEFT) == FluidAmount()


def test_remove_can_take_one_liquid(fluid):
    water, count = block_of(fluid)
    oil, _ = block_of(fluid, LiquidDef.oil())
    total = fluid.particle_count
    assert fluid.remove(BLOCK, liquid=oil).count == total - count
    particles = fluid.read_particles()
    assert set(particles.liquids) == {water.index}


def test_remove_can_be_capped_and_leaves_other_ids(fluid):
    block_of(fluid)
    before = set(fluid.read_particles().ids)
    each = fluid.measure(BLOCK).area / len(before)
    assert fluid.remove(BLOCK, max_area=0.5 * each) == FluidAmount()
    gone = fluid.remove(BLOCK, max_area=10.5 * each)
    assert gone.count == 10 and gone.area == pytest.approx(10 * each)
    after = set(fluid.read_particles().ids)
    assert after < before and len(before - after) == 10


def test_remove_takes_nothing_at_zero_or_below(fluid):
    # As when a pump's pipe is already full.
    block_of(fluid)
    assert fluid.remove(BLOCK, max_area=0) == FluidAmount()
    assert fluid.remove(BLOCK, max_area=-1) == FluidAmount()


def test_a_cap_that_is_not_finite_is_refused(fluid):
    _, count = block_of(fluid)
    with pytest.raises(InvalidInputError) as info:
        fluid.remove(BLOCK, max_area=math.inf)
    assert (info.value.field, info.value.value) == ("max_area", math.inf)
    assert fluid.particle_count == count


# -- pushing -----------------------------------------------------------------------


def test_accelerate_adds_to_velocities_inside_only(fluid):
    block_of(fluid)
    changed = fluid.accelerate(LEFT, (0, 2))
    moving, particles = velocities(fluid)
    fast = [v for v in moving if v.y == pytest.approx(2)]
    still = [v for v in moving if v.y == 0]
    assert len(fast) == changed and len(still) == particles.count - changed
    fluid.accelerate(LEFT, (0, 2))
    assert max(v.y for v in velocities(fluid)[0]) == pytest.approx(4)


def test_accelerate_can_push_one_liquid(fluid):
    water, _ = block_of(fluid)
    oil, _ = block_of(fluid, LiquidDef.oil())
    fluid.accelerate(BLOCK, (1, 0), liquid=water)
    moving, particles = velocities(fluid)
    for index, velocity in enumerate(moving):
        expected = 1 if particles.liquids[index] == water.index else 0
        assert velocity.x == pytest.approx(expected)
    assert oil.is_valid


def test_blend_velocity_moves_toward_a_velocity(fluid):
    block_of(fluid)
    fluid.accelerate(BLOCK, (4, 0))
    fluid.blend_velocity(BLOCK, (0, 0), 0.25)
    assert all(v.x == pytest.approx(3) for v in velocities(fluid)[0])
    fluid.blend_velocity(BLOCK, (0, 1), 1.0)
    assert all((v.x, v.y) == pytest.approx((0, 1)) for v in velocities(fluid)[0])


def test_a_bad_push_names_its_argument(fluid):
    block_of(fluid)
    with pytest.raises(InvalidInputError) as info:
        fluid.accelerate(BLOCK, (math.nan, 0))
    assert info.value.field == "velocity_change"
    with pytest.raises(InvalidInputError) as info:
        fluid.blend_velocity(BLOCK, (0, 0), math.inf)
    assert (info.value.field, info.value.value) == ("share", math.inf)


def test_pushed_liquid_moves_in_the_next_step(world, fluid):
    block_of(fluid)
    before = fluid.read_particles()
    centre = sum(before.positions[0::2]) / before.count
    fluid.accelerate(BLOCK, (3, 0))
    for _ in range(10):
        world.step(1 / 60, 4)
    after = fluid.read_particles()
    assert sum(after.positions[0::2]) / after.count > centre + 0.2


# -- explosions --------------------------------------------------------------------


def test_explode_throws_the_liquid_outward(fluid):
    block_of(fluid)
    pushed = fluid.explode((0, 0.5), radius=0.3, impulse_per_length=1.0)
    assert pushed > 0
    moving, particles = velocities(fluid)
    for index, velocity in enumerate(moving):
        if velocity.length > 0:
            away = particles.position(index) - (0, 0.5)
            assert velocity.dot(away) >= 0


def test_explode_spares_liquids_its_mask_leaves_out(fluid):
    block_of(fluid, LiquidDef(category_bits=0x2))
    assert fluid.explode((0, 0.5), 0.5, 1.0, mask=0x1) == 0
    assert fluid.explode((0, 0.5), 0.5, 1.0, mask=0x2) > 0


def test_the_worlds_explosion_throws_liquid_too(world, fluid):
    block_of(fluid)
    world.explode((0, 0.5), radius=0.5, impulse_per_length=1.0)
    assert any(v.length > 0 for v in velocities(fluid)[0])


def test_a_bad_explosion_names_its_field(fluid):
    with pytest.raises(InvalidInputError) as info:
        fluid.explode((0, 0), radius=-1.0, impulse_per_length=1.0)
    assert (info.value.field, info.value.value) == ("radius", -1.0)


# -- emitters ----------------------------------------------------------------------


def run(world, steps=30):
    for _ in range(steps):
        world.step(1 / 60, 4)


def test_an_emitter_pours_liquid(world, fluid):
    water = fluid.create_liquid()
    tap = water.create_emitter(point1=(0, 0), point2=(0.5, 0), velocity=(0, -2))
    assert water.emitters == [tap] and tap.liquid is water
    run(world, 60)
    # 0.5 m at 2 m/s, about 174 particles a second, before any merge.
    assert 100 < fluid.particle_count < 250


def test_an_emitter_along_its_mouth_emits_nothing(world, fluid):
    water = fluid.create_liquid()
    water.create_emitter(point1=(0, 0), point2=(1, 0), velocity=(2, 0))
    run(world)
    assert fluid.particle_count == 0


def test_a_disabled_emitter_emits_nothing(world, fluid):
    water = fluid.create_liquid()
    tap = water.create_emitter(velocity=(0, -2), enabled=False)
    assert tap.enabled is False
    run(world)
    assert fluid.particle_count == 0
    tap.enabled = True
    run(world)
    assert fluid.particle_count > 0


def test_an_emitter_stops_when_its_area_is_poured(world, fluid):
    water = fluid.create_liquid()
    tap = water.create_emitter(
        point1=(0, 0), point2=(0.5, 0), velocity=(0, -2), area=0.2
    )
    assert tap.area == pytest.approx(0.2)
    run(world, 60)
    # What is left is less than a particle.
    particle = 0.866 * fluid.particle_spacing**2
    assert 0 <= tap.area < particle * 1.001
    everywhere = AABB((-100, -100), (100, 100))
    poured = fluid.measure(everywhere).area
    assert poured + tap.area == pytest.approx(0.2, rel=1e-3)
    tap.area += 0.1
    run(world, 60)
    assert fluid.measure(everywhere).area == pytest.approx(0.3, abs=particle)


def test_a_pump_neither_makes_nor_loses_liquid(world, fluid):
    water, _ = block_of(fluid)
    everywhere = AABB((-100, -100), (100, 100))
    total = fluid.measure(everywhere).area
    outlet = water.create_emitter(
        point1=(0, 3), point2=(0.5, 3), velocity=(0, 2), area=0
    )
    pumped = 0.0
    for _ in range(30):
        taken = fluid.remove(LEFT, water, max_area=0.2 - outlet.area).area
        outlet.area += taken
        pumped += taken
        world.step(1 / 60, 4)
    assert pumped > 0.2
    now = fluid.measure(everywhere).area + outlet.area
    assert now == pytest.approx(total, rel=1e-3)


def test_a_negative_area_is_refused(fluid):
    water = fluid.create_liquid()
    with pytest.raises(InvalidInputError) as info:
        water.create_emitter(area=-1)
    assert (info.value.field, info.value.value) == ("area", -1.0)


def test_an_emitter_reads_back_and_changes(world, fluid):
    water = fluid.create_liquid()
    cart = world.new_body().dynamic().position(3, 3).box(0.5, 0.5).build()
    made = EmitterDef(
        body=cart, point1=(0, 0.3), point2=(0.2, 0.3), velocity=(0, 2), area=1.5
    )
    hose = water.create_emitter(made)
    assert hose.to_def() == made and hose.to_def().body is cart
    fixed = EmitterDef(point1=(1, 1), point2=(2, 1), velocity=(0, -1))
    hose.set_def(fixed)
    assert hose.to_def() == fixed and hose.to_def().body is None


def test_an_emitter_ends_with_its_body_or_liquid(world, fluid):
    water = fluid.create_liquid()
    cart = world.new_body().dynamic().position(3, 3).box(0.5, 0.5).build()
    hose = water.create_emitter(body=cart, velocity=(0, 2))
    tap = water.create_emitter(velocity=(0, -2))
    cart.destroy()
    assert not hose.is_valid and water.emitters == [tap]
    with pytest.raises(DestroyedError):
        hose.to_def()
    water.destroy()
    assert not tap.is_valid
    with pytest.raises(DestroyedError):
        water.emitters


def test_destroying_an_emitter_keeps_its_liquid(world, fluid):
    water = fluid.create_liquid()
    tap = water.create_emitter(velocity=(0, -2))
    run(world, 10)
    count = fluid.particle_count
    tap.destroy()
    tap.destroy()  # again: nothing
    assert water.emitters == [] and fluid.particle_count == count
    run(world, 10)
    assert fluid.particle_count <= count


def test_a_fluid_holds_at_most_max_emitters(fluid):
    water = fluid.create_liquid()
    for _ in range(MAX_EMITTERS):
        water.create_emitter()
    with pytest.raises(ValueError, match=str(MAX_EMITTERS)):
        water.create_emitter()


def test_max_emitters_is_the_headers():
    found = re.search(
        r"#define B2_MAX_EMITTERS (\d+)", HEADER.read_text(encoding="utf-8")
    )
    assert found and int(found[1]) == MAX_EMITTERS


def test_a_bad_emitter_names_its_field(world, fluid):
    water = fluid.create_liquid()
    with pytest.raises(InvalidInputError) as info:
        water.create_emitter(velocity=(math.nan, 0))
    assert info.value.field == "velocity"
    elsewhere = World()
    stranger = elsewhere.new_body().dynamic().build()
    with pytest.raises(InvalidInputError) as info:
        water.create_emitter(body=stranger)
    assert info.value.field == "body"
    elsewhere.destroy()


def test_an_emitter_def_is_data():
    tap = EmitterDef(point1=(0, 2), velocity=(0, -1), enabled=False)
    assert EmitterDef.from_dict(tap.to_dict()) == tap
    assert eval(repr(tap), {"EmitterDef": EmitterDef, "Vec2": type(tap.point1)}) == tap
    assert EmitterDef().to_dict() == {}
