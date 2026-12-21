"""A snapshot holds the world's fluid too: its liquids, emitters and particles."""

import pytest

from fluidfun import HAS_THREADS, World

DT = 1 / 60


class Recorder(World):
    """A world that writes down every report, in order."""

    def __init__(self, *args, **kwargs):
        self.log = []
        super().__init__(*args, **kwargs)

    def object_created(self, obj):
        assert obj.is_valid
        self.log.append(("created", obj))

    def object_destroyed(self, obj, cause):
        assert obj.is_valid
        self.log.append(("destroyed", obj, cause))


@pytest.fixture
def world():
    world = Recorder(gravity=(0, -10))
    yield world
    world.destroy()


def pool(world):
    """A tank with a pool, a box floating in it, and a tap on a moving body."""
    tank = world.add_body()
    tank.add_chain([(-3, 6), (-3, 0), (3, 0), (3, 6)], loop=False)
    box = world.new_body().dynamic().position(0, 3).box(0.6, 0.6, density=0.3).build()
    spout = world.new_body().kinematic().position(-2, 4).circle(0.1).build()
    fluid = world.create_fluid(particle_spacing=0.1)
    water = fluid.create_liquid()
    oil = fluid.create_liquid(density=0.7, viscosity=1.0)
    water.spawn_box((-2.8, 0.2), (2.8, 1.5))
    oil.spawn_box((-1, 3.6), (1, 4.2))
    tap = water.create_emitter(
        body=spout, point1=(-0.2, -0.3), point2=(0.2, -0.3), velocity=(0, -2)
    )
    return box, spout, fluid, water, oil, tap


def run(world, steps):
    hashes = []
    for _ in range(steps):
        world.step(DT)
        hashes.append(world.state_hash)
    return hashes


def positions(fluid):
    particles = fluid.read_particles()
    return [tuple(particles.position(i)) for i in range(fluid.particle_count)]


@pytest.mark.parametrize("threads", [1, 4])
def test_the_same_steps_again_give_the_same_states(threads):
    if threads > 1 and not HAS_THREADS:
        pytest.skip("this build has no threads")
    world = World(gravity=(0, -10), threads=threads)
    fluid = pool(world)[2]
    run(world, 40)
    snapshot = world.snapshot()
    before, count = positions(fluid), fluid.particle_count
    first = run(world, 90)
    end = positions(fluid)
    assert fluid.particle_count > count, "the tap should have been running"
    for _ in range(2):
        world.restore(snapshot)
        assert positions(fluid) == before
        assert run(world, 90) == first
        assert positions(fluid) == end
    world.destroy()


@pytest.mark.parametrize("what", ["fluid", "liquid", "emitter", "body"])
def test_what_was_destroyed_is_live_again_and_the_same_object(world, what):
    _, spout, fluid, water, oil, tap = pool(world)
    run(world, 10)
    snapshot = world.snapshot()
    after = run(world, 20)
    {"fluid": fluid, "liquid": water, "emitter": tap, "body": spout}[what].destroy()
    assert not tap.is_valid
    run(world, 2)
    world.restore(snapshot)
    assert world.fluid is fluid
    assert fluid.liquids == [water, oil]
    assert water.emitters == [tap] and oil.emitters == []
    assert run(world, 20) == after


def test_what_was_made_since_is_destroyed_and_names_nothing_else(world):
    _, _, fluid, water, oil, tap = pool(world)
    snapshot = world.snapshot()
    honey = fluid.create_liquid()
    second = water.create_emitter(point1=(0, 5), point2=(0.4, 5))
    world.restore(snapshot)
    assert not honey.is_valid and not second.is_valid
    assert fluid.liquids == [water, oil] and water.emitters == [tap]
    # fluidfun gives the same ids out again.
    new, new_tap = (
        fluid.create_liquid(),
        water.create_emitter(point1=(0, 5), point2=(0.4, 5)),
    )
    assert new.is_valid and new_tap.is_valid
    assert not honey.is_valid and not second.is_valid


def test_a_fluid_made_since_goes_and_another_can_be_made(world):
    empty = world.snapshot()
    _, _, fluid, water, _, _ = pool(world)
    full = world.snapshot()
    after = run(world, 20)
    world.restore(empty)
    assert world.fluid is None and not fluid.is_valid and not water.is_valid
    other = world.create_fluid()
    assert not fluid.is_valid
    world.restore(full)
    assert world.fluid is fluid and not other.is_valid
    assert run(world, 20) == after


def test_reports_the_fluid_too(world):
    _, _, fluid, water, oil, tap = pool(world)
    snapshot = world.snapshot()
    fluid.destroy()
    other = world.create_fluid()
    syrup = other.create_liquid()
    world.log.clear()
    world.restore(snapshot)
    assert world.log == [
        ("destroyed", syrup, snapshot),
        ("destroyed", other, snapshot),
        ("created", fluid),
        ("created", water),
        ("created", tap),
        ("created", oil),
    ]


def test_settings_go_back(world):
    _, _, _, water, oil, tap = pool(world)
    water.set_cohesion_between(oil, 0.25)
    snapshot = world.snapshot()
    then = water.to_def()
    water.set_def(oil.to_def())
    water.set_cohesion_between(oil, 0.5)
    tap.enabled = False
    world.restore(snapshot)
    assert water.to_def() == then
    assert water.get_cohesion_between(oil) == 0.25
    assert tap.enabled
