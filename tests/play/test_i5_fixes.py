"""Regression tests for I5: quests, salience/framing, agendas persistence, contracts, economy, dungeongen."""

from __future__ import annotations

from types import SimpleNamespace

from aidnd.mind import NpcConfig, NpcState
from aidnd.mind.agenda import Agenda, Milestone
from aidnd.server.play.engine import core
from aidnd.server.play.engine.journal import _facts_ru
from aidnd.server.play.engine.pc.hero import _npc_save
from aidnd.server.play.engine.quests import bridge, framing, salience, seeds
from aidnd.server.play.engine.session import persist
from aidnd.server.play.mechanics import contracts
from aidnd.worldgen import WorldStore
from aidnd.worldgen.dungeongen import _reachable_without, _solvable_back


def test_salience_and_framing_resolve_int_deed_ids():
    deeds = {42: {"id": 42, "verb": "theft", "actor": "npc:v", "gt": 1000, "data": {"what": "украл муку"}}}
    seed = {
        "sid": "s1",
        "pattern": "kin_debt",
        "giver": "npc:g",
        "giver_name": "Горм",
        "cast": {"villain": "npc:v", "prize": None},
        "goal": {"done": {"type": "have", "item": "мука"}},
        "evidence": ["deed:42"],
    }
    ctx = {
        "deeds": deeds,
        "recent": {},
        "aff_edges": {("npc:g", "npc:v"): -0.5},
        "prox": {"npc:g": 1.0},
        "now_gt": 1000,
    }
    s_with_deed = salience.score(dict(seed), ctx)
    s_without = salience.score({**seed, "evidence": []}, ctx)
    assert s_with_deed > s_without

    facts = framing._evidence_facts(seed, deeds, {"npc:v": "Вор"})
    assert facts == ["Вор: украл муку"]


def test_open_milestone_returns_agenda_index_and_anchor_idx_matches():
    done_ag = Agenda("старое", "ambition", 0.5, [Milestone("d", "need", None, {}, {"type": "wealth", "value": 10})])
    done_ag.status = "done"
    m0 = Milestone("m0", "acquire", "x", {}, {"type": "have", "item": "ключ"})
    m1 = Milestone("m1", "acquire", "y", {}, {"type": "have", "item": "кольцо"})
    active_ag = Agenda("новое", "ambition", 0.8, [m0, m1])
    active_ag.cursor = 1  # second milestone of agenda index 1

    st = NpcState.from_config(NpcConfig(id="npc:g", name="Г"))
    st.agendas = [done_ag, active_ag]
    person = SimpleNamespace(state=st)

    ag, m, idx = seeds._open_milestone(person)
    assert ag is active_ag and m is m1 and idx == 1

    ct = {"seed": {"evidence": [f"agenda:npc:g:{idx}"]}}
    assert bridge._anchor_idx(ct, st.agendas, {"type": "have", "item": "кольцо"}) == 1


def test_npc_save_persists_agendas(tmp_path, monkeypatch):
    store = WorldStore(str(tmp_path / "live.db"))
    monkeypatch.setattr(persist, "_STORE", store)
    saved = dict(core._S._d())
    d = core._S._d()
    try:
        st = NpcState.from_config(NpcConfig(id="npc:g", name="Г"))
        ms = Milestone("вернуть вещь", "acquire", "npc:v", {"source": "дом"}, {"type": "have", "item": "кольцо"})
        ag = Agenda("вернуть кольцо", "ambition", 0.75, [ms])
        ag.cursor = 0
        st.agendas = [ag]
        d.clear()
        d.update(wid=1, people={"npc:g": SimpleNamespace(id="npc:g", name="Г", state=st)})
        _npc_save("npc:g")
        row = store.get_npc_state(1, "npc:g")
        assert row and len(row.get("agendas") or []) == 1
        assert row["agendas"][0]["summary"] == "вернуть кольцо"
        assert row["agendas"][0]["milestones"][0]["done"] == {"type": "have", "item": "кольцо"}
    finally:
        d.clear()
        d.update(saved)


def test_contract_on_give_and_complete_handle_missing_want_and_missing_giver(tmp_path, monkeypatch):
    store = WorldStore(str(tmp_path / "live.db"))
    monkeypatch.setattr(persist, "_STORE", store)
    saved = dict(core._S._d())
    d = core._S._d()
    try:
        d.clear()
        d.update(wid=1, gt=600, people={})
        # Active contract with no 'want' key (wealth/affinity emergent step) and missing giver
        store.save_contract(
            1,
            "ct:no-want",
            "active",
            {"giver": "npc:gone", "giver_name": "Пропавший", "kind": "bring", "reward": 5},
        )
        assert contracts._contract_on_give("npc:gone", {"name": "хлеб"}) is None
        msg = contracts._contract_complete(store.contracts(1, "active")[0])
        assert "уже нет" in msg
    finally:
        d.clear()
        d.update(saved)


def test_solvable_back_and_reachable_without_respect_one_way_chutes_and_secrets():
    rooms = [{"id": 0}, {"id": 1}]
    one_way_only = [{"a": 0, "b": 1, "kind": "chute", "one_way": True}]
    assert _solvable_back(rooms, one_way_only, goal=1) is False

    with_stairs_back = one_way_only + [{"a": 1, "b": 0, "kind": "stairs", "one_way": False}]
    assert _solvable_back(rooms, with_stairs_back, goal=1) is True

    secret_only = [{"a": 0, "b": 1, "kind": "secret", "one_way": False}]
    assert _solvable_back(rooms, secret_only, goal=1) is False
    assert _reachable_without(rooms, secret_only, cut=None) == {0}

    reverse_chute = [{"a": 1, "b": 0, "kind": "chute", "one_way": True}]
    assert _reachable_without(rooms, reverse_chute, cut=None) == {0}


def test_journal_accept_reads_what_fallback():
    txt = _facts_ru("accept", {"giver_name": "Гильдия", "what": "Шайка у мельницы", "reward": 12})
    assert "Шайка у мельницы" in txt


def test_playtest_fixes_trim_descriptors_topics_and_jobs():
    from types import SimpleNamespace

    from aidnd.server.play.engine.core import _scene_descriptors, _trim_text
    from aidnd.server.play.engine.narrator.voice import _topics_for
    from aidnd.server.play.engine.worldbuild.jobs import _WORKCAP

    # Clean word/sentence trimming — never mid-word cut like "из с"
    s = "Принеси мне мешочек с монетами, отдам тебе десять зм из своих сбережений."
    tr = _trim_text(s, 52)
    assert not tr.endswith("из с") and (tr.endswith("…") or tr.endswith("."))

    # Hair & face descriptors without noun get "волосы" / "лицо" appended ("русые" must not match "усы")
    p1 = SimpleNamespace(persona={"sex": "m", "look": {"hair": "русые, длинные"}})
    p2 = SimpleNamespace(persona={"sex": "f", "look": {"hair": "тёмно-каштановые, в косе"}})
    p3_face = SimpleNamespace(persona={"sex": "m", "look": {"face": "округлое, загорелое"}})
    desc = _scene_descriptors({"p1": p1, "p2": p2, "p3": p3_face}, ["p1", "p2", "p3"])
    assert "русые волосы" in desc["p1"]
    assert "тёмно-каштановые волосы" in desc["p2"]
    assert "округлое лицо" in desc["p3"]

    # _topics_for never leaks private 'wants' and never hard-chops at 40 chars
    p3 = SimpleNamespace(persona={
        "rumors": ["говорят, Аля знает, где спрятан клад старого мельника"],
        "wants": ["отыскать способ отомстить хозяину трактира"],
    })
    topics = _topics_for(p3)
    assert all("отомстить" not in t for t in topics)
    assert any("старого мельника" in t for t in topics)

    # Tavern workcap bounded (no 6 innkeepers in one hall)
    assert _WORKCAP["таверн"] <= 2 and _WORKCAP["трактир"] <= 2
