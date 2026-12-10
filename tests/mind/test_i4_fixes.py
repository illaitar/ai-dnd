"""Regression tests for I4: mind projection, voice/first-contact, sound, convo, and worldsim fixes."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from aidnd.inference import LLMBadOutput
from aidnd.mind import NpcConfig, NpcState
from aidnd.mind.llm_agent import TRAIT_RU
from aidnd.mind.project import Event, project_and_apply, project_event
from aidnd.server.play.engine import core
from aidnd.server.play.engine.convo import conv_note_say, conv_of, conv_tick
from aidnd.server.play.engine.narrator import lookup as lookup_mod
from aidnd.server.play.engine.narrator import snapshot as snapshot_mod
from aidnd.server.play.engine.narrator import voice as voice_mod
from aidnd.server.play.engine.session.config import PLAYER
from aidnd.server.play.engine.sound.audibility import audibility
from aidnd.server.play.engine.worldsim import _promise_due_end


def test_project_event_does_not_mutate_relationships_or_create_self_rel():
    st = NpcState.from_config(NpcConfig(id="npc:w", name="В", role="житель"))
    ev = Event(actor="npc:a", target="npc:w", intensity=0.2, physical_threat=0.0, target_harm=0.0, tags=["дар"])
    project_event(ev, st, perc=1.0, affinity_target=0.0)
    assert "npc:a" not in st.relationships
    assert "npc:w" not in st.relationships

    project_and_apply(ev, [st], perceive=lambda _w: 1.0)
    assert "npc:w" not in st.relationships


def test_audibility_unplaced_dicts_without_id_do_not_match():
    assert audibility({}, {}, 0.8) is None
    assert audibility({"id": "z1"}, {"id": "z1"}, 0.8) == "L1"


def test_conv_tick_drops_departed_member_returning_none():
    lv = {"clock": 0}
    conv_note_say(lv, "a", "b", "привет", "у очага")
    places = {"a": "у очага"}  # b left the scene entirely -> None
    conv_tick(lv, places.get)
    assert conv_of(lv, "a") is None


def test_promise_due_end_does_not_break_evening_to_morning_at_midnight():
    # Made at 19:00 (1140) for morning (06:00-11:00 next day -> ends at 1440 + 660 = 2100)
    due_end = _promise_due_end(19 * 60, "morning")
    assert due_end == 1440 + 11 * 60
    assert 1440 + 40 < due_end  # 00:40 next day is NOT overdue yet


def test_voice_raises_on_broken_json_and_aligns_acquainted(monkeypatch):
    saved = dict(core._S._d())
    d = core._S._d()
    d.clear()
    d.update(wid=1, gt=600, city_name="Клейт", live={}, loc=1)

    class _Stub:
        def __init__(self, content):
            self.content = content
            self.calls = []

        def call(self, role, messages, **kw):
            self.calls.append(messages)
            return {"content": self.content}

    try:
        monkeypatch.setattr(core, "_binfo", lambda _bid: {"name": "площадь"})
        monkeypatch.setattr(core, "_city_name", lambda: "Клейт")

        st = NpcState.from_config(NpcConfig(id="npc:m", name="Марья", role="торговка"))
        st.memory.add("какое-то упоминание", 10, 0.4, about=[PLAYER])
        npc = SimpleNamespace(id="npc:m", name="Марья", role="торговка", state=st, persona={})

        stub_ok = _Stub('{"say": "Добрый день.", "player_tone": "neutral"}')
        monkeypatch.setattr(core, "_model", lambda: stub_ok)
        voice_mod._voice(npc, {"affinity": 0.0}, "greet")
        user_msg = stub_ok.calls[-1][1]["content"]
        assert "незнакомец" in user_msg

        stub_bad = _Stub('{"say": ')
        monkeypatch.setattr(core, "_model", lambda: stub_bad)
        with pytest.raises(LLMBadOutput):
            voice_mod._voice(npc, {"affinity": 0.0}, "greet")
    finally:
        d.clear()
        d.update(saved)


def test_world_lookup_default_does_not_reveal_map_fog(monkeypatch):
    saved = dict(core._S._d())
    d = core._S._d()
    d.clear()
    marked = []

    class _FakeCity:
        key_buildings = {7: SimpleNamespace(node=10)}

        def route(self, _a, _b):
            return SimpleNamespace(found=False)

    d.update(wid=1, city=_FakeCity(), people={})
    try:
        monkeypatch.setattr(core, "_binfo", lambda _bid: {"name": "Кузница", "kind": "кузница"})
        monkeypatch.setattr(core, "_mark_seen", lambda bid, **kw: marked.append(bid))
        res = lookup_mod._world_lookup("где кузница", 1)
        assert "Кузница" in res
        assert marked == []
        lookup_mod._world_lookup("где кузница", 1, reveal=True)
        assert marked == [7]
    finally:
        d.clear()
        d.update(saved)


def test_dm_snapshot_matches_zone_name_in_convs():
    saved = dict(core._S._d())
    d = core._S._d()
    d.clear()
    w = SimpleNamespace(
        bodies={PLAYER: SimpleNamespace(place="у очага", down=lambda: False)},
        ground={},
        npc_minds={},
    )
    d.update(
        wid=1,
        gt=600,
        people={},
        live={
            "loc": 5,
            "clock": 2,
            "world": w,
            "zones": [{"id": "z0", "name": "у очага", "cx": 0, "cy": 0}],
            "zone_names": {"z0": "у очага"},
            "zonemap": {PLAYER: "z0"},
            "names": {"npc:a": "Аля", "npc:b": "Борх"},
            "convs": [{"zone": "у очага", "members": ["npc:a", "npc:b"], "log": [("npc:a", "секретный разговор")]}],
            "last": {},
        },
    )
    try:
        snap = snapshot_mod._dm_snapshot({"location": {"name": "Трактир"}})
        assert "секретный разговор" in snap
    finally:
        d.clear()
        d.update(saved)


def test_trait_ru_and_emo_disgust():
    assert "empathy" in TRAIT_RU and "vengefulness" in TRAIT_RU
    st = NpcState.from_config(NpcConfig(id="npc:d", name="Д", role="ж"))
    st.emotion["disgust"] = 0.8
    assert core._emo(st) == "отвращение"
