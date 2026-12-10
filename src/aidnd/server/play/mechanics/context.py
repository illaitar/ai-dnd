"""Session-agnostic context bundle for mechanics modules (`combat`, `contracts`, `deals`, `items`).

Allows mechanics functions to receive `(session, store, pb)` explicitly (or a single `ctx`)
instead of reaching into global `_S`/`_store`/`PB`, while keeping default resolution to the
current request context so existing handlers and monkeypatched tests stay unchanged.

Key functions
-------------
MechanicsContext : Frozen dataclass carrying `(session, store, pb)` with a `.wid` property.
resolve_ctx(...) -> tuple : Resolve `(session, store, pb, wid)` from explicit args or defaults.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, MutableMapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class MechanicsContext:
    """Explicit dependency bundle passed into mechanics functions for session-agnostic execution."""

    session: MutableMapping[str, Any]
    store: Any
    pb: Mapping[str, Any]

    @property
    def wid(self) -> int:
        return int(self.session["wid"])


def resolve_ctx(
    ctx: MechanicsContext | None = None,
    *,
    session: MutableMapping[str, Any] | None = None,
    store: Any = None,
    pb: Mapping[str, Any] | None = None,
    default_session: Any = None,
    default_store_fn: Callable[[], Any] | None = None,
    default_wid_fn: Callable[[], int] | None = None,
    default_pb: Mapping[str, Any] | None = None,
) -> tuple[Any, Any, Any, int]:
    """Resolve `(session, store, pb, wid)` from explicit arguments or module-level defaults."""
    if ctx is not None:
        s = ctx.session if session is None else session
        st = ctx.store if store is None else store
        p = ctx.pb if pb is None else pb
        return s, st, p, int(s["wid"])
    s = default_session if session is None else session
    st = default_store_fn() if (store is None and default_store_fn is not None) else store
    p = default_pb if pb is None else pb
    if session is not None:
        wid = int(s["wid"])
    elif default_wid_fn is not None:
        wid = int(default_wid_fn())
    else:
        wid = int(s["wid"])
    return s, st, p, wid
