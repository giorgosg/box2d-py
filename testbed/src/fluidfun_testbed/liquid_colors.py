"""The colours the testbed draws each liquid in, by its index in the fluid."""

import numpy as np

from fluidfun import DRAW_PARTICLE_RECORD, MAX_LIQUIDS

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


#: Sand's colour, dry and soaked. Every sand is drawn in these.
SAND_RGBA = (0xE2, 0xBE, 0x7C, 0xFF)
WET_SAND_RGBA = (0x8A, 0x65, 0x3A, 0xFF)

#: How far apart in brightness the lightest and darkest grains of sand are.
SAND_GRAININESS = 0.35

_RECORD = np.dtype(DRAW_PARTICLE_RECORD.numpy)


def grain_records(frame):
    """A LiquidFrame's grains as a numpy array of records, without a copy."""
    return np.frombuffer(frame.grains, dtype=_RECORD, count=frame.grain_count)


def looks(sands):
    """How to draw each liquid's particles, by its index: the colours dry and
    wet, each (n, 4) from 0 to 1, and how much its grains differ in shade."""
    dry = LIQUID_RGBA.astype(np.float32) / 255
    wet = dry.copy()
    graininess = np.zeros(len(dry), np.float32)
    for index in sands:
        dry[index] = np.divide(SAND_RGBA, 255)
        wet[index] = np.divide(WET_SAND_RGBA, 255)
        graininess[index] = SAND_GRAININESS
    return dry, wet, graininess


def grain_colors(records, sands):
    """Each record's colour, (n, 4) bytes: what the GL shader works out."""
    dry, wet, graininess = looks(sands)
    liquids = records["liquid"]
    share = (records["wetness"] / np.float32(255))[:, None]
    color = dry[liquids] * (1 - share) + wet[liquids] * share
    shade = 1 + graininess[liquids] * (records["grain"] / np.float32(255) - 0.5)
    color[:, :3] *= shade[:, None]
    return (np.clip(color, 0, 1) * 255 + 0.5).astype(np.uint8)


def outline_color(rgba):
    """The line around a liquid of this colour: paler, and opaque."""
    r, g, b, _ = (int(value) for value in rgba)
    return tuple((value + 255) // 2 for value in (r, g, b)) + (255,)
