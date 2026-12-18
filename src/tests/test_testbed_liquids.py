"""The testbed draws the world's liquid: arrays, colours and the frame hook."""

import pytest

from fluidfun import DebugDraw, LiquidDef, World
from fluidfun_testbed import tb_liquids  # noqa: F401  (registers the scenes)
from fluidfun_testbed.base_test import BaseTest
from fluidfun_testbed import testbed_simulation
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


def test_particle_arrays_match_the_readout(world):
    liquid_colors = colors()
    fluid = two_liquids(world)
    particles = fluid.read_particles()
    positions, radii, drawn = liquid_colors.particle_arrays(particles)
    rgba = liquid_colors.LIQUID_RGBA
    assert positions.shape == (particles.count, 2)
    assert positions[5].tolist() == pytest.approx(list(particles.position(5)))
    scale = liquid_colors.RADIUS_SCALE
    assert radii[5] == pytest.approx(particles.sizes[5] * 0.5 * scale)
    assert {tuple(c) for c in drawn} == {tuple(rgba[0]), tuple(rgba[1])}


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

    def draw_particles(self, particles):
        self.drawn.append(particles.count)


def simulation_on(world, renderer):
    """A simulation drawing ``world`` with ``renderer``, without the app."""
    simulation = testbed_simulation.TestbedSimulation.__new__(
        testbed_simulation.TestbedSimulation
    )
    simulation.world = world
    simulation.debug_draw = renderer
    simulation._particles = None
    simulation.current_test = None
    simulation.run_hook = lambda *args: None
    return simulation


def test_the_frame_draws_the_liquid_and_reuses_its_arrays(world):
    fluid = two_liquids(world)
    renderer = Recorder()
    simulation = simulation_on(world, renderer)
    simulation.draw()
    first = simulation._particles
    simulation.draw()
    assert renderer.drawn == [fluid.particle_count] * 2
    assert simulation._particles is first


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


def test_no_fluid_or_a_renderer_without_particles_draws_nothing(world):
    renderer = Recorder()
    simulation_on(world, renderer).draw()
    assert renderer.drawn == []
    two_liquids(world)
    simulation_on(world, DebugDraw()).draw_liquid()  # no draw_particles: skipped


def test_the_liquid_scenes_are_registered():
    assert set(BaseTest.registry["Liquids"]) == {
        "Dam Break",
        "Buoyancy",
        "Tap and Drain",
        "Oil and Water",
    }


def test_the_imgui_renderer_draws_a_circle_a_particle(world):
    colors()
    imgui = pytest.importorskip("imgui_bundle").imgui
    from fluidfun_testbed.debug_draw_imgui import ImGuiDebugDraw

    fluid = two_liquids(world)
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
        before = draw_list.cmd_buffer.size(), draw_list.vtx_buffer.size()
        renderer.draw_particles(fluid.read_particles())
        added = draw_list.vtx_buffer.size() - before[1]
        renderer.end_frame()
        # Eight segments a circle, at least that many vertices each.
        assert added >= 8 * fluid.particle_count
    finally:
        if window_open:
            imgui.end()
        imgui.end_frame()
        imgui.destroy_context(context)
