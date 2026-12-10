"""Turn-based combat engine (5e-lite): initiative d20+dex, turn = movement (cells, BFS) + one
action (attack / dodge / flee / end). Attack d20+to_hit vs AC (dodge = disadvantage), damage dice+bonus,
resist/immune by type. Morale: weak units flee. Deterministic via seed. Log dry, like DM at table.

Key functions
-------------
roll_dice(spec, rng) -> int : Parse dice notation and roll the result.
Encounter(party, foes, seed, ...) : Orchestrate combat: init, turns, actions, log.
act_move(c, tx, ty) -> str | None : Move combatant via pathfinding; None if success.
act_attack(c, target_id) -> str | None : Attack with d20 roll, damage, crits.
act_dodge(c) -> str | None : Defensive stance (disadvantage to attackers).
act_flee(c) -> str | None : Flee combat if at map edge.
status() -> str : Return battle state: "active" / "won" / "lost" / "draw".
ai_turn(c) -> None : Enemy AI: morale check, approach/kite, attack or flee.
"""

from __future__ import annotations

import re
from collections import deque
from random import Random

from .model import Combatant

MAX_ROUNDS = 40
MORALE_HP = 0.3                      # below this hp fraction, weak (cr<2) check morale
MORALE_DC = 8


def roll_dice(spec: str, rng: Random) -> int:
    m = re.fullmatch(r"(\d+)d(\d+)", spec or "1d4")
    n, d = (int(m.group(1)), int(m.group(2))) if m else (1, 4)
    return sum(rng.randint(1, d) for _ in range(n))


class Encounter:
    def __init__(self, party: list, foes: list, seed: str, w: int = 12, h: int = 9,
                 obstacles: set | None = None, waves: list | None = None):
        self.rng = Random(f"enc|{seed}")
        self.w, self.h = w, h
        self.obstacles = obstacles if obstacles is not None else self._gen_obstacles()
        self.pending_waves = list(waves or [])             # waves 2..n (first already in foes)
        self.units: dict[str, Combatant] = {}
        for i, c in enumerate(party):
            c.side = "party"
            self._spawn(c, left=True, slot=i)
        for i, c in enumerate(foes):
            c.side = "foes"
            self._spawn(c, left=False, slot=i)
        order = sorted(self.units.values(),
                       key=lambda c: -(self.rng.randint(1, 20) + c.init_mod))
        self.order = [c.id for c in order]
        self.ti = 0                                        # turn index in order
        self.round = 1
        self.log: list[str] = []
        self.moved: int = 0                                # cells spent in current turn
        self.acted: bool = False
        self._dodged_this_turn: bool = False
        self.parley_outcome: dict | None = None
        self._log(f"Инициатива: {', '.join(self.units[i].name for i in self.order)}.")

    def foes_cleared(self) -> bool:
        return not any(u.side == "foes" and not u.down() for u in self.units.values())

    def next_wave(self) -> bool:
        """If current foes defeated and waves remain — spawn next wave at far wall."""
        if not self.pending_waves or not self.foes_cleared():
            return False
        wave = self.pending_waves.pop(0)
        base = len(self.units)
        for i, c in enumerate(wave):
            c.side = "foes"
            c.id = f"{c.id}:w{len(self.pending_waves)}:{i}"    # unique id in wave
            self._spawn(c, left=False, slot=base + i)
            self.order.append(c.id)
        self._log(f"Из темноты накатывает подмога врага: {', '.join(c.name for c in wave)}.")
        return True

    # ------------------------------------------------------------ setup --- #
    def _gen_obstacles(self) -> set:
        out = set()
        for _ in range(self.w * self.h // 10):
            x, y = self.rng.randrange(2, self.w - 2), self.rng.randrange(self.h)
            out.add((x, y))
        return out

    def _spawn(self, c: Combatant, left: bool, slot: int) -> None:
        xs = range(0, 2) if left else range(self.w - 2, self.w)
        for _ in range(200):
            x, y = self.rng.choice(list(xs)), self.rng.randrange(self.h)
            if (x, y) not in self.obstacles and not self._occupied(x, y):
                c.x, c.y = x, y
                break
        self.units[c.id] = c

    # ------------------------------------------------------------ geo ----- #
    def _occupied(self, x, y, ignore=None):
        return any(u.x == x and u.y == y and not u.down() and u.id != ignore
                   for u in self.units.values())

    def dist(self, a: Combatant, b: Combatant) -> int:
        return max(abs(a.x - b.x), abs(a.y - b.y))

    def path_len(self, c: Combatant, tx: int, ty: int) -> int | None:
        """BFS over cells (8 directions), obstacles and occupied cells impassable."""
        if (tx, ty) in self.obstacles or self._occupied(tx, ty, ignore=c.id):
            return None
        seen, q = {(c.x, c.y)}, deque([(c.x, c.y, 0)])
        while q:
            x, y, d = q.popleft()
            if (x, y) == (tx, ty):
                return d
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    nx, ny = x + dx, y + dy
                    if (dx or dy) and 0 <= nx < self.w and 0 <= ny < self.h \
                            and (nx, ny) not in seen and (nx, ny) not in self.obstacles \
                            and not self._occupied(nx, ny, ignore=c.id):
                        seen.add((nx, ny))
                        q.append((nx, ny, d + 1))
        return None

    # ------------------------------------------------------------ turn ----- #
    def current(self) -> Combatant | None:
        alive = [i for i in self.order if not self.units[i].down()]
        if not alive:
            return None
        while self.units[self.order[self.ti % len(self.order)]].down():
            self.ti += 1
            if self.ti % len(self.order) == 0:
                self.round += 1
        return self.units[self.order[self.ti % len(self.order)]]

    def status(self) -> str:
        if self.parley_outcome is not None:
            return "parley"
        party = any(u.side == "party" and not u.down() for u in self.units.values())
        foes = any(u.side == "foes" and not u.down() for u in self.units.values())
        if party and foes and self.round <= MAX_ROUNDS:
            return "active"
        if party and not foes:
            return "won"
        if foes and not party:
            if any(u.side == "party" and u.fled for u in self.units.values()):
                return "fled"
            return "lost"
        return "draw"

    def end_turn(self) -> None:
        c = self.current()
        if c:
            if not self._dodged_this_turn and (self.acted or self.moved):
                c.dodging = False
            for k in list(c.status):                       # statuses fade at end of OWN turn
                if c.status[k] > 0:
                    c.status[k] -= 1
                if c.status[k] <= 0:
                    del c.status[k]
        self.ti += 1
        self.moved, self.acted, self._dodged_this_turn = 0, False, False
        if self.ti % len(self.order) == 0:
            self.round += 1

    def _log(self, s: str) -> None:
        self.log.append(s)
        if len(self.log) > 200:
            self.log = self.log[-120:]

    # ------------------------------------------------------------ actions - #
    def act_move(self, c: Combatant, tx: int, ty: int) -> str | None:
        d = self.path_len(c, tx, ty)
        if d is None:
            return "туда не пройти"
        if d > c.speed - self.moved:
            return "слишком далеко для этого хода"
        c.x, c.y = tx, ty
        self.moved += d
        return None

    def _flanked(self, c: Combatant, t: Combatant) -> bool:
        """Melee flanking: another living ally of c stands adjacent to target t."""
        if self.dist(c, t) > c.reach:
            return False
        return any(
            u.side == c.side and u.id != c.id and not u.down() and self.dist(u, t) <= 1
            for u in self.units.values()
        )

    def act_attack(
        self,
        c: Combatant,
        target_id: str,
        *,
        hit_bonus: int = 0,
        dmg_bonus: int = 0,
        verb: str = "атакует",
    ) -> str | None:
        if self.acted:
            return "действие уже потрачено"
        t = self.units.get(target_id)
        if not t or t.down() or t.side == c.side:
            return "не цель"
        if self.dist(c, t) > c.range:
            return "не дотянуться"
        self.acted = True
        tags: list[str] = []
        aimed = c.status.pop("aimed", 0) > 0
        if aimed:
            hit_bonus += 3
            dmg_bonus += 2
            tags.append("прицел")
        has_adv_status = c.status.pop("advantage", 0) > 0
        flanked = self._flanked(c, t)
        if flanked:
            hit_bonus += 2
            tags.append("фланг +2")
        staggered_t = t.status.get("staggered", 0) > 0
        crowded = c.range > 1 and any(u.side != c.side and not u.down() and self.dist(c, u) <= 1
                                      for u in self.units.values())
        adv = has_adv_status or staggered_t
        dis = t.dodging or crowded or (c.status.get("staggered", 0) > 0)
        r1 = self.rng.randint(1, 20)
        if adv and not dis:
            roll = max(r1, self.rng.randint(1, 20))
            tags.append("преим.")
        elif dis and not adv:
            roll = min(r1, self.rng.randint(1, 20))
            tags.append("помеха")
        else:
            roll = r1
        total = roll + c.to_hit + hit_bonus
        tag_s = f" [{', '.join(tags)}]" if tags else ""
        if roll == 1 or (roll != 20 and total < t.ac):
            self._log(f"{c.name} {verb}{tag_s}: промах ({total} против AC {t.ac} у {t.name}).")
            return None
        dmg = roll_dice(c.dmg_dice, self.rng) + c.dmg_bonus + dmg_bonus
        if has_adv_status and (staggered_t or flanked):
            dmg += roll_dice("1d6", self.rng)
            tags.append("точный +1d6")
            tag_s = f" [{', '.join(tags)}]"
        if roll == 20:
            dmg += roll_dice(c.dmg_dice, self.rng)
        dmg = max(0, dmg)
        if c.dmg_type in t.immune:
            dmg = 0
        elif c.dmg_type in t.resist:
            dmg //= 2
        t.hp -= dmg
        elem_hits = []                                     # weapon elemental payload (on_hit)
        for el in c.on_hit:
            n = el["amount"]
            if el["type"] in t.immune:
                n = 0
            elif el["type"] in t.resist:
                n //= 2
            if n > 0:
                t.hp -= n
                elem_hits.append(f"+{n} {el['ru']}")
        if (dmg > 0 or elem_hits) and t.status.pop("asleep", 0):   # a landed hit wakes the sleeping
            self._log(f"{t.name} просыпается от удара.")
        crit = " (крит!)" if roll == 20 else ""
        etail = (" (" + ", ".join(elem_hits) + ")") if elem_hits else ""
        if t.hp <= 0:
            t.alive = False
            self._log(f"{c.name} {verb}{tag_s}: {t.name} получает {dmg} урона{crit}{etail} и падает.")
        else:
            self._log(f"{c.name} {verb}{tag_s}: {t.name} получает {dmg} урона{crit}{etail} [{t.hp}/{t.max_hp}]")
        return None

    def act_heavy(self, c: Combatant, target_id: str) -> str | None:
        """Power strike: -2 to hit for +4 damage."""
        return self.act_attack(c, target_id, hit_bonus=-2, dmg_bonus=4, verb="рубит сплеча")

    def act_shove(self, c: Combatant, target_id: str) -> str | None:
        """Melee shove: contested STR/DEX -> push 1 cell back + stagger (disadvantage)."""
        if self.acted:
            return "действие уже потрачено"
        t = self.units.get(target_id)
        if not t or t.down() or t.side == c.side:
            return "не цель"
        if self.dist(c, t) > c.reach:
            return "для толчка нужно подойти вплотную"
        self.acted = True
        atk = self.rng.randint(1, 20) + max(c.str_mod, c.dex_mod)
        dfn = self.rng.randint(1, 20) + max(t.str_mod, t.dex_mod)
        if atk < dfn:
            self._log(f"{c.name} толкает {t.name}, но тот устоял ({atk} против {dfn}).")
            return None
        t.status["staggered"] = 1
        dx = 0 if t.x == c.x else (1 if t.x > c.x else -1)
        dy = 0 if t.y == c.y else (1 if t.y > c.y else -1)
        nx, ny = t.x + dx, t.y + dy
        pushed = ""
        if (dx or dy) and 0 <= nx < self.w and 0 <= ny < self.h \
                and (nx, ny) not in self.obstacles and not self._occupied(nx, ny, ignore=t.id):
            t.x, t.y = nx, ny
            pushed = " и отбрасывает на шаг назад"
        self._log(f"{c.name} сбивает {t.name} с ног{pushed} ({atk} против {dfn}) — цель ошеломлена.")
        return None

    def act_feint(self, c: Combatant, target_id: str) -> str | None:
        """Tactical feint: contested DEX/CHA vs WIS -> advantage next strike + stagger target."""
        if self.acted:
            return "действие уже потрачено"
        t = self.units.get(target_id)
        if not t or t.down() or t.side == c.side:
            return "не цель"
        if self.dist(c, t) > max(c.range, 2):
            return "слишком далеко для финта"
        self.acted = True
        atk = self.rng.randint(1, 20) + max(c.dex_mod, c.cha_mod)
        dfn = self.rng.randint(1, 20) + t.wis_mod
        if atk < dfn:
            self._log(f"{c.name} делает ложный выпад, но {t.name} не ведётся ({atk} против {dfn}).")
            return None
        c.status["advantage"] = 2
        t.status["staggered"] = 1
        self._log(f"{c.name} обманывает {t.name} финтом ({atk} против {dfn}) — следующий удар с преимуществом.")
        return None

    def act_aim(self, c: Combatant) -> str | None:
        """Steady aim (ranged only): spend all movement this turn for +3 to hit & +2 dmg on shot."""
        if c.range <= 1:
            return "прицеливаться можно только с дальнобойным оружием"
        if self.moved > 0:
            return "ты уже двигался в этот ход — стой на месте, чтобы прицелиться"
        if c.status.get("aimed", 0) > 0:
            return "ты уже прицелился"
        self.moved = c.speed
        c.status["aimed"] = 1
        self._log(f"{c.name} замирает и берёт цель на мушку (+3 к попаданию, +2 к урону).")
        return None

    def act_use_consumable(self, c: Combatant, item_name: str, effects: list[str] | None = None) -> str | None:
        """Spend combat action to drink/apply a consumable; caller applies state effects."""
        if self.acted:
            return "действие уже потрачено"
        self.acted = True
        eff = f" ({', '.join(effects)})" if effects else ""
        self._log(f"{c.name} использует «{item_name}»{eff} [{c.hp}/{c.max_hp}].")
        return None

    def act_parley(self, c: Combatant, offer_gold: int = 0) -> str | None:
        """Attempt truce/yield with sentient foes (CHA check; bloodied foes & coin lower DC)."""
        if self.acted:
            return "действие уже потрачено"
        foes = [u for u in self.units.values() if u.side != c.side and not u.down()]
        if not foes:
            return "договариваться не с кем"
        if not any(u.sentient for u in foes):
            return "с ними не договориться — звери и нежить не торгуются"
        self.acted = True
        party = [u for u in self.units.values() if u.side == c.side and not u.down()]
        hp_ratio = sum(u.hp for u in foes) / max(1, sum(u.max_hp for u in foes))
        dc = 14
        if hp_ratio < 0.35:
            dc -= 5
        elif hp_ratio < 0.65:
            dc -= 3
        if len(foes) > len(party):
            dc += 2
        if offer_gold > 0:
            dc -= min(6, 1 + offer_gold // 5)
        dc = max(5, dc)
        roll = self.rng.randint(1, 20)
        total = roll + c.cha_mod
        bribe_s = f", предлагая {offer_gold} зм" if offer_gold > 0 else ""
        if roll == 20 or (roll != 1 and total >= dc):
            self.parley_outcome = {"gold": offer_gold, "roll": roll, "total": total, "dc": dc}
            self._log(
                f"{c.name} договаривается{bribe_s} ({total} против DC {dc}): "
                "противники опускают оружие."
            )
            return None
        self._log(
            f"{c.name} пытается договориться{bribe_s} ({total} против DC {dc}), "
            "но враги не слушают."
        )
        return None

    def act_dodge(self, c: Combatant) -> str | None:
        if self.acted:
            return "действие уже потрачено"
        self.acted, c.dodging, self._dodged_this_turn = True, True, True
        self._log(f"{c.name} уходит в глухую защиту.")
        return None

    def act_flee(self, c: Combatant) -> str | None:
        if self.acted:
            return "действие уже потрачено"
        edge = min(c.x, c.y, self.w - 1 - c.x, self.h - 1 - c.y)
        if edge > 0:
            return "до края не добраться — сперва отойди"
        self.acted, c.fled = True, True
        self._log(f"{c.name} покидает бой.")
        return None

    # ------------------------------------------------------------ AI ------ #
    def ai_turn(self, c: Combatant) -> None:
        """Simple tactic: morale → flee; else approach nearest foe and attack.
        Statuses: bound/asleep — skip turn; afraid — kite away, don't attack."""
        foes = [u for u in self.units.values() if u.side != c.side and not u.down()]
        if not foes:
            self.end_turn()
            return
        if c.incapacitated():
            self._log(f"{c.name} {'связан' if c.status.get('bound') else 'спит'} — ход потерян.")
            self.end_turn()
            return
        if c.status.get("afraid", 0) > 0:                   # afraid: kites toward edge, doesn't attack
            nearest = min(foes, key=lambda u: self.dist(c, u))
            spot = self._kite(c, nearest)
            if spot:
                c.x, c.y = spot
            self._log(f"{c.name} в ужасе пятится прочь.")
            self.end_turn()
            return
        if c.side == "party" and c.kind == "npc" and c.bravery < 0.35 and c.hp < c.max_hp * 0.35 \
                and self.rng.randint(1, 20) < 10:
            edge_cell = min(((x, y) for x in range(self.w) for y in range(self.h)
                             if min(x, y, self.w - 1 - x, self.h - 1 - y) == 0
                             and self.path_len(c, x, y) is not None),
                            key=lambda p: self.path_len(c, p[0], p[1]), default=None)
            if edge_cell:
                d = self.path_len(c, *edge_cell)
                if d is not None and d <= c.speed:
                    c.x, c.y = edge_cell
                    self.act_flee(c)
                    self.end_turn()
                    return
        if c.kind == "monster" and c.cr < 2 and c.hp < c.max_hp * MORALE_HP \
                and self.rng.randint(1, 20) < MORALE_DC:
            edge_cell = min(((x, y) for x in range(self.w) for y in range(self.h)
                             if min(x, y, self.w - 1 - x, self.h - 1 - y) == 0
                             and self.path_len(c, x, y) is not None),
                            key=lambda p: self.path_len(c, p[0], p[1]), default=None)
            if edge_cell:
                d = self.path_len(c, *edge_cell)
                if d is not None and d <= c.speed:
                    c.x, c.y = edge_cell
                    self.act_flee(c)
                    self.end_turn()
                    return
        t = min(foes, key=lambda u: self.dist(c, u))
        if c.side == "party" and c.kind == "npc" and c.bravery >= 0.55:
            pc_u = self.units.get("pc")
            if pc_u and not pc_u.down() and pc_u.hp < pc_u.max_hp * 0.65:
                threats = [u for u in foes if self.dist(u, pc_u) <= 2]
                if threats:
                    t = min(threats, key=lambda u: self.dist(u, pc_u))
        if c.range > 1:                                     # RANGED: keep distance, shoot
            if any(self.dist(c, u) <= 1 for u in foes):     # someone adjacent — kite away
                spot = self._kite(c, min(foes, key=lambda u: self.dist(c, u)))
                if spot:
                    c.x, c.y = spot
            elif self.dist(c, t) > c.range:                 # target out of range — approach
                spot = self._approach(c, t, c.range)
                if spot:
                    c.x, c.y = spot
        elif self.dist(c, t) > c.range:                     # melee: close in
            spot = self._approach(c, t, c.range)
            if spot:
                c.x, c.y = spot
        if self.dist(c, t) <= c.range:
            self.act_attack(c, t.id)
        self.end_turn()

    def _approach(self, c: Combatant, t: Combatant, stop: int):
        """Cell within move range that closes distance to t (stop if dist ≤ stop). None if blocked."""
        best, bd = None, self.dist(c, t)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                if not (dx or dy):
                    continue
                steps, x, y = 0, c.x, c.y
                while steps < c.speed:
                    nx, ny = x + dx, y + dy
                    if not (0 <= nx < self.w and 0 <= ny < self.h) \
                            or (nx, ny) in self.obstacles or self._occupied(nx, ny, ignore=c.id):
                        break
                    x, y, steps = nx, ny, steps + 1
                    nd = max(abs(x - t.x), abs(y - t.y))
                    if nd < bd:
                        best, bd = (x, y), nd
                    if nd <= stop:
                        break
        return best

    def _kite(self, c: Combatant, foe: Combatant):
        """Move away from foe (up to 3 cells), maximizing distance. None if trapped."""
        best, bd, lim = None, self.dist(c, foe), min(c.speed, 3)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                if not (dx or dy):
                    continue
                steps, x, y = 0, c.x, c.y
                while steps < lim:
                    nx, ny = x + dx, y + dy
                    if not (0 <= nx < self.w and 0 <= ny < self.h) \
                            or (nx, ny) in self.obstacles or self._occupied(nx, ny, ignore=c.id):
                        break
                    x, y, steps = nx, ny, steps + 1
                if steps:
                    nd = max(abs(x - foe.x), abs(y - foe.y))
                    if nd > bd:
                        best, bd = (x, y), nd
        return best

    def view(self) -> dict:
        cur = self.current()
        sentient_foes = any(u.side == "foes" and not u.down() and u.sentient for u in self.units.values())
        return {"w": self.w, "h": self.h, "obstacles": sorted(self.obstacles),
                "units": [u.view() for u in self.units.values()],
                "order": self.order, "turn": (cur.id if cur else None), "round": self.round,
                "moved": self.moved, "acted": self.acted,
                "sentient_foes": sentient_foes,
                "status": self.status(), "log": self.log[-14:]}
