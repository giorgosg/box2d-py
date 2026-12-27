"""
The compiled library, with Box2D's input checks turned into exceptions.

Box2D validates what it is given -- a joint definition with a NaN anchor, a
negative density, a pogo spring with a negative rest length -- and in a
release build it handles a failed check by logging a line and returning
early. A setter silently does nothing; a create function returns a null id.
Either way Python carried on, and the mistake surfaced later and somewhere
else, typically as a DestroyedError from an object that was never created.

So this module installs a log callback, and wraps every library function
that can fail a check. The callback records the failure; the wrapper raises
:class:`InvalidInputError` as soon as the call that failed returns, with what
it can tell of the field concerned from the arguments (see ``_failed_check``).

Getters and validity checks are not wrapped. They contain no checks, and they
are the hot path: every id access calls an ``_IsValid`` function. A test parses
Box2D's sources to make sure no function with a check is ever left unwrapped.

Box2D's other log messages -- a body going unstable, a snapshot from another
build -- are warnings rather than errors, and go to the ``fluidfun`` logger.
"""

import logging
import re
import threading
import types
from typing import Any, Callable, NoReturn, Optional

from ._box2d import ffi, lib as _raw_lib

__all__ = ["lib", "ffi", "InvalidInputError", "is_checked", "writable"]

log = logging.getLogger("fluidfun")


class InvalidInputError(ValueError):
    """Box2D rejected an argument.

    The message names the Box2D function and the check that failed, e.g.
    ``b2CreatePogoJoint rejected its input: b2IsValidVec2( def->normal )``, and
    the same is here as data, for code that shows it by the field concerned.

    Attributes:
        function: The Box2D function called, such as ``"b2CreateBody"``.
        condition: The check that failed, as Box2D's source writes it.
        field: The Python name of the field or argument refused, such as
            ``"linear_damping"``; None if it cannot be told.
        value: The value refused, as Python holds it; None if it is not known.
    """

    def __init__(
        self,
        message: str,
        *,
        function: str = "",
        condition: str = "",
        field: Optional[str] = None,
        value: Any = None,
    ) -> None:
        super().__init__(message)
        self.function = function
        self.condition = condition
        self.field = field
        self.value = value


# Exported from the package, so report it as living there.
InvalidInputError.__module__ = "fluidfun"


class _Pending(threading.local):
    """Failed checks reported by the log callback and not yet raised.

    Kept per thread: Box2D logs on whichever thread made the call that failed
    -- one of its own workers, during a multithreaded step -- and a failure
    belongs to the call on that thread, not to whatever another thread checks
    next. A list rather than a flag so that nothing is lost if two arrive
    together.
    """

    def __init__(self) -> None:
        self.checks = []


_pending = _Pending()

_INVALID_INPUT = re.compile(r"invalid input: (?P<condition>.*) in (?P<function>\w+)")


@ffi.callback("b2LogCallbackFcn")
def _on_log(message) -> None:
    text = ffi.string(message).decode("utf-8", "replace").strip()
    if text.startswith("invalid input"):
        _pending.checks.append(text)
    else:
        log.warning(text)


_raw_lib.b2SetLogCallback(_on_log)


def _raise_pending(called: str, args: tuple[Any, ...]) -> NoReturn:
    """Raise for the failed checks, naming the function that was called.

    Box2D names the function the check is written in, which is sometimes an
    internal helper -- every create-shape function checks the density in
    b2CreateShape -- so the helper is mentioned after the public name. The
    first failure is the one the error's attributes describe.
    """
    # Only here, as it needs the field tables, which need this module.
    from ._failed_check import describe

    messages = list(_pending.checks)
    _pending.checks.clear()
    described = []
    for text in messages:
        match = _INVALID_INPUT.match(text)
        if match is None:
            described.append(text)
            continue
        where = "" if match["function"] == called else f" (in {match['function']})"
        described.append(f"{called} rejected its input: {match['condition']}{where}")
    match = _INVALID_INPUT.match(messages[0])
    condition = match["condition"] if match else messages[0]
    field, value = describe(called, condition, args) if match else (None, None)
    raise InvalidInputError(
        "; ".join(described),
        function=called,
        condition=condition,
        field=field,
        value=value,
    )


# Functions that never check their input, and so are passed through untouched.
_UNCHECKED = re.compile(r"_(Get|Is)[A-Z]|^b2(Get|Default|Is)[A-Z]")


#: Getters that check their input all the same.
_CHECKED_GETTERS = {
    "b2MotionLockJoint_IsLinearLockEnabled",
    "b2Fluid_GetDrawParticles",
}


def is_checked(name: str) -> bool:
    """Whether calls to the named library function are checked for errors."""
    return name in _CHECKED_GETTERS or (
        name.startswith("b2") and not _UNCHECKED.search(name)
    )


def _checked(function: Callable[..., Any], name: str) -> Callable[..., Any]:
    def call(*args: Any) -> Any:
        result = function(*args)
        if _pending.checks:
            _raise_pending(name, args)
        return result

    call.__name__ = call.__qualname__ = name
    call.__wrapped__ = function
    return call


class _CheckedLib:
    """Stands in for the cffi ``lib``, wrapping the functions that check input.

    Everything else -- constants, global variables, functions that cannot
    fail a check -- is the library's own object. Wrapped functions are cached
    on first use; nothing else is, so a global variable is always read fresh.
    """

    def __getattr__(self, name: str) -> Any:
        value = getattr(_raw_lib, name)
        # cffi cdata are all callable, constants included, so test for what
        # the library's functions actually are.
        if isinstance(value, types.BuiltinFunctionType) and is_checked(name):
            value = _checked(value, name)
            setattr(self, name, value)
        return value

    def __dir__(self) -> list[str]:
        return dir(_raw_lib)


lib = _CheckedLib()


def writable(buffer: Any) -> Any:
    """``buffer`` as a C ``char[]`` for a bulk export to write into, its
    length in bytes. Used in a ``with``, which lets go of the buffer after,
    so a ``bytearray`` can be resized again even if the export raised."""
    return ffi.from_buffer(buffer, require_writable=True)
