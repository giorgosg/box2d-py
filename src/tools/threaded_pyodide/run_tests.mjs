// Run the test suite on a threaded Pyodide, under node.
//
//     node run_tests.mjs WORK PROJECT [pytest arguments]
//
// `pyodide venv` runs only stock Pyodide, so this loads WORK/dist itself. The
// wheels in WORK/wheels are installed, and WORK/site is where pytest is.
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";

const [work, project, ...args] = process.argv.slice(2).map((arg, i) => (i < 2 ? path.resolve(arg) : arg));
const dist = path.join(work, "dist");
const { loadPyodide } = createRequire(import.meta.url)(path.join(dist, "pyodide.js"));

const pyodide = await loadPyodide({ indexURL: `${dist}/` });
const site = pyodide.runPython("import site; site.getsitepackages()[0]");
for (const name of fs.readdirSync(path.join(work, "wheels"))) {
  const wheel = new Uint8Array(fs.readFileSync(path.join(work, "wheels", name)));
  pyodide.unpackArchive(wheel, "wheel", { extractDir: site });
}
pyodide.mountNodeFS("/site", path.join(work, "site"));
pyodide.mountNodeFS("/project", project);
pyodide.globals.set("args", pyodide.toPy(args));
const code = pyodide.runPython(`
import importlib, os, sys
sys.path.append("/site")
os.chdir("/project")
importlib.invalidate_caches()
import fluidfun
assert fluidfun.HAS_THREADS, "this wheel was built without threads"
import pytest
int(pytest.main(args))
`);
process.exit(code);
