# tests/test_ownership.py
"""A wrapper must stay alive for as long as Box2D has its object.

An id coming back from Box2D -- in a ray cast, an event, ``body.joints`` --
turns into the object the caller made through its world's id tables. These
began as regression tests for the cffi handles that did that job before: a
handle in Box2D's user data did not keep its object alive, so once the caller
dropped the wrapper and it was collected, the next lookup read freed memory
and cffi aborted the interpreter: ``Fatal Python error: ffi.from_handle() ...
points to garbage``. They now hold the tables to keeping every wrapper.

A crash cannot be caught, so each scenario runs in a child interpreter and
the test asserts it exits cleanly.
"""

import contextlib
import gc
import io
import subprocess
import sys
import textwrap
import weakref

import pytest

from fluidfun import World

#: Run before each crash scenario's last line. Collecting frees any wrapper
#: nothing holds, and the allocations after it reuse that memory, so a dangling
#: handle reads garbage reliably rather than finding the old object intact.
_FORGET = """
import gc
gc.collect()
_churn = [bytearray(64) for _ in range(20000)]
"""


def run_isolated(*parts: str) -> str:
    """Run the program ``parts`` make up in a fresh interpreter, returning what
    it printed. Each part is dedented on its own, and ``FORGET()`` on a line of
    its own stands for collecting and reusing whatever nothing holds.

    Fails the test with the child's stderr if it did not exit cleanly, which is
    how a fatal error in cffi shows up: killed by SIGABRT.
    """
    program = "".join(textwrap.dedent(part) for part in parts)
    source = "from fluidfun import *\n" + program.replace("FORGET()", _FORGET)
    if sys.platform == "emscripten":
        # WebAssembly cannot start a subprocess. Run in this interpreter
        # instead, so the fix is still checked there; a regression aborts the
        # whole run rather than failing one test, which still fails the build.
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            exec(source, {"__name__": "isolated"})
        return printed.getvalue()
    result = subprocess.run(
        [sys.executable, "-c", source], capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0, (
        f"the interpreter died with exit status {result.returncode}:\n"
        f"{result.stderr[-2000:]}"
    )
    return result.stdout


@pytest.fixture
def ground_and_ball(world):
    ground = world.new_body().static().build()
    ball = world.new_body().dynamic().position(0, 2).circle(0.5).build()
    return ground, ball


# --- joints ------------------------------------------------------------------


def test_reading_body_joints_after_dropping_the_joint():
    out = run_isolated(
        """
        world = World()
        ground = world.new_body().static().build()
        ball = world.new_body().dynamic().position(0, 2).circle(0.5).build()
        world.add_revolute_joint(ground, ball, anchor=(0, 2))
        FORGET()
        print(type(ball.joints[0]).__name__)
        """
    )
    assert out.strip() == "RevoluteJoint"


def test_body_joints_returns_the_joint_the_caller_was_given(world, ground_and_ball):
    ground, ball = ground_and_ball
    joint = world.add_revolute_joint(ground, ball, anchor=(0, 2))

    assert ball.joints[0] is joint
    assert ground.joints[0] is joint


def collected(make) -> bool:
    """Whether the object ``make()`` returns is freed once nothing else holds it."""
    ref = weakref.ref(make())
    gc.collect()
    return ref() is None


def test_a_destroyed_joint_is_released(world, ground_and_ball):
    ground, ball = ground_and_ball

    def destroyed_joint():
        joint = world.add_revolute_joint(ground, ball, anchor=(0, 2))
        joint.destroy()
        return joint

    assert collected(destroyed_joint)


@pytest.mark.parametrize("which", ["body_a", "body_b"])
def test_a_joint_destroyed_with_its_body_is_released(world, which):
    def joint_gone_with_a_body():
        ground = world.new_body().static().build()
        ball = world.new_body().dynamic().position(0, 2).circle(0.5).build()
        joint = world.add_revolute_joint(ground, ball, anchor=(0, 2))
        getattr(joint, which).destroy()
        assert not joint.is_valid
        return joint

    assert collected(joint_gone_with_a_body)


def test_objects_destroyed_with_their_world_are_released(world):
    """The world holds its bodies and joints only while Box2D has them, so a
    destroyed world that is still referenced does not pin everything it held."""
    refs = []

    def build():
        ground = world.new_body().static().build()
        ball = world.new_body().dynamic().position(0, 2).circle(0.5).build()
        joint = world.add_revolute_joint(ground, ball, anchor=(0, 2))
        refs.extend(weakref.ref(thing) for thing in (ground, ball, joint))

    build()
    world.destroy()
    gc.collect()

    assert [ref() for ref in refs] == [None, None, None]
    assert world.bodies == []


def test_a_world_with_joints_is_still_freed_when_dropped():
    """The world holds its joints and each joint holds its world, a cycle the
    collector has to break. Freeing the world is what destroys it in Box2D."""

    def world_with_joints():
        world = World()
        ground = world.new_body().static().build()
        ball = world.new_body().dynamic().position(0, 2).circle(0.5).build()
        world.add_revolute_joint(ground, ball, anchor=(0, 2))
        world.add_mouse_joint(ball, (1, 2))
        return world

    assert collected(world_with_joints)


def test_a_mouse_joint_gone_with_its_body_takes_its_proxy_body_too(
    world, ground_and_ball
):
    """The drag is a kinematic proxy body joined to the dragged one. Box2D
    takes the joint down with the dragged body, and the proxy, which nothing
    else uses, goes with it rather than lingering in the world."""
    ground, ball = ground_and_ball
    joint = world.add_mouse_joint(ball, (1, 2))
    assert len(world.bodies) == 3

    ball.destroy()

    assert world.bodies == [ground]
    assert not joint.is_valid
    joint.destroy()  # still allowed, and still a no-op


def test_a_mouse_joint_whose_proxy_body_is_destroyed(world, ground_and_ball):
    """The proxy is reachable through world.bodies, so it can be destroyed
    like any other body, which takes the joint with it."""
    ground, ball = ground_and_ball
    joint = world.add_mouse_joint(ball, (1, 2))
    proxy = next(body for body in world.bodies if body not in (ground, ball))

    proxy.destroy()

    assert world.bodies == [ground, ball]
    assert not joint.is_valid
    assert ball.joints == []


#: A pendulum whose joint reports an event on every step it carries load.
_REPORTING_JOINT = """
world = World()
ground = world.new_body().static().build()
ball = world.new_body().dynamic().position(1, 2).circle(0.5).build()
joint = world.add_revolute_joint(ground, ball, anchor=(0, 2))
joint.force_threshold = 0.0
"""


def test_joint_events_after_dropping_the_joint():
    out = run_isolated(
        _REPORTING_JOINT,
        """
        del joint
        FORGET()
        world.step(1 / 60)
        print(type(world.get_joint_events()[0].joint).__name__)
        """,
    )
    assert out.strip() == "RevoluteJoint"


@pytest.mark.parametrize(
    "remove", ["joint.destroy()", "ball.destroy()", "ground.destroy()"]
)
def test_joint_events_after_the_joint_is_destroyed(remove):
    """The events are Box2D's record of the last step, so they still name a
    joint destroyed since. It is left out rather than resolved."""
    out = run_isolated(
        _REPORTING_JOINT,
        f"""
        world.step(1 / 60)
        assert world.get_joint_events()
        {remove}
        del joint
        FORGET()
        print(world.get_joint_events())
        """,
    )
    assert out.strip() == "[]"


# --- bodies --------------------------------------------------------------------


def test_body_events_after_the_body_is_destroyed():
    out = run_isolated(
        """
        world = World()
        ball = world.new_body().dynamic().position(0, 2).circle(0.5).build()
        world.step(1 / 60)
        assert world.get_body_events()
        ball.destroy()
        del ball
        FORGET()
        print(world.get_body_events())
        """
    )
    assert out.strip() == "[]"


# --- shapes --------------------------------------------------------------------

#: A sensor with a ball sitting inside it, overlapping from the first step.
_SENSED_BALL = """
world = World(gravity=(0, 0))
ground = world.new_body().static().build()
sensor = ground.add_circle(radius=2, is_sensor=True, enable_sensor_events=True)
ball = world.new_body().dynamic().build()
visitor = ball.add_circle(radius=0.5, enable_sensor_events=True)
world.step(1 / 60)
assert len(world.get_sensor_events().begin) == 1
"""


@pytest.mark.parametrize("remove", ["ball.destroy()", "visitor.destroy()"])
def test_sensor_events_after_the_visitor_is_destroyed(remove):
    """A destroyed shape reads as None, as it does in contact events: Box2D
    reports the sensor losing it, and that is worth knowing."""
    out = run_isolated(
        _SENSED_BALL,
        f"""
        {remove}
        del ball, visitor
        FORGET()
        begin = world.get_sensor_events().begin
        print([(e.sensor is sensor, e.visitor) for e in begin])
        world.step(1 / 60)
        end = world.get_sensor_events().end
        print([(e.sensor is sensor, e.visitor) for e in end])
        """,
    )
    assert out.split("\n")[:2] == ["[(True, None)]", "[(True, None)]"]


def test_sensor_events_after_the_sensor_is_destroyed():
    out = run_isolated(
        _SENSED_BALL,
        """
        sensor.destroy()
        del sensor
        FORGET()
        begin = world.get_sensor_events().begin
        print([(e.sensor, e.visitor is visitor) for e in begin])
        world.step(1 / 60)
        end = world.get_sensor_events().end
        print([(e.sensor, e.visitor is visitor) for e in end])
        """,
    )
    assert out.split("\n")[:2] == ["[(None, True)]", "[(None, True)]"]


@pytest.mark.parametrize(
    "make, hit",
    [
        ("Circle.create(ground, radius=1.0)", "Circle"),
        ("Box.create(ground, 2, 2)", "Box"),
        ("Capsule.create(ground, (-1, 0), (1, 0), radius=0.5)", "Capsule"),
        ("Polygon.create(ground, [(-1, -1), (1, -1), (0, 1)])", "Polygon"),
        ("Segment.create(ground, (0, -1), (0, 1))", "Segment"),
        (
            "Chain.create(ground, [(-1, -1), (1, -1), (1, 1), (-1, 1)], loop=True)",
            "ChainSegment",
        ),
    ],
)
def test_a_shape_made_directly_and_dropped(make, hit):
    """The shape classes are public, and their ``create`` builds a shape without
    going through ``body.add_*``, which was where the body took hold of it."""
    out = run_isolated(
        f"""
        world = World()
        ground = world.new_body().static().build()
        {make}
        FORGET()
        hits = world.cast_ray((-5, 0.1), (10, 0))
        print(type(hits[0].shape).__name__)
        """
    )
    assert out.strip() == hit


def test_a_shape_made_directly_belongs_to_its_body(world):
    from fluidfun import Chain, Circle

    body = world.new_body().static().build()
    shape = Circle.create(body, radius=1.0)
    chain = Chain.create(body, [(-1, -1), (1, -1), (1, 1)])

    assert body.shapes == [shape]
    assert body.chains == [chain]


# --- destroying during a step ------------------------------------------------

#: A ball resting on the ground, with pre-solve events so a callback runs
#: during the step, and a second body carrying one of everything: a shape, a
#: chain, a joint to the ball and a drag. Each statement in ``ACTIONS`` is
#: attempted in turn from inside the first callback, and what happened to each
#: is printed after the step, one line apiece.
_DURING_A_STEP = """
world = World()
ground = world.new_body().static().build()
ground.add_box(10, 1, enable_pre_solve_events=True)
ball = world.new_body().dynamic().position(0, 0.6).build()
ball.add_circle(radius=0.5, enable_pre_solve_events=True)
other = world.new_body().dynamic().position(5, 5).build()
other_shape = other.add_circle(radius=0.3)
chain = ground.add_chain([(-3, 3), (-4, 3), (-6, 3), (-7, 3)])  # faces up
joint = world.add_distance_joint(other, ball)
drag = world.add_mouse_joint(other, (5, 6))
attempts = []

def pre_solve(shape_a, shape_b, manifold):
    if attempts:
        return
    for action in ACTIONS:
        try:
            exec(action, globals())
        except RuntimeError as error:
            attempts.append(str(error))
        else:
            attempts.append("allowed")

world.pre_solve = pre_solve
while not attempts:
    world.step(1 / 60)
print("\\n".join(attempts))
"""


def during_a_step(*actions: str) -> str:
    """The scenario above, attempting ``actions`` from inside the step."""
    return _DURING_A_STEP.replace("ACTIONS", repr(list(actions)))


#: What each refused destroy is called, the lookups that would have followed
#: a released wrapper's handle, and what they find instead.
_REFUSED = {
    "joint.destroy()": (
        "joint",
        """
        del joint
        FORGET()
        print(sorted(type(j).__name__ for j in ball.joints))
        """,
        "['DistanceJoint']",
    ),
    "drag.destroy()": (
        "joint",
        """
        del drag
        FORGET()
        print(sorted(type(j).__name__ for j in other.joints))
        """,
        "['DistanceJoint', 'MouseJoint']",
    ),
    "other.destroy()": (
        "body",
        """
        del other, other_shape, joint, drag
        FORGET()
        print(sorted(type(j).__name__ for j in ball.joints))
        """,
        "['DistanceJoint']",
    ),
    "other_shape.destroy()": (
        "shape",
        """
        del other_shape
        FORGET()
        print([type(s).__name__ for s in world.query_circle(other.position, 0.1)])
        """,
        "['Circle']",
    ),
    "chain.destroy()": (
        "chain",
        """
        del chain
        FORGET()
        print([type(hit.shape).__name__ for hit in world.cast_ray((-5, 8), (0, -6))])
        """,
        "['ChainSegment']",
    ),
    "world.destroy()": ("world", "print(world.is_valid)", "True"),
}


@pytest.mark.parametrize("action", list(_REFUSED))
def test_destroying_during_a_step_is_refused(action):
    """Box2D ignores a destroy while the world is stepping, but the wrapper
    used to be released regardless -- with Box2D still holding its handle. And
    destroying the world mid-step frees it under the solver. Each is refused
    with an error that says what to do instead, and the object carries on."""
    what, then, found = _REFUSED[action]
    out = run_isolated(during_a_step(action), then)
    assert out.splitlines()[:2] == [
        f"cannot destroy a {what} during a world callback; destroy it after the step",
        found,
    ]


def test_stepping_during_a_step_is_refused():
    """Box2D returns from a nested step at once, and the nested call used to
    clear the lock on its way out while the outer step was still running, so
    a destroy after it got through."""
    out = run_isolated(
        during_a_step("world.step(1 / 60)", "joint.destroy()"),
        """
        del joint
        FORGET()
        print(sorted(type(j).__name__ for j in ball.joints))
        """,
    )
    assert out.splitlines()[:3] == [
        "cannot step the world from a world callback",
        "cannot destroy a joint during a world callback; destroy it after the step",
        "['DistanceJoint']",
    ]


@pytest.mark.parametrize(
    "action, what",
    [
        ("world.new_body().dynamic().position(1, 5).circle(0.2).build()", "body"),
        ("world.add_body(body_type='dynamic')", "body"),
        ("ball.add_circle(radius=0.2)", "shape"),
        ("Circle.create(ball, radius=0.2)", "shape"),
        ("Box.create(ball, 0.2, 0.2)", "shape"),
        ("ground.add_chain([(1, 3), (2, 3), (3, 3), (4, 3)])", "chain"),
        ("world.add_distance_joint(other, ball)", "joint"),
        ("world.add_mouse_joint(ball, (0, 2))", "joint"),
    ],
)
def test_creating_during_a_step_is_refused(action, what):
    """Box2D creates nothing while the world is stepping and hands back a null
    id, which surfaced as a DestroyedError for something never made. Each is
    refused up front, leaving nothing half-made behind -- a mouse joint's
    proxy body included."""
    out = run_isolated(
        during_a_step(action),
        """
        print(len(world.bodies), len(ball.shapes), len(ground.chains),
              len(ball.joints))
        """,
    )
    assert out.splitlines()[:2] == [
        f"cannot create a {what} during a world callback; create it after the step",
        "4 1 1 1",
    ]


def test_what_was_refused_during_a_step_can_be_destroyed_after_it(world):
    ground = world.new_body().static().build()
    ground.add_box(10, 1, enable_pre_solve_events=True)
    ball = world.new_body().dynamic().position(0, 0.6).build()
    ball.add_circle(radius=0.5, enable_pre_solve_events=True)
    joint = world.add_mouse_joint(ball, (0, 2))
    refused = []

    def pre_solve(shape_a, shape_b, manifold):
        for thing in (joint, ball):
            try:
                thing.destroy()
            except RuntimeError:
                refused.append(thing)

    world.pre_solve = pre_solve
    world.step(1 / 60)
    world.pre_solve = None
    assert refused and joint.is_valid and ball.is_valid

    joint.destroy()
    ball.destroy()

    assert world.bodies == [ground]
