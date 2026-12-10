"""Population projection: turn a bare frontier role into a placed, mind-bearing townsperson.

This module lives in `worldgen/` because population is *generated* content assembled from the
pool (personas, homes, workplaces) — the runtime scene layer only reads `Townsperson`.
It was previously `aidnd/play/population.py` (the vestigial "twin" package); moved here per
docs/structure.md so every domain owns one folder.

Key functions
-------------
Townsperson (dataclass) : runtime projection of one NPC — identity + placement (home node /
    workplace id) + visible stats + attached `mind.NpcState` + optional pool persona/portraits.
    `.view()` renders the safe public dict.
person_core(role, rng) -> dict : mechanical core of ONE pool NPC WITHOUT placement (name, sex,
    11 traits, charisma, wealth). Shared by the offline pool forge (`scripts/peoplegen.py`) so
    the bank and `populate()` produce mechanically-consistent people.
populate(city, ...) -> dict : seed a whole town — key-building workers + commoners by house +
    a couple of deviants (thief / thug). Deterministic by seed. Used by offline demos.
_traits / _name / _person : deterministic helpers (role trait profile, sex-consistent name,
    fully-placed person). `_traits`, `_MALE`, `_FEMALE` are re-used by `scripts/depgen.py`.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from aidnd.mind import TRAITS, NpcConfig, NpcState

_MALE = ["Бран", "Горм", "Освин", "Тэд", "Ральф", "Кедрик", "Дунн", "Обер", "Хальд", "Ветл",
         "Сим", "Рэн", "Тол", "Ланн", "Ход", "Мерек"]
_FEMALE = ["Мара", "Сельма", "Лия", "Нэлл", "Гвен", "Ода", "Ирма", "Хельга", "Бета", "Юна",
           "Аля", "Мойра", "Тира", "Роза", "Виль", "Эмса"]
_SURN = ["Камнехват", "Тихвуд", "Долинный", "Пивовар", "Кожемяка", "Рыжий", "с Холма",
         "Вересковый", "Косой", "Быстрый", "Медовар", "Тёмный", "Полынь", "Овражный"]

# roles of key buildings (in rotation) — ancestral set of frontier town
KEY_ROLES = ["трактирщик", "кузнец", "лавочник", "стражник", "жрец", "знахарка",
             "бард", "мельник", "дубильщик", "сапожник"]

ROLE_TRAITS: dict[str, dict[str, float]] = {
    "трактирщик": {"sociability": .8, "honesty": .6, "greed": .55, "ambition": .55},
    "кузнец": {"honesty": .6, "pride": .68, "bravery": .65, "irritability": .58},
    "лавочник": {"greed": .75, "sociability": .6, "honesty": .5, "ambition": .68},
    "стражник": {"lawful": .85, "loyalty": .8, "bravery": .8, "honesty": .7, "malice": .08, "pride": .62},
    "жрец": {"honesty": .85, "loyalty": .75, "lawful": .75, "malice": .05, "pride": .55},
    "знахарка": {"honesty": .85, "sociability": .65, "loyalty": .7, "curiosity": .72},
    "бард": {"sociability": .9, "curiosity": .75, "pride": .72, "ambition": .65},
    "мельник": {"honesty": .55, "greed": .55, "sociability": .42},
    "дубильщик": {"honesty": .55, "bravery": .45, "sociability": .38, "irritability": .62},
    "сапожник": {"honesty": .6, "sociability": .5},
    "горожанин": {"honesty": .55, "bravery": .45},
    "дитя": {"curiosity": .78, "sociability": .72, "bravery": .35, "malice": .10, "greed": .30},
    "старик": {"curiosity": .35, "bravery": .35, "irritability": .55, "honesty": .65, "malice": .15, "ambition": .25},
    "бродяга": {"greed": .85, "honesty": .12, "lawful": .15, "bravery": .4, "malice": .48},
    "головорез": {"greed": .72, "bravery": .82, "honesty": .2, "lawful": .15, "malice": .72, "irritability": .7, "pride": .68},
}
_DEFAULT_TRAITS: dict[str, float] = {"malice": 0.20}
_CHA = {"бард": .85, "трактирщик": .7, "знахарка": .6, "жрец": .55, "лавочник": .5}
_WEALTH = {"лавочник": .6, "трактирщик": .5, "кузнец": .45, "мельник": .5, "жрец": .35}


@dataclass
class Townsperson:
    id: str
    name: str
    role: str
    home: int                       # home node (citygraph)
    work: str | None                # key building id (workplace) / None
    charisma: float
    appearance: float               # visible wealth
    state: NpcState = field(default=None)
    persona: dict = None            # rich persona from pool (worldgen) — None for bare population
    portraits: dict = None          # {emotion: path-to-portrait} from pool
    keys: list = None               # keys to locked containers of own building (owner) — runtime

    def view(self) -> dict:
        return {"id": self.id, "name": self.name, "role": self.role, "home": self.home,
                "work": self.work, "charisma": round(self.charisma, 2),
                "appearance": round(self.appearance, 2)}


def _name(rng: random.Random) -> tuple[str, str]:
    """Name + sex (coordinated: sex chosen FIRST, name — from pool of that sex)."""
    sex = "m" if rng.random() < 0.5 else "f"
    first = rng.choice(_MALE if sex == "m" else _FEMALE)
    return f"{first} {rng.choice(_SURN)}", sex


def _traits(role: str, rng: random.Random) -> dict:
    t = {k: _DEFAULT_TRAITS.get(k, 0.5) for k in TRAITS}
    for k, v in ROLE_TRAITS.get(role, {}).items():
        t[k] = v
    for k in t:
        t[k] = min(1.0, max(0.0, t[k] + rng.uniform(-0.20, 0.20)))
    return t


def _person(pid: str, role: str, home: int, work: str | None, rng: random.Random) -> Townsperson:
    name, _sex = _name(rng)
    cfg = NpcConfig(id=pid, name=name, role=role, traits=_traits(role, rng))
    st = NpcState.from_config(cfg)
    for n in st.needs:                              # light background of needs
        st.needs[n] = round(rng.uniform(0.1, 0.35), 2)
    cha = min(1.0, max(0.1, _CHA.get(role, 0.3) + rng.uniform(-0.1, 0.1)))
    app = min(1.0, max(0.1, _WEALTH.get(role, 0.25) + rng.uniform(-0.08, 0.08)))
    return Townsperson(pid, name, role, home, work, cha, app, st)


def person_core(role: str, rng: random.Random) -> dict:
    """Mechanical core of NPC for POOL (no placement): name, 11 traits, charisma, wealth. Same generator
    as population → bank and populate yield consistent mechanics."""
    cha = min(1.0, max(0.1, _CHA.get(role, 0.3) + rng.uniform(-0.1, 0.1)))
    app = min(1.0, max(0.1, _WEALTH.get(role, 0.25) + rng.uniform(-0.08, 0.08)))
    name, sex = _name(rng)
    return {"name": name, "sex": sex, "traits": _traits(role, rng),
            "charisma": round(cha, 2), "appearance": round(app, 2)}


def populate(city, seed: int = 1, commoners: int = 12, deviants: int = 2) -> dict:
    """Populate town: key building workers + townspeople by houses + couple of deviants."""
    rng = random.Random(f"pop|{seed}")
    houses = [h.node for h in city.houses.values()]
    rng.shuffle(houses)
    hi = iter(houses)
    people: dict[str, Townsperson] = {}

    for i, (bid, kb) in enumerate(sorted(city.key_buildings.items())):
        role = KEY_ROLES[i % len(KEY_ROLES)]
        p = _person(f"npc:key{i}", role, next(hi, kb.interior), bid, rng)
        people[p.id] = p

    for i in range(commoners):
        p = _person(f"npc:town{i}", "горожанин", next(hi, 0), None, rng)
        people[p.id] = p

    for i in range(deviants):
        role = "бродяга" if i % 2 == 0 else "головорез"
        p = _person(f"npc:rogue{i}", role, next(hi, 0), None, rng)
        people[p.id] = p

    return people
