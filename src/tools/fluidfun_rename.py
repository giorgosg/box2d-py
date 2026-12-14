"""Turn box2d-python's names into fluidfun-python's, on the fluidfun branch.

The branch is long-lived and takes main in by merging, so code from main keeps
arriving with ``import box2d`` in it. Run this after every merge from main:

    python src/tools/fluidfun_rename.py

It is idempotent: on an already renamed tree it changes nothing.

What it does:

- moves ``src/box2d`` to ``src/fluidfun`` and ``testbed/src/box2d_testbed`` to
  ``testbed/src/fluidfun_testbed``, merging in files that a merge placed under
  the old names;
- rewrites the Python package names in tracked text files: ``import box2d``,
  ``box2d.World``, the ``box2d`` logger, ``box2d-python``,
  ``box2d_testbed`` and so on.

What it leaves alone: Box2D itself (the ``box2d`` submodule, ``box2d/*.h``
includes, ``box2d.org``), the repository's own name ``box2d-py``, and
CHANGELOG.md, which is box2d-python's history.

test_fluidfun_rename.py fails if anything the script would change is left.
"""

import io
import os
import re
import shutil
import subprocess
import sys
import tokenize

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

#: Directories that move, old to new, relative to the root.
MOVES = [
    ("src/box2d", "src/fluidfun"),
    ("testbed/src/box2d_testbed", "testbed/src/fluidfun_testbed"),
]

#: Files never rewritten, relative to the root.
SKIP = {
    "CHANGELOG.md",
    "uv.lock",
    ".gitmodules",
    "src/tools/fluidfun_rename.py",
    "src/tests/test_fluidfun_rename.py",
}

TEXT_SUFFIXES = {
    ".py",
    ".pyi",
    ".rst",
    ".md",
    ".toml",
    ".yml",
    ".yaml",
    ".cfg",
    ".in",
    ".txt",
    ".sh",
    ".html",
    ".js",
    ".ts",
    ".c",
    ".h",
    ".json",
}

#: Rewrites that hold anywhere, code, strings and prose alike.
_EVERYWHERE = [
    # Also inside r"\1box2d_testbed." and box2d_testbed_user.
    (re.compile(r"(?<![A-Za-z])box2d_testbed(?![A-Za-z0-9])"), "fluidfun_testbed"),
    (re.compile(r"\bbox2d-testbed\b"), "fluidfun-testbed"),
    (re.compile(r"\bbox2d-python\b"), "fluidfun-python"),
    (re.compile(r"\bbox2d_python\b"), "fluidfun_python"),
    (re.compile(r"\bsrc/box2d\b"), "src/fluidfun"),
    (re.compile(r"\b(import|from) box2d\b"), r"\1 fluidfun"),
    # box2d.World, box2d._box2d, ~box2d.InvalidInputError; not box2d.h or
    # box2d.org, which are Box2D's.
    (re.compile(r"(?<![\w/.-])box2d\.(?!h\b|org\b)(?=[A-Za-z_])"), "fluidfun."),
    # ``box2d`` in reST and `box2d` in Markdown name the package.
    (re.compile(r"(`+)box2d\1(?!`)"), r"\1fluidfun\1"),
    (re.compile(r"""getLogger\((['"])box2d\1\)"""), r"getLogger(\1fluidfun\1)"),
    # A module-name prefix: walk_packages(path, "box2d."), startswith("box2d.").
    (re.compile(r"""(['"])box2d\.\1"""), r"\1fluidfun.\1"),
]

#: Python identifiers that name the packages.
_NAMES = {"box2d": "fluidfun", "box2d_testbed": "fluidfun_testbed"}

#: A string literal that is exactly "box2d" names the package, unless it is
#: the submodule's directory or Box2D's include directory.
_BOX2D_STRING = re.compile(r"""(['"])box2d\1""")
_SUBMODULE_PATH = re.compile(
    r"""(PROJECT_ROOT\s*[,/]\s*|ROOT\s*[,/]\s*|parents\[\d\]\s*/\s*|["']include["']\s*/\s*)$"""
)
_INCLUDE_AFTER = re.compile(r"""^\s*/\s*["']include["']""")
_SRC_BEFORE = re.compile(r"""["']src["']\s*[,/]\s*$""")


def _rewrite_text(text):
    for pattern, replacement in _EVERYWHERE:
        text = pattern.sub(replacement, text)
    return text


def _rewrite_python(text):
    """Rename the ``box2d`` name in code; rewrite strings and comments as text."""
    tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    lines = text.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))

    def position(row_col):
        row, col = row_col
        return offsets[row - 1] + col

    pieces = []
    last = 0
    for token in tokens:
        start, end = position(token.start), position(token.end)
        if start < last:
            continue
        original = text[start:end]
        if token.type == tokenize.NAME and original in _NAMES:
            new = _NAMES[original]
        elif token.type == tokenize.STRING and _BOX2D_STRING.fullmatch(original):
            before, after = text[max(0, start - 40) : start], text[end : end + 40]
            keep = (
                _SUBMODULE_PATH.search(before) and not _SRC_BEFORE.search(before)
            ) or _INCLUDE_AFTER.match(after)
            new = original if keep else original.replace("box2d", "fluidfun")
        elif token.type in (tokenize.STRING, tokenize.COMMENT) or (
            hasattr(tokenize, "FSTRING_MIDDLE")
            and token.type == tokenize.FSTRING_MIDDLE
        ):
            new = _rewrite_text(original)
        else:
            new = original
        pieces.append(text[last:start])
        pieces.append(new)
        last = end
    pieces.append(text[last:])
    return "".join(pieces)


_TABLE_BORDER = re.compile(r"^=+( +=+)*$")
_UNDERLINE = re.compile(r"""^([=\-~^"'*+#])\1+$""")


def _rewrite_table(lines):
    """A reST simple table, renamed cell by cell and laid out again.

    The new names are longer, so a column may need widening; the widths and
    gaps are kept where the text still fits, so a renamed table is left alone.
    """
    border = lines[0]
    spans = [match.span() for match in re.finditer(r"=+", border)]
    cells = []
    for line in lines:
        if _TABLE_BORDER.match(line):
            cells.append(None)
            continue
        row = []
        for index, (start, _end) in enumerate(spans):
            stop = spans[index + 1][0] if index + 1 < len(spans) else len(line)
            row.append(_rewrite_text(line[start:stop].rstrip()))
        cells.append(row)
    widths = [end - start for start, end in spans]
    for row in filter(None, cells):
        for index, cell in enumerate(row):
            widths[index] = max(widths[index], len(cell))
    gaps = [spans[i + 1][0] - spans[i][1] for i in range(len(spans) - 1)] + [0]
    indent = " " * spans[0][0]
    out = []
    for row in cells:
        if row is None:
            parts = ["=" * width + " " * gap for width, gap in zip(widths, gaps)]
        else:
            parts = [
                cell.ljust(width + gap) for cell, width, gap in zip(row, widths, gaps)
            ]
        out.append((indent + "".join(parts)).rstrip())
    return out


def _rewrite_rst(text):
    """reST, keeping simple tables and title underlines well formed."""
    lines = text.split("\n")
    out = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if _TABLE_BORDER.match(line.strip()) and len(line.split()) > 1:
            # A table runs to the blank line after its last border.
            end = i + 1
            borders = 1
            while end < len(lines):
                stripped = lines[end].strip()
                if _TABLE_BORDER.match(stripped):
                    borders += 1
                elif not stripped and borders >= 2:
                    break
                end += 1
            if borders >= 2:
                out.extend(_rewrite_table(lines[i:end]))
                i = end
                continue
        new = _rewrite_text(line)
        out.append(new)
        if (
            new != line
            and i + 1 < len(lines)
            and _UNDERLINE.match(lines[i + 1])
            and len(lines[i + 1]) >= len(line.rstrip())
        ):
            out.append(lines[i + 1][0] * max(len(lines[i + 1]), len(new.rstrip())))
            i += 2
            continue
        i += 1
    return "\n".join(out)


def rewrite(path, text):
    """The renamed text of one file, ``path`` relative to the root."""
    if path.endswith((".py", ".pyi")):
        return _rewrite_python(text)
    if path.endswith(".rst"):
        return _rewrite_rst(text)
    if os.path.basename(path) == "pyproject.toml" or path.endswith(".in"):
        # Package lists and package-data keys: include = ["box2d", "box2d.*"],
        # box2d = ["_bulk.c"], recursive-include box2d *.
        text = re.sub(r"""(['"])box2d(\.\*)?\1""", r"\1fluidfun\2\1", text)
        text = re.sub(r"(?m)^box2d(\s*=)", r"fluidfun\1", text)
        text = re.sub(r"(?m)^(recursive-include) box2d\b", r"\1 fluidfun", text)
    if path.endswith((".yml", ".yaml", ".md")):
        text = re.sub(r"--verifytypes box2d\b", "--verifytypes fluidfun", text)
    return _rewrite_text(text)


def _tracked_files():
    output = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True
    ).stdout.decode()
    return [path for path in output.split("\0") if path]


def _move(old, new):
    """Move a directory with git, merging into ``new`` if both exist."""
    old_abs = os.path.join(ROOT, old)
    if not os.path.isdir(old_abs):
        return
    tracked = subprocess.run(
        ["git", "ls-files", "-z", old], cwd=ROOT, capture_output=True, check=True
    ).stdout.decode()
    for path in filter(None, tracked.split("\0")):
        target = new + path[len(old) :]
        os.makedirs(os.path.dirname(os.path.join(ROOT, target)), exist_ok=True)
        subprocess.run(["git", "mv", "-f", path, target], cwd=ROOT, check=True)
    # What is left is untracked: build products and caches.
    shutil.rmtree(old_abs, ignore_errors=True)


def pending():
    """Tracked files whose text the script would still change."""
    found = []
    for path in _tracked_files():
        if path in SKIP or path.startswith("box2d/"):
            continue
        if os.path.splitext(path)[1] not in TEXT_SUFFIXES:
            continue
        full = os.path.join(ROOT, path)
        if not os.path.isfile(full):
            continue
        with open(full, encoding="utf-8") as handle:
            text = handle.read()
        if rewrite(path, text) != text:
            found.append(path)
    return found


def main():
    for old, new in MOVES:
        _move(old, new)
    changed = pending()
    for path in changed:
        full = os.path.join(ROOT, path)
        with open(full, encoding="utf-8") as handle:
            text = handle.read()
        with open(full, "w", encoding="utf-8") as handle:
            handle.write(rewrite(path, text))
    for path in changed:
        print(path)
    print(f"{len(changed)} files rewritten", file=sys.stderr)


if __name__ == "__main__":
    main()
