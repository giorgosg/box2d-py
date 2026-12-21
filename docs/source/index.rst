fluidfun-python
===============

Python bindings for `fluidfun <https://github.com/giorgosg/fluidfun>`_, the
`Box2D <https://box2d.org/>`_ 2D physics engine 3.3 with liquids added, built
with `cffi <https://cffi.readthedocs.io/>`_. fluidfun itself is compiled into
the package and does the simulating; the bodies, shapes, joints, liquids,
queries and events around it are ordinary Python objects.

It runs on Linux, macOS and Windows with Python 3.12, 3.13 or 3.14, and in
WebAssembly under Pyodide. It installs as ``fluidfun-python`` and imports as
``fluidfun``:

.. code-block:: python

    from fluidfun import World

    world = World(gravity=(0, -10))
    ground = world.new_body().static().box(40, 1).build()
    box = world.new_body().dynamic().position(0, 4).box(1, 1).build()

    for _ in range(60):
        world.step(1 / 60, 4)

:doc:`getting_started/install` covers installing it, and
:doc:`getting_started/quickstart` builds a first scene step by step.

.. toctree::
   :maxdepth: 2
   :caption: Getting started

   getting_started/install
   getting_started/quickstart

.. toctree::
   :maxdepth: 2
   :caption: Guides

   guides/concepts
   guides/lifetime
   guides/snapshots
   guides/own_classes
   guides/defs_as_data
   guides/events
   guides/queries
   guides/callbacks_threading
   guides/character_movement
   guides/debug_drawing

.. toctree::
   :maxdepth: 2
   :caption: Testbed

   testbed/running
   testbed/scenarios
   testbed/console
   testbed/browser

.. toctree::
   :maxdepth: 2
   :caption: Overviews

   glance/index

.. toctree::
   :maxdepth: 2
   :caption: API reference

   api/api
