"""Regression tests for B1–B4 + D1–D6 NPC brain realism fixes."""

from __future__ import annotations

from types import SimpleNamespace

from aidnd.mind import Body, Item, NpcConfig, NpcState, World
from aidnd.mind.act import decide, enumerate_actions, score
from aidnd.mind.agenda import Agenda, Milestone, _met, _wealth
from aidnd.mind.appraisal import appraise_present, load_race_relations
from aidnd.mind.attention import _activity_of
from aidnd.mind.decay import decay_lazy
from aidnd.mind.event import Event
from aidnd.mind.goals import propose_goals
from aidnd.mind.llm_agent import build_prompt
from aidnd.mind.project import project_and_apply
from aidnd.mind.sim import perceive
from aidnd.mind.tick import _decay_emotion
from aidnd.mind.value import perceived_pwin, pwin
from aidnd.server.play.engine import core
from aidnd.server.play.engine.narrator import voice as voice_mod
from aidnd.server.play.engine.session.config import PLAYER
from aidnd.server.play.engine.world import _gossip
from aidnd.server.play.mechanics.haggle import deal_corridor
from aidnd.society import PLACE


def test_passive_copresence_does_not_saturate_to_ecstasy():
    w = World()
    st = NpcState.from_config(
        NpcConfig(id="a", name="Аля", race="человек", traits={"sociability": 0.7, "bravery": 0.5, "pride": 0.5})
    )
    w.add(Body("a", "зал", race="человек"))
    w.add(Body("b", "зал", charisma=0.75, appearance=0.5, race="человек"))
    rr = load_race_relations()
    for _ in range(10):
        _decay_emotion(st)
        appraise_present(st, w, perceive(st, w), rr, skip_seed_id="pc")
    assert st.emotion["joy"] <= 0.50


def test_witness_of_murder_lowers_affinity_records_memory_and_guard_confronts():
    ev = Event("killer", "victim", 0.9, 0.7, 1.0, ["убийство", "насилие", "смерть"], zone="зал")
    friend = NpcState.from_config(
        NpcConfig(id="fr", name="Друг", traits={"bravery": 0.7, "empathy": 0.7},
                  worldview={"morals": {"death": -0.3, "violence": -0.3}})
    )
    friend.relationships["victim"] = {"affinity": 0.9, "trust": 0.9, "fear": 0.0, "anchored": True}
    friend.relationships["killer"] = {"affinity": 0.4, "trust": 0.4, "fear": 0.0, "anchored": True}

    guard = NpcState.from_config(
        NpcConfig(id="gd", name="Стражник", role="стражник",
                  traits={"bravery": 0.85, "lawful": 0.9, "loyalty": 0.8, "honesty": 0.8, "empathy": 0.6},
                  worldview={"morals": {"death": -0.7, "violence": -0.6}, "taboos": ["убийство"]})
    )
    project_and_apply(ev, [friend, guard], perceive=lambda _w: 1.0)
    assert friend.relationships["killer"]["affinity"] < 0.4
    assert friend.relationships["killer"]["anchored"] is True
    assert any("убийство" in m.text for m in friend.memory.items)

    w = World()
    w.link("зал", "улица")
    w.add(Body("gd", "зал", power=1.8))
    w.add(Body("killer", "зал", power=1.0))
    w.add(Body("victim", "зал", hp=0, alive=False))
    (act, _g, _u), _ = decide(guard, w, perceive(guard, w))
    assert act.kind == "attack" and act.target == "killer"


def test_proxemics_moves_proud_citizen_away_from_filthy_player_beggar():
    w = World()
    w.link("у очага", "дальний угол")
    proud = NpcState.from_config(
        NpcConfig(id="p", name="Гордец", race="человек",
                  traits={"pride": 0.95, "sociability": 0.3, "bravery": 0.5, "malice": 0.3, "honesty": 0.5})
    )
    w.add(Body("p", "у очага", race="человек"))
    w.add(Body("pc", "у очага", race="человек", appearance=0.05, squalor=1.0, charisma=0.1))
    appraise_present(proud, w, perceive(proud, w), load_race_relations(), skip_seed_id="pc")
    assert "pc" not in proud.relationships
    ranked = score(proud, w, perceive(proud, w))
    assert ranked[0][0].kind == "move" and ranked[0][0].to == "дальний угол"


def test_build_prompt_includes_worldview_memory_agenda_and_surface():
    cfg = NpcConfig(
        id="npc:p", name="Освин", race="дворф", role="священник",
        worldview={"faith": {"deity": "Светлая-Мать", "devotion": 0.8},
                   "morals": {"death": -0.9}, "taboos": ["убийство", "людоедство"]},
    )
    st = NpcState.from_config(cfg)
    st.memory.add("чужак убил моего брата!", 10, 0.95, kind="event", about=["pc"])
    st.agendas = [Agenda("отомстить за брата", "revenge", 0.9, [Milestone("найти убийцу", "harm", "pc")])]
    w = World()
    w.add(Body("npc:p", "зал", race="дворф"))
    w.add(Body("pc", "зал", race="орк", squalor=0.9, carrying=[Item("топор", 0.5, kind="weapon")]))
    prompt = build_prompt(st, w, perceive(st, w), {"names": {"pc": "чужак"}, "roles": {"pc": "странник"}})[1]["content"]
    for token in ("Светлая-Мать", "убийство", "дворф", "орк", "грязный", "вооружён", "убил моего брата", "отомстить за брата"):
        assert token in prompt


def test_voice_pins_salient_player_memory_under_noise(monkeypatch):
    saved = dict(core._S._d())
    d = core._S._d()
    d.clear()
    d.update(wid=1, gt=15000, city_name="Клейт", live={}, loc=1)

    class _Stub:
        def __init__(self):
            self.calls = []

        def call(self, role, messages, **kw):
            self.calls.append(messages)
            return {"content": '{"say": "Убирайся!", "player_tone": "neutral"}'}

    stub = _Stub()
    try:
        monkeypatch.setattr(core, "_binfo", lambda _bid: {"name": "площадь"})
        monkeypatch.setattr(core, "_city_name", lambda: "Клейт")
        monkeypatch.setattr(core, "_model", lambda: stub)
        st = NpcState.from_config(NpcConfig(id="npc:m", name="Эмса", role="трактирщик"))
        st.memory.add("чужак убил моего брата Ивана!", 10, 0.95, kind="event", about=[PLAYER])
        for i in range(80):
            st.memory.add(f"видел торговца на площади ({i})", 100 + i * 10, 0.3, kind="observation")
        st.relationships[PLAYER] = {"affinity": -0.25, "trust": 0.0, "fear": 0.1, "anchored": True}
        npc = SimpleNamespace(id="npc:m", name="Эмса", role="трактирщик", state=st, persona={})
        voice_mod._voice(npc, st.relationships[PLAYER], "reply", "Привет, как торговля?")
        sys_txt = stub.calls[-1][0]["content"]
        assert "убил моего брата" in sys_txt
    finally:
        d.clear()
        d.update(saved)


def test_gossip_strips_nested_prefix_dedupes_and_warns_listener():
    saved = dict(core._S._d())
    core._S._d()["gt"] = 1000
    try:
        a = NpcState.from_config(NpcConfig(id="a", name="Аля"))
        b = NpcState.from_config(NpcConfig(id="b", name="Борх"))
        c = NpcState.from_config(NpcConfig(id="c", name="Кедрик"))
        a.memory.add("чужак убил мельника у колодца!", 100, 0.9, kind="event", about=[PLAYER])
        _gossip(a, "Аля", b)
        _gossip(b, "Борх", c)
        _gossip(c, "Кедрик", a)  # originator must NOT get their own rumor back
        assert len(a.memory.items) == 1
        assert c.memory.items[-1].text.count("рассказал(а) мне:") == 1
        assert b.relationships[PLAYER]["fear"] > 0 and b.relationships[PLAYER]["affinity"] < 0
    finally:
        core._S._d().clear()
        core._S._d().update(saved)


def test_wealth_reads_coin_amount_and_child_skips_alcohol_and_haggle_respects_affinity():
    w = World()
    st = NpcState.from_config(NpcConfig(id="n1", name="Дитя", role="дитя"))
    w.add(Body("n1", "зал", loot=[Item("кошель", 0.78, kind="coin", amount=50)]))
    w.ground["зал"] = [Item("кружка эля", 0.3, satisfies="hunger"), Item("хлеб", 0.3, satisfies="hunger")]
    assert _wealth(st, w) == 50.0
    assert _met({"type": "wealth", "value": 50}, st, w) is True
    acts = enumerate_actions(st, w, perceive(st, w))
    use_names = [a.item.name for a in acts if a.kind == "use" and a.item]
    assert "кружка эля" not in use_names and "хлеб" in use_names

    s_n, b_n = {"wealth": 0.5}, {"wealth": 0.4}
    tr = {"greed": 0.5, "ambition": 0.5}
    cor_friend = deal_corridor(20, s_n, tr, b_n, tr, 0.5, affinity=0.7)
    cor_neutral = deal_corridor(20, s_n, tr, b_n, tr, 0.5, affinity=0.0)
    cor_enemy = deal_corridor(20, s_n, tr, b_n, tr, 0.5, affinity=-0.8)
    assert cor_enemy is None
    assert cor_friend[0] < cor_neutral[0]


def test_attention_at_home_night_and_decay_loyalty_and_self_regard_cap_and_society_places():
    st = NpcState.from_config(NpcConfig(id="x", traits={"loyalty": 0.9, "vengefulness": 0.1, "pride": 0.99, "bravery": 0.99, "ambition": 0.99}))
    st.at_home = True
    assert _activity_of(st, 2 * 60) == "asleep"

    # Self-regard bias capped so 1.0 vs 4.0 is never perceived as a win
    me, boss = Body("x", "a", power=1.0), Body("b", "a", power=4.0)
    assert abs(pwin(me, boss) - 0.2) < 1e-6
    assert perceived_pwin(me, boss, st) < 0.45

    # Loyalty preserves friendship longer than low loyalty
    st2 = NpcState.from_config(NpcConfig(id="y", traits={"loyalty": 0.1, "vengefulness": 0.9}))
    for s in (st, st2):
        s.last_decay_gt = 1000
        s.relationships["buddy"] = {"affinity": 0.9, "trust": 0.9, "fear": 0.0, "anchored": True}
    decay_lazy(st, 1000 + 21 * 1440)
    decay_lazy(st2, 1000 + 21 * 1440)
    assert st.relationships["buddy"]["affinity"] > st2.relationships["buddy"]["affinity"]

    # Society routine balance: home sates hunger, prowl sates purpose
    assert PLACE["home"].sates.get("hunger", 0) > 0
    assert PLACE["prowl"].sates.get("purpose", 0) > 0


def test_heard_from_creates_converse_goal_and_desperation_enables_acquire():
    w = World()
    st = NpcState.from_config(NpcConfig(id="a", traits={"sociability": 0.5, "greed": 0.4, "honesty": 0.5, "lawful": 0.5}))
    w.add(Body("a", "зал"))
    w.add(Body("pc", "зал", appearance=0.9, attention=0.1))
    st._heard_from = "pc"
    st.needs["hunger"] = 0.95
    st.needs["wealth"] = 0.95
    gs = propose_goals(st, w, perceive(st, w))
    assert any(g.kind == "converse" and g.target == "pc" for g in gs)
    assert any(g.kind == "acquire" and g.target == "pc" for g in gs)


def test_apply_actions_use_item_and_child_alcohol_guard():
    from aidnd.mind.llm_agent import apply_actions

    w = World()
    w.ground["зал"] = [
        Item("Трубка из корня", 0.2, satisfies="comfort"),
        Item("Кружка эля", 0.2, satisfies="hunger"),
    ]
    adult = NpcState.from_config(NpcConfig(id="a", role="горожанин"))
    child = NpcState.from_config(NpcConfig(id="c", role="дитя"))
    adult.needs["comfort"] = 0.8
    child.needs["hunger"] = 0.8
    w.add(Body("a", "зал"))
    w.add(Body("c", "зал"))

    log_adult = apply_actions([{"tool": "use", "item": "Трубка из корня"}], adult, w, clock=1)
    assert any("Трубка" in e for e in log_adult)
    assert adult.needs["comfort"] < 0.5

    log_child = apply_actions([{"tool": "use", "item": "Кружка эля"}], child, w, clock=1)
    assert log_child == ["use✗"]
    assert child.needs["hunger"] == 0.8
    prompt_child = build_prompt(child, w, perceive(child, w), {})
    assert "Кружка эля" not in prompt_child
