# src/tests/test_body.py
import pytest
from fluidfun import World, Vec2, Box, Circle
from fluidfun._box2d import lib
from fluidfun.dataclasses import MassData
from pytest import approx


def aprx(a):
    return approx(a, rel=1e-3, abs=1e-3)


def test_basic_body():
    world = World()
    body = world.new_body().build()
    assert body.position == (0, 0)


def test_dynamic_body():
    world = World()
    body = world.new_body().dynamic().position(2.0, 3.0).build()
    assert body.position == (2.0, 3.0)


def test_box_shape():
    world = World()
    body = world.new_body().build()
    body.add_box(1.0, 2.0)
    # Basic shape existence check
    assert lib.b2Body_GetShapeCount(body._body_id) == 1


def test_circle_shape():
    world = World()
    body = world.new_body().build()
    body.add_circle(1.0)

    # Verify shape count
    assert lib.b2Body_GetShapeCount(body._body_id) == 1


def test_velocity_properties():
    world = World()
    body = world.new_body().dynamic().build()

    # Test linear velocity
    body.linear_velocity = (2.0, 3.0)
    assert body.linear_velocity == (2.0, 3.0)

    # Test angular velocity
    body.angular_velocity = 1.5
    assert pytest.approx(body.angular_velocity) == 1.5


def test_multiple_shapes():
    world = World()
    body = world.new_body().build()
    body.add_box(1.0, 2.0)
    body.add_circle(0.5)

    assert lib.b2Body_GetShapeCount(body._body_id) == 2


def test_position_updates():
    world = World()
    body = world.new_body().dynamic().position(1.0, 2.0).build()

    # Test initial position
    assert body.position == Vec2(1.0, 2.0)

    # Update position
    body.position = (3.0, 4.0)
    assert body.position == Vec2(3.0, 4.0)


def test_zero_velocity():
    world = World()
    body = world.new_body().dynamic().build()

    # Set zero velocity
    body.linear_velocity = (0.0, 0.0)
    body.angular_velocity = 0.0

    # Verify values
    assert body.linear_velocity == Vec2(0.0, 0.0)
    assert body.angular_velocity == 0.0


def test_body_type():
    world = World()

    # Dynamic body
    dynamic_body = world.new_body().dynamic().build()
    assert dynamic_body.type == "dynamic"

    # Static body
    static_body = world.new_body().static().build()
    assert static_body.type == "static"

    # Kinematic body
    kinematic_body = world.new_body().kinematic().build()
    assert kinematic_body.type == "kinematic"


def test_circle_shape_with_custom_center():
    world = World()
    body = world.new_body().build()
    body.add_circle(0.5, center=(1.0, 2.0), density=0.5)

    # Verify shape count and properties
    assert lib.b2Body_GetShapeCount(body._body_id) == 1


def test_static_body_type():
    world = World()
    body = world.new_body().build()
    assert body.type == "static"


def test_initial_velocity():
    world = World()
    body = (
        world.new_body()
        .dynamic()
        .linear_velocity(2.0, 3.0)
        .angular_velocity(1.5)
        .build()
    )

    # Test initial linear velocity
    assert body.linear_velocity == Vec2(2.0, 3.0)

    # Test initial angular velocity
    assert pytest.approx(body.angular_velocity) == 1.5


def test_sleep_enabled():
    world = World()
    body = world.new_body().dynamic().enable_sleep(False).build()

    # Verify sleep is disabled
    assert not body.enable_sleeping


def test_initial_position_reuse():
    world = World()
    body = world.new_body().dynamic().position(1.0, 2.0).build()

    # Test initial position
    assert body.position == Vec2(1.0, 2.0)

    # Update position using builder pattern
    body.position = (3.0, 4.0)
    assert body.position == Vec2(3.0, 4.0)


def test_restitution_and_sensors():
    world = World(gravity=(0, -10))

    # Create a bouncing ball
    ball = world.new_body().dynamic().position(0, 5).build()
    ball.add_circle(0.5, restitution=0.8)  # High restitution

    # Create static ground
    world.new_body().static().position(0, 0).build().add_box(10, 1)

    # Simulate drop
    y_positions = []
    for _ in range(10):
        world.step(1 / 60, 6)
        y_positions.append(ball.position.y)

    # Should bounce higher than 1 unit
    assert max(y_positions) > 1.0


def test_sensor_shape():
    world = World(gravity=(0, 0))

    # Create sensor
    sensor_body = world.new_body().static().build()
    sensor_body.add_box(2, 2, is_sensor=True)

    # Create overlapping dynamic body
    dynamic_body = world.new_body().dynamic().position(0, 0).build()
    dynamic_body.add_box(1, 1)

    # Sensor should detect overlap but no collision response
    for _ in range(50):
        world.step(1 / 60, 6)
    assert dynamic_body.position.x == aprx(0)
    assert dynamic_body.position.y == aprx(0)


def test_shape_removal():
    world = World()
    body = world.new_body().build()

    # Add two shapes
    body.add_box(1, 1)
    body.add_circle(0.5)

    assert lib.b2Body_GetShapeCount(body._body_id) == 2

    # Remove one shape
    removed = body.shapes[0]
    body.remove_shape(removed)

    assert lib.b2Body_GetShapeCount(body._body_id) == 1
    assert removed not in body.shapes
    assert not removed.is_valid, "the same as removed.destroy()"


def test_body_damping():
    world = World()

    body = (
        world.new_body()
        .dynamic()
        .linear_damping(0.5)
        .angular_damping(0.5)
        .linear_velocity(10, 0)
        .angular_velocity(5)
        .build()
    )

    # Initial velocities
    assert body.linear_velocity.x == 10
    assert body.angular_velocity == 5

    # Simulate damping
    for _ in range(50):
        world.step(1 / 60, 6)

    # Velocities should be reduced
    assert body.linear_velocity.x < 9
    assert body.angular_velocity < 4


def test_fixed_rotation():
    world = World()
    body = world.new_body().dynamic().fixed_rotation(True).build()

    # Apply torque
    body.apply_torque(10.0)
    world.step(1 / 60, 6)

    # With fixed rotation, angular velocity should remain 0
    assert body.angular_velocity == 0.0


def test_body_bullet_property():
    world = World()
    body = world.new_body().bullet(True).build()
    assert body.is_bullet == True
    body.is_bullet = False
    assert body.is_bullet == False


def test_gravity_scale_effect():
    world = World(gravity=(0, -10))
    body = world.new_body().dynamic().gravity_scale(0.5).build()
    body.add_box(1, 1, density=1)

    initial_y = body.position.y
    world.step(1 / 60, 6)
    delta_normal = body.position.y - initial_y

    world.gravity = (0, -10)
    body2 = world.new_body().dynamic().gravity_scale(2.0).build()
    body2.add_box(1, 1, density=1)
    world.step(1 / 60, 6)
    delta_scaled = body2.position.y - initial_y

    assert abs(delta_scaled) > abs(delta_normal) * 1.5


def test_sleep_threshold_behavior():
    world = World()
    body = (
        world.new_body().dynamic().sleep_threshold(0.1).linear_velocity(0.2, 0).build()
    )

    for _ in range(100):
        world.step(1 / 60, 6)

    assert body.sleep_threshold == aprx(0.1)
    assert lib.b2Body_IsAwake(body._body_id) == True


def test_force_application():
    world = World(gravity=(0, 0))
    body = world.new_body().dynamic().build()
    body.add_box(1, 1)

    for _ in range(60):
        body.apply_force((10, 0))
        world.step(1 / 60, 6)

    assert body.linear_velocity.x > 1.0


def test_impulse_application():
    world = World(gravity=(0, 0))
    body = world.new_body().dynamic().build()
    body.add_box(1, 1)

    body.apply_linear_impulse((100, 0), body.position)
    world.step(1 / 60, 6)

    assert body.linear_velocity.x > 20.0


def test_angular_velocity_via_builder():
    world = World()
    body = world.new_body().dynamic().angular_velocity(3.0).build()
    assert body.angular_velocity == pytest.approx(3.0)


def test_extreme_damping_values():
    world = World()
    body = (
        world.new_body()
        .dynamic()
        .linear_damping(10.0)
        .angular_damping(10.0)
        .linear_velocity(100, 0)
        .angular_velocity(100)
        .build()
    )

    world.step(1 / 60, 6)

    assert body.linear_velocity.x < 90
    assert body.angular_velocity < 90


def test_negative_gravity_scale():
    world = World(gravity=(0, -10))
    body = world.new_body().dynamic().gravity_scale(-0.5).build()
    body.add_box(1, 1)

    initial_y = body.position.y
    world.step(1 / 60, 6)
    assert body.position.y > initial_y


def test_mixed_body_properties():
    world = World(gravity=(0, -10))
    body = (
        world.new_body()
        .dynamic()
        .position(5, 10)
        .linear_velocity(2, -1)
        .angular_velocity(1.5)
        .fixed_rotation(True)
        .bullet(True)
        .gravity_scale(0.8)
        .build()
    )

    assert body.position == (5, 10)
    assert body.linear_velocity == (2, -1)
    # Box2D starts a body with fixed rotation still, whatever spin it was given.
    assert body.angular_velocity == 0.0
    assert body.fixed_rotation == True
    assert body.is_bullet == True
    assert body.gravity_scale == aprx(0.8)


def test_builder_shape_chaining():
    world = World()
    body = (
        world.new_body()
        .dynamic()
        .position(2, 3)
        .box(2.0, 1.0, density=0.5)
        .circle(0.5, center=(1, 0), restitution=0.8)
        .build()
    )

    assert body.position == (2, 3)
    assert len(body.shapes) == 2
    assert lib.b2Body_GetShapeCount(body._body_id) == 2

    # Verify box properties
    box = body.shapes[0]
    assert isinstance(box, Box)
    assert box.density == aprx(0.5)

    # Verify circle properties
    circle = body.shapes[1]
    assert isinstance(circle, Circle)
    assert circle.restitution == aprx(0.8)


def test_complex_builder_chain():
    world = World(gravity=(0, -10))
    body = (
        world.new_body()
        .dynamic()
        .position(0, 5)
        .linear_velocity(0, 0)
        .angular_velocity(1.5)
        .gravity_scale(0.5)
        .bullet(True)
        .circle(1.0, restitution=0.9)
        .build()
    )

    assert body.gravity_scale == aprx(0.5)
    assert body.is_bullet == True
    assert body.shapes[0].restitution == aprx(0.9)
    assert body.angular_velocity == aprx(1.5)


def test_mixed_shapes():
    world = World()
    body = (
        world.new_body()
        .dynamic()
        .box(1, 0.5)
        .capsule((1.0, 0.0), (2.0, 0.0), 0.5)
        .circle(0.5)
        .segment((0, 0), (1, 1))
        # .polygon([(-1,0), (0,1), (1,0)]) # segfaults... is it a box2d bug?
        .build()
    )

    # Verify all shapes added
    assert len(body.shapes) == 4


def test_polygon_shape():
    world = World()
    body = world.new_body().polygon([(-1, 0), (0, 1), (1, 0)]).build()
    assert len(body.shapes) == 1


def test_body_properties_get_set():
    import pytest
    from fluidfun import World, Vec2

    # Create a world with a non-zero gravity (helps testing gravity scale)
    world = World(gravity=(0, -10))

    # Create a dynamic body with initial properties via the builder chain
    body = (
        world.new_body()
        .dynamic()
        .position(5, 10)
        .linear_velocity(2, 3)
        .angular_velocity(1.0)
        .fixed_rotation(False)
        .gravity_scale(1.5)
        .bullet(False)
        .linear_damping(0.1)
        .angular_damping(0.2)
        .sleep_threshold(0.05)
        .build()
    )

    # Check the initial properties as set by the builder
    assert body.position == Vec2(5, 10)
    assert body.linear_velocity == Vec2(2, 3)
    assert body.angular_velocity == pytest.approx(1.0)
    assert body.linear_damping == pytest.approx(0.1)
    assert body.angular_damping == pytest.approx(0.2)
    assert body.sleep_threshold == pytest.approx(0.05)
    assert body.type == "dynamic"
    assert body.fixed_rotation == False
    assert body.is_bullet == False
    assert body.gravity_scale == pytest.approx(1.5)

    # Test modifying properties after construction

    # Update position
    body.position = (7, 7)
    assert body.position == Vec2(7, 7)

    # Update velocities
    body.linear_velocity = (4, 5)
    assert body.linear_velocity == Vec2(4, 5)

    body.angular_velocity = 2.0
    assert body.angular_velocity == pytest.approx(2.0)

    # Update damping values
    body.linear_damping = 0.3
    assert body.linear_damping == pytest.approx(0.3)

    body.angular_damping = 0.4
    assert body.angular_damping == pytest.approx(0.4)

    # Update sleep threshold
    body.sleep_threshold = 0.1
    assert body.sleep_threshold == pytest.approx(0.1)

    # Modify fixed rotation and bullet flags
    body.fixed_rotation = True
    assert body.fixed_rotation is True

    body.is_bullet = True
    assert body.is_bullet is True

    # Update gravity scale
    body.gravity_scale = 2.0
    assert body.gravity_scale == pytest.approx(2.0)

    # Test awake state: first set to False then back to True
    body.awake = False
    assert body.awake is False

    body.awake = True
    assert body.awake is True

    # Test enabled state: disable then re-enable
    body.enabled = False
    assert body.enabled is False

    body.enabled = True
    assert body.enabled is True

    # Test rotation property: set the rotation to ~90° (1.5708 radians)
    body.rotation = 1.5708
    assert body.rotation == pytest.approx(1.5708)


# --- contact recycling ------------------------------------------------------


def test_contact_recycling_round_trips():
    """The runtime counterpart of BodyDef.enable_contact_recycling.

    The definition flag was bound but there was no way to read or change it
    on a live body.
    """
    world = World()
    body = world.add_body(body_type="dynamic", position=(0, 0))
    body.add_box(1, 1)

    assert body.enable_contact_recycling is True, "Box2D defaults it on"
    body.enable_contact_recycling = False
    assert body.enable_contact_recycling is False
    body.enable_contact_recycling = True
    assert body.enable_contact_recycling is True
    world.destroy()


def test_contact_recycling_follows_the_body_def():
    world = World()
    body = world.add_body(
        body_type="dynamic", position=(0, 0), enable_contact_recycling=False
    )
    body.add_box(1, 1)

    assert body.enable_contact_recycling is False
    world.destroy()


def test_recycled_contacts_are_counted():
    """The world counters report recycling, so the two views should agree."""
    world = World()
    ground = world.add_body(position=(0, 0))
    ground.add_box(20, 1)
    box = world.add_body(body_type="dynamic", position=(0, 1.4))
    box.add_box(1, 1)

    recycled = 0
    for _ in range(120):
        world.step(1 / 60, 4)
        recycled += world.counters.recycled_contact_count

    assert recycled > 0, "a box resting on the ground should reuse its contacts"
    world.destroy()


def test_a_long_name_keeps_box2ds_ten_bytes():
    """Box2D keeps B2_NAME_LENGTH (10) bytes of a name, whichever way it is set."""
    world = World()
    built = world.new_body().name("abcdefghijklmnop").build()
    added = world.add_body(name="abcdefghijklmnop")
    assigned = world.add_body()
    with pytest.warns(UserWarning, match="10 bytes"):
        assigned.name = "abcdefghijklmnop"
    assert built.name == added.name == assigned.name == "abcdefghij"


def test_a_name_that_fits_is_kept_whole_without_a_warning(recwarn):
    body = World().add_body()
    body.name = "ten bytes!"
    assert body.name == "ten bytes!"
    assert not recwarn.list


def test_a_long_name_is_not_cut_inside_a_character():
    """'a' and four 'é' are 9 bytes, and a fifth 'é' would need 11, so it is
    left out whole rather than split, which made the name unreadable."""
    world = World()
    built = world.new_body().name("aéééééé").build()
    assigned = world.add_body()
    with pytest.warns(UserWarning):
        assigned.name = "aéééééé"
    assert built.name == assigned.name == "aéééé"


@pytest.mark.parametrize("center", [(0.5, 0), [0.5, 0], Vec2(0.5, 0)])
def test_a_mass_can_be_set_whole(world, center):
    body = world.add_body(body_type="dynamic")
    body.mass_data = MassData(2.0, center, 3.0)
    assert body.mass_data.mass == 2.0
    assert body.mass_data.center == Vec2(0.5, 0)
