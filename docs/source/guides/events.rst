Events
======

Box2D does not call back into the program when something happens during a
step. It records what happened -- shapes that began or stopped touching, hits,
sensor overlaps, bodies that moved, joints under strain -- and the program
reads the record once the step has returned, when it is free to change the
world in response. This page covers which events there are, how to ask for
them, and what they carry.

Reading events
--------------

Each kind has a getter on the world, and each getter describes the step that
has just finished. Reading does not consume the events, so asking twice
between steps gives the same answer, but the next step replaces them: read
them after every step, rather than every few.

=====================  =================================================  ===============================================
Events                 Getter                                             Asked for by
=====================  =================================================  ===============================================
Contact begin and end  :meth:`~fluidfun.world.World.get_contact_events`,  ``enable_contact_events`` on either shape
                       its ``begin`` and ``end``
Contact hits           :meth:`~fluidfun.world.World.get_contact_events`,  ``enable_hit_events`` on either shape
                       its ``hit``
Sensor begin and end   :meth:`~fluidfun.world.World.get_sensor_events`    ``is_sensor`` on the sensor, and
                                                                          ``enable_sensor_events`` on both shapes
Body moves             :meth:`~fluidfun.world.World.get_body_events`      nothing: every awake body
Joints under strain    :meth:`~fluidfun.world.World.get_joint_events`     a joint's ``force_threshold`` or
                                                                          ``torque_threshold``
=====================  =================================================  ===============================================

The shape flags are keyword arguments wherever a shape is made, and properties
of the shape afterwards; ``body.enable_contact_events()`` and
``body.enable_hit_events()`` set them on every shape of a body. All three
flags are off by default, as in Box2D, since reporting costs time. So a sensor
sees nothing until it turns on ``enable_sensor_events``, and then only the
shapes that turn it on too.

Contacts beginning and ending
-----------------------------

A contact begins when two shapes start touching and ends when they stop. Each
event names the two shapes, ``shape_a`` and ``shape_b``, in no particular
order, and carries a :class:`~fluidfun.events.Contact`: a handle on the contact
itself, which compares equal across steps. So a contact can key a dictionary,
from its begin event until the end event with an equal handle.

A ball dropped with some bounce begins and ends a contact with the ground at
each bounce, until it comes to rest on it:

.. code-block:: python

    >>> from fluidfun import World
    >>> world = World()
    >>> ground = world.new_body().static().box(20, 1).build()
    >>> ball = (
    ...     world.new_body().dynamic().position(0, 4)
    ...     .circle(0.5, restitution=0.5, enable_contact_events=True).build()
    ... )
    >>> happened, touching = [], {}
    >>> for _ in range(240):
    ...     world.step(1 / 60, 4)
    ...     events = world.get_contact_events()
    ...     for event in events.begin:
    ...         happened.append("begin")
    ...         touching[event.contact] = (event.shape_a, event.shape_b)
    ...     for event in events.end:
    ...         happened.append("end")
    ...         del touching[event.contact]
    >>> happened
    ['begin', 'end', 'begin', 'end', 'begin']
    >>> [contact] = touching

Contact data
------------

While the contact lasts, its :attr:`~fluidfun.events.Contact.data` is a
:class:`~fluidfun.dataclasses.ContactData`: its two shapes and its manifold, the
contact points and the normal, which points from ``shape_a`` to ``shape_b``.
The same is available without events, by asking a body or a shape for its
``contact_data``:

.. code-block:: python

    >>> contact.is_valid
    True
    >>> data = contact.data
    >>> data.shape_a.body is ground, data.manifold.normal, len(data.manifold.points)
    (True, Vec2(0.0, 1.0), 1)
    >>> ball.contact_data[0].manifold.normal
    Vec2(0.0, 1.0)

Box2D can discard a contact at any step, so check
:attr:`~fluidfun.events.Contact.is_valid` before reading ``data``, which is None
once the contact is gone.

Destroyed shapes in events
--------------------------

Destroying a shape, or the body it is on, ends its contacts, and the end
events arrive after the next step. In those, and in any other event read after
the shape was destroyed, the destroyed shape is None:

.. code-block:: python

    >>> ball.destroy()
    >>> world.step(1 / 60, 4)
    >>> [(event.shape_a is ground.shapes[0], event.shape_b) for event in world.get_contact_events().end]
    [(True, None)]
    >>> contact.is_valid, contact.data
    (False, None)

So code that handles events checks a shape for None before using it.

Hits
----

A hit event reports two shapes coming together faster than the world's
:attr:`~fluidfun.world.World.hit_event_threshold`, 1 m/s by default, with the
point and normal of the impact and the ``approach_speed``. It is the event for
a sound or a spark on impact, since it says how hard:

.. code-block:: python

    >>> rock = world.new_body().dynamic().position(0, 5).circle(0.5, enable_hit_events=True).build()
    >>> hits = []
    >>> for _ in range(60):
    ...     world.step(1 / 60, 4)
    ...     hits += world.get_contact_events().hit
    >>> [round(hit.approach_speed, 1) for hit in hits]
    [9.0]
    >>> hits[0].normal
    Vec2(0.0, 1.0)

Sensors
-------

A sensor shape, made with ``is_sensor=True``, never collides. Instead it
reports shapes that begin or stop overlapping it, as
:meth:`~fluidfun.world.World.get_sensor_events` returns them: each event names
the ``sensor`` and the ``visitor``. A sensor may sit on a body of any type,
including a static one, and never reports shapes on its own body. Box2D works
out sensor overlaps at the end of the step, from where the shapes ended up.
Since Box2D 3.2 it also sweeps fast shapes against static sensors, and
bullets against every sensor not on a bullet, so a shape that crosses a
sensor within a single step is still reported: it begins, and ends at the
next step.

Sensor events are opt-in on both sides: the sensor needs
``enable_sensor_events``, and a visitor is reported only if it has it too, so a
shape left without it passes through unseen. Here a ghost and a rock fall into
a sensor, and only the rock, which opts in, is reported:

.. code-block:: python

    >>> world.destroy()
    >>> world = World()
    >>> zone = (
    ...     world.new_body().static().position(0, 2)
    ...     .box(4, 2, is_sensor=True, enable_sensor_events=True).build()
    ... )
    >>> ghost = world.new_body().dynamic().position(-1, 6).circle(0.25).build()
    >>> rock = (
    ...     world.new_body().dynamic().position(1, 6)
    ...     .circle(0.25, enable_sensor_events=True).build()
    ... )
    >>> entered = []
    >>> for _ in range(60):
    ...     world.step(1 / 60, 4)
    ...     entered += [event.visitor.body for event in world.get_sensor_events().begin]
    >>> entered == [rock]
    True

A sensor's ``sensor_overlaps`` lists what is inside it at the moment, without
events. Destroying a shape inside a sensor ends its overlap, with the
destroyed shape None, as in contact events:

.. code-block:: python

    >>> zone.shapes[0].sensor_overlaps == rock.shapes
    True
    >>> rock.destroy()
    >>> world.step(1 / 60, 4)
    >>> [(event.sensor is zone.shapes[0], event.visitor) for event in world.get_sensor_events().end]
    [(True, None)]

Body moves
----------

:meth:`~fluidfun.world.World.get_body_events` lists each body the step
simulated, which is every body that is awake and not static, with its new
``transform``. A sleeping body is left out, so updating what is drawn from it
is cheaper than reading every body after every step. ``fell_asleep`` is True on a body's last event before it
sleeps, so whatever follows that body can stop too:

.. code-block:: python

    >>> world.destroy()
    >>> world = World()
    >>> ground = world.new_body().static().box(20, 1).build()
    >>> crate = world.new_body().dynamic().position(0, 3).box(1, 1).build()
    >>> moves = []
    >>> for _ in range(120):
    ...     world.step(1 / 60, 4)
    ...     moves += world.get_body_events()
    >>> all(move.body is crate for move in moves)
    True
    >>> moves[-1].fell_asleep, crate.awake, round(moves[-1].transform.p.y, 2)
    (True, False, 1.0)

Box2D reports what the simulation moved: moving a body by setting its
position is not reported as a move.

Moves into a buffer
^^^^^^^^^^^^^^^^^^^

A renderer drawing hundreds of bodies wants their places, not an object per
body. :meth:`~fluidfun.world.World.write_moves` writes the same moves into a
buffer it is given -- a ``bytearray``, a ``memoryview``, an ``array.array``, a
numpy array -- as packed records, in C. Under Pyodide, with 500 bodies moving,
that takes about 10 microseconds a frame, where building the events and
packing them by hand takes about 5 milliseconds (``src/tools/bench_moves.py``
measures it).

Each record is 24 bytes, little-endian, described by
:data:`~fluidfun.records.MOVE_RECORD` so nothing has to hand-code its offsets:

=======  =====  =========================================================================================
offset   type   field
=======  =====  =========================================================================================
0        u32    ``key``: the body's :attr:`~fluidfun.body.Body.key`
4        f32    ``x``
8        f32    ``y``
12       f32    ``cos``: the rotation, as Box2D keeps it
16       f32    ``sin``
20       u32    ``flags``: :attr:`MoveFlags.ASLEEP <fluidfun.records.MoveFlags.ASLEEP>` if it fell asleep
=======  =====  =========================================================================================

.. code-block:: python

    >>> import struct
    >>> from fluidfun import MOVE_RECORD
    >>> crate = world.new_body().dynamic().position(0, 3).box(1, 1).build()
    >>> world.step(1 / 60, 4)
    >>> buffer = bytearray(MOVE_RECORD.itemsize * world.move_count)
    >>> count = world.write_moves(buffer)
    >>> key, x, y, cos, sin, flags = struct.unpack_from(MOVE_RECORD.struct, buffer)
    >>> key == crate.key, round(y, 2)
    (True, 3.0)

The key stands in for the body, so the rows need no Python object to be read,
and can go as they are to a worker or to JavaScript. A program keeps its own
map from keys to whatever it draws, filled by
:meth:`~fluidfun.world.World.object_created` and emptied by
:meth:`~fluidfun.world.World.object_destroyed` (see :doc:`own_classes`):

- **A key is the body's while it lives.** Once it is destroyed, Box2D gives
  the slot to the next body made, which then has the same key.
- **Rows never name a body that is gone.** A body destroyed after the step is
  left out, even when a new body has taken its slot.
- **The hooks come first.** Everything made or destroyed before
  ``write_moves`` has been reported by then, so the map is up to date before
  the rows are read.

A buffer too small is not an error: as many records as fit are written, and
the count returned is how many there are in all, so a caller can grow the
buffer and call again. :attr:`~fluidfun.world.World.move_count` gives a size to
start from. For the first frame, or after placing bodies by hand,
:meth:`~fluidfun.world.World.write_transforms` writes the same record for every
body, moved or not, and sets the flag on those asleep.

Joints under strain
-------------------

A joint reports an event for each step in which the force it applies exceeds
its ``force_threshold``, or its torque its ``torque_threshold``. Both default
to the largest 32-bit float, so a joint reports nothing until one is set. This is how
a breakable joint is made: read the events after the step, and destroy the
joints that report. A weight of about 0.79 kg hangs from this hinge, pulling
with about 7.9 N, and the hinge breaks at 5 N:

.. code-block:: python

    >>> ceiling = world.new_body().static().position(5, 10).build()
    >>> weight = world.new_body().dynamic().position(5, 8).circle(0.5).build()
    >>> hinge = world.add_revolute_joint(ceiling, weight, anchor=(5, 10))
    >>> hinge.force_threshold = 5.0
    >>> world.step(1 / 60, 4)
    >>> for event in world.get_joint_events():
    ...     event.joint.destroy()
    >>> hinge.is_valid
    False

A joint destroyed since the step, on its own or with one of its bodies, is left
out of the joint events, as a destroyed body is left out of the body events.
