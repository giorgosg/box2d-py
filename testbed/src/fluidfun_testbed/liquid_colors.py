"""The colours the testbed draws each liquid in, by its index in the fluid."""

import numpy as np

from fluidfun import MAX_LIQUIDS

#: One RGBA colour a liquid, by :attr:`fluidfun.Liquid.index`: water first,
#: then colours far enough apart to tell two liquids side by side.
LIQUID_RGBA = np.array(
    [
        (0x3D, 0x8B, 0xE0, 0xE0),  # water blue
        (0xE0, 0xB0, 0x2A, 0xE0),  # amber
        (0x5C, 0xC4, 0x5E, 0xE0),  # green
        (0xD9, 0x4B, 0x6B, 0xE0),  # rose
        (0x9B, 0x6B, 0xE0, 0xE0),  # violet
        (0x4B, 0xD0, 0xC8, 0xE0),  # teal
        (0xE0, 0x7A, 0x3D, 0xE0),  # orange
        (0xB8, 0xB8, 0xC8, 0xE0),  # silver
    ]
    * (MAX_LIQUIDS // 8),
    dtype=np.uint8,
)

#: Drawn radius over half a particle's size: a little more than touching,
#: so liquid at rest reads as a body of liquid rather than a pile of dots.
RADIUS_SCALE = 1.25


def particle_arrays(particles):
    """Positions (n, 2), radii (n,) and colours (n, 4) to draw ``particles``.

    Views on the readout's own buffers where it can, so a frame copies the
    particles once, into the vertex buffer.
    """
    count = particles.count
    positions = np.frombuffer(particles.positions, dtype=particles.positions.typecode)
    positions = positions[: 2 * count].reshape(count, 2)
    radii = np.frombuffer(particles.sizes, dtype=particles.sizes.typecode)[:count]
    radii = radii * (0.5 * RADIUS_SCALE)
    liquids = np.frombuffer(particles.liquids, dtype=np.uint8)[:count]
    return positions, radii, LIQUID_RGBA[liquids]
