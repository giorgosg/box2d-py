"""Asking the liquid: body state, events, sensor area, measuring, surface."""

import pytest

from fluidfun import (
    AABB,
    FluidAmount,
    FluidBodyState,
    LiquidDef,
    ShapeProxy,
    Vec2,
    World,
)

POOL = AABB((-1, 0), (1, 0.6))


@pytest.fixture
def world():
    made = World()
    # A floor and walls, so the pool keeps its depth.
    made.new_body().static().box(3, 0.2).position(0, -0.1).build()
    for x in (-1.1, 1.1):
        made.new_body().static().box(0.2, 2).position(x, 1).build()
    yield made
    if made.is_valid:
        made.destroy()


@pytest.fixture
def fluid(world):
    return world.create_fluid()


@pytest.fixture
def water(fluid):
    liquid = fluid.create_liquid()
    liquid.spawn_box(POOL.lower, POOL.upper)
    return liquid


def run(world, steps):
    for _ in range(steps):
        world.step(1 / 60, 4)


def ball(world, y, density=0.5):
    body = world.new_body().dynamic().position(0, y).build()
    body.add_circle(radius=0.15, density=density)
    return body


# -- body state ----------------------------------------------------------------


def test_a_floating_body_is_in_liquid_and_pushed_up(world, fluid, water):
    floater = ball(world, 0.5)
    run(world, 90)
    state = fluid.get_body_state(floater)
    assert state.in_liquid and state.liquid is water
    assert 0.2 < state.submerged < 0.8
    assert state.force.y > 0


def test_a_body_away_from_liquid_reads_zero(world, fluid, water):
    far = world.new_body().dynamic().position(10, 10).build()
    far.add_circle(radius=0.2)
    world.step(1 / 60, 4)
    assert fluid.get_body_state(far) == FluidBodyState()


def test_a_static_body_never_feels_liquid(world, fluid, water):
    post = world.new_body().static().position(0, 0.3).circle(0.1).build()
    run(world, 5)
    assert fluid.get_body_state(post).in_liquid is False


def test_body_state_names_the_liquid_most_of_the_reach_is(world, fluid):
    fluid.create_liquid().spawn_box((-1, 0), (0, 0.6))
    oil = fluid.create_liquid(LiquidDef.oil())
    oil.spawn_box((0.4, 0), (1, 0.6))
    body = world.new_body().kinematic().position(0.7, 0.3).build()
    body.add_circle(radius=0.1)
    world.step(1 / 60, 4)
    assert fluid.get_body_state(body).liquid is oil


# -- events --------------------------------------------------------------------


def collect(world, fluid, steps):
    seen = {"body_begin": [], "body_end": [], "sensor_begin": [], "sensor_end": []}
    for _ in range(steps):
        world.step(1 / 60, 4)
        events = fluid.get_events()
        for kind in seen:
            seen[kind] += getattr(events, kind)
    return seen


def test_a_body_dropped_in_begins_with_its_liquid(world, fluid, water):
    dropped = ball(world, 1.5)
    seen = collect(world, fluid, 60)
    begun = [event for event in seen["body_begin"] if event.body is dropped]
    assert len(begun) == 1
    assert begun[0].begin is True and begun[0].liquid is water


def test_a_body_whose_liquid_drains_away_ends(world, fluid, water):
    # Draining, not lifting: a body rising out of a pool carries up the
    # particles lying on it, so it stays in liquid.
    sunk = world.new_body().kinematic().position(0, 0.3).build()
    sunk.add_circle(radius=0.1)
    run(world, 2)
    fluid.remove(AABB((-5, -5), (5, 5)))
    seen = collect(world, fluid, 2)
    ended = [event for event in seen["body_end"] if event.body is sunk]
    assert len(ended) == 1 and ended[0].begin is False and ended[0].liquid is None
    assert fluid.get_body_state(sunk).in_liquid is False


def test_destroying_a_body_in_liquid_ends_it_with_no_body(world, fluid, water):
    sunk = world.new_body().kinematic().position(0, 0.3).build()
    sunk.add_circle(radius=0.1)
    run(world, 2)
    sunk.destroy()
    seen = collect(world, fluid, 2)
    assert any(event.body is None for event in seen["body_end"])


def test_a_sensor_filling_begins_and_draining_ends(world, fluid, water):
    sensor = world.new_body().static().position(0, 0.2)
    sensor = sensor.box(0.4, 0.2, is_sensor=True).build().shapes[0]
    seen = collect(world, fluid, 2)
    assert [event.sensor for event in seen["sensor_begin"]] == [sensor]
    assert seen["sensor_begin"][0].liquid is water
    fluid.remove(POOL)
    seen = collect(world, fluid, 2)
    assert [event.sensor for event in seen["sensor_end"]] == [sensor]
    assert seen["sensor_end"][0].begin is False
    assert seen["sensor_end"][0].liquid is water


def test_a_sensor_tells_its_liquids_apart(world, fluid, water):
    sensor = world.new_body().static().position(0, 0.3)
    sensor = sensor.box(1.8, 0.5, is_sensor=True).build().shapes[0]
    collect(world, fluid, 2)
    oil = fluid.create_liquid(LiquidDef.oil())
    fluid.remove(AABB((-1, 0), (0, 1)))
    oil.spawn_box((-1, 0), (-0.1, 0.6))
    seen = collect(world, fluid, 1)
    assert [event.liquid for event in seen["sensor_begin"]] == [oil]
    each = [fluid.get_sensor_area(sensor, liquid) for liquid in (water, oil)]
    assert min(each) > 0.1
    assert fluid.get_sensor_area(sensor) == pytest.approx(sum(each))
    oil.destroy()
    seen = collect(world, fluid, 1)
    # Destroying the liquid ends it, and its wrapper is gone by then.
    assert [event.sensor for event in seen["sensor_end"]] == [sensor]
    assert seen["sensor_end"][0].liquid is None


def test_no_liquid_no_events(world, fluid):
    events = fluid.get_events()
    assert events.body_begin == events.body_end == []
    assert events.sensor_begin == events.sensor_end == []


# -- sensor area and measuring -------------------------------------------------


def test_a_sensor_under_liquid_reads_near_its_area(world, fluid, water):
    sensor = world.new_body().static().position(0, 0.2)
    sensor = sensor.box(0.8, 0.3, is_sensor=True).build().shapes[0]
    run(world, 30)
    assert fluid.get_sensor_area(sensor) == pytest.approx(0.8 * 0.3, rel=0.35)


def test_a_solid_shape_holds_no_liquid(world, fluid, water):
    solid = world.new_body().static().position(0, 0.2).box(0.4, 0.2).build()
    run(world, 2)
    assert fluid.get_sensor_area(solid.shapes[0]) == 0


def test_measure_counts_what_a_region_holds(world, fluid, water):
    total = fluid.measure(POOL)
    assert total.count == fluid.particle_count
    assert total.area == pytest.approx(2 * 0.6, rel=0.2)
    assert total.mass == pytest.approx(total.area * water.to_def().density)
    half = fluid.measure(AABB((-1, 0), (0, 0.6)))
    assert 0.4 < half.count / total.count < 0.6
    proxy = fluid.measure(ShapeProxy.box(1, 0.6, center=(-0.5, 0.3)))
    assert proxy.count == pytest.approx(half.count, rel=0.1)
    assert fluid.measure(AABB((5, 5), (6, 6))) == FluidAmount()


def test_measure_one_liquid(world, fluid, water):
    heavy = fluid.create_liquid(LiquidDef(density=3))
    heavy.spawn_box((-0.5, 0.7), (0.5, 0.9))
    only_heavy = fluid.measure(AABB((-1, 0), (1, 1)), liquid=heavy)
    assert 0 < only_heavy.count < fluid.particle_count
    assert only_heavy.mass == pytest.approx(3 * only_heavy.area)


# -- the surface ---------------------------------------------------------------


def test_the_surface_is_the_top_of_the_liquid(world, fluid, water):
    # A spawn has no density until a step: all of it reads as spray.
    assert fluid.get_surface_height((0, 5)) is None
    world.step(1 / 60, 4)
    surface = fluid.get_surface_height((0, 5))
    assert isinstance(surface, Vec2)
    assert surface.x == pytest.approx(0)
    assert surface.y == pytest.approx(0.6, abs=0.08)
    # From below the surface too: it is the top of that column.
    below = fluid.get_surface_height((0, 0.1))
    assert below is not None and below.y == pytest.approx(surface.y)


def test_no_liquid_below_no_surface(fluid, water):
    assert fluid.get_surface_height((5, 5)) is None
