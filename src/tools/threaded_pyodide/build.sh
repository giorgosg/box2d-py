#!/usr/bin/env bash
# Build Pyodide with threads, so that World(threads=N) works in a browser.
#
#     src/tools/threaded_pyodide/build.sh [WORK]
#
# Stock Pyodide has no threads, and a wheel built with them does not load on
# it, nor the other way round. This builds the same Pyodide release from
# source with -pthread, and cffi, which fluidfun needs, to match. It leaves
#
#     WORK/dist/     what a page serves, in place of Pyodide's own files
#     WORK/wheels/   cffi's wheel
#
# It takes about 10 minutes on 8 cores, and 4 GB. It needs Python 3.13 with its
# headers, node, shasum, and Debian's autoconf automake libtool libltdl-dev
# pkg-config patch wget xxd, or the like of them.
set -euo pipefail

# The release that pyproject.toml builds the usual wheel for.
PYODIDE_VERSION=0.29.4
EMSCRIPTEN_VERSION=4.0.9
CFFI_VERSION=1.17.1
CFFI_SHA256=1c39c6016c32bc48dd54561950ebd6836e1670f2ae46128f67cf49e789c52824
# How many threads stand ready, for all the worlds of a page together. A
# thread cannot start while Python runs, so a step that needs more would wait
# for ever. The thread that steps is not one of them.
THREAD_POOL_SIZE="${THREAD_POOL_SIZE:-8}"

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORK="${1:-$HOME/.cache/fluidfun-threaded-pyodide}"
mkdir -p "$WORK"
WORK="$(cd "$WORK" && pwd)"
SOURCE="$WORK/pyodide"
export PYODIDE_JOBS="${PYODIDE_JOBS:-$(nproc)}"

# Pyodide's Makefile asks pkg-config for the host Python.
HOST_PYTHON="$(python3.13 -c 'import sysconfig; print(sysconfig.get_config_var("LIBPC"))')"
export PKG_CONFIG_PATH="$HOST_PYTHON${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}"

if [ ! -f "$SOURCE/.fluidfun-patched" ]; then
    echo "==> Fetching Pyodide $PYODIDE_VERSION and Emscripten $EMSCRIPTEN_VERSION"
    rm -rf "$SOURCE"
    git -c advice.detachedHead=false clone -q --depth 1 --branch "$PYODIDE_VERSION" \
        https://github.com/pyodide/pyodide.git "$SOURCE"
    patch -d "$SOURCE" -p1 < "$HERE/pyodide.patch"
    cp "$HERE/python.patch" "$SOURCE/cpython/patches/0100-No-Python-threads.patch"
    # Pyodide would build a compiler cache here first, which one build has no
    # use for.
    sed -i 's/^export _EMCC_CCACHE=1/unset _EMCC_CCACHE/' "$SOURCE/pyodide_env.sh"
    EMSDK="$SOURCE/emsdk/emsdk"
    git clone -q --depth 1 https://github.com/emscripten-core/emsdk.git "$EMSDK"
    (
        cd "$EMSDK"
        ./emsdk install "$EMSCRIPTEN_VERSION"
        cat ../patches/*.patch | patch -p1 -d upstream/emscripten
        ./emsdk activate --embedded "$EMSCRIPTEN_VERSION"
        touch .complete
    )
    touch "$SOURCE/.fluidfun-patched"
fi

# Everything linked together has to be compiled for threads. This reaches all
# of it: Python, libffi, Pyodide's core and Emscripten's own libraries.
export EMCC_CFLAGS="-pthread"
export EXTRA_LDFLAGS="-sPTHREAD_POOL_SIZE=$THREAD_POOL_SIZE"

echo "==> Building Python"
make -C "$SOURCE/cpython"
echo "==> Building Pyodide"
make -C "$SOURCE" dist/pyodide.asm.js dist/pyodide.js dist/python_stdlib.zip dist/package.json

echo "==> Building cffi $CFFI_VERSION"
CFFI="$WORK/cffi"
rm -rf "$CFFI"
mkdir -p "$CFFI/src"
wget -q -O "$CFFI/cffi.tar.gz" \
    "https://files.pythonhosted.org/packages/source/c/cffi/cffi-$CFFI_VERSION.tar.gz"
echo "$CFFI_SHA256  $CFFI/cffi.tar.gz" | shasum -a 256 -c -
tar xf "$CFFI/cffi.tar.gz" -C "$CFFI/src" --strip-components 1
INSTALLED="$(echo "$SOURCE"/cpython/installs/python-3.13.*)"
EXTENSION="$CFFI/_cffi_backend.cpython-313-wasm32-emscripten.so"
(
    # shellcheck source=/dev/null
    source "$SOURCE/pyodide_env.sh"
    emcc -O2 -fPIC -fwasm-exceptions -sSUPPORT_LONGJMP=wasm -sSIDE_MODULE=1 \
        -I"$INSTALLED/include/python3.13" \
        -I"$SOURCE/cpython/build/libffi/target/include" \
        -DFFI_BUILDING=1 -DUSE__THREAD -DHAVE_SYNC_SYNCHRONIZE \
        -DHAVE_FFI_PREP_CIF_VAR=1 -DHAVE_FFI_PREP_CLOSURE_LOC=1 \
        -DHAVE_FFI_CLOSURE_ALLOC=1 \
        "$CFFI/src/src/c/_cffi_backend.c" -o "$EXTENSION"
)
rm -rf "$WORK/wheels" "$WORK/dist"
python3.13 "$HERE/cffi_wheel.py" "$CFFI/src" "$EXTENSION" "$WORK/wheels" "$CFFI_VERSION"

mkdir "$WORK/dist"
cp "$SOURCE"/dist/{pyodide.asm.full.js,pyodide.asm.wasm,pyodide.js,pyodide.mjs,python_stdlib.zip,package.json} "$WORK/dist"
python3.13 "$HERE/finish.py" "$WORK/dist"
rm "$WORK/dist/pyodide.asm.full.js"
# No packages: Pyodide's own are built without threads, and would not load.
cat > "$WORK/dist/pyodide-lock.json" <<JSON
{"info": {"abi_version": "2025_0", "arch": "wasm32", "platform": "emscripten_${EMSCRIPTEN_VERSION//./_}", "python": "3.13.2", "version": "$PYODIDE_VERSION"}, "packages": {}}
JSON
echo "==> Built $WORK/dist and $WORK/wheels"
