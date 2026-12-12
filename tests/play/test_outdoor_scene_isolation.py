"""Regression tests: standing outdoors must NEVER leak indoor building text or NPC actions."""

from __future__ import annotations

import os
import tempfile

import pytest

from aidnd.server.play.engine import core
from aidnd.server.play.engine.loop.live.build import _live_build
from aidnd.server.play.engine.loop.live.conductor import _live_tick
from aidnd.server.play.engine.narrator import scene_digest as sd_mod
from aidnd.server.play.engine.session import persist


@pytest.fixture
def isolated_world(monkeypatch):
    from aidnd.server.play.engine.world import _play
    from aidnd.worldgen import WorldStore

    monkeypatch.setattr(persist, "_STORE", WorldStore(os.path.join(tempfile.mkdtemp(), "live.db")))
    core._S["city"] = None
    core._S["dungeon"] = None
    core._S["combat"] = None
    _play()
    core._S["gt"] = 8 * 60
    return None


def test_outdoor_standing_at_building_door_does_not_run_indoor_npcs(isolated_world, monkeypatch):
    city, people, crof, cr2b, _loc = (
        core._S["city"],
        core._S["people"],
        core._S["crof"],
        core._S["cr2b"],
        core._S["loc"],
    )
    # Pick a node that has a building with occupants
    b_loc = next(n for n, bid in cr2b.items() if bid)
    pids = list(people.keys())[:3]
    for pid in pids:
        crof[pid] = b_loc
    core._S["loc"] = b_loc
    core._S["inside"] = None  # player is OUTSIDE on the street!

    _live_build(city, people, crof, cr2b, b_loc)
    lv = core._S["live"]
    assert lv["inside"] is None
    assert "под открытым небом" in lv["pdesc"]

    # If indoor NPCs tried to think, this monkeypatch would fail the test
    called = []
    monkeypatch.setattr(
        "aidnd.server.play.engine.world.decide_hybrid",
        lambda *a, **k: (called.append(True) or None),
    )
    feed, address = _live_tick(people)
    assert called == [], "indoor NPCs behind closed walls must not play out turns on the street"
    assert address == []
    assert any("из-за закрытой двери" in f["text"] for f in feed)


def test_scene_digest_outdoor_prompt_forbids_interior_hallucinations(monkeypatch):
    captured = []

    class _FakeModel:
        def call(self, role, msgs, options=None):
            captured.append(msgs)
            return {"content": "По мокрой мостовой мимо проходит прохожий."}

    monkeypatch.setattr(sd_mod, "_model", lambda: _FakeModel())
    out = sd_mod.scene_digest(
        [{"k": "deed", "who": "мужчина", "text": "проходит мимо по улице"}],
        "Улица снаружи",
        inside=False,
    )
    assert "мостовой" in out
    user_msg = captured[0][1]["content"]
    assert "СНАРУЖИ НА УЛИЦЕ" in user_msg
    assert "НЕ описывай интерьеры" in user_msg


def test_binfo_avoids_bare_zdanie_fallback(isolated_world):
    st, wid = core._store(), core._wid()
    st.save_building(wid, "b:plain1", False, 0, "Здание", {"type": "купеческий дом"})
    assert core._binfo("b:plain1")["name"] == "Купеческий дом"
    st.save_building(wid, "b:plain2", False, 0, "", {})
    assert core._binfo("b:plain2")["name"] == "Жилой дом"
