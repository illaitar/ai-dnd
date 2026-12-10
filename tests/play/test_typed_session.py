"""Unit tests for the typed Session model and _SessProxy compatibility."""

from __future__ import annotations

from collections.abc import MutableMapping

from aidnd.server.play.engine.session.state import _CUR, _S, Session, _fresh_sess


def test_session_typed_attributes_and_dict_semantics():
    sess = _fresh_sess(wid=7, seed=42)
    assert isinstance(sess, Session)
    assert isinstance(sess, MutableMapping)
    assert sess.wid == 7 and sess["wid"] == 7
    assert sess.seed == 42 and sess["seed"] == 42
    assert "wid" in sess and "city" in sess
    assert "combat" not in sess
    assert sess.get("combat") is None
    assert sess.combat is None

    sess.gt = 540
    assert "gt" in sess and sess["gt"] == 540 and sess.gt == 540

    sess["combat"] = {"npc": "npc:1"}
    assert "combat" in sess and sess.combat == {"npc": "npc:1"}

    popped = sess.pop("combat", None)
    assert popped == {"npc": "npc:1"}
    assert "combat" not in sess and sess.combat is None

    sess["ad_hoc_test_flag"] = True
    assert sess["ad_hoc_test_flag"] is True
    assert "ad_hoc_test_flag" in sess.to_dict()


def test_session_clear_and_contextvar_proxy():
    sess = Session(wid=9, seed=99, gt=720)
    assert "gt" in sess and sess["gt"] == 720
    tok = _CUR.set(sess)
    try:
        assert _S.current() is sess
        assert _S["wid"] == 9
        _S["inside"] = "b:tavern"
        assert sess.inside == "b:tavern"
        _S.clear()
        assert _S["wid"] == 9 and _S["seed"] == 99
        assert "inside" not in _S and sess.inside is None
        assert "gt" not in _S and sess.gt is None
    finally:
        _CUR.reset(tok)
