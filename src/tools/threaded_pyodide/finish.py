#!/usr/bin/env python3
"""Finish a threaded build's pyodide.asm.js, which every thread's worker loads.

    python finish.py DIST

Each change must match exactly once, so another Pyodide or Emscripten version
stops here rather than giving a build that fails in some thread later.
"""

import pathlib
import sys


def replace(text: str, old: str, new: str) -> str:
    found = text.count(old)
    if found != 1:
        raise SystemExit(f"expected this once, found it {found} times: {old}")
    return text.replace(old, new)


def finish(text: str) -> str:
    # Pyodide drops Emscripten's exports from the end of the file, and with
    # them the lines after, which start the module in a thread's worker.
    exports = "if (typeof exports === 'object' && typeof module === 'object') {"
    start_thread = "var isPthread = globalThis.self"
    head, rest = text.split(exports)
    text = (
        head
        + "globalThis._createPyodideModule = _createPyodideModule;\n"
        + start_thread
        + rest.split(start_thread)[1]
    )

    # Pyodide's loader adds this import on the main thread. No thread but that
    # one runs Python, so the others need it only to be there.
    imports = "function getWasmImports(){assignWasmImports();return{"
    text = replace(
        text,
        imports,
        imports + "...(ENVIRONMENT_IS_PTHREAD?{sentinel:{"
        "create_sentinel:()=>null,is_sentinel:()=>0}}:{}),",
    )

    # When Pyodide is itself in a worker, Emscripten would start that worker's
    # own script again for a thread. The page says where this file is.
    text = replace(
        text,
        "var pthreadMainJs=_scriptName;",
        "var pthreadMainJs=globalThis.pyodideThreadScript??_scriptName;",
    )

    # Emscripten 4.0.9 grows a thread's function table by a module's size, as
    # if it were as long as the main thread's was when that loaded the module.
    # Python adds functions of its own there, so it is shorter.
    return replace(
        text,
        "wasmTable.grow(metadata.tableSize)",
        "wasmTable.grow(Math.max(0,tableBase+metadata.tableSize-wasmTable.length))",
    )


if __name__ == "__main__":
    dist = pathlib.Path(sys.argv[1])
    full = (dist / "pyodide.asm.full.js").read_text()
    (dist / "pyodide.asm.js").write_text(finish(full))
