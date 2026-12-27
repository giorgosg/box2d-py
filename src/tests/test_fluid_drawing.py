"""What drawing the liquid needs: grains for the GPU, and the smooth surface."""

import array
import math
import struct

import pytest

from fluidfun import (
    AABB,
    DRAW_PARTICLE_RECORD,
    DestroyedError,
    FluidSurface,
    InvalidInputError,
    LiquidDef,
    World,
)

RECORD = struct.Struct(DRAW_PARTICLE_RECORD.struct)
NAMES = [field.name for field in DRAW_PARTICLE_RECORD.fields]


@pytest.fixture
def world():
    made = World(gravity=(0, 0))
    yield made
    if made.is_valid:
        made.destroy()


@pytest.fixture
def fluid(world):
    return world.create_fluid()


@pytest.fixture
def water(fluid):
    liquid = fluid.create_liquid()
    liquid.spawn_box((0, 0), (1, 1))
    return liquid


@pytest.fixture
def sand(fluid, water):
    liquid = fluid.create_liquid(LiquidDef.sand())
    liquid.spawn_box((3, 0), (4, 1), velocity=(4, 0))
    return liquid


def grains(fluid, **options):
    """The records written with room for every particle, as dicts."""
    buffer = bytearray(RECORD.size * fluid.particle_count)
    count = fluid.write_draw_particles(buffer, **options)
    return [
        dict(zip(NAMES, RECORD.unpack_from(buffer, i * RECORD.size)))
        for i in range(count)
    ]


def area(surface, part):
    """The area of one part's triangles, counter-clockwise ones positive."""
    total = 0.0
    v = surface.vertices
    for i in range(part.first_vertex, part.first_vertex + part.vertex_count, 3):
        ax, ay, bx, by, cx, cy = v[2 * i : 2 * i + 6]
        total += ((bx - ax) * (cy - ay) - (cx - ax) * (by - ay)) / 2
    return total


def outline_area(points):
    turned = points[1:] + points[:1]
    return sum(p.x * q.y - q.x * p.y for p, q in zip(points, turned)) / 2


# -- grains --------------------------------------------------------------------


def test_the_c_record_matches_its_description():
    from fluidfun._box2d import ffi

    assert ffi.sizeof("b2FluidDrawParticle") == DRAW_PARTICLE_RECORD.itemsize == 16
    offsets = {f.name: f.offset for f in DRAW_PARTICLE_RECORD.fields}
    assert offsets.pop("x") == ffi.offsetof("b2FluidDrawParticle", "position")
    assert offsets.pop("y") == 4
    for name, offset in offsets.items():
        assert offset == ffi.offsetof("b2FluidDrawParticle", name)
    assert DRAW_PARTICLE_RECORD.struct == "<fffBBBB"


def test_the_record_is_a_numpy_dtype(fluid, sand):
    np = pytest.importorskip("numpy")
    rows = np.empty(fluid.particle_count, np.dtype(DRAW_PARTICLE_RECORD.numpy))
    assert fluid.write_draw_particles(rows) == len(rows)
    assert set(rows["liquid"].tolist()) == {0, sand.index}


def test_grains_say_what_the_particles_are(fluid, water, sand):
    particles = fluid.read_particles()
    rows = grains(fluid)
    assert len(rows) == particles.count
    where = {(particles.positions[2 * i], particles.positions[2 * i + 1]): i
             for i in range(particles.count)}  # fmt: skip
    for row in rows:
        i = where[row["x"], row["y"]]
        assert row["size"] == particles.sizes[i]
        assert row["liquid"] == particles.liquids[i]
        # 4 m/s of the 8 that is full speed, for the sand; the water is still.
        assert row["speed"] == (127 if row["liquid"] == sand.index else 0)
        assert row["wetness"] == 0
    assert len({row["grain"] for row in rows}) > 100


def test_full_speed_sets_the_scale(fluid, sand):
    assert {r["speed"] for r in grains(fluid, liquids=[sand], full_speed=4)} == {255}


def test_wet_sand_reads_wet(fluid):
    sand = fluid.create_liquid(LiquidDef.sand(), porosity=0.4)
    water = fluid.create_liquid()
    sand.set_soaking(water, 1.0)
    sand.spawn_box((0, 0), (1, 1))
    water.spawn_box((0, 1), (1, 1.5))
    fluid.world.gravity = (0, -10)
    fluid.world.new_body().static().box(4, 0.2, offset=(0.5, -0.1)).build()
    for _ in range(60):
        fluid.world.step(1 / 60, 4)
    assert max(r["wetness"] for r in grains(fluid, liquids=[sand])) > 0
    assert {r["wetness"] for r in grains(fluid, liquids=[water])} <= {0}


def test_only_the_liquids_asked_for(fluid, water, sand):
    assert {r["liquid"] for r in grains(fluid, liquids=[sand])} == {sand.index}
    assert len(grains(fluid, liquids=iter([water, sand]))) == fluid.particle_count
    assert grains(fluid, liquids=[]) == []


def test_the_view_and_what_it_is_relative_to(fluid, water, sand):
    near = grains(fluid, origin=(3.5, 0.5), view=AABB((-0.6, -0.6), (0.6, 0.6)))
    assert {r["liquid"] for r in near} == {sand.index}
    assert all(abs(r["x"]) <= 0.7 and abs(r["y"]) <= 0.7 for r in near)


def test_a_short_buffer_takes_what_fits(fluid, water):
    buffer = bytearray(b"\xee" * (3 * RECORD.size + 5))
    assert fluid.write_draw_particles(buffer) == 3
    assert buffer[-5:] == b"\xee" * 5
    buffer.append(0)  # it was let go of
    assert fluid.write_draw_particles(bytearray()) == 0


def test_buffers_that_will_not_do(fluid, water):
    with pytest.raises(BufferError):
        fluid.write_draw_particles(bytes(160))
    assert fluid.write_draw_particles(array.array("f", [0.0] * 40)) == 10


# -- the surface ---------------------------------------------------------------


def test_the_surface_covers_the_liquid(fluid, water):
    surface = fluid.build_surface()
    (part,) = surface.parts
    assert part.liquid is water
    assert (part.first_vertex, part.vertex_count) == (0, surface.vertex_count)
    assert (part.first_loop, part.loop_count) == (0, surface.loop_count) == (0, 1)
    assert surface.vertex_count % 3 == 0
    assert surface.cell_size == pytest.approx(fluid.particle_spacing / 2)
    assert area(surface, part) == pytest.approx(1.0, abs=0.15)
    # The outline goes round the same area, counter-clockwise.
    assert outline_area(surface.outline(0)) == pytest.approx(area(surface, part), 1e-3)


def test_a_hole_goes_the_other_way_round(fluid):
    ring = fluid.create_liquid()
    ring.spawn_box((0, 0), (2, 2))
    fluid.remove(AABB((0.6, 0.6), (1.4, 1.4)))
    surface = fluid.build_surface(triangles=False)
    assert surface.vertex_count == 0
    areas = sorted(outline_area(surface.outline(i)) for i in range(surface.loop_count))
    assert areas[0] < -0.3 and areas[-1] > 3.5


def test_each_liquid_has_its_part(fluid, water, sand):
    surface = fluid.build_surface()
    assert [part.liquid for part in surface.parts] == [water, sand]
    assert sum(part.vertex_count for part in surface.parts) == surface.vertex_count
    second = surface.parts[1]
    xs = surface.vertices[2 * second.first_vertex :: 2]
    assert min(xs) > 2.5
    assert [p.liquid for p in fluid.build_surface(liquids=[sand]).parts] == [sand]


def test_no_liquids_is_none_of_them(fluid, water):
    surface = fluid.build_surface(liquids=[])
    assert (surface.parts, surface.vertex_count, surface.loop_count) == ([], 0, 0)


def test_a_surface_is_reused_and_outlives_the_fluid(fluid, water, sand):
    surface = fluid.build_surface()
    vertices = surface.vertices
    assert fluid.build_surface(surface, liquids=[water], outlines=False) is surface
    assert surface.vertices is vertices
    assert surface.loop_count == 0 and len(surface.points) == 0
    kept = surface.vertices[:]
    fluid.destroy()
    assert surface.vertices == kept
    with pytest.raises(DestroyedError):
        fluid.build_surface()


def test_the_surface_is_relative_to_its_origin(fluid, water, sand):
    surface = fluid.build_surface(
        origin=(3.5, 0.5), view=AABB((-1, -1), (1, 1)), cell_size=0.1, threshold=0.5
    )
    assert [part.liquid for part in surface.parts] == [sand]
    assert surface.cell_size == pytest.approx(0.1)
    assert all(math.fabs(value) < 1 for value in surface.vertices)


def test_an_empty_fluid_has_no_surface(fluid):
    assert fluid.build_surface() == FluidSurface(cell_size=fluid.particle_spacing / 2)
    with pytest.raises(IndexError):
        fluid.build_surface().outline(0)


# -- what is refused -----------------------------------------------------------


@pytest.mark.parametrize(
    "options, field",
    [
        ({"view": AABB((1, 1), (0, 0))}, "view"),
        ({"cell_size": -1.0}, "cell_size"),
        ({"threshold": 0.0}, "threshold"),
        ({"threshold": 0.0, "liquids": []}, "threshold"),
    ],
)
def test_a_bad_surface_setting_is_named(fluid, water, options, field):
    with pytest.raises(InvalidInputError) as caught:
        fluid.build_surface(**options)
    assert caught.value.field == field


@pytest.mark.parametrize(
    "options, field",
    [({"view": AABB((1, 1), (0, 0))}, "view"), ({"full_speed": 0.0}, "full_speed")],
)
def test_a_bad_draw_setting_is_named(fluid, water, options, field):
    with pytest.raises(InvalidInputError) as caught:
        fluid.write_draw_particles(bytearray(160), **options)
    assert caught.value.field == field


def test_liquids_of_another_fluid_are_refused(fluid, water):
    other = World()
    stranger = other.create_fluid().create_liquid()
    with pytest.raises(ValueError, match="another fluid"):
        fluid.build_surface(liquids=[stranger])
    with pytest.raises(ValueError, match="another fluid"):
        fluid.write_draw_particles(bytearray(16), liquids=[stranger])
    stranger.destroy()
    with pytest.raises(DestroyedError):
        fluid.build_surface(liquids=[stranger])
    other.destroy()
