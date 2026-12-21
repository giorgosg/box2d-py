Snapshots
=========

A snapshot holds a world's whole simulation state at one moment, and the world
can be put back to it: for undo, for rewinding, or for starting again from a
point part way through.

.. code-block:: python

    >>> from fluidfun import World
    >>> world = World(gravity=(0, -10))
    >>> ground = world.new_body().static().box(20, 1).build()
    >>> crate = world.new_body().dynamic().position(0, 5).box(1, 1).build()
    >>> start = world.snapshot()
    >>> for _ in range(120):
    ...     world.step(1 / 60)
    >>> landed = world.state_hash
    >>> world.restore(start)
    >>> crate.position
    Vec2(0.0, 5.0)

It is exact, contacts, the solver's own state and every particle of the world's
fluid included. Given the same steps
and the same changes, the world does the same again:

.. code-block:: python

    >>> for _ in range(120):
    ...     world.step(1 / 60)
    >>> world.state_hash == landed
    True

The same objects
----------------

Restoring gives back the objects the world had, not copies of them. One that
was destroyed since is live again, and one that was made since is destroyed:

.. code-block:: python

    >>> crate.destroy()
    >>> late = world.new_body().dynamic().position(3, 5).circle(1).build()
    >>> world.restore(start)
    >>> crate.is_valid, late.is_valid
    (True, False)
    >>> world.bodies[1] is crate
    True

A world that overrides :meth:`~fluidfun.world.World.object_created` and
:meth:`~fluidfun.world.World.object_destroyed` is told of both, with the snapshot
as the cause of what goes. It is not told of what only moved, so an application
that keeps positions of its own reads them all again, with
:meth:`~fluidfun.world.World.write_transforms` for instance.

The world's fluid, its liquids and their emitters come back and go in the same
way, and are reported too.

Your own state
--------------

A snapshot holds what Box2D simulates. ``user_data``, the attributes of
:doc:`your own classes <own_classes>` and the world's callbacks are left as they
are when it is restored. If yours should go back too, keep a copy with the
snapshot:

.. code-block:: python

    >>> score = {"left": 1, "right": 0}
    >>> moment = world.snapshot(), dict(score)
    >>> score["left"] += 1
    >>> snapshot, saved = moment
    >>> world.restore(snapshot)
    >>> score.update(saved)
    >>> score
    {'left': 1, 'right': 0}

Keeping many
------------

A snapshot can be restored any number of times, but only into the world it was
taken of. It is in memory only, and cannot be saved to a file.
:attr:`~fluidfun.snapshot.Snapshot.size` is what it takes, which comes to a megabyte
or so for several hundred bodies in contact, and grows with the particles. For a long rewind, take one every
second, say, and step on from the nearest to reach a moment in between.
