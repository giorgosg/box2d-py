"""What a frame draws of the world's liquid, whichever renderer draws it."""

from fluidfun import DRAW_PARTICLE_RECORD, FluidSurface


class LiquidFrame:
    """The liquid in view: the smooth surface of what flows, and sand's grains.

    Kept from frame to frame, so that a steady pool reuses its memory, and
    liquid that sleeps under a still camera is not worked out again.

    Attributes:
        surface: The shapes of every liquid but sand, with their outlines.
        grains: A ``DRAW_PARTICLE_RECORD`` for each grain, ``grain_count`` of
            them. It may have room for more.
        sands: The indices of the liquids that are sand.
    """

    #: The least a cell of the surface's grid is across, in pixels: finer
    #: than this is work nobody sees.
    CELL_PIXELS = 3.0

    def __init__(self):
        self.surface = FluidSurface()
        self.grains = bytearray()
        self.grain_count = 0
        self.sands = frozenset()
        self._read = None

    def read(self, fluid, view, pixel=0.0, as_particles=False):
        """Bring this up to date with ``fluid``.

        Args:
            fluid: The fluid.
            view: The part of the world in view, an AABB.
            pixel: How large a pixel is in the world, if it is known.
            as_particles: Give every liquid as grains, and no surface.
        """
        bounds = (*view.lower, *view.upper)
        liquids = fluid.liquids
        now = (fluid, liquids, fluid.change_count, bounds, pixel, as_particles)
        if now == self._read:
            return
        self._read = now

        sand = [each for each in liquids if each.to_def().friction_angle > 0]
        self.sands = frozenset(each.index for each in sand)
        flowing = [] if as_particles else [e for e in liquids if e not in sand]
        fluid.build_surface(
            self.surface,
            view=view,
            liquids=flowing,
            cell_size=max(fluid.particle_spacing / 2, self.CELL_PIXELS * pixel),
        )

        room = DRAW_PARTICLE_RECORD.itemsize * fluid.particle_count
        if len(self.grains) < room:
            # Made anew, half as large again, rather than resized: a renderer
            # may still hold an array over the old one.
            self.grains = bytearray(room + room // 2)
        self.grain_count = fluid.write_draw_particles(
            self.grains, view=view, liquids=liquids if as_particles else sand
        )
