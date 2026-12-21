"""World.snapshot and World.restore: the same world, put back exactly."""

import gc

import pytest

from fluidfun import HAS_THREADS, Body, DestroyedError, MouseJoint, Snapshot, World

DT = 1 / 60


class Recorder(World):
    """Writes down every report, and runs ``react`` on it if set."""

    def __init__(self, *args, **kwargs):
        self.log = []
        self.react = None
        super().__init__(*args, **kwargs)

    def object_created(self, obj):
        assert obj.is_valid
        self.log.append(("created", obj))
        if self.react:
            self.react("created", obj)

    def object_destroyed(self, obj, cause):
        assert obj.is_valid
        self.log.append(("destroyed", obj, cause))
        if self.react:
            self.react("destroyed", obj)


@pytest.fixture
def world():
    world = Recorder(gravity=(0, -10))
    yield world
    world.destroy()


def scene(world):
    """A floor made of a chain, a pile of boxes, and two joined by a hinge."""
    floor = world.add_body()
    floor.add_chain([(-20, 5), (-20, 0), (20, 0), (20, 5)], loop=False)
    boxes = [
        world.new_body()
        .dynamic()
        .position(i % 4 * 1.1, 1 + i // 4 * 1.1)
        .box(1, 1, enable_contact_events=True)
        .build()
        for i in range(16)
    ]
    hinge = world.add_revolute_joint(boxes[0], boxes[1], anchor=(0.5, 1))
    return floor, boxes, hinge


def run(world, steps):
    hashes = []
    for _ in range(steps):
        world.step(DT)
        hashes.append(world.state_hash)
    return hashes


def check_whole(world):
    """Every way from one object to another leads to live ones that agree."""
    for body in world.bodies:
        assert body.is_valid
        for shape in body.shapes:
            assert shape.is_valid and shape.body is body
        for chain in body.chains:
            assert chain.is_valid
            for segment in chain.segments:
                assert segment.is_valid and segment.body is body
        for joint in body.joints:
            assert joint.is_valid and body in (joint.body_a, joint.body_b)
    counters = world.counters
    assert counters.body_count == len(world._bodies)
    assert counters.shape_count == len(world._shapes)
    assert counters.joint_count == len(world._joints)


@pytest.mark.parametrize("threads", [1, 4])
def test_the_same_steps_again_give_the_same_states(threads):
    if threads > 1 and not HAS_THREADS:
        pytest.skip("this build has no threads")
    world = World(gravity=(0, -10), threads=threads)
    scene(world)
    run(world, 30)
    snapshot = world.snapshot()
    before = world.state_hash
    first = run(world, 200)
    for _ in range(2):
        world.restore(snapshot)
        assert world.state_hash == before
        assert run(world, 200) == first
    world.destroy()


def test_what_was_destroyed_is_live_again_and_the_same_object(world):
    floor, boxes, hinge = scene(world)
    chain = floor.chains[0]
    segments = list(chain.segments)
    shape = boxes[0].shapes[0]
    snapshot = world.snapshot()
    after = run(world, 60)

    boxes[0].destroy()  # and the hinge with it
    boxes[5].shapes[0].destroy()
    floor.destroy()
    run(world, 5)
    world.restore(snapshot)

    check_whole(world)
    assert world.bodies == [floor, *boxes]
    assert boxes[0].shapes == [shape] and boxes[0].joints == [hinge]
    assert floor.chains == [chain] and chain.segments == segments
    assert run(world, 60) == after


def test_what_was_made_since_is_destroyed(world):
    floor, boxes, _ = scene(world)
    snapshot = world.snapshot()
    ball = world.new_body().dynamic().position(0, 9).circle(1).build()
    extra = boxes[2].add_circle(radius=0.2)
    wall = floor.add_chain([(0, 9), (1, 9), (2, 9), (3, 9)])
    joint = world.add_distance_joint(ball, boxes[3])
    world.restore(snapshot)

    check_whole(world)
    for gone in (ball, extra, wall, *wall.segments, joint):
        assert not gone.is_valid
    with pytest.raises(DestroyedError):
        _ = ball.position


def test_an_object_made_since_never_comes_to_name_another(world):
    """Box2D gives its ids out again after a restore."""
    snapshot = world.snapshot()
    old = world.new_body().dynamic().circle(1).build()
    old_id = old._body_id.index1, old._body_id.generation
    world.restore(snapshot)
    new = world.new_body().dynamic().circle(1).build()
    assert (new._body_id.index1, new._body_id.generation) == old_id
    assert new.is_valid and not old.is_valid and not old.shapes[0].is_valid


def test_going_back_and_forth_between_snapshots(world):
    empty = world.snapshot()
    _, boxes, _ = scene(world)
    full = world.snapshot()
    after = run(world, 40)
    for _ in range(3):
        world.restore(empty)
        assert world.bodies == [] and not boxes[0].is_valid
        check_whole(world)
        world.restore(full)
        check_whole(world)
        assert run(world, 40) == after


def test_objects_nothing_else_holds_come_back(world):
    scene(world)
    snapshot = world.snapshot()
    after = run(world, 30)
    for body in list(world.bodies):
        body.destroy()
    world.log.clear()
    del body
    gc.collect()
    world.restore(snapshot)
    check_whole(world)
    assert run(world, 30) == after


def test_a_mouse_joint_goes_and_comes_back_with_its_proxy(world):
    _, boxes, _ = scene(world)
    drag = world.add_mouse_joint(boxes[9], boxes[9].position)
    dragging = world.snapshot()
    drag.target = (5, 5)
    drag.destroy()
    world.restore(dragging)
    check_whole(world)
    assert isinstance(drag, MouseJoint) and drag.is_valid
    assert drag.target != (5, 5)
    drag.target = (3, 8)
    run(world, 5)
    drag.destroy()
    check_whole(world)


def test_settings_go_back_and_what_is_pythons_stays(world):
    body = world.add_body(user_data="then")
    calls = []
    snapshot = world.snapshot()
    world.gravity = (1, 2)
    body.user_data = "now"
    body.destroy()
    world.custom_filter = lambda a, b: calls.append(1) or True
    world.restore(snapshot)
    assert world.gravity == (0, -10)
    assert body.user_data == "now"
    for _ in range(2):
        world.new_body().dynamic().circle(1, enable_custom_filtering=True).build()
    world.step(DT)
    assert calls


def test_queries_and_events_find_the_objects(world):
    _, boxes, _ = scene(world)
    snapshot = world.snapshot()
    run(world, 3)
    boxes[12].destroy()
    world.restore(snapshot)
    assert world.get_contact_events().begin == []
    assert world.get_body_events() == []
    [hit] = world.cast_ray((0, 20), (0, -40), first_hit_only=True)
    assert hit.shape.body is boxes[12]
    seen = []
    for _ in range(60):
        world.step(DT)
        seen += world.get_contact_events().begin
    assert seen
    assert all(e.shape_a is not None and e.shape_b is not None for e in seen)


# -- reports -------------------------------------------------------------------


def test_reports_what_goes_then_what_comes_back(world):
    kept = world.new_body().dynamic().circle(1).build()
    other = world.new_body().dynamic().position(5, 0).box(1, 1).build()
    joint = world.add_weld_joint(kept, other)
    snapshot = world.snapshot()
    other_shape = other.shapes[0]
    other.destroy()
    late = world.new_body().circle(1).build()
    late_shape = late.shapes[0]
    world.log.clear()
    world.restore(snapshot)
    assert world.log == [
        ("destroyed", late_shape, snapshot),
        ("destroyed", late, snapshot),
        ("created", other),
        ("created", other_shape),
        ("created", joint),
    ]
    world.log.clear()
    world.restore(snapshot)
    assert world.log == []
    other.destroy()
    assert [entry[1] for entry in world.log] == [joint, other_shape, other]


def test_an_object_never_reported_is_not_reported_back(world):
    from fluidfun import BodyDef

    quiet = Body(world, BodyDef())
    snapshot = world.snapshot()
    quiet.destroy()
    world.restore(snapshot)
    quiet.destroy()
    assert world.log == []


def test_a_report_that_raises_does_not_stop_the_restore(world):
    a, b = world.add_body(), world.add_body()
    snapshot = world.snapshot()
    a.destroy()
    b.destroy()
    late = world.add_body()

    def fail(what, obj):
        raise LookupError(what)

    world.log.clear()
    world.react = fail
    with pytest.raises(LookupError, match="destroyed"):
        world.restore(snapshot)
    world.react = None
    assert [entry[1] for entry in world.log] == [late, a, b]
    assert world.bodies == [a, b] and not late.is_valid
    check_whole(world)


def test_a_report_may_change_the_world(world):
    a, b = world.add_body(), world.add_body()
    snapshot = world.snapshot()
    world.add_body()
    made = []

    def meddle(what, obj):
        if what == "destroyed" and not made:
            made.append(world)  # not again for what is made and destroyed here
            made.append(world.add_body())
            b.destroy()

    world.react = meddle
    world.restore(snapshot)
    world.react = None
    assert world.bodies == [a, b]
    assert not made[1].is_valid
    check_whole(world)


def test_a_report_may_destroy_what_is_coming_back(world):
    a, b = world.add_body(), world.add_body()
    snapshot = world.snapshot()
    a.destroy()
    b.destroy()
    world.log.clear()
    world.react = lambda what, obj: b.destroy() if obj is a else None
    world.restore(snapshot)
    world.react = None
    assert world.bodies == [a]
    assert [entry[:2] for entry in world.log] == [("created", a), ("destroyed", b)]


def test_a_report_may_destroy_the_world():
    world = Recorder()
    snapshot = world.snapshot()
    world.add_body()
    world.react = lambda what, obj: world.destroy()
    with pytest.raises(DestroyedError):
        world.restore(snapshot)
    assert not world.is_valid


# -- refusals ------------------------------------------------------------------


def test_only_its_own_world_takes_it(world):
    other = World()
    with pytest.raises(ValueError, match="its own world"):
        other.restore(world.snapshot())
    other.destroy()
    with pytest.raises(TypeError, match="not bytes"):
        world.restore(b"")


def test_refused_once_the_world_is_destroyed():
    world = World()
    body = world.add_body()
    snapshot = world.snapshot()
    world.destroy()
    with pytest.raises(DestroyedError):
        world.restore(snapshot)
    with pytest.raises(DestroyedError):
        world.snapshot()
    assert not body.is_valid


def test_refused_during_a_step(world):
    snapshot = world.snapshot()
    refused = []

    def custom_filter(a, b):
        for action in (world.snapshot, lambda: world.restore(snapshot)):
            try:
                action()
            except RuntimeError as error:
                refused.append(str(error))
        return True

    for _ in range(2):
        world.new_body().dynamic().circle(1, enable_custom_filtering=True).build()
    world.custom_filter = custom_filter
    world.step(DT)
    assert len(refused) >= 2 and all("during a world callback" in r for r in refused)


def test_refused_while_something_is_being_destroyed(world):
    snapshot = world.snapshot()
    body = world.add_body()

    def again(what, obj):
        with pytest.raises(RuntimeError, match="being destroyed"):
            world.restore(snapshot)
        with pytest.raises(RuntimeError, match="being destroyed"):
            world.snapshot()

    world.react = again
    body.destroy()
    world.react = None
    assert world.bodies == []


def test_size_and_repr(world):
    empty = world.snapshot()
    scene(world)
    full = world.snapshot()
    assert isinstance(full, Snapshot)
    assert 0 < empty.size < full.size
    assert "bodies=17" in repr(full) and "joints=1" in repr(full)
