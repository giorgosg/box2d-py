"""What Box2D 3.3 changed for the binding.

Box2D 3.3 took the motion locks off the body: fixed_rotation is back as a
body flag, and a motion lock joint keeps a body from moving along x or y. It
also added a cap on the revolute joint's spring and its own buoyancy for a
flat water line, a chain builder that merges polygons into chain loops, and
a count of the tasks a step hands to the thread pool.
"""

import math

import pytest

from fluidfun import (
    HAS_THREADS,
    BoxDef,
    ChainResult,
    InvalidInputError,
    MotionLockJoint,
    MotionLockJointDef,
    PolygonDef,
    World,
    compute_chains,
)

DT = 1 / 60


def run(world, seconds):
    for _ in range(round(seconds / DT)):
        world.step(DT, 4)


@pytest.fixture
def ground(world):
    return world.add_body()


def a_box(world, position=(0, 5), **kwargs):
    body = world.add_body(body_type="dynamic", position=position, **kwargs)
    body.add_box(1, 1)
    return body


# -- the motion lock joint ----------------------------------------------------------


def test_a_lock_on_x_lets_the_body_fall_straight_down(world, ground):
    body = a_box(world, linear_velocity=(3, 0))
    world.add_motion_lock_joint(ground, body, anchor=(0, 5), lock_linear_x=True)
    run(world, 1.0)
    assert body.position.x == pytest.approx(0.0, abs=1e-3)
    assert body.position.y < 1.0


def test_a_lock_on_y_lets_the_body_slide_but_not_fall(world, ground):
    body = a_box(world, linear_velocity=(3, 0))
    world.add_motion_lock_joint(ground, body, anchor=(0, 5), lock_linear_y=True)
    run(world, 1.0)
    assert body.position.y == pytest.approx(5.0, abs=1e-2)
    assert body.position.x > 2.0


def test_both_locks_hold_the_body_at_a_point_it_may_still_turn_about(world, ground):
    body = a_box(world, angular_velocity=2.0)
    world.add_motion_lock_joint(
        ground, body, anchor=(0, 5), lock_linear_x=True, lock_linear_y=True
    )
    run(world, 1.0)
    assert body.position.x == pytest.approx(0.0, abs=1e-2)
    assert body.position.y == pytest.approx(5.0, abs=1e-2)
    assert abs(body.rotation) > 0.5


def test_the_locks_switch_on_and_off_while_the_joint_lives(world, ground):
    body = a_box(world)
    lock = world.add_motion_lock_joint(ground, body, anchor=(0, 5), lock_linear_y=True)
    assert isinstance(lock, MotionLockJoint)
    assert (lock.lock_linear_x, lock.lock_linear_y) == (False, True)
    run(world, 0.5)
    assert body.position.y == pytest.approx(5.0, abs=1e-2)

    lock.lock_linear_y = False
    lock.lock_linear_x = True
    # At rest it fell asleep, and a lock changed does not wake it.
    body.awake = True
    assert (lock.lock_linear_x, lock.lock_linear_y) == (True, False)
    run(world, 0.5)
    assert body.position.y < 4.5


def test_the_joint_reads_back_as_its_definition(world, ground):
    body = a_box(world)
    made = MotionLockJointDef(ground, body, anchor=(0, 5), lock_linear_x=True)
    lock = world.add_joint(made)
    again = lock.to_def()
    assert type(again) is MotionLockJointDef
    assert (again.lock_linear_x, again.lock_linear_y) == (True, False)


# -- fixed rotation ---------------------------------------------------------------


def test_fixed_rotation_keeps_a_body_from_turning(world):
    body = a_box(world, fixed_rotation=True)
    assert body.fixed_rotation is True
    body.apply_torque(50.0)
    run(world, 0.5)
    assert body.rotation == 0.0


def test_fixed_rotation_set_live_stops_the_spin_and_keeps_the_inertia(world):
    body = a_box(world, angular_velocity=3.0)
    inertia = body.rotational_inertia
    body.fixed_rotation = True
    assert body.angular_velocity == 0.0
    assert body.rotational_inertia == inertia

    body.fixed_rotation = False
    body.apply_torque(50.0)
    run(world, 0.25)
    assert body.angular_velocity != 0.0


# -- the revolute joint's spring cap ------------------------------------------------


def sag(world, ground, **spring):
    """How far a weighted arm on a sprung hinge droops below level."""
    arm = world.add_body(body_type="dynamic", position=(1, 5))
    arm.add_box(2, 0.2, density=20)
    world.add_revolute_joint(
        ground,
        arm,
        anchor=(0, 5),
        enable_spring=True,
        spring_hertz=5.0,
        spring_damping_ratio=1.0,
        **spring,
    )
    run(world, 2.0)
    return -arm.rotation


def test_a_capped_spring_lets_the_arm_droop_further():
    sags = []
    for spring in ({}, {"max_spring_torque": 10.0}):
        world = World(gravity=(0, -10))
        try:
            sags.append(sag(world, world.add_body(), **spring))
        finally:
            world.destroy()
    uncapped, capped = sags
    assert capped > uncapped + 0.5


def test_the_spring_cap_reads_and_writes(world, ground):
    arm = a_box(world)
    hinge = world.add_revolute_joint(ground, arm, anchor=(0, 5))
    assert hinge.max_spring_torque == pytest.approx(3.4028235e38)
    hinge.max_spring_torque = 12.5
    assert hinge.max_spring_torque == 12.5
    made = world.add_revolute_joint(ground, a_box(world), max_spring_torque=4.0)
    assert made.to_def().max_spring_torque == 4.0


# -- Box2D's own buoyancy -----------------------------------------------------------


def float_a_box(density, seconds=4.0):
    world = World(gravity=(0, -10))
    try:
        body = world.add_body(body_type="dynamic", position=(0, 2))
        shape = body.add_box(1, 1, density=density)
        for _ in range(round(seconds / DT)):
            shape.apply_buoyancy(water_position=(0, 0), linear_drag=2.0)
            world.step(DT, 4)
        return body.position.y
    finally:
        world.destroy()


def test_a_light_box_floats_with_its_share_under_the_line():
    # Half as dense as the water: it floats with half of itself under.
    assert float_a_box(0.5) == pytest.approx(0.0, abs=0.1)


def test_a_box_denser_than_the_water_sinks():
    assert float_a_box(2.0) < -5.0


def test_buoyancy_before_the_first_step_does_nothing(world):
    body = a_box(world)
    body.shapes[0].apply_buoyancy(water_position=(0, 10))
    assert body.linear_velocity == (0, 0)


def test_a_water_normal_that_is_not_a_unit_vector_is_refused(world):
    shape = a_box(world).shapes[0]
    with pytest.raises(InvalidInputError) as raised:
        shape.apply_buoyancy(water_normal=(0, 2))
    assert raised.value.field == "water_normal"
    assert raised.value.value == (0, 2)


def test_a_negative_density_is_refused(world):
    shape = a_box(world).shapes[0]
    with pytest.raises(InvalidInputError) as raised:
        shape.apply_buoyancy(density=-1.0)
    assert raised.value.field == "density"
    assert math.isclose(raised.value.value, -1.0)


# -- the chain builder --------------------------------------------------------------


def loop_area(points):
    return 0.5 * sum(
        a.x * b.y - b.x * a.y for a, b in zip(points, points[1:] + points[:1])
    )


def test_a_row_of_boxes_welds_into_one_rectangle():
    # Float noise on the seams, as tiles placed by hand have.
    row = [
        BoxDef(1, 1, offset=(i + 0.0001 * (i - 1), 0.0001 * (i - 1))) for i in range(3)
    ]
    result = compute_chains(row)
    assert result.status == "success"
    assert len(result.chains) == 1
    assert len(result.chains[0]) == 4
    # Counter-clockwise, as a chain wants, so its normals face out.
    assert loop_area(result.chains[0]) == pytest.approx(3.0, abs=0.01)


def test_boxes_meeting_at_a_corner_say_so():
    boxes = [BoxDef(1, 1, offset=(0.5, 0.5)), BoxDef(1, 1, offset=(1.5, 1.5))]
    result = compute_chains(boxes)
    assert result.status == "corner_touch"
    assert len(result.chains) == 1


def test_overlapping_boxes_say_so():
    boxes = [BoxDef(1, 1), BoxDef(1, 1)]
    assert compute_chains(boxes).status == "overlap"


def test_polygon_definitions_and_no_polygons_at_all():
    triangle = PolygonDef([(0, 0), (1, 0), (0, 1)])
    square = BoxDef(1, 1, offset=(0.5, -0.5))
    assert len(compute_chains([triangle, square]).chains) == 1
    assert compute_chains([]) == ChainResult([], "success")


def test_a_weld_tolerance_that_is_not_finite_is_refused():
    with pytest.raises(ValueError):
        compute_chains([BoxDef(1, 1)], weld_tolerance=math.nan)


def test_the_loops_make_a_chain_a_box_rests_on(world):
    tiles = [BoxDef(1, 1, offset=(x, 0)) for x in range(-5, 6)]
    ground = world.add_body()
    for points in compute_chains(tiles).chains:
        ground.add_chain(points, loop=True)
    box = a_box(world, position=(0, 3))
    run(world, 2.0)
    assert box.position.y == pytest.approx(1.0, abs=0.05)


# -- the step's counters ------------------------------------------------------------


@pytest.mark.skipif(not HAS_THREADS, reason="needs threads")
def test_enqueue_count_counts_the_tasks_handed_to_the_pool():
    single, threaded = World(), World(threads=4)
    try:
        for world in (single, threaded):
            for i in range(50):
                a_box(world, position=(0.1 * i, 1.1 * i))
            world.add_body().add_box(40, 1)
            run(world, 0.25)
        for world in (single, threaded):
            assert 0 < world.counters.enqueue_count <= world.counters.task_count
        assert threaded.counters.enqueue_count > single.counters.enqueue_count
    finally:
        single.destroy()
        threaded.destroy()
