"""The fluidfun branch keeps no box2d-python names.

Merges from main bring code that says ``import box2d``. This fails until
``python src/tools/fluidfun_rename.py`` has been run over the merge.
"""

import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).parents[2]
TOOLS = ROOT / "src" / "tools"

if not (ROOT / ".git").exists() or sys.platform == "emscripten":
    # Pyodide cannot start processes, so cannot ask git.
    pytest.skip("needs a git checkout and git", allow_module_level=True)

sys.path.insert(0, str(TOOLS))
import fluidfun_rename  # noqa: E402


def test_nothing_is_left_to_rename():
    left = fluidfun_rename.pending()
    assert not left, f"run src/tools/fluidfun_rename.py; still to rename: {left}"


def test_the_old_package_directories_are_gone():
    for old, _ in fluidfun_rename.MOVES:
        tracked = subprocess.run(
            ["git", "ls-files", old], cwd=ROOT, capture_output=True, text=True
        ).stdout
        assert not tracked, f"{old} still holds tracked files"


@pytest.mark.parametrize(
    "path, before, after",
    [
        ("a.py", "import box2d\n", "import fluidfun\n"),
        (
            "a.py",
            "from box2d.world import World\n",
            "from fluidfun.world import World\n",
        ),
        ("a.py", "x = box2d.Vec2(1, 2)\n", "x = fluidfun.Vec2(1, 2)\n"),
        ("a.py", 'log = getLogger("box2d")\n', 'log = getLogger("fluidfun")\n'),
        ("a.py", 'sub(r"\\1box2d_testbed.", s)\n', 'sub(r"\\1fluidfun_testbed.", s)\n'),
        # Box2D's own: the submodule, its headers and its site.
        ("a.py", 'p = ROOT / "box2d" / "src"\n', 'p = ROOT / "box2d" / "src"\n'),
        ("a.py", 'p = here.parents[2] / "box2d"\n', 'p = here.parents[2] / "box2d"\n'),
        (
            "a.py",
            's = "#include \\"box2d/box2d.h\\""\n',
            's = "#include \\"box2d/box2d.h\\""\n',
        ),
        (
            "a.rst",
            "See ``box2d`` and box2d.org.\n",
            "See ``fluidfun`` and box2d.org.\n",
        ),
        ("a.md", "github.com/giorgosg/box2d-py\n", "github.com/giorgosg/box2d-py\n"),
        ("MANIFEST.in", "recursive-include box2d *\n", "recursive-include box2d *\n"),
    ],
)
def test_rewrite(path, before, after):
    assert fluidfun_rename.rewrite(path, before) == after


def test_a_table_column_widens_to_fit_the_longer_name():
    before = "=====  ====\nA      ``box2d``\n=====  ====\n\n"
    after = "=====  ============\nA      ``fluidfun``\n=====  ============\n\n"
    assert fluidfun_rename.rewrite("a.rst", before) == after


def test_a_title_underline_grows_with_its_title():
    before = "box2d-python\n============\n"
    assert fluidfun_rename.rewrite("a.rst", before) == (
        "fluidfun-python\n===============\n"
    )
