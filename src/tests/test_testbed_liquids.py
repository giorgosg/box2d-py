"""The testbed draws the world's liquid: arrays, colours and the frame hook."""

import pytest

from fluidfun import (
    AABB,
    DRAW_PARTICLE_RECORD,
    DebugDraw,
    Fluid,
    LiquidDef,
    World,
)
from fluidfun_testbed import tb_liquids  # noqa: F401  (registers the scenes)
from fluidfun_testbed.base_test import BaseTest
from fluidfun_testbed import testbed_simulation
from fluidfun_testbed.liquid_frame import LiquidFrame
from fluidfun_testbed.testbed_state import state


def colors():
    """The liquid_colors module, which needs numpy: CI's build jobs install
    the bindings and the testbed without it, so these tests skip there."""
    pytest.importorskip("numpy")
    from fluidfun_testbed import liquid_colors

    return liquid_colors


@pytest.fixture
def world():
    made = World()
    yield made
    if made.is_valid:
        made.destroy()


def two_liquids(world):
    fluid = world.create_fluid()
    fluid.create_liquid().spawn_box((-1, 0), (0, 1))
    fluid.create_liquid(LiquidDef.oil()).spawn_box((0, 0), (1, 1))
    return fluid


def sand_and_water(world):
    fluid = world.create_fluid()
    fluid.create_liquid().spawn_box((-1, 0), (0, 1))
    fluid.create_liquid(LiquidDef.sand()).spawn_box((0.2, 0), (1, 1))
    return fluid


EVERYTHING = AABB((-100, -100), (100, 100))


def test_a_frame_has_a_surface_and_grains_of_sand(world):
    fluid = sand_and_water(world)
    water, sand = fluid.liquids
    frame = LiquidFrame()
    frame.read(fluid, EVERYTHING)
    assert [part.liquid for part in frame.surface.parts] == [water]
    assert frame.sands == {sand.index}
    assert frame.grain_count == list(fluid.read_particles().liquids).count(sand.index)
    frame.read(fluid, EVERYTHING, as_particles=True)
    assert frame.surface.parts == []
    assert frame.grain_count == fluid.particle_count


def test_a_frame_is_only_read_again_when_something_changed(world, monkeypatch):
    fluid = sand_and_water(world)
    frame = LiquidFrame()
    builds = []
    build = Fluid.build_surface
    monkeypatch.setattr(
        Fluid, "build_surface", lambda *a, **k: builds.append(1) or build(*a, **k)
    )
    frame.read(fluid, EVERYTHING)
    frame.read(fluid, EVERYTHING)
    assert len(builds) == 1
    frame.read(fluid, AABB((-1, -1), (1, 1)))  # the camera moved
    assert len(builds) == 2
    world.step(1 / 60, 4)
    frame.read(fluid, AABB((-1, -1), (1, 1)))
    assert len(builds) == 3
    fluid.liquids[0].destroy()
    frame.read(fluid, AABB((-1, -1), (1, 1)))
    assert frame.surface.parts == []


def test_a_far_camera_gets_a_coarser_surface(world):
    fluid = two_liquids(world)
    frame = LiquidFrame()
    frame.read(fluid, EVERYTHING, pixel=0.001)
    assert frame.surface.cell_size == pytest.approx(fluid.particle_spacing / 2)
    frame.read(fluid, EVERYTHING, pixel=0.1)
    assert frame.surface.cell_size == pytest.approx(0.3)


def test_grains_are_coloured_by_liquid_wetness_and_shade():
    liquid_colors = colors()
    import numpy as np

    kinds = [(0, 0, 0), (0, 0, 255), (1, 0, 0), (1, 0, 255), (1, 255, 128)]
    records = np.zeros(len(kinds), np.dtype(DRAW_PARTICLE_RECORD.numpy))
    for row, (liquid, wetness, grain) in zip(records, kinds):
        row["liquid"], row["wetness"], row["grain"] = liquid, wetness, grain
    drawn = liquid_colors.grain_colors(records, sands={1}).tolist()
    # Water does not differ by grain; sand does, and darkens when it is wet.
    assert drawn[0] == drawn[1] == liquid_colors.LIQUID_RGBA[0].tolist()
    assert sum(drawn[2]) < sum(drawn[3])
    assert drawn[4] == pytest.approx(liquid_colors.WET_SAND_RGBA, abs=1)


def test_every_liquid_has_a_colour_and_the_first_two_differ():
    from fluidfun import MAX_LIQUIDS

    rgba = colors().LIQUID_RGBA
    assert len(rgba) == MAX_LIQUIDS
    assert tuple(rgba[0]) != tuple(rgba[1])


class Recorder(DebugDraw):
    def __init__(self):
        super().__init__()
        self.drawn = []

    def start_frame(self):
        pass

    def end_frame(self):
        pass

    def draw_liquid(self, frame):
        self.drawn.append(len(frame.surface.parts))


def simulation_on(world, renderer):
    """A simulation drawing ``world`` with ``renderer``, without the app."""
    simulation = testbed_simulation.TestbedSimulation.__new__(
        testbed_simulation.TestbedSimulation
    )
    simulation.world = world
    simulation.debug_draw = renderer
    simulation._liquid = LiquidFrame()
    simulation.current_test = None
    simulation.run_hook = lambda *args: None
    return simulation


def test_the_simulation_draws_the_liquid(world):
    two_liquids(world)
    renderer = Recorder()
    simulation_on(world, renderer).draw()
    assert renderer.drawn == [2]


def test_the_menu_can_draw_every_particle(world):
    fluid = two_liquids(world)
    simulation = simulation_on(world, Recorder())
    state.draw_liquid_particles = True
    try:
        simulation.draw()
    finally:
        state.draw_liquid_particles = False
    assert simulation._liquid.grain_count == fluid.particle_count


def test_the_menu_can_turn_the_liquid_off(world):
    two_liquids(world)
    renderer = Recorder()
    simulation = simulation_on(world, renderer)
    state.draw_liquid = False
    try:
        simulation.draw()
    finally:
        state.draw_liquid = True
    assert renderer.drawn == []


def test_no_fluid_or_a_renderer_without_liquid_draws_nothing(world):
    renderer = Recorder()
    simulation_on(world, renderer).draw()
    assert renderer.drawn == []
    two_liquids(world)
    simulation_on(world, DebugDraw()).draw_liquid()  # no draw_liquid method: skipped


def test_the_liquid_scenes_are_registered():
    assert set(BaseTest.registry["Liquids"]) == {
        "Dam Break",
        "Buoyancy",
        "Tap and Drain",
        "Sand and Water",
        "Oil and Water",
    }


def test_the_imgui_renderer_draws_shapes_and_grains(world):
    colors()
    imgui = pytest.importorskip("imgui_bundle").imgui
    from fluidfun_testbed.debug_draw_imgui import ImGuiDebugDraw

    fluid = sand_and_water(world)
    context = imgui.create_context()
    window_open = False
    try:
        io = imgui.get_io()
        io.display_size = imgui.ImVec2(400.0, 300.0)
        io.delta_time = 1.0 / 60.0
        io.backend_flags |= imgui.BackendFlags_.renderer_has_textures
        imgui.new_frame()
        imgui.set_next_window_pos((0.0, 0.0))
        imgui.set_next_window_size((400.0, 300.0))
        imgui.begin("Simulation")
        window_open = True
        renderer = ImGuiDebugDraw()
        renderer.camera.set_view((0, 0.5), 2.0, 400, 300)
        renderer.start_frame()
        draw_list = imgui.get_window_draw_list()
        flags = draw_list.flags
        frame = LiquidFrame()

        def added(**options):
            before = draw_list.vtx_buffer.size()
            frame.read(fluid, renderer.drawing_bounds, **options)
            renderer.draw_liquid(frame)
            return draw_list.vtx_buffer.size() - before

        # Eight segments a circle, at least that many vertices each.
        both = added()
        assert both >= frame.surface.vertex_count + 8 * frame.grain_count
        assert frame.surface.vertex_count > 0 and frame.grain_count > 0
        assert added(as_particles=True) >= 8 * fluid.particle_count
        assert draw_list.flags == flags
        renderer.end_frame()
    finally:
        if window_open:
            imgui.end()
        imgui.end_frame()
        imgui.destroy_context(context)
