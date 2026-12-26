#!/usr/bin/env bash
# Build fluidfun's wheel for a threaded Pyodide, and run the suite on both.
#
#     src/tools/threaded_pyodide/wheel.sh [WORK]
#
# WORK is where build.sh left its Pyodide, and gets the wheel too, in
# WORK/wheels. It needs what build_wasm.sh does: pyodide-build, and node.
#
# The wheel has "1threads" in its name, as its tag is that of the usual one:
# neither loads on the other's Pyodide, and no tag there is says so.
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
WORK="$(cd "${1:-$HOME/.cache/fluidfun-threaded-pyodide}" && pwd)"
cd "$PROJECT_ROOT"

# The compiler Pyodide was built with, when that was here. Else the right one
# has to be on PATH: `pyodide xbuildenv install-emscripten` gets it.
EMSDK="$WORK/pyodide/emsdk/emsdk"
if [ -d "$EMSDK" ]; then
    # shellcheck source=/dev/null
    source "$EMSDK/emsdk_env.sh" 2> /dev/null
fi

# Setuptools takes what an earlier build left as up to date, whether or not it
# had threads, and a native extension beside the sources likewise. So the
# build has a copy of its own.
BUILD="$(mktemp -d)"
trap 'rm -rf "$BUILD"' EXIT
tar cf - --exclude=.git --exclude=.venv --exclude='*.so' --exclude=__pycache__ \
    --exclude=./build --exclude=./dist --exclude=./.claude . | tar xf - -C "$BUILD"

echo "==> Building the wheel"
(cd "$BUILD" && EMCC_CFLAGS=-pthread pyodide build --outdir "$BUILD/dist")
rm -f "$WORK"/wheels/fluidfun_python-*.whl
python -m wheel tags --build 1threads --remove "$BUILD"/dist/fluidfun_python-*.whl
cp "$BUILD"/dist/fluidfun_python-*.whl "$WORK/wheels/"

echo "==> Running the suite on threaded Pyodide"
rm -rf "$WORK/site"
python -m pip install --quiet --target "$WORK/site" pytest
node src/tools/threaded_pyodide/run_tests.mjs "$WORK" "$PROJECT_ROOT" \
    src/tests -q -p no:cacheprovider --ignore=src/tests/test_build_config.py
