#!/usr/bin/env python3
"""Pack cffi's sources and a threaded _cffi_backend into a wheel.

python cffi_wheel.py SOURCES EXTENSION OUT VERSION
"""

import base64
import hashlib
import pathlib
import sys
import zipfile

sources, extension, out = map(pathlib.Path, sys.argv[1:4])
version = sys.argv[4]
tag = "cp313-cp313-pyemscripten_2025_0_wasm32"
info = f"cffi-{version}.dist-info"
files = {
    f"cffi/{path.name}": path.read_bytes()
    for path in sorted((sources / "src" / "cffi").iterdir())
    if path.is_file()
}
files[extension.name] = extension.read_bytes()
files[f"{info}/licenses/LICENSE"] = (sources / "LICENSE").read_bytes()
files[f"{info}/METADATA"] = (sources / "PKG-INFO").read_bytes()
files[f"{info}/WHEEL"] = (
    f"Wheel-Version: 1.0\nGenerator: threaded_pyodide\n"
    f"Root-Is-Purelib: false\nTag: {tag}\n"
).encode()

record = ""
for name, data in files.items():
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=")
    record += f"{name},sha256={digest.decode()},{len(data)}\n"
files[f"{info}/RECORD"] = f"{record}{info}/RECORD,,\n".encode()

out.mkdir(parents=True, exist_ok=True)
wheel = out / f"cffi-{version}-1threads-{tag}.whl"
with zipfile.ZipFile(wheel, "w", zipfile.ZIP_DEFLATED) as archive:
    for name, data in files.items():
        archive.writestr(name, data)
print(wheel)
