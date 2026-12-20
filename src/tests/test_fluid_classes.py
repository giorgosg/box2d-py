"""A fluid, its liquids and their emitters take part in a world's class map
and its made and destroyed reports, as bodies, shapes and joints do.

So a program can give a liquid what it gives a body -- a name, an id, a
style, a record of what it spawned -- by naming its own class.
"""

import dataclasses

import pytest

from fluidfun import (
    Body,
    DestroyedError,
    Emitter,
    Fluid,
    Liquid,
    World,
    classes_with,
)


class Recorder(World):
    """A world that writes down every report, in order."""

    def __init__(self, *args, **kwargs):
        self.log = []
        super().__init__(*args, **kwargs)

    def object_created(self, obj):
        self.log.append(("created", obj))

    def object_destroyed(self, obj, cause):
        self.log.append(("destroyed", obj, cause))


@pytest.fixture
def world():
    world = Recorder()
    yield world
    world.destroy()


class Pool(Fluid):
    pass


class Paint(Liquid):
    """A liquid that keeps a colour and a record of what it spawned."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.colour = "blue"
        self.spawns = []

    def spawn_box(self, lower_bound, upper_bound, velocity=(0, 0)):
        added = super().spawn_box(lower_bound, upper_bound, velocity)
        self.spawns.append(("box", added))
        return added


class Tap(Emitter):
    pass


CLASSES = {Fluid: Pool, Liquid: Paint, Emitter: Tap}


# -- the class map -------------------------------------------------------------


def test_the_world_makes_the_mapped_fluid_liquid_and_emitter():
    world = World(classes=CLASSES)
    fluid = world.create_fluid()
    paint = fluid.create_liquid()
    tap = paint.create_emitter(point1=(0, 2), point2=(0.5, 2))
    assert type(fluid) is Pool
    assert type(paint) is Paint
    assert type(tap) is Tap
    # What the world hands back later is the same object.
    assert world.fluid is fluid
    assert fluid.liquids == [paint]
    assert paint.emitters == [tap]
    world.destroy()


def test_a_mapped_liquid_keeps_its_own_attributes_and_overrides():
    world = World(classes=CLASSES)
    paint = world.create_fluid().create_liquid()
    assert paint.colour == "blue"
    added = paint.spawn_box((-0.5, 0), (0.5, 1))
    assert added > 0
    assert paint.spawns == [("box", added)]
    world.destroy()


def test_class_for_answers_for_the_fluid_classes():
    world = World(classes=CLASSES)
    assert world.class_for(Liquid) is Paint
    assert World().class_for(Liquid) is Liquid
    world.destroy()


def test_classes_with_mixes_into_a_liquid():
    class Named:
        name = "unnamed"

    classes = classes_with(Named, Liquid)
    assert list(classes) == [Liquid]
    world = World(classes=classes)
    liquid = world.create_fluid().create_liquid()
    assert isinstance(liquid, Named) and isinstance(liquid, Liquid)
    assert liquid.name == "unnamed"
    world.destroy()


@pytest.mark.parametrize(
    "classes, error",
    [
        ({Liquid: Pool}, TypeError),
        ({Emitter: Paint}, TypeError),
        ({Fluid: Body}, TypeError),
    ],
)
def test_a_fluid_class_maps_only_to_a_subclass_of_itself(classes, error):
    with pytest.raises(error):
        World(classes=classes)


def test_a_liquid_class_that_fails_leaves_no_liquid_behind():
    class Broken(Liquid):
        def __init__(self, *args, **kwargs):
            raise RuntimeError("no")

    world = World(classes={Liquid: Broken})
    fluid = world.create_fluid()
    with pytest.raises(RuntimeError, match="no"):
        fluid.create_liquid()
    assert fluid.liquid_count == 0
    assert fluid.liquids == []
    world.destroy()


def test_a_fluid_class_that_fails_leaves_the_world_free_for_another():
    class Broken(Fluid):
        def __init__(self, *args, **kwargs):
            raise RuntimeError("no")

    world = World(classes={Fluid: Broken})
    with pytest.raises(RuntimeError, match="no"):
        world.create_fluid()
    assert world.fluid is None
    world.destroy()

    world = World()
    world.create_fluid()
    world.destroy()


def test_an_emitter_class_that_fails_leaves_no_emitter_behind():
    class Broken(Emitter):
        def __init__(self, *args, **kwargs):
            raise RuntimeError("no")

    world = World(classes={Emitter: Broken})
    water = world.create_fluid().create_liquid()
    with pytest.raises(RuntimeError, match="no"):
        water.create_emitter(point1=(0, 2), point2=(0.5, 2), velocity=(0, -2))
    assert water.emitters == []
    for _ in range(30):
        world.step(1 / 60, 4)
    assert world.fluid.particle_count == 0
    world.destroy()


# -- made ----------------------------------------------------------------------


def test_a_fluid_liquid_and_emitter_are_reported_as_made(world):
    fluid = world.create_fluid()
    water = fluid.create_liquid()
    tap = water.create_emitter(point1=(0, 2), point2=(0.5, 2))
    assert world.log == [
        ("created", fluid),
        ("created", water),
        ("created", tap),
    ]


def test_a_liquid_is_whole_and_findable_when_reported():
    seen = []

    class Looking(World):
        def object_created(self, obj):
            if isinstance(obj, Liquid):
                seen.append((obj in obj.fluid.liquids, obj.to_def().viscosity))

    world = Looking()
    world.create_fluid().create_liquid(viscosity=2.0)
    assert seen == [(True, 2.0)]
    world.destroy()


def test_an_error_in_object_created_reaches_the_caller_and_the_liquid_stays():
    class Raising(World):
        def object_created(self, obj):
            if isinstance(obj, Liquid):
                raise ValueError("listener")

    world = Raising()
    fluid = world.create_fluid()
    with pytest.raises(ValueError, match="listener"):
        fluid.create_liquid()
    (liquid,) = fluid.liquids
    assert liquid.is_valid
    world.destroy()


# -- destroyed -----------------------------------------------------------------


def _fluid_with_two_liquids(world):
    fluid = world.create_fluid()
    water = fluid.create_liquid()
    oil = fluid.create_liquid()
    tap = water.create_emitter(point1=(0, 2), point2=(0.5, 2))
    drip = oil.create_emitter(point1=(1, 2), point2=(1.5, 2))
    world.log.clear()
    return fluid, water, oil, tap, drip


def test_a_fluid_reports_each_liquids_emitters_then_the_liquid_then_itself(world):
    fluid, water, oil, tap, drip = _fluid_with_two_liquids(world)
    fluid.destroy()
    assert world.log == [
        ("destroyed", tap, fluid),
        ("destroyed", water, fluid),
        ("destroyed", drip, fluid),
        ("destroyed", oil, fluid),
        ("destroyed", fluid, fluid),
    ]
    assert not any(obj.is_valid for obj in (fluid, water, oil, tap, drip))
    assert world.fluid is None


def test_a_liquid_reports_its_emitters_then_itself(world):
    fluid, water, oil, tap, drip = _fluid_with_two_liquids(world)
    water.destroy()
    assert world.log == [("destroyed", tap, water), ("destroyed", water, water)]
    assert fluid.liquids == [oil]
    assert oil.emitters == [drip]


def test_an_emitter_reports_only_itself(world):
    fluid, water, oil, tap, drip = _fluid_with_two_liquids(world)
    tap.destroy()
    assert world.log == [("destroyed", tap, tap)]
    assert water.emitters == []
    assert water.is_valid


def test_destroying_a_body_reports_the_emitters_on_it(world):
    water = world.create_fluid().create_liquid()
    sprinkler = world.add_body("kinematic", position=(0, 3))
    other = world.add_body("kinematic", position=(3, 3))
    on_it = water.create_emitter(body=sprinkler, point1=(0, 0), point2=(0.3, 0))
    elsewhere = water.create_emitter(body=other, point1=(0, 0), point2=(0.3, 0))
    fixed = water.create_emitter(point1=(5, 2), point2=(5.3, 2))
    world.log.clear()
    sprinkler.destroy()
    assert world.log == [
        ("destroyed", on_it, sprinkler),
        ("destroyed", sprinkler, sprinkler),
    ]
    assert not on_it.is_valid
    with pytest.raises(DestroyedError):
        on_it.to_def()
    assert water.emitters == [elsewhere, fixed]


def test_an_emitter_moved_to_another_body_goes_with_that_one(world):
    water = world.create_fluid().create_liquid()
    first = world.add_body("kinematic")
    second = world.add_body("kinematic")
    tap = water.create_emitter(body=first, point1=(0, 0), point2=(0.3, 0))
    tap.set_def(dataclasses.replace(tap.to_def(), body=second))
    world.log.clear()
    first.destroy()
    assert world.log == [("destroyed", first, first)]
    second.destroy()
    assert world.log[1:] == [
        ("destroyed", tap, second),
        ("destroyed", second, second),
    ]


def test_a_destroyed_liquid_can_still_be_read_when_reported():
    read = []

    class Reading(World):
        def object_destroyed(self, obj, cause):
            if isinstance(obj, Liquid):
                read.append((obj.index, obj.to_def().viscosity, obj.fluid.liquid_count))

    world = Reading()
    fluid = world.create_fluid()
    fluid.create_liquid()
    syrup = fluid.create_liquid(viscosity=2.0)
    syrup.destroy()
    assert read == [(1, 2.0, 2)]
    world.destroy()


def test_the_world_reports_its_fluid_with_everything_else():
    world = Recorder()
    fluid = world.create_fluid()
    water = fluid.create_liquid()
    body = world.add_body("kinematic")
    on_body = water.create_emitter(body=body, point1=(0, 0), point2=(0.3, 0))
    fixed = water.create_emitter(point1=(5, 2), point2=(5.3, 2))
    world.log.clear()
    world.destroy()
    gone = [entry[1] for entry in world.log]
    assert all(entry[2] is world for entry in world.log)
    assert sorted(map(id, gone)) == sorted(
        map(id, [body, on_body, fixed, water, fluid])
    )
    # Children before parents.
    assert gone.index(on_body) < gone.index(body)
    assert gone.index(on_body) < gone.index(water)
    assert gone.index(fixed) < gone.index(water) < gone.index(fluid)
    for obj in gone:
        assert obj.is_valid is False
    with pytest.raises(DestroyedError):
        water.to_def()


def test_destroying_twice_reports_once(world):
    fluid, water, oil, tap, drip = _fluid_with_two_liquids(world)
    water.destroy()
    water.destroy()
    tap.destroy()
    fluid.destroy()
    fluid.destroy()
    assert [entry[1] for entry in world.log] == [tap, water, drip, oil, fluid]


def test_destroying_again_from_a_report_is_a_no_op():
    class Again(Recorder):
        def object_destroyed(self, obj, cause):
            super().object_destroyed(obj, cause)
            obj.destroy()
            if isinstance(obj, Emitter):
                obj.liquid.destroy()

    world = Again()
    fluid = world.create_fluid()
    water = fluid.create_liquid()
    tap = water.create_emitter(point1=(0, 2), point2=(0.5, 2))
    world.log.clear()
    fluid.destroy()
    assert world.log == [
        ("destroyed", tap, fluid),
        ("destroyed", water, fluid),
        ("destroyed", fluid, fluid),
    ]
    world.destroy()


def test_a_report_cannot_add_to_a_fluid_liquid_or_body_that_is_going():
    refused = []

    class Adding(World):
        def object_destroyed(self, obj, cause):
            try:
                if isinstance(obj, Fluid):
                    obj.create_liquid()
                elif isinstance(obj, Liquid):
                    obj.create_emitter()
                elif isinstance(obj, Body):
                    self.fluid.liquids[0].create_emitter(body=obj)
            except RuntimeError as error:
                refused.append(str(error))

    world = Adding()
    fluid = world.create_fluid()
    water = fluid.create_liquid()
    world.add_body("kinematic").destroy()
    fluid.destroy()
    assert refused == [
        "cannot add to a body while it is being destroyed",
        "cannot add to a liquid while it is being destroyed",
        "cannot add to a fluid while it is being destroyed",
    ]
    assert not water.is_valid
    world.destroy()


def test_an_error_in_object_destroyed_comes_after_the_destroy_completes():
    class Raising(World):
        def object_destroyed(self, obj, cause):
            raise ValueError(type(obj).__name__)

    world = Raising()
    fluid = world.create_fluid()
    water = fluid.create_liquid()
    with pytest.raises(ValueError, match="Liquid"):
        fluid.destroy()
    assert not water.is_valid and not fluid.is_valid
    assert world.fluid is None
    world.create_fluid()
    with pytest.raises(ValueError, match="Fluid"):
        world.destroy()


def test_a_destroy_refused_mid_step_reports_nothing(world):
    fluid, water, oil, tap, drip = _fluid_with_two_liquids(world)
    body = world.add_body(body_type="dynamic")
    body.add_polygon([(0, 0), (1, 0), (0, 1)], enable_pre_solve_events=True)
    ground = world.add_body(position=(0, -0.5))
    ground.add_box(10, 1, enable_pre_solve_events=True)
    attempts = []

    def destroy_mid_step(shape_a, shape_b, manifold):
        for obj in (tap, water, fluid):
            try:
                obj.destroy()
            except RuntimeError:
                attempts.append(type(obj).__name__)
        return True

    world.pre_solve = destroy_mid_step
    world.log.clear()
    for _ in range(10):
        world.step(1 / 60, 4)

    assert attempts[:3] == ["Emitter", "Liquid", "Fluid"]
    assert world.log == []
    assert tap.is_valid and water.is_valid and fluid.is_valid
