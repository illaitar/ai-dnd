"""Regression tests for bugs surfaced during the live DeepSeek long quest-arc playtest."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from aidnd.server.play.engine import core, journal
from aidnd.server.play.handlers import contracts as h_contracts
from aidnd.worldgen.store import WorldStore


def test_scene_descriptors_never_leak_english_build_or_vihor_hair():
    p1 = SimpleNamespace(
        persona={"sex": "f", "build": "average", "look": {}},
    )
    p2 = SimpleNamespace(
        persona={"sex": "m", "build": "broad", "look": {"hair": "рыжий вихор"}},
    )
    out = core._scene_descriptors({"npc:1": p1, "npc:2": p2}, ["npc:1", "npc:2"])
    assert "average" not in out["npc:1"]
    assert "обычного сложения" in out["npc:1"]
    assert "вихор волосы" not in out["npc:2"]
    assert "рыжий вихор" in out["npc:2"]


def test_journal_accept_facts_avoids_duplicate_prefix_and_adds_zm():
    txt = journal._facts_ru(
        "accept",
        {
            "giver_name": "Нэлл Тихвуд",
            "target_name": "Освин Пивовар",
            "where": "человек: Освин Пивовар",
            "reward": 18,
        },
    )
    assert "место: человек:" not in txt
    assert "18 зм" in txt


def test_multistep_accept_hands_over_step2_deliver_item_and_ad_take_logs_journal(tmp_path, monkeypatch):
    st = WorldStore(tmp_path / "quest_fix.db")
    st.save_item({"id": "it:ring", "name": "серебряное кольцо", "kind": "trinket", "worth": 5})
    st.inv_add(1, "it:ring", holder="npc:giver")

    ct_data = {
        "giver": "npc:giver",
        "giver_name": "Нэлл",
        "kind": "befriend",
        "target": "npc:oswin",
        "target_name": "Освин",
        "where": "человек: Освин",
        "reward": 18,
        "step": 0,
        "steps": [
            {"kind": "befriend", "target": "npc:oswin", "target_name": "Освин", "where": "человек: Освин"},
            {
                "kind": "deliver",
                "want": "серебряное кольцо",
                "deliver_item": "it:ring",
                "target": "npc:oswin",
                "target_name": "Освин",
                "where": "вручить: Освин",
            },
        ],
    }
    st.save_contract(1, "ct:multi:1", "board", ct_data)

    beats = []
    monkeypatch.setattr(h_contracts, "_play", lambda: None)
    monkeypatch.setattr(
        h_contracts,
        "_w",
        lambda: SimpleNamespace(_store=lambda: st, _wid=lambda: 1),
    )
    monkeypatch.setattr(h_contracts, "_pc_remember", lambda *a, **k: None)
    monkeypatch.setattr(journal, "j_beat", lambda cid, beat, facts: beats.append((cid, beat, facts)))

    class _Req:
        async def json(self):
            return {"id": "ct:multi:1"}

    res = asyncio.run(h_contracts.ad_take(_Req()))
    assert res["taken"] is True
    assert res["note"] and "серебряное кольцо" in res["note"]
    assert any(r["item_id"] == "it:ring" for r in st.inventory(1, "pc"))
    assert len(beats) == 1 and beats[0][0] == "ct:multi:1" and beats[0][1] == "accept"
