"""Scenes with fluidfun's particle liquids."""

from dataclasses import replace

from fluidfun import AABB, Color, LiquidDef

from .base_test import UI, BaseTest

#: Text over the liquid, which is drawn under everything else.
LABEL = Color(255, 255, 255, 255)


def tank(world, width, height, thickness=0.2):
    """An open box standing on y = 0, ``width`` wide inside, ``height`` tall."""
    half = width / 2
    (
        world.new_body()
        .static()
        .box(width + 2 * thickness, thickness, offset=(0, -thickness / 2))
        .box(thickness, height, offset=(-half - thickness / 2, height / 2))
        .box(thickness, height, offset=(half + thickness / 2, height / 2))
        .build()
    )


def fluid_status(fluid):
    """The particle count and how long the liquid took, for a status line."""
    return f"particles: {fluid.particle_count}   liquid: {fluid.profile.total:.2f} ms"


class DamBreak(BaseTest, category="Liquids", name="Dam Break"):
    """A column of water let go at one end of a tank, into a stack of boxes.

    The fluid starts at a block of water: spawn_box packs it a little
    tighter than at rest, so it settles a touch as it falls. The wave runs
    the length of the tank, knocks the boxes about, rides up the far wall
    and sloshes back until it lies level. Drag a box through it with the
    mouse.
    """

    camera_center = (0, 2.5)
    camera_zoom = 4.5

    boxes = UI.int(6, min=0, max=12)

    def setup(self):
        tank(self.world, 10, 4)
        self.fluid = self.world.create_fluid()
        self.water = self.fluid.create_liquid()
        self.water.spawn_box((-5, 0), (-2.5, 3))
        crate = self.world.new_body().dynamic().box(0.5, 0.5, density=0.6)
        for i in range(self.boxes):
            crate.position(3 + 0.6 * (i % 2), 0.25 + 0.5 * (i // 2)).build()

    def status(self):
        return fluid_status(self.fluid)


class Buoyancy(BaseTest, category="Liquids", name="Buoyancy"):
    """Bodies of four densities dropped into a pool of water, density 1.

    What floats sits as deep as its density: a body of 0.3 rides with most
    of it out, one of 0.9 barely shows, and one of 1.5 sinks. Each body's
    label is how much of it is under, from get_body_state, which also gives
    the liquid's push on it. Drag one under and let it go.
    """

    camera_center = (0, 2)
    camera_zoom = 4

    DENSITIES = (0.3, 0.6, 0.9, 1.5)

    def setup(self):
        tank(self.world, 8, 3)
        self.fluid = self.world.create_fluid()
        self.fluid.create_liquid().spawn_box((-4, 0), (4, 1.8))
        self.floaters = []
        for i, density in enumerate(self.DENSITIES):
            body = self.world.new_body().dynamic().position(-3 + 2 * i, 3)
            if i % 2:
                body.circle(0.35, density=density)
            else:
                body.box(0.7, 0.5, density=density)
            self.floaters.append((density, body.build()))

    def debug_draw(self, debug_draw):
        for density, body in self.floaters:
            state = self.fluid.get_body_state(body)
            text = f"{density}: {state.submerged:.0%} under"
            debug_draw.draw_string(body.position + (-0.4, 0.7), text, LABEL)

    def status(self):
        return fluid_status(self.fluid)


class TapAndDrain(BaseTest, category="Liquids", name="Tap and Drain"):
    """A tap pours into a tank, and a drain in its floor empties it.

    The tap is an emitter, a mouth the liquid leaves at a set speed, so the
    flow is that speed times its width, 0.4 m. The drain is a sensor shape:
    each step the scene removes liquid inside it, as fluid.remove takes any
    shape as a region, and carries over what the next particle in line was
    too large for. With the drain's rate above the tap's flow the level falls,
    until no more reaches the drain than the tap pours; below it, it rises.
    The gauge on the right is a second sensor, read with get_sensor_area.
    """

    camera_center = (0, 2.5)
    camera_zoom = 4

    tap_speed = UI.float(3.0, min=0.0, max=8.0, label="Tap speed")
    drain_rate = UI.float(1.0, min=0.0, max=8.0, label="Drain m²/s")

    #: The most the drain falls behind by, in m²: over the coarsest particle
    #: here, and little enough not to gulp once liquid reaches a dry drain.
    MOST_OWED = 0.2

    def setup(self):
        tank(self.world, 6, 4)
        self.fluid = self.world.create_fluid()
        water = self.fluid.create_liquid()
        self.tap = water.create_emitter(
            point1=(-2.6, 4.5), point2=(-2.2, 4.5), velocity=(0, -self.tap_speed)
        )
        floor = self.world.new_body().static()
        self.drain = floor.position(0, 0.1).box(0.4, 0.2, is_sensor=True)
        self.drain = self.drain.build().shapes[0]
        gauge = self.world.new_body().static().position(2.5, 0.75)
        self.gauge = gauge.box(0.5, 1.5, is_sensor=True).build().shapes[0]
        self.owed = 0.0

    @tap_speed.callback
    def on_tap_speed(self, key, value):
        self.tap.set_def(replace(self.tap.to_def(), velocity=(0, -float(value))))

    def after_step(self, dt):
        self.owed = min(self.owed + self.drain_rate * dt, self.MOST_OWED)
        self.owed -= self.fluid.remove(self.drain, max_area=self.owed).area

    def status(self):
        held = self.fluid.get_sensor_area(self.gauge)
        level = held / 0.5
        return f"{fluid_status(self.fluid)}   gauge: {level:.2f} m of 1.5"


class SandAndWater(BaseTest, category="Liquids", name="Sand and Water"):
    """A heap of sand, with water poured over it.

    Sand is a liquid with a friction angle, so it comes to rest as a heap
    rather than lying flat. This sand is porous too: set_soaking lets the water
    into it, where it darkens the grains it fills, and soaked sand holds a
    gentler slope than dry, so the heap slumps. Turn the water off, or drag
    the ball through the heap. The testbed draws sand grain by grain and the
    water as a smooth shape; "Liquid as particles" in the Draw menu draws both
    as particles.
    """

    camera_center = (0, 2)
    camera_zoom = 3.5

    pouring = UI.bool(True, label="Water")

    def setup(self):
        tank(self.world, 7, 3)
        self.fluid = self.world.create_fluid(particle_spacing=0.06)
        water = self.fluid.create_liquid()
        sand = self.fluid.create_liquid(LiquidDef.sand(), porosity=0.4)
        sand.set_soaking(water, 1.0)
        sand.spawn_box((-1.3, 0), (1.3, 1.9))
        self.tap = water.create_emitter(
            point1=(-0.6, 5), point2=(-0.4, 5), velocity=(0, -2), area=3.0
        )
        self.tap.enabled = self.pouring
        self.world.new_body().dynamic().position(2.6, 0.3).circle(
            0.3, density=2
        ).build()

    @pouring.callback
    def on_pouring(self, key, value):
        self.tap.enabled = value

    def status(self):
        return f"{fluid_status(self.fluid)}   water left: {self.tap.area:.2f} m²"


class OilAndWater(BaseTest, category="Liquids", name="Oil and Water"):
    """Water and oil poured in side by side, which separate as they settle.

    Oil is lighter, 0.6 against water's 1, so it ends up on top; it is also
    thicker and does not cling to water, so the two stay apart. Click in the
    liquid to set off a small explosion there: fluid.explode throws only the
    liquid, which then sorts itself out again.
    """

    camera_center = (0, 2)
    camera_zoom = 3.5

    def setup(self):
        tank(self.world, 6, 3)
        self.fluid = self.world.create_fluid()
        self.water = self.fluid.create_liquid()
        self.oil = self.fluid.create_liquid(LiquidDef.oil())
        self.water.spawn_box((-3, 0), (0, 1.5))
        self.oil.spawn_box((0, 0), (3, 1.5))

    def on_mouse_down(self, pos):
        self.fluid.explode(pos, radius=0.3, impulse_per_length=1.5, falloff=0.3)

    def status(self):
        water = self.fluid.measure(AABB((-3, 0), (3, 3)), liquid=self.water)
        oil = self.fluid.measure(AABB((-3, 0), (3, 3)), liquid=self.oil)
        return f"{fluid_status(self.fluid)}   water {water.area:.2f} m²  oil {oil.area:.2f} m²"
