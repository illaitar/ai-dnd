"""Unit tests for the centralized pydantic LLM output schemas (aidnd.inference.schemas)."""

from __future__ import annotations

import pytest

from aidnd.inference.schemas import (
    ConsequenceSchema,
    VerdictSchema,
    parse_json_object,
    validate_contract_offer,
    validate_intent_plan,
    validate_npc_decision,
    validate_persona,
    validate_spell_law,
    validate_wild_magic,
)


def test_parse_json_object_handles_fences_and_surrounding_prose():
    assert parse_json_object('```json\n{"a": 1, "b": "x"}\n```') == {"a": 1, "b": "x"}
    assert parse_json_object('Вот ответ: {"verb": "move", "zone": "z1"} готово.') == {
        "verb": "move",
        "zone": "z1",
    }
    assert parse_json_object("[1, 2, 3]") is None
    assert parse_json_object("") is None
    assert parse_json_object(None) is None


def test_validate_intent_plan_normalizes_and_caps():
    res = validate_intent_plan(
        {
            "verdict": "do",
            "plan": [
                {"verb": "wait"},
                {"verb": "move", "zone": "z1"},
                {"verb": "take", "item": "it:1"},
                {"verb": "say", "npc": "npc:a"},
                {"verb": "attack", "npc": "npc:a"},
            ],
        },
        cap=3,
    )
    assert res["verdict"] == "do"
    assert [s["verb"] for s in res["plan"]] == ["move", "take", "say"]

    narr = validate_intent_plan({"verdict": "narrate", "plan": [{"verb": "move", "detail": "смотрю"}]})
    assert narr == {"verdict": "narrate", "plan": [{"verb": "wait", "detail": "смотрю"}]}


def test_validate_npc_decision_clamps_and_rejects_empty():
    dec = validate_npc_decision(
        {
            "think": "x" * 300,
            "does": "y" * 300,
            "actions": [{"tool": "wait"}, {"tool": "say"}, {"tool": "move"}, {"tool": "extra"}],
        }
    )
    assert len(dec["think"]) == 160
    assert len(dec["does"]) == 160
    assert len(dec["actions"]) == 3

    with pytest.raises(ValueError):
        validate_npc_decision({"think": "empty", "actions": []}, require_actions=True)

    empty_ok = validate_npc_decision({"think": "idle", "actions": []}, require_actions=False)
    assert empty_ok["actions"] == []


def test_validate_spell_law_and_wild_magic_clamping():
    base = {
        "name": "Искра",
        "flavor": "огонь",
        "sensory": "вспышка",
        "law": "жжёт",
        "kind": "damage",
        "target": "single",
        "power": 2,
        "range": 4,
        "duration": 2,
        "taboo": False,
    }
    law = validate_spell_law(
        {
            "name": "Огненный вихрь " * 10,
            "power": 99,
            "range": 50,
            "duration": 99,
            "taboo": True,
            "mech": {
                "dice": "12d20",
                "dmg_type": "invalid",
                "heal": 50,
                "status": {"kind": "afraid", "turns": 99},
                "aoe": {"shape": "burst", "radius": 20},
                "light": True,
            },
        },
        base=base,
        budget=3,
    )
    assert len(law["name"]) <= 40
    assert law["power"] == 3
    assert law["range"] == 12
    assert law["duration"] == 20
    assert law["mech"]["damage"] == {"dice": "3d8", "type": "fire"}
    assert law["mech"]["heal"] == 6
    assert law["mech"]["status"] == {"kind": "afraid", "turns": 20}
    assert law["mech"]["aoe"] == {"shape": "burst", "radius": 2}
    assert law["mech"]["light"] is True

    wm = validate_wild_magic(
        {"effect": "nuke", "magnitude": 99, "element": "плазма", "text": ""},
        valid_elements={"огонь", "лёд"},
        reason="обрыв",
    )
    assert wm["effect"] == "backfire"
    assert wm["magnitude"] == 3
    assert wm["element"] == ""
    assert "обрыв" in wm["text"]


def test_validate_persona_and_contract_offer_and_verdict():
    p = validate_persona(
        {
            "sex": "m",
            "age": "ancient",
            "portrait": ["weathered face", "русский тег", "scar"],
            "carry": {"coins": -10, "goods": "хлеб"},
            "gear": {"weapon": {"name": "нож", "tier": "legendary"}},
        },
        ctx_sex="f",
    )
    assert p["sex"] == "f"
    assert p["age"] == "adult"
    assert p["portrait"] == ["weathered face", "scar"]
    assert p["carry"]["coins"] == 0
    assert p["carry"]["goods"] == ["хлеб"]
    assert p["gear"]["weapon"] == {"name": "нож", "tier": "modest", "note": ""}

    offer = validate_contract_offer(
        {
            "steps": [{"kind": "invalid", "want": "  трава ", "target": None}],
            "reward": -5,
            "pitch": " Принеси траву. ",
        }
    )
    assert offer["steps"] == [{"kind": "bring", "want": "трава", "target": ""}]
    assert offer["reward"] == 0
    assert offer["pitch"] == "Принеси траву."

    v = VerdictSchema(difficulty=15, skill="dex")
    c = ConsequenceSchema(narration="Тихо.", effects=[{"hp": -1}])
    assert v.possible is True and v.difficulty == 15
    assert c.effects == [{"hp": -1}]
