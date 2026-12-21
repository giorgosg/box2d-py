"""
Snapshots of a world: its whole simulation state at one moment.

:meth:`.World.snapshot` takes one and :meth:`.World.restore` puts the same
world back to it, for undo, rewind and restarting from a moment.

What Box2D keeps -- every position, velocity, contact, setting and sleeping
island -- is one opaque block of bytes that Box2D writes and reads. It names
bodies, shapes, chains and joints by id only, so a :class:`Snapshot` also
holds the Python objects those ids belonged to, and gives them their ids back.
"""

from typing import TYPE_CHECKING, Any, Iterator, Union

from ._checked import ffi, lib
from .joint import MouseJoint
from .lifetime import raw_id

if TYPE_CHECKING:  # annotations only; world imports this module
    from .body import Body
    from .fluid import Emitter, Fluid, Liquid
    from .joint import Joint
    from .shape import Chain, Shape
    from .world import World

    _Held = Union[Body, Shape, Chain, Joint, Fluid, Liquid, Emitter]


class Snapshot:
    """A world's simulation state at one moment, made by :meth:`.World.snapshot`.

    It does not change, and can be restored any number of times, into the
    world it was taken of and no other. It lives in memory only: it cannot be
    saved to a file.

    It keeps the world and the objects that were in it alive, so drop it once
    it is no longer wanted.
    """

    __slots__ = (
        "_world",
        "_image",
        "_bodies",
        "_shapes",
        "_chains",
        "_joints",
        "_fluid",
        "_liquids",
        "_tables",
        "_reported",
    )

    def __init__(self, world: "World") -> None:
        """Use :meth:`.World.snapshot`, which checks that one can be taken."""
        world_id = world._world_id
        size = lib.b2World_GetSnapshot(world_id, ffi.NULL, 0)
        self._image = ffi.new("uint8_t[]", size)
        lib.b2World_GetSnapshot(world_id, self._image, size)

        self._world = world
        # Ids are held here too: an object lets go of its own when destroyed.
        self._bodies = []
        self._chains = []
        for body in world._bodies.values():
            chains = tuple(body._chains)
            self._bodies.append(
                (body, raw_id(body, "_body_id"), tuple(body._shapes), chains)
            )
            self._chains.extend((chain, raw_id(chain, "_chain_id")) for chain in chains)
        self._shapes = [(s, raw_id(s, "_shape_id")) for s in world._shapes.values()]
        self._joints = [
            (j, raw_id(j, "_joint_id"), getattr(j, "_proxy", None))
            for j in world._joints.values()
        ]
        # The fluid and its id, and each liquid with its id and its emitters
        # with theirs. ``liquid.emitters`` leaves out any that have ended.
        fluid = world.fluid
        self._fluid = (fluid, raw_id(fluid, "_fluid_id"))
        self._liquids = [
            (
                liquid,
                raw_id(liquid, "_liquid_id"),
                [(e, raw_id(e, "_emitter_id")) for e in liquid.emitters],
            )
            for liquid in (fluid.liquids if fluid is not None else ())
        ]
        self._tables = (
            dict(world._bodies),
            dict(world._shapes),
            dict(world._joints),
        )
        self._reported = {
            id(obj) for obj in self._objects() if getattr(obj, "_reported", False)
        }

    @property
    def size(self) -> int:
        """How many bytes of simulation state this holds, for budgeting a
        history of them. The Python objects it keeps alive are not counted."""
        return len(self._image)

    def __repr__(self) -> str:
        return (
            f"<Snapshot bodies={len(self._bodies)} shapes={len(self._shapes)} "
            f"joints={len(self._joints)} size={self.size}>"
        )

    def _objects(self) -> "Iterator[_Held]":
        """Every object in it, in the order a world reports them made: a body,
        its shapes, its chains with their segments, then joints, and last the
        fluid, and each liquid with its emitters."""
        for body, _, shapes, chains in self._bodies:
            yield body
            yield from shapes
            for chain in chains:
                yield chain
                yield from chain.segments
        for joint, _, _ in self._joints:
            yield joint
        if self._fluid[0] is not None:
            yield self._fluid[0]
        for liquid, _, emitters in self._liquids:
            yield liquid
            for emitter, _ in emitters:
                yield emitter

    def _give_back(self) -> None:
        """Give every object its id, and the world and its bodies their lists.

        Called once Box2D has the state back, and whatever is not in this
        snapshot has let go of its id.
        """
        world = self._world
        tables: Any = (world._bodies, world._shapes, world._joints)
        for table, held in zip(tables, self._tables):
            # The same table, refilled: a Contact holds on to the shapes'.
            table.clear()
            table.update(held)
        for body, body_id, shapes, chains in self._bodies:
            body._body_id = body_id
            body._shapes[:] = shapes
            body._chains[:] = chains
        for shape, shape_id in self._shapes:
            shape._shape_id = shape_id
        for chain, chain_id in self._chains:
            chain._chain_id = chain_id
        for joint, joint_id, proxy in self._joints:
            joint._joint_id = joint_id
            if isinstance(joint, MouseJoint):
                joint._proxy = proxy
        fluid, fluid_id = self._fluid
        world._fluid = fluid
        if fluid is None:
            return
        fluid._fluid_id = fluid_id
        fluid._liquids.clear()
        for liquid, liquid_id, emitters in self._liquids:
            liquid._liquid_id = liquid_id
            fluid._liquids.add(liquid_id, liquid)
            liquid._emitters.clear()
            for emitter, emitter_id in emitters:
                emitter._emitter_id = emitter_id
                liquid._emitters.add(emitter_id, emitter)
