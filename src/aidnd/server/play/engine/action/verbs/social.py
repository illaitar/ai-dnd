"""Social, eavesdrop, lodging rest, and tavern meal verb executors.

Key functions
-------------
_say_aloud(text: str, sc: dict) -> dict : Room-wide player speech/act grounded in live scene snapshot.
verb_listen(intent: dict, out: dict) -> dict : Perception roll to eavesdrop on another room zone.
verb_rest(cr2b: dict, loc, out: dict) -> dict : Pay for lodging and sleep until morning.
_try_tavern_meal(text: str, res: dict) -> bool : Fulfill freeform food/drink orders inside taverns.
"""

from __future__ import annotations

import random
import re

from aidnd.server.play.engine.core import _DM_SYS, _PC_CAP, _S, PB, PLAYER

from . import _ff

_DISRUPTIVE_RE = re.compile(
    # a loud/visible player act the whole room notices (→ salient); NOT ordinary speech
    r"кричу|ору\b|заор|во весь голос|громко (говорю|спрашива|зов|крич)|рычу|выхватыва|обнажа"
    r"|хвата\w* за (нож|меч|оруж|клинок|груд)|достаю (нож|меч|клинок|оруж)|швыр"
    r"|броса\w* (кружк|в стену|об пол|об стол)|опрокид|бью кулак|стуч\w* по стол|разбива"
    r"|угрожа|за грудки",
    re.IGNORECASE,
)

_TAVERN_MEAL_RE = re.compile(
    r"(похлёбк|похлебк|суп|ед[ауы]|поесть|поужин|позавтрак|обед|хлеб|жаркое|мяс[оа]|эл[ья]|пив[оа]|вин[оа]|кружк|выпить|заказ)",
    re.IGNORECASE,
)


def _say_aloud(text: str, sc: dict) -> dict:
    """Player speaks with no specific target: the room hears it (pc_said/pc_spoke feed the world
    tick), a loud/visible line marks the scene salient, and the DM narrates the world's reaction
    grounded in the live scene snapshot."""
    ff = _ff()
    out: dict = {"narr": []}
    if _S.get("combat"):
        out["narr"].append("Бой уже идёт — действуй в бою.")
        out["combat"] = True
        return out
    if not text:
        out["narr"].append("Ничего не происходит.")
        return out
    lv = _S.get("live")
    if lv is not None:
        lv["pc_said"] = text
        lv["pc_spoke"] = True
        if _DISRUPTIVE_RE.search(text):
            lv["salient"] = f"чужак: {text[:70]}"
    mgr = ff._model()
    resp = mgr.call(
        "narrator",
        [
            {"role": "system", "content": _DM_SYS},
            {
                "role": "user",
                "content": f"{ff._dm_snapshot(sc)}\n\nИГРОК ЗАЯВЛЯЕТ: «{text}»",
            },
        ],
        options={"temperature": 0.5},
    )
    line = (resp.get("content") or "").strip()
    out["narr"].append(line or "Ничего не происходит.")
    return out


def verb_listen(intent: dict, out: dict) -> dict:
    """Perception roll to eavesdrop on a target zone or the nearest other active conversation."""
    ff = _ff()
    lv = _S.get("live") or {}
    zones_l = lv.get("zones") or []
    zn = {z["id"]: z for z in zones_l}
    zn_by_name = {z["name"]: z["id"] for z in zones_l}
    zid = str(intent.get("zone") or "")
    if zid not in zn:
        zid = zn_by_name.get(zid, "")
    if zid not in zn:
        my_id = (lv.get("zonemap") or {}).get(PLAYER)
        my_name = (lv.get("zone_names") or {}).get(my_id)
        c = next(
            (c for c in (lv.get("convs") or []) if c.get("zone") not in (None, my_id, my_name)),
            None,
        )
        cz = c.get("zone") if c else None
        zid = cz if cz in zn else zn_by_name.get(cz)
    if not zid or zid not in zn:
        out["narr"].append("Прислушиваться не к кому — рядом никто не шепчется.")
        out["fail"] = True
        return out
    z = zn[zid]
    n = int(ff._store().flag_get(ff._wid(), "listen") or 0) + 1
    ff._store().flag_set(ff._wid(), "listen", str(n))
    roll = random.Random(f"listen|{n}").randint(1, 20)
    mod = _PC_CAP.mod("wis")
    dc = round(PB["listen_dc_base"] + float(z.get("noise", 0.4)) * PB["listen_noise_k"])
    ff._gt_add(PB["step_min"])
    if roll + mod >= dc:
        _S["eaves"] = {
            "place": (lv.get("zone_names") or {}).get(zid, z["name"]),
            "loc": lv.get("loc"),
            "until": (lv.get("clock") or 0) + PB["listen_ticks"],
        }
        out["narr"].append(
            f"Восприятие: {roll}+{mod} против {dc} — ты замираешь словно "
            f"невзначай, и слова от «{z['name']}» долетают ясно."
        )
    else:
        _S.pop("eaves", None)
        out["narr"].append(
            f"Восприятие: {roll}+{mod} против {dc} — гул зала глотает чужие слова."
        )
        out["fail"] = True
    return out


def verb_rest(cr2b: dict, loc, out: dict) -> dict:
    """Pay for lodging at the current building and sleep until morning."""
    ff = _ff()
    bid = cr2b.get(loc)
    data = ((ff._store().get_building(ff._wid(), bid) or {}).get("data")) if bid else {}
    if "lodging" not in ((data or {}).get("services") or []):
        out["narr"].append("Здесь не переночуешь — ищи место с ночлегом.")
        out["fail"] = True
        return out
    if ff._pc_coins() < PB["rest_cost"]:
        out["narr"].append(f"Ночлег стоит {PB['rest_cost']} зм — а у тебя пусто.")
        out["fail"] = True
        return out
    now = ff._gt()
    if ff._phase(now) == "morning":
        out["narr"].append("Утро на дворе — какой сон? Разве что вздремнуть, да жалко дня.")
        out["fail"] = True
        return out
    ff._store().purse_add(ff._wid(), "pc", -PB["rest_cost"])
    wake = (now // 1440) * 1440 + PB["rest_until_h"] * 60
    if wake <= now:
        wake += 1440
    ff._gt_set(wake)
    ff._mana_sleep((wake - now) / 60.0)
    ff._apply_routine()
    ff._pc_hp(set_to=PB["pc_max_hp"])
    ff._pc_save()
    out["narr"].append(
        f"Ты снимаешь тюфяк за {PB['rest_cost']} зм и спишь до утра. Силы вернулись."
    )
    out["refresh"] = True
    return out


def _try_tavern_meal(text: str, res: dict) -> bool:
    """Handle freeform ordering food/drink inside a tavern instead of aborting with 'not at hand'."""
    ff = _ff()
    bid = _S.get("inside")
    if not bid or not _TAVERN_MEAL_RE.search(text):
        return False
    info = ff._binfo(bid)
    bk = (info.get("kind", "") + " " + info.get("name", "")).lower()
    if not any(w in bk for w in ("таверн", "трактир", "корчм", "постоял")):
        return False
    cost = 1
    if ff._pc_coins() < cost:
        res["narr"].append("В кошеле пусто — на горячую миску не хватает и одной монеты.")
        return True
    ff._store().purse_add(ff._wid(), "pc", -cost)
    ff._gt_add(10)
    hp0 = ff._pc_hp()
    hp_max = int(PB.get("pc_max_hp", 18))
    if hp0 < hp_max:
        ff._pc_hp(set_to=min(hp_max, hp0 + 2))
        ff._pc_save()
        res["narr"].append(
            f"На стойке появляется горячая миска похлёбки и кружка эля (−{cost} зм). "
            f"Тепло расходится по телу (+{min(2, hp_max - hp0)} HP)."
        )
    else:
        res["narr"].append(
            f"На стойке появляется горячая миска похлёбки и кружка эля (−{cost} зм). "
            "Ты неспешно утоляешь голод."
        )
    return True
