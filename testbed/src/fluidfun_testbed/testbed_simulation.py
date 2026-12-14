from .testbed_state import state

# Imported for their side effect: each module registers its scenarios on
# BaseTest.registry when it loads.
from . import (  # noqa: F401
    tb_benchmark,
    tb_joints,
    tb_shapes,
    tb_collision,
    tb_events,
    tb_stacking,
    tb_character,
    tb_bodies,
    tb_continuous,
    tb_clock,
    tb_liquids,
)
from fluidfun import World
from .base_test import BaseTest
from .scenario_loader import loader
from .scenario_store import UserStore, user_scenario_dir
import functools
import time
import traceback


class TestbedSimulation:
    """
    Handles Box2D physics, world, and test switching.
    """

    def __init__(self, debug_draw):
        self.world = None
        self._applied_settings = None
        self.threads = state.threads
        self.debug_draw = debug_draw
        self._particles = None

        # The user's own scenarios, so they are in the Tests panel from the
        # start rather than only after the editor has been opened. Loaded after
        # the builtins above, which keeps the first scenario a builtin one.
        for ref, error in loader.load_store(UserStore(user_scenario_dir())):
            print(f"skipping user scenario {ref.name}: {error.message}")

        state.all_tests = BaseTest.get_all_tests()
        state.current_test_cls = BaseTest.get_first_test()
        self.current_test_cls = state.current_test_cls
        self.current_test_obj = None
        self.init_test()

    def init_test(self):
        self.current_test_cls = state.current_test_cls
        self.threads = state.threads
        print(f"Initializing test: {self.current_test_cls.__name__}")
        if self.world:
            self.world.destroy()
        self._run(self.make_world())
        state.scenario_error = None
        self._failed_hooks = set()

        # A scenario being edited is a scenario that breaks, and taking the
        # whole app down with it would mean losing the editor holding the fix.
        # So a failure here leaves an empty world and no current scenario, and
        # everything that would have driven one checks for that; the error goes
        # where the scenario's own panel was.
        try:
            test = state.current_test_cls(self.world)
            # Handed over after construction rather than to it, so a scenario
            # overriding __init__ need take only the world.
            test._new_world = functools.partial(self._new_world_for, test)
            self.current_test_obj = test
            test.setup()
        except BaseException:
            state.scenario_error = traceback.format_exc()
            print(state.scenario_error, end="")
            self.current_test_obj = None
        state.current_test_obj = self.current_test_obj

        # Frame the new scenario. Without this a pan carried into whatever you
        # opened next, which usually meant looking at empty space with no clue
        # which way the scene was. The Reset button does not come through here,
        # so restarting a scenario keeps the view you had set up.
        self.reset_view()
        state.perf.physics_ms_max = 0
        state.perf.draw_ms_max = 0

    def make_world(self):
        """A new world, made with the settings panel's values as they are now."""
        world = World(gravity=state.gravity, threads=state.threads)
        self._configure(world)
        return world

    def _new_world_for(self, test):
        """Make the world ``test`` rebuilds in, and run it if ``test`` is open.

        The scenario calls this whenever it rebuilds -- the Reset button among
        others -- and destroys its old world itself. A scenario object can
        outlive its turn, though: a name in the console can hold one, and
        rebuilding that must not take the open scenario's world away.

        Returns:
            World: The new world.
        """
        world = self.make_world()
        if test is self.current_test_obj:
            self._run(world)
            # A new scene: the hooks set aside for raising get another go, and
            # the panel stops showing what they raised until one does again.
            self._failed_hooks = set()
            state.scenario_error = None
        return world

    def _run(self, world):
        """Make ``world`` the one stepped, drawn and bound in the console."""
        self.world = world
        self.threads = world.threads
        self._applied_settings = self.world_settings()
        state.step_count = 0

    @staticmethod
    def world_settings():
        """The world settings the UI can change, as a comparable snapshot."""
        return (
            state.enable_continuous,
            state.enable_sleeping,
            state.enable_warm_starting,
            state.max_linear_speed,
            state.contact_recycle_distance,
        )

    def apply_world_settings(self):
        """Push the UI's world settings onto the world.

        Kept in one place so a setting added to the panel cannot be applied on
        a fresh world but forgotten when it is changed later, or the reverse.
        """
        self._configure(self.world)
        self._applied_settings = self.world_settings()

    @staticmethod
    def _configure(world):
        """Set the UI's world settings on ``world``."""
        world.enable_continuous = state.enable_continuous
        world.enable_sleeping = state.enable_sleeping
        world.enable_warm_starting = state.enable_warm_starting
        world.max_linear_speed = state.max_linear_speed
        world.contact_recycle_distance = state.contact_recycle_distance

    def reset_view(self):
        """Point the camera at the current scenario.

        Through run_hook, as it runs the scenario's view(), which it may
        override.
        """
        self.run_hook("apply_view")

    def run_hook(self, name, *args):
        """Call one of the scenario's own methods: a per-frame hook like
        after_step, or an input handler like on_key_down.

        A method that raises is not called again until the scenario is
        rebuilt. Left to raise it would either take the app down or, once
        caught, print a traceback per frame for as long as the window is open
        -- and the scene is still worth looking at while the method driving it
        is broken. None of them is called on a scene whose rebuild raised
        halfway: they may rely on what setup had yet to build.

        Returns what the method returned, or None if it was not called.
        """
        test = self.current_test_obj
        if test is None or name in self._failed_hooks or _half_built(test):
            return None
        return self._guarded(test, name, getattr(test, name), *args)

    def set_control(self, name, value):
        """Set one of the scenario's controls, as its panel does.

        The control's callbacks run as setting it runs them, and one that
        raises is set aside as a hook is: the control is greyed out until the
        scenario is rebuilt. Unlike the hooks, the controls are offered on a
        half-built scene, since Reset is how it gets another go.
        """
        test = self.current_test_obj
        if test is None or name in self._failed_hooks:
            return
        self._guarded(test, name, setattr, test, name, value)

    def press(self, name):
        """Press one of the scenario's buttons, as its panel does."""
        test = self.current_test_obj
        if test is not None:
            self.set_control(name, (getattr(test, name) or 1) + 1)

    def is_set_aside(self, name):
        """Whether the hook or control ``name`` raised and is not being called."""
        return name in self._failed_hooks

    def _guarded(self, test, name, function, *args):
        """Call ``function`` for ``test``'s ``name``, reporting what it raises.

        What it raised goes in the scenario's panel and the terminal. Raised
        by setup -- run again by Reset, or by whatever else rebuilt the scene
        -- it is reported as a failed first build is, and nothing is set
        aside, so Reset can try again. Raised by the method itself, that
        method is set aside until the next rebuild.
        """
        try:
            return function(*args)
        except BaseException:
            # Read after the rebuild that may have raised has cleared the last
            # one, so this is the error shown.
            error = traceback.format_exc()
            if _half_built(test):
                print(f"rebuilding {test.name} failed:\n{error}", end="")
            else:
                self._failed_hooks.add(name)
                print(f"{name} raised; not calling it again:\n{error}", end="")
            state.scenario_error = error
            return None

    def status_lines(self):
        """The scenario's status() as a list of lines, empty for none."""
        status = self.run_hook("status")
        if status is None:
            return []
        if isinstance(status, str):
            return status.splitlines()
        if isinstance(status, (list, tuple)):
            return [str(line) for line in status]
        return [str(status)]

    def update_physics(self):
        if (
            self.current_test_cls != state.current_test_cls
            or self.threads != state.threads
        ):
            self.init_test()
        if self.world_settings() != self._applied_settings:
            self.apply_world_settings()

        start = time.perf_counter()
        self.world.step(1 / state.hertz, state.substeps)
        elapsed = (time.perf_counter() - start) * 1000.0  # elapsed time in ms
        self.run_hook("after_step", 1 / state.hertz)
        smoothing = state.perf.smoothing_avg
        state.perf.physics_ms = elapsed
        state.perf.physics_ms_avg *= smoothing
        state.perf.physics_ms_avg += elapsed * (1 - smoothing)
        state.perf.physics_ms_max = max(state.perf.physics_ms_max, elapsed)
        state.perf.profile = self.world.profile
        state.perf.counters = self.world.counters
        state.perf.awake = self.world.awake_body_count
        state.step_count += 1

    #: The particle arrays the liquid is drawn from: no more than it needs.
    LIQUID_FIELDS = ("positions", "sizes", "liquids")

    def draw(self):
        self.debug_draw.start_frame()
        self.world.draw(self.debug_draw)
        self.draw_liquid()
        self.run_hook("debug_draw", self.debug_draw)
        self.debug_draw.end_frame()

    def draw_liquid(self):
        """Draw the world's liquid, if it has any and the menu says to.

        The readout's arrays are kept from frame to frame, so drawing a
        steady pool allocates nothing.
        """
        fluid = self.world.fluid
        # A renderer that cannot draw particles, such as a test's, skips them.
        draw = getattr(self.debug_draw, "draw_particles", None)
        if fluid is None or draw is None or not state.draw_liquid:
            return
        self._particles = fluid.read_particles(
            out=self._particles, fields=self.LIQUID_FIELDS
        )
        if self._particles.count:
            draw(self._particles)


def _half_built(test):
    """Whether ``test``'s setup has run and not finished: it raised, so the
    scene is whatever it built before that."""
    return getattr(test, "_setup_started", False) and not test.is_set_up
