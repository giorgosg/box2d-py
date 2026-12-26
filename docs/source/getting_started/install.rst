Installation
============

fluidfun-python needs Python 3.12, 3.13 or 3.14, on Linux, macOS or Windows. It
also runs in WebAssembly, under Pyodide.

From PyPI
---------

.. code-block:: bash

    pip install --pre fluidfun-python

The testbed, a window of example scenarios to run and edit, is a package of
its own, ``fluidfun-testbed``, so a game does not have to install it. The
``testbed`` extra brings it in:

.. code-block:: bash

    pip install --pre "fluidfun-python[testbed]"

``--pre`` is needed while the release is a candidate, 3.2.0rc1: pip skips
pre-releases unless asked. Wheels are built for Linux (x86_64 and aarch64,
glibc and musl), macOS (arm64 and x86_64) and Windows (AMD64), so nothing is
compiled there; elsewhere pip builds the source package, which needs the tools
listed under building from source. The 0.1.x releases on PyPI predate the Box2D v3.2 port
and have a different API.

From git
--------

The current ``main``, built from source, so it needs the same tools as
building from source does, below:

.. code-block:: bash

    pip install "fluidfun-python @ git+https://github.com/giorgosg/box2d-py.git" \
        "fluidfun-testbed @ git+https://github.com/giorgosg/box2d-py.git#subdirectory=testbed"

From source
-----------

Box2D is compiled from source as part of the build. That needs:

- git
- a C compiler
- CMake 3.22 or newer
- Box2D itself, which is a git submodule, so clone with
  ``--recurse-submodules``, or run ``git submodule update --init`` in a clone
  made without it.

.. code-block:: bash

    git clone --recurse-submodules https://github.com/giorgosg/box2d-py.git
    cd box2d-py
    pip install -e . -e ./testbed

``-e`` installs in editable mode: ``src/`` and ``testbed/src/`` are what get imported, so edits to
the Python take effect without installing again. The project's
`CONTRIBUTING.md <https://github.com/giorgosg/box2d-py/blob/main/CONTRIBUTING.md>`_
covers the rest of development, from the ``uv`` setup to running the tests,
and `web/README.md <https://github.com/giorgosg/box2d-py/blob/main/web/README.md>`_
covers building for WebAssembly.

Versions
--------

From its first release for Box2D v3.2.0, the binding's version follows
Box2D's. Its releases for Box2D v3.2.0 are numbered:

- ``3.2.0rc1``, ``3.2.0rc2`` and so on, for release candidates;
- ``3.2.0``, the release;
- ``3.2.0.1``, ``3.2.0.2`` and so on, for fixes to the binding alone, built
  against the same Box2D.

These are ordinary `PEP 440 <https://peps.python.org/pep-0440/>`_ versions,
so pip orders them as listed. ``fluidfun-python>=3.2.0rc1,<3.3`` asks for any of
them. The release candidate has to be named in the lower bound: PEP 440 sorts
``3.2.0rc1`` before ``3.2``, and pip skips pre-releases unless a specifier
names one, so ``>=3.2`` alone would leave the candidates out.

.. note::

   This package is built against fluidfun, Box2D 3.3 with liquids added: its
   submodule in ``box2d/`` is pinned to a commit of fluidfun's main branch, which
   reports ``BOX2D_VERSION`` as Box2D's own ``(3, 3, 0)``.

Two values tell the versions apart at runtime. ``fluidfun.__version__`` is the
binding's, read from the installed package; imported from a source tree that
was never installed, it is ``"0+unknown"``:

.. code-block:: python

    import fluidfun

    print(fluidfun.__version__)

``fluidfun.BOX2D_VERSION`` is the Box2D the binding was built against:

.. code-block:: python

    >>> fluidfun.BOX2D_VERSION
    (3, 3, 0)

``fluidfun.FLUIDFUN_VERSION`` is the fluidfun it was built against: Box2D's
three numbers, then fluidfun's own, which starts again at 0 when Box2D's
change:

.. code-block:: python

    >>> fluidfun.FLUIDFUN_VERSION
    (3, 3, 0, 0)

Threads
-------

``fluidfun.HAS_THREADS`` says whether a world can step on more than one thread.
Box2D brings its own thread pool, so it is True everywhere but WebAssembly,
where threads take a wheel and a Pyodide that are both built with them, and the
usual ones are not. The project's ``src/tools/threaded_pyodide`` builds both.
Without them, ``World(threads=2)`` raises
:class:`RuntimeError`.

.. code-block:: python

    from fluidfun import HAS_THREADS, World

    world = World(threads=4 if HAS_THREADS else 1)
