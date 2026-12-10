"""Session state machinery — typed per-world Session model and its contextvar proxy.

Key functions
-------------
Session : Typed dataclass + MutableMapping representing one world's in-memory play session.
_fresh_sess(wid, seed) -> Session : Build a fresh in-memory world session.
_SessProxy : Proxy so code can keep saying _S[...] or _S.<field> for the current world session.
_wid() -> int : World id of the current session.
current_world_id() : World ID of current request (for log tagging) or None outside play session.
"""

from __future__ import annotations

import asyncio
import contextvars
import threading
from collections.abc import Iterator, MutableMapping
from dataclasses import dataclass, field, fields
from typing import Any

_CORE_KEYS = ("wid", "seed", "city", "people", "crof", "cr2b", "loc", "geom", "model")


@dataclass
class Session(MutableMapping[str, Any]):
    """Typed per-world in-memory session with full dict compatibility for legacy `_S[k]` callers."""

    wid: int = 1
    seed: int = 1
    city: Any = None
    city_name: str | None = None
    people: dict[str, Any] | None = None
    crof: dict[str, Any] | None = None
    crof_kind: dict[str, str] | None = None
    cr2b: dict[Any, str] | None = None
    loc: Any = None
    geom: dict[str, Any] | None = None
    model: Any = None

    pc: Any = None
    pc_hp: int | None = None
    pc_name: str | None = None
    gt: int | None = None
    inside: str | None = None
    zone: str | None = None
    room: Any = None
    live: dict[str, Any] | None = None
    scene: dict[str, Any] | None = None
    combat: dict[str, Any] | None = None
    dungeon: dict[str, Any] | None = None
    dlg: dict[str, Any] | None = None
    eaves: dict[str, Any] | None = None
    seen: set[str] | None = None
    looked: set[Any] | None = None
    commit: dict[str, Any] | None = None
    lairs: dict[str, Any] | None = None
    mana: float | None = None
    mana_cap: float | None = None
    mana_gt: int | None = None
    fat: float | None = None
    fat_until: int | None = None
    karma: float | None = None
    glyphs: list[str] | None = None
    inscriber: Any = None
    smith: Any = None
    insp: Any = None
    insp_gt: int | None = None
    needs_gt: int | None = None
    keynode: dict[str, Any] | None = None
    kps: Any = None
    last_tone: str | None = None
    pending_offer: dict[str, Any] | None = None
    routine_key: Any = None
    events_key: Any = None
    transit: dict[str, Any] | None = None
    depart_postpone: dict[str, Any] | None = None
    npc: Any = None
    build_stage: str | None = None
    board_news: list[str] | None = None
    econ_news: list[str] | None = None
    guild_news: list[str] | None = None
    quest_news: list[str] | None = None

    _present: set[str] = field(default_factory=lambda: set(_CORE_KEYS), repr=False, compare=False)
    _extra: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    def __post_init__(self) -> None:
        for k in _SESSION_FIELD_ORDER:
            if k not in _CORE_KEYS and object.__getattribute__(self, k) is not _SESSION_DEFAULTS[k]:
                self._present.add(k)

    def __setattr__(self, name: str, value: Any) -> None:
        object.__setattr__(self, name, value)
        if name in _SESSION_FIELDS and hasattr(self, "_present"):
            self._present.add(name)

    def __getitem__(self, key: str) -> Any:
        if key in _SESSION_FIELDS:
            if key not in self._present:
                raise KeyError(key)
            return object.__getattribute__(self, key)
        return self._extra[key]

    def __setitem__(self, key: str, value: Any) -> None:
        if key in _SESSION_FIELDS:
            object.__setattr__(self, key, value)
            self._present.add(key)
        else:
            self._extra[key] = value

    def __delitem__(self, key: str) -> None:
        if key in _SESSION_FIELDS:
            if key not in self._present:
                raise KeyError(key)
            self._present.discard(key)
            object.__setattr__(self, key, _SESSION_DEFAULTS[key])
        else:
            del self._extra[key]

    def __contains__(self, key: object) -> bool:
        if not isinstance(key, str):
            return False
        if key in _SESSION_FIELDS:
            return key in self._present
        return key in self._extra

    def __iter__(self) -> Iterator[str]:
        yield from (k for k in _SESSION_FIELD_ORDER if k in self._present)
        yield from self._extra

    def __len__(self) -> int:
        return len(self._present) + len(self._extra)

    def clear(self) -> None:
        for k in list(self._present):
            object.__setattr__(self, k, _SESSION_DEFAULTS[k])
        self._present.clear()
        self._extra.clear()

    def to_dict(self) -> dict[str, Any]:
        """Plain dict snapshot of currently populated keys."""
        return {k: self[k] for k in self}


_SESSION_FIELD_ORDER = tuple(
    f.name for f in fields(Session) if f.name not in ("_present", "_extra")
)
_SESSION_FIELDS = frozenset(_SESSION_FIELD_ORDER)
_SESSION_DEFAULTS = {
    f.name: f.default for f in fields(Session) if f.name not in ("_present", "_extra")
}

_SESS: dict[int, Session] = {}  # world_id → world session (in memory)
_CUR: contextvars.ContextVar[Session | None] = contextvars.ContextVar("play_sess", default=None)
_UID: contextvars.ContextVar[int | None] = contextvars.ContextVar("play_uid", default=None)
_WORLD_LOCKS: dict[int, threading.RLock] = {}
_WORLD_LOCKS_GUARD = threading.Lock()
_ASYNC_LOCKS: dict[tuple[int, int], asyncio.Lock] = {}


def world_lock(wid: int | None = None) -> threading.RLock:
    """Per-world re-entrant thread lock (guards cold-start assembly & non-HTTP callers)."""
    key = _wid() if wid is None else int(wid)
    with _WORLD_LOCKS_GUARD:
        lk = _WORLD_LOCKS.get(key)
        if lk is None:
            lk = threading.RLock()
            _WORLD_LOCKS[key] = lk
        return lk


def world_async_lock(wid: int) -> asyncio.Lock:
    """Per-world asyncio lock scoped to the running event loop (serializes HTTP turns per user)."""
    loop_id = id(asyncio.get_running_loop())
    key = (loop_id, int(wid))
    lk = _ASYNC_LOCKS.get(key)
    if lk is None:
        lk = asyncio.Lock()
        _ASYNC_LOCKS[key] = lk
    return lk


def _fresh_sess(wid: int, seed: int) -> Session:
    return Session(wid=wid, seed=seed)


class _SessProxy:
    """Code still says _S[...] or _S.<field> — behind it stands the CURRENT world Session.
    Outside auth boundary (tests/dev) — shared world 1."""

    def _d(self) -> Session:
        d = _CUR.get()
        if d is None:
            d = _SESS.setdefault(1, _fresh_sess(1, 1))
            _CUR.set(d)
        return d

    def current(self) -> Session:
        """Return the typed Session instance for the current request/world."""
        return self._d()

    def __getitem__(self, k: str):
        return self._d()[k]

    def __setitem__(self, k: str, v: Any):
        self._d()[k] = v

    def __delitem__(self, k: str):
        del self._d()[k]

    def __contains__(self, k: object) -> bool:
        return k in self._d()

    def get(self, k: str, default: Any = None):
        return self._d().get(k, default)

    def setdefault(self, k: str, default: Any = None):
        return self._d().setdefault(k, default)

    def pop(self, k: str, default: Any = None):
        return self._d().pop(k, default)

    def update(self, *a, **kw):
        self._d().update(*a, **kw)

    def clear(self):
        """Reset to a FRESH session, keeping the current wid/seed (test isolation —
        wipes hook state like 'seen'/'dlg' without corrupting the shared world-1 slot
        that other tests reusing the default session depend on)."""
        d = self._d()
        wid, seed = d.get("wid", 1), d.get("seed", 1)
        d.clear()
        d.update(_fresh_sess(wid, seed))


_S = _SessProxy()


def _wid() -> int:
    return _S["wid"]


def current_world_id():
    """World ID of current request (for log tagging) or None outside play session."""
    s = _CUR.get()
    return s.get("wid") if s else None
