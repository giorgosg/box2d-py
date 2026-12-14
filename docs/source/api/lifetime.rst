Lifetime and Errors
===================

Every wrapper checks, each time it is used, that the Box2D object it names
still exists. Once that object is gone -- destroyed itself, or taken down with
its body or world -- using the wrapper raises :exc:`~fluidfun.lifetime.DestroyedError` rather
than reaching into freed memory. An argument Box2D rejects raises
:exc:`~fluidfun.InvalidInputError`. Both are importable from ``fluidfun``.

.. autoexception:: fluidfun.lifetime.DestroyedError

.. autoexception:: fluidfun.InvalidInputError
