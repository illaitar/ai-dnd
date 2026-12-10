"""Regression tests for I1: security, SQLite isolation, per-world locks, contextvars, and auth."""

from __future__ import annotations

import os
import tempfile

import pytest

from aidnd.server.play.engine.session.state import _CUR, _SESS, _UID, _fresh_sess
from aidnd.worldgen.store import WorldStore


def test_store_inv_drop_and_destroy_world_preserve_other_world_items() -> None:
    with tempfile.TemporaryDirectory() as td:
        st = WorldStore(os.path.join(td, "live.db"))
        st.save_item({"id": "it:shared", "name": "Меч"})
        st.inv_add(1, "it:shared", holder="pc")
        st.inv_add(2, "it:shared", holder="pc")
        st.deed_add(1, 100, "pc", "theft", "npc1", "tavern")

        st.inv_drop(1, "it:shared")
        # World 2 still owns it:shared — items row MUST survive
        assert st.get_item("it:shared") is not None
        assert st.inventory(2, "pc")[0]["item_id"] == "it:shared"

        st.destroy_world(1)
        assert st.deeds(1) == []
        assert st.get_item("it:shared") is not None

        st.inv_drop(2, "it:shared")
        assert st.get_item("it:shared") is None


def test_store_atomic_flag_inc_and_purse_add() -> None:
    with tempfile.TemporaryDirectory() as td:
        st = WorldStore(os.path.join(td, "live.db"))
        assert st.flag_inc(0, "llm|u1|20261210", 1) == 1
        assert st.flag_inc(0, "llm|u1|20261210", 1) == 2
        assert st.purse_add(1, "pc", 10) == 10
        assert st.purse_add(1, "pc", -25) == 0


def test_put_item_ids_are_world_scoped() -> None:
    from aidnd.server.play.mechanics.items import _put_item

    t1 = _CUR.set(_fresh_sess(101, 101))
    try:
        id1 = _put_item("npcinv|p1|weapon", "Меч", "weapon", holder="p1")
    finally:
        _CUR.reset(t1)
    t2 = _CUR.set(_fresh_sess(202, 202))
    try:
        id2 = _put_item("npcinv|p1|weapon", "Меч", "weapon", holder="p1")
    finally:
        _CUR.reset(t2)
    assert id1 != id2


def test_bcap_cache_is_world_scoped() -> None:
    from aidnd.server.play.engine import worldsim

    worldsim._BCAP[(901, "key:1")] = 11
    worldsim._BCAP[(902, "key:1")] = 29
    t1 = _CUR.set(_fresh_sess(901, 901))
    try:
        assert worldsim._building_cap("key:1") == 11
    finally:
        _CUR.reset(t1)
    t2 = _CUR.set(_fresh_sess(902, 902))
    try:
        assert worldsim._building_cap("key:1") == 29
    finally:
        _CUR.reset(t2)
    worldsim._BCAP.pop((901, "key:1"), None)
    worldsim._BCAP.pop((902, "key:1"), None)


def test_debuglog_requires_owner_when_not_open_play(monkeypatch) -> None:
    from fastapi import HTTPException
    from starlette.requests import Request

    from aidnd.server.play.handlers.misc import _require_debug_owner

    monkeypatch.delenv("AIDND_OPEN_PLAY", raising=False)
    req = Request({"type": "http", "method": "GET", "path": "/api/play/debuglog", "headers": []})
    req.state.user = type("U", (), {"email": "stranger@example.com"})()
    with pytest.raises(HTTPException) as exc:
        _require_debug_owner(req)
    assert exc.value.status_code == 403

    req.state.user = type("U", (), {"email": "kleit@yandex.ru"})()
    _require_debug_owner(req)


def test_contextvars_propagated_into_threadpool() -> None:
    import contextvars
    from concurrent.futures import ThreadPoolExecutor

    tok = _UID.set(4242)
    try:
        with ThreadPoolExecutor(max_workers=2) as ex:
            fut = ex.submit(contextvars.copy_context().run, _UID.get)
            assert fut.result() == 4242
    finally:
        _UID.reset(tok)


def test_login_and_landing_html_security_fixes() -> None:
    root = os.path.join(os.path.dirname(__file__), "..", "..", "src", "aidnd", "server", "web")
    with open(os.path.join(root, "login.html"), encoding="utf-8") as f:
        login = f.read()
    assert 'startsWith("/") && !rawNext.startsWith("//")' in login
    with open(os.path.join(root, "landing.html"), encoding="utf-8") as f:
        landing = f.read()
    assert "fetch('/usage')" in landing
    assert "/usage/me" not in landing
    assert "r.ok&&d.ok" in landing
    assert _SESS is not None
