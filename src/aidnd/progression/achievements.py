"""Achievements & creative feats catalog (36 curated + dynamic LLM-awarded creative feats).

Achievements reward bold, tactical, peaceful, or inventive play with REAL progression:
XP, bonus skill points, skill insights, unique relics in inventory, or situational skills.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .icons import pick_icon


@dataclass(frozen=True)
class AchievementDef:
    id: str
    title: str
    desc: str
    category: str  # combat | tactics | diplomacy | shadow | magic | party | craft | legend
    icon: str
    reward: dict = field(default_factory=dict)  # {xp?, skill_point?, insight?, item?, skill?}
    hidden: bool = False


_RAW_ACHIEVEMENTS: list[tuple] = [
    # Combat & Survival
    ("ach_first_blood", "Первая кровь", "Победить в своём первом настоящем бою.", "combat",
     ("crossed-swords", "bloody-sword"), {"xp": 45}),
    ("ach_on_a_thread", "На волоске", "Выиграть бой, оставшись с 3 HP или меньше.", "combat",
     ("heart-beats", "broken-heart"), {"xp": 70, "skill": "sit_last_stand"}),
    ("ach_solo_pack", "Один в поле воин", "Одолеть группу из 2+ врагов в одиночку.", "combat",
     ("gladiator", "helmet"), {"xp": 80, "item": {"name": "Кольцо упорства", "kind": "misc", "tier": "fine", "note": "трофей за победу в меньшинстве"}}),
    ("ach_critical_eye", "В яблочко", "Нанести критический удар (натуральная 20) в бою.", "combat",
     ("bullseye", "spark"), {"xp": 40, "insight": True}),
    ("ach_executioner", "Без шансов", "Победить 5 противников за странствие.", "combat",
     ("guillotine", "skull"), {"xp": 75}),
    ("ach_lair_breaker", "Гроза логовищ", "Полностью зачистить первое логово за стенами города.", "combat",
     ("castle", "torch"), {"xp": 90, "skill_point": 1}),
    ("ach_guild_bronze", "Бронзовый жетон", "Повысить ранг в гильдии приключенцев.", "combat",
     ("medal", "badge"), {"xp": 100, "item": {"name": "Клинок гильдии", "kind": "weapon", "tier": "fine", "note": "знак отличия гильдии"}}),

    # Tactics & Mastery
    ("ach_tactician", "Мастер манёвра", "Применить тактический приём («Толчок», «Финт», «Мощный» или «Прицел») 3 раза.", "tactics",
     ("chess", "tactics"), {"xp": 55, "insight": True}),
    ("ach_feint_finish", "Ложный выпад", "Добить врага точным ударом после «Финта».", "tactics",
     ("fencing", "rapier"), {"xp": 65, "skill": "sit_phantom_riposte"}),
    ("ach_potion_clutch", "Глоток жизни", "Выпить целебное зелье прямо посреди боя и победить.", "tactics",
     ("potion", "flask"), {"xp": 50}),
    ("ach_flank_dance", "В тисках", "Нанести 3 удара с фланга вместе со спутниками.", "tactics",
     ("pincer", "swords"), {"xp": 65, "insight": True}),
    ("ach_skill_rank_3", "Рука помнит", "Прокачать любое умение до 3-го ранга практикой или инсайтами.", "tactics",
     ("anvil", "star"), {"xp": 60}),
    ("ach_skill_rank_5", "Мастер своего дела", "Довести любое умение до 5-го ранга.", "tactics",
     ("laurel-crown", "trophy"), {"xp": 110, "skill_point": 1}),
    ("ach_skill_rank_10", "За гранью предела", "Поднять любое умение до 10-го ранга и выше.", "tactics",
     ("shooting-star", "crown"), {"xp": 220, "skill_point": 1}),
    ("ach_insight_first", "Момент озарения", "Получить первый инсайт, мгновенно подняв ранг умения.", "tactics",
     ("light-bulb", "spark"), {"xp": 50}),

    # Diplomacy & Twists
    ("ach_peacemaker", "Миротворец", "Завершить бой мирными переговорами (`parley`).", "diplomacy",
     ("handshake", "dove"), {"xp": 65, "skill": "sit_silver_tongue"}),
    ("ach_bloodless_lair", "Без единой капли", "Закрыть логово или городской инцидент через переговоры без убийства.", "diplomacy",
     ("peace", "olive"), {"xp": 110, "skill_point": 1}),
    ("ach_double_agent", "Двойной агент", "Предупредить цель активного заказа (`contract_warn`), сорвав замысел заказчика.", "diplomacy",
     ("masks", "two-shadows"), {"xp": 95, "skill": "sit_counterplot"}),
    ("ach_bribe_talk", "Золото говорит", "Откупиться монетой в разгар боя и уйти живым.", "diplomacy",
     ("coins", "gold-bar"), {"xp": 50}),
    ("ach_town_friend", "Свой в городе", "Завести настоящего друга среди горожан (высокое тепло/доверие).", "diplomacy",
     ("heart", "goblet"), {"xp": 60}),
    ("ach_tavern_nerves", "Стальные нервы", "Устроить переполох в таверне и выстоять под напряжённым взглядом зала.", "diplomacy",
     ("beer-stein", "dagger"), {"xp": 55}, True),

    # Party & Companions
    ("ach_first_ally", "Первый спутник", "Принять первого живого горожанина в свой отряд.", "party",
     ("allies", "banner"), {"xp": 55}),
    ("ach_brother_arms", "Плечом к плечу", "Выиграть бой вместе со спутником без потерь.", "party",
     ("shield-wall", "flag"), {"xp": 75, "insight": True}),
    ("ach_full_band", "Настоящая дружина", "Собрать в отряде сразу 2 или более спутников.", "party",
     ("standard", "war-banner"), {"xp": 90, "item": {"name": "Рог дружины", "kind": "misc", "tier": "fine", "note": "символ сплочённого отряда"}}),
    ("ach_fallen_vow", "Клятва над телом", "Потерять спутника в настоящем бою — и не сломаться.", "party",
     ("tombstone", "skull"), {"xp": 85, "skill": "sit_oath_of_ash"}, True),

    # Shadow & Dungeon Exploration
    ("ach_trap_dancer", "Танцор на шипах", "Увернуться от ловушки в подземелье.", "shadow",
     ("bear-trap", "boots"), {"xp": 45}),
    ("ach_secret_finder", "Глаз на тайники", "Отыскать потайную дверь или сокровищницу в подземелье.", "shadow",
     ("secret-door", "magnifying-glass"), {"xp": 65}),
    ("ach_light_fingers", "Лёгкая рука", "Успешно стащить монеты или вещь, не попавшись.", "shadow",
     ("pickpocket", "key"), {"xp": 55}),
    ("ach_dungeon_delver", "В глубину", "Спуститься в подземелье и вернуться на поверхность живым.", "shadow",
     ("lantern", "door"), {"xp": 50}),

    # Magic & Craft
    ("ach_first_law", "Законодатель чар", "Вписать первый чистый магический закон в свой гримуар.", "magic",
     ("spell-book", "pentagram"), {"xp": 75, "insight": True}),
    ("ach_glyph_scholar", "Собиратель глифов", "Изучить новый глиф у городского наставника.", "magic",
     ("rune-stone", "scroll"), {"xp": 55}),
    ("ach_enchanter", "Кузнец рун", "Вплести чары в оружие или предмет.", "magic",
     ("enchant", "crystal"), {"xp": 70}),
    ("ach_alchemist_novel", "Новатор ремесла", "Создать новую вещь комбинацией предметов или крафтом.", "craft",
     ("cauldron", "mortar"), {"xp": 65, "item": {"name": "Клеймо изобретателя", "kind": "misc", "tier": "fine", "note": "памятный знак мастера"}}),

    # Legend & Creativity
    ("ach_multiclass", "Два пути", "Изучить уникальные умения сразу из 2 разных классов.", "legend",
     ("compass", "books"), {"xp": 70}),
    ("ach_forged_skill", "Рождённое в деле", "Открыть своё первое уникальное ситуативное умение.", "legend",
     ("flame", "spark"), {"xp": 80}),
    ("ach_creative_spark", "Нестандартный ход", "Решить задачу творческим freeform-способом, удивив мир.", "legend",
     ("star-swirl", "phoenix"), {"xp": 95, "skill_point": 1}),
]


def _build_achievements() -> tuple[dict[str, AchievementDef], list[AchievementDef]]:
    used: set[str] = set()
    by_id: dict[str, AchievementDef] = {}
    lst: list[AchievementDef] = []
    for row in _RAW_ACHIEVEMENTS:
        aid, title, desc, cat, kws, reward = row[:6]
        hidden = bool(row[6]) if len(row) > 6 else False
        icon = pick_icon(kws, category="achievement" if cat == "legend" else cat, exclude=used)
        used.add(icon)
        ad = AchievementDef(
            id=aid, title=title, desc=desc, category=cat, icon=icon, reward=dict(reward), hidden=hidden
        )
        by_id[aid] = ad
        lst.append(ad)
    return by_id, lst


ACHIEVEMENT_BY_ID, ALL_ACHIEVEMENTS = _build_achievements()
