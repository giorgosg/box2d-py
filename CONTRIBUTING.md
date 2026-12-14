# Contributing to box2d-py

How to build box2d-py from a clone, run what CI runs, and the conventions the
code, the tests and the documentation keep to. The [README](README.md) is for
using it.

## Building from source

Box2D is compiled from source as part of the build, so it needs git, a C
compiler and CMake 3.22 or newer. Box2D itself is a git submodule, so clone
with `--recurse-submodules`, or run `git submodule update --init` in a clone
made without it. Everything on the Python side comes out of `uv.lock`.

```bash
git clone --recurse-submodules https://github.com/giorgosg/box2d-py.git
cd box2d-py
uv sync --python 3.13 --extra dev --extra testbed
```

That creates `.venv`, builds Box2D with CMake, compiles the CFFI module, and
installs the package in editable mode -- `src/` is what gets imported, so
Python edits take effect with no reinstall.

The CMake builds live in `build/cmake/<platform>`, so rebuilding after a change
only recompiles what changed. Delete `build/` to start from scratch, which is
also how to switch compilers: CMake keeps the one it found first.

pip does the same job, which is what CI uses:

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]" -e ./testbed
```

Not the `testbed` extra, which would take the testbed from PyPI rather than
the clone.

Either way, the testbed then runs from the clone:

```bash
uv run fluidfun-testbed
```

## Running the tests

```bash
uv run pytest
uv run pytest -m gui   # 3 more, each opening a real window
```

The `gui` tests are left out by default because they need a display. The
headless tests run the whole imgui shell on null backends, drawing through
imgui, but the `gui` tests are the only ones that open a real window and draw
with the OpenGL renderer, so they matter on an imgui_bundle upgrade. On a
machine without a display,
`xvfb-run -a uv run pytest -m gui` gives them one. The testbed's other tests
are left out when `fluidfun-testbed` is not installed, which is how most of the CI
matrix runs them.

The sharing server in `server/` has its own suite, run by `npm test`, and the
WebAssembly build has `src/tools/build_wasm.sh`, which builds the wheels and
runs the suite inside Pyodide. CI builds that wheel with cibuildwheel, runs the
suite the same way but for the testbed's tests, and fails if the wheel or its
import goes over the budget in `src/tools/wasm_budget.py`. [`server/README.md`](server/README.md) and
[`web/README.md`](web/README.md) cover what each needs.

The desktop testbed hides the editor's **Share** and **Open link** buttons,
since its scenarios are already files. To try them, start the sharing server
locally first -- `npm run dev` in `server/`, after the setup
[`server/README.md`](server/README.md) describes -- and point the testbed at
it:

```bash
BOX2D_TESTBED_SHARING=desktop \
BOX2D_TESTBED_SERVER=http://127.0.0.1:8787 \
uv run fluidfun-testbed
```

## Lint, formatting and the docs

Lint and formatting are ruff, as CI runs them; `pre-commit install` runs both
on each commit:

```bash
uv run ruff check src setup.py web docs/source
uv run ruff format src setup.py web docs/source
```

ruff is pinned to one version in three places that must agree: the `dev` extra
in `pyproject.toml`, the hook's `rev` in `.pre-commit-config.yaml`, and CI's
lint job, which reads the first. So a formatter release cannot reformat files
nobody touched.

The package ships a `py.typed` marker, so every public function, method,
property and attribute carries a complete annotation. CI's types job holds
that, failing on anything pyright cannot fully type:

```bash
uv run pyright --verifytypes fluidfun --ignoreexternal
```

The report names each gap. pyright is pinned in the `dev` extra, which the
types job reads, as the lint job reads ruff's.

The documentation is Sphinx, published on
[readthedocs](https://box2d-py.readthedocs.io/). CI builds it with warnings as
errors and every unresolved reference reported:

```bash
uv run sphinx-build -W --keep-going -n -b html docs/source docs/build/html
```

## Releasing

The two packages are released together, at one version: `pyproject.toml`,
`testbed/pyproject.toml`, the `testbed` extra's pin and the testbed's
dependency on the binding all carry it, and `test_build_config.py` holds them
together. Publishing a GitHub release runs `publish.yml`, which uploads
`fluidfun-testbed` and then `fluidfun-python` to PyPI and attaches the Pyodide wheel
to the release. A run that fails part way can be re-run: what is already up is
skipped. A version PyPI already has cannot be replaced, so bump it first.

Each project on PyPI has to trust `publish.yml` as a trusted publisher, with no
environment. A project that does not exist yet needs a pending publisher,
under the account's publishing settings, before its first release.

## Conventions

### Examples run

The examples are tests, so they cannot drift from the code unnoticed:

- The Python blocks in `README.md` and in the pages under `docs/source` are
  run by `src/tests/test_doc_examples.py`. Each file's blocks run in order in
  one namespace, as a reader working down the page would run them, and a block
  written as a `>>>` session runs as a doctest, so its output is checked too.
  The pages are listed in its `PAGES`, so a new page with Python on it is added
  there.
- In the docs, Python goes in a plain `.. code-block:: python`, with no options,
  so the test finds it; shell commands are `bash`, `console` or `text`.
- A page whose examples assume names already bound, as the testbed console
  page's session assumes the names the console binds, gets them from its
  entry in the test's `PRELUDES`, bound as the testbed would bind them.
- A README block that cannot run under pytest at all is preceded by an HTML
  comment starting `not run:` and saying why, which renders as nothing on
  GitHub and PyPI:

  ````markdown
  <!-- not run: opens the testbed's window -->
  ```python
  from fluidfun_testbed import main
  main()
  ```
  ````

- The examples in the `fluidfun` package's docstrings run too, through
  `src/tests/test_doctests.py`. Each has to stand on its own, importing what it
  uses, as a reader copying it would have to.

### The API

Some rules hold across the whole API, and a test holds each one:

- Anywhere box2d-py takes a point, it accepts any vector-like: a tuple, a list,
  a `Vec2` or a raw `b2Vec2`. `Vec2` itself, and the body builder's `position`
  and `linear_velocity`, also take the two components as separate scalars.
  `src/tests/test_point_conformance.py` tries every point-taking parameter with
  every form, and fails when a new one appears without being added to it.
  `from_dict` is the exception: it reads data, so it takes what `to_dict`
  writes, a point as `[x, y]`.
- Engine objects refuse attributes they do not define, so a misspelt property
  raises instead of quietly setting nothing (`test_fixed_attributes.py`).
- An argument Box2D rejects raises `fluidfun.InvalidInputError` from the call
  that passed it, and leaves the world as it was (`test_invalid_input.py`).
  Its `field` and `value` come from reading the check against the call:
  `test_error_structure.py` walks every check in Box2D's sources, and fails on
  one it cannot answer or a field no table has.
- Every call into Box2D passes the number of arguments its header declares
  (`test_api_arity.py`), which is what catches a signature that changed on a
  Box2D upgrade while keeping its name.

### The tests

- `src/tests/conftest.py` provides a `world` fixture, a fresh world destroyed
  after the test, and `random_left_as_it_was` for a test that seeds Python's
  `random`. It also points `BOX2D_TESTBED_SCENARIOS` at a temporary directory
  for the whole session, so no test reads or writes your own scenarios.
- A test module that needs the testbed's imgui starts with
  `pytest.importorskip("imgui_bundle", reason="needs the testbed extra")`. In
  a module where only some tests need it, those few carry a `skipif` mark
  instead, as `needs_gui_stack` does in `test_testbed.py`, so the rest still
  run without the extra. A test that opens a window is marked `gui`.

### Shipped scenarios

The scenarios shipped in `testbed/src/fluidfun_testbed/tb_*.py` double as examples of the
library, so they keep to these:

- The docstring says what the scenario shows, what to look at and why, and any
  keys it takes.
- Bodies are made with the builder, `world.new_body()...build()`, with
  `.static()` spelt out for the ground.
- Comments explain the physics or the reason for a number, not what the next
  line does.
- Only the public API: nothing from `fluidfun._box2d` or `ffi`, and no
  underscore attributes.
- Controls give `min=` and `max=` by keyword, and use `UI.float` for anything
  physical.
- Imports run standard library, then `fluidfun`, then the testbed.

### Commits

A commit's subject is one sentence in the imperative saying what changes, such
as "Let Mat22.solve take any vector-like, as the other Mat22 methods do", with
no prefix. The body, where there is one, says what the change does and why.
