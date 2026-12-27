# Pyodide with threads

`World(threads=4)` steps on four threads in a browser too, given a Pyodide and
a wheel that are both built with threads. The usual ones are not, and neither
loads with the other's. These scripts build the pair:

```bash
src/tools/threaded_pyodide/build.sh    # Pyodide, and cffi: about 10 minutes, once
src/tools/threaded_pyodide/wheel.sh    # fluidfun's wheel, and the suite run on both
```

Both work in `~/.cache/fluidfun-threaded-pyodide`, or a directory given to
them, and leave there:

| | |
|---|---|
| `dist/` | what a page serves in place of Pyodide's own files |
| `wheels/` | the wheels of fluidfun and cffi, with `1threads` in their names |

CI builds them as well: the `threaded-pyodide` artifact of the Build Matrix
workflow.

## What a page has to do

- **Be cross-origin isolated**, as browsers share memory between threads only
  then. The page is served with `Cross-Origin-Opener-Policy: same-origin` and
  `Cross-Origin-Embedder-Policy: require-corp`. A sandboxed iframe with an
  origin of its own also needs `allow="cross-origin-isolated"`: Chromium 151
  asks for it, Firefox 153 does not. `crossOriginIsolated` says whether it
  worked. Where it did not, the page can load the usual build.
- **Say where `pyodide.asm.js` is, when Pyodide runs in a worker.** Each thread
  loads that file. Set `globalThis.pyodideThreadScript` to its address, which
  can be a blob's, before calling `loadPyodide`.
- **Run Pyodide in a worker.** Browsers do not let a page's main thread sleep
  until another thread is done, as Box2D does. Only a worker is tested.

## What is different from the usual build

- **Compiled packages have to be built with threads too.** Pyodide's own are
  not, so the lock file here lists none. Pure Python packages are fine.
- **The threads are for compiled code.** `threading.Thread.start()` raises
  `RuntimeError`, as in the usual Pyodide.
- **Box2D's threads cannot call Python.** A world with `custom_filter`,
  `pre_solve`, `pre_continuous`, `friction_mixer` or `restitution_mixer` set
  has to step with a `worker_count` of 1, and raises `RuntimeError` otherwise.
- **There are 8 threads for the whole page**, started with it, besides the one
  that runs Python. A step that needs more raises. `THREAD_POOL_SIZE=16
  build.sh` makes it 16.

## What is patched

- `pyodide.patch`: Pyodide's own startup runs only on the main thread.
- `python.patch`: Python refuses to start threads of its own.
- `finish.py`: the end of the file that starts a thread is kept, a thread gets
  the one import it lacks, and a bug of Emscripten 4.0.9 with modules loaded
  at runtime is worked around.

A new Pyodide version means a new `PYODIDE_VERSION` in `build.sh`, with the
others that [have to agree](../../../web/README.md#versions-have-to-agree).
`finish.py` stops if what it changes is no longer there.
