# Freeform Craft via Constrained LLM — Implementation Plan (Variant C)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the held regex-combine with a unified freeform craft loop — *Propose · Ground · Compute · Freeze* — where the LLM parses intent and mints a novel node, but code owns every number and the result freezes into a per-world graph overlay for deterministic reuse.

**Architecture:** One entry (`_do_craft`) handles all craft. A deterministic fast-path resolves known/previously-minted nodes with **no LLM**. On a genuine miss, a constrained craft-parser LLM call turns freeform text + the bag's items (grounded vocabulary) into a structured plan `{inputs, process, target|NOVEL, novel_spec}`. Code lints the plan against the graph, computes attributes via the existing `node_attrs` formula (never the LLM), mints a novel node into a per-world overlay (`live.db`, append-only, content-addressed), and materialises it through the existing spark ladder. Next time, that combo is a fast-path hit.

**Tech Stack:** Python, SQLite (`WorldStore`), Ollama/OpenAI-compat via `httpx` (`ModelManager`), pytest. No new dependencies.

## Global Constraints

- **Code owns dice, inventory, and attributes.** The LLM only parses intent, picks structure (from/process/treatments), and names/describes. Its text never becomes a stat. (Dwarf-Fortress law: composite attributes are *computed*, never blended by the generator.)
- **No runtime LLM fallback.** `LLMUnavailable`/`LLMBadOutput` propagate to the existing FastAPI handlers (`app.py:47/55` → 503/502). Unparseable-but-reachable output → `None` → an honest "не пойму, что смастерить" narration. Never a canned stub result.
- **No mechanical gates.** A nonsensical/destructive/absurd craft still happens: it fails *in fiction* via the `waste`/`crude` spark bands (dice we already own), never via an LLM refusal or a hard block.
- **No hardcoded gameplay numbers in the play layer.** New tunables (`craft_reask`, `craft_novel_name_max`) go in `PB` (`session/config.py`). Pure `aidnd.items` modules may own their own structural constants (mint prefix, hash length) — the `convo.py` exception.
- **No Claude co-author** on commits. **Deploy** the finished green increment to prod.
- **Promotion (discovery → shared canon) is out of scope** — that is sub-project 2. The content-addressed key is world-agnostic so cross-world aggregation stays possible later.

---

## File Structure

**Create:**
- `src/aidnd/items/mint.py` — pure overlay/mint helpers: `mint_key`, `novel_node`, `lint_node`, `merged_graph`. No server deps.
- `src/aidnd/server/play/mechanics/craft_parser.py` — the constrained LLM parser: `parse_craft`, `_craft_sys_prompt`, `_normalize_plan`.
- `tests/items/test_mint.py`, `tests/play/test_craft_parser.py`.

**Modify:**
- `src/aidnd/worldgen/store.py` — add `minted_nodes` table + `mint_node`/`minted_nodes` methods; add table to `destroy_world`.
- `src/aidnd/items/graph.py:110` — `node_item` already takes `graph=`; no change. (Confirm only.)
- `src/aidnd/server/play/mechanics/items.py` — thread `graph=` into `_put_graph_item`; add `_craft_graph`/`_overlay`; **rewrite** `_do_craft` as the unified pipeline; **delete** `_COMBINE_KW`, `_put_combine_item`, `_do_combine` (all uncommitted).
- `src/aidnd/server/play/engine/session/config.py` — add `craft_reask`, `craft_novel_name_max` to `PB`.
- `tests/play/test_craft.py` — rewrite `test_novel_combine_forges_an_exploding_arrow` to drive the parser path; keep the rest.

**Untouched (consumed as-is):** `_craft_band`, `_flaw_attrs`, `_mw_attrs`, `_pc_luck`, `_pc_inspiration`, `_PC_CAP`, `_PROC_STATION`, `STATION_HINTS/RU`, `_pool_add_new`, `_gt_add`, `arbiter.py`, `freeform.py:324` (still calls `_do_craft(detail, out)`).

---

### Data model

**`minted_nodes` table** (per-world overlay, in `live.db`):
```sql
CREATE TABLE IF NOT EXISTS minted_nodes (
  world_id INTEGER, node_id TEXT, data TEXT,
  PRIMARY KEY (world_id, node_id)
);
```
`data` = `json.dumps(node)` where a node matches the itemgraph shape:
`{"name": str, "kind": str, "form": str, "from": [node_id], "process": proc_id, "treatments": [node_id]}`.

**Content-addressed node id** (`mint.mint_key`): `"mint:" + sha1("//".join(sorted(inputs) + [process] + sorted(treatments)))[:12]`. Structural and order-independent — the same combine always yields the same id, so re-crafting reuses the frozen node.

**Craft plan** (parser output, names not ids — ids resolved during Ground):
```json
{"inputs": ["стрела","пороховой заряд"], "process": "привязать", "target": "NOVEL",
 "novel": {"from": "стрела", "treatments": ["пороховой заряд"],
           "name": "пороховая стрела", "blurb": "стрела с зарядом у наконечника"}}
```

---

## Task 1: Per-world minted-node overlay in the store

**Files:**
- Modify: `src/aidnd/worldgen/store.py` (schema block ~30-70; `destroy_world` ~152-164)
- Test: `tests/items/test_mint_store.py` (create)

**Interfaces:**
- Produces: `WorldStore.mint_node(world_id: int, node_id: str, data: dict) -> bool` (True if newly inserted; idempotent via `INSERT OR IGNORE`), `WorldStore.minted_nodes(world_id: int) -> dict[str, dict]`.

- [ ] **Step 1: Write the failing test**
```python
# tests/items/test_mint_store.py
import os, tempfile
from aidnd.worldgen import WorldStore

def _db():
    return WorldStore(os.path.join(tempfile.mkdtemp(), "live.db"))

def test_mint_node_persists_and_is_idempotent():
    s = _db()
    node = {"name": "пороховая стрела", "kind": "weapon", "form": "стрела",
            "from": ["стрела"], "process": "привязать", "treatments": ["пороховой заряд"]}
    assert s.mint_node(1, "mint:abc123", node) is True          # newly minted
    assert s.mint_node(1, "mint:abc123", {"name": "OTHER"}) is False  # immutable: keeps first
    assert s.minted_nodes(1)["mint:abc123"]["name"] == "пороховая стрела"
    assert s.minted_nodes(2) == {}                               # per-world isolation

def test_destroy_world_clears_minted_nodes():
    s = _db()
    s.mint_node(1, "mint:x", {"name": "n"})
    s.destroy_world(1)
    assert s.minted_nodes(1) == {}
```

- [ ] **Step 2: Run it, confirm it fails** — `uv run pytest tests/items/test_mint_store.py -q` → FAIL (`mint_node` missing).

- [ ] **Step 3: Implement.** In `WorldStore.__init__`'s schema block add the `minted_nodes` CREATE TABLE. Add methods near `save_item`/`get_item` (store.py ~296):
```python
def mint_node(self, world_id, node_id, data):
    cur = self._c.execute(
        "INSERT OR IGNORE INTO minted_nodes (world_id, node_id, data) VALUES (?,?,?)",
        (world_id, node_id, json.dumps(data, ensure_ascii=False)))
    self._c.commit()
    return cur.rowcount > 0

def minted_nodes(self, world_id):
    rows = self._c.execute(
        "SELECT node_id, data FROM minted_nodes WHERE world_id=?", (world_id,)).fetchall()
    return {nid: json.loads(d) for nid, d in rows}
```
Add `"minted_nodes"` to the tuple deleted in `destroy_world` (store.py ~161).

- [ ] **Step 4: Run tests** — `uv run pytest tests/items/test_mint_store.py -q` → PASS.

- [ ] **Step 5: Commit** — `git add src/aidnd/worldgen/store.py tests/items/test_mint_store.py && git commit -m "feat(items): per-world minted-node overlay in the store"`

---

## Task 2: Pure mint helpers (`aidnd/items/mint.py`)

**Files:**
- Create: `src/aidnd/items/mint.py`, `tests/items/test_mint.py`

**Interfaces:**
- Consumes: `graph.node_attrs`, `graph.node_form` (both accept `graph=`).
- Produces:
  - `mint_key(inputs: list[str], process: str, treatments: list[str] | None = None) -> str`
  - `merged_graph(base: dict, overlay: dict) -> dict` — `{**base, "nodes": {**base["nodes"], **overlay}}`
  - `novel_node(spec: dict, graph: dict) -> dict` — builds the node dict; `kind`/`form` inherited from `spec["from"]`'s node.
  - `lint_node(spec: dict, graph: dict) -> tuple[bool, str]` — `(ok, reason)`.

- [ ] **Step 1: Write the failing tests**
```python
# tests/items/test_mint.py
from aidnd.items.mint import mint_key, merged_graph, novel_node, lint_node

GRAPH = {"materials": {"железо": {"твёрдость": 40}},
         "processes": {"привязать": {}, "ковка": {"острота": 10}},
         "nodes": {"стрела": {"name": "стрела", "kind": "weapon", "form": "стрела",
                              "from": ["железо"], "process": "ковка"},
                   "пороховой заряд": {"name": "пороховой заряд", "kind": "component",
                              "form": "заряд", "from": ["железо"], "process": "ковка"}}}

def test_mint_key_is_structural_and_order_independent():
    a = mint_key(["стрела", "пороховой заряд"], "привязать")
    b = mint_key(["пороховой заряд", "стрела"], "привязать")
    assert a == b and a.startswith("mint:") and len(a) == len("mint:") + 12
    assert mint_key(["стрела"], "ковка") != a               # different structure → different id

def test_novel_node_inherits_kind_and_form_from_primary():
    spec = {"from": "стрела", "treatments": ["пороховой заряд"], "process": "привязать",
            "name": "пороховая стрела"}
    n = novel_node(spec, GRAPH)
    assert n["kind"] == "weapon" and n["form"] == "стрела"    # from «стрела»
    assert n["from"] == ["стрела"] and n["treatments"] == ["пороховой заряд"]
    assert n["name"] == "пороховая стрела"

def test_lint_rejects_unreal_refs_and_accepts_valid():
    good = {"from": "стрела", "treatments": ["пороховой заряд"], "process": "привязать",
            "name": "пороховая стрела"}
    assert lint_node(good, GRAPH)[0] is True
    assert lint_node({**good, "from": "звездолёт"}, GRAPH)[0] is False    # unreal from
    assert lint_node({**good, "process": "телепортация"}, GRAPH)[0] is False  # unreal process
    assert lint_node({**good, "name": ""}, GRAPH)[0] is False             # empty name

def test_merged_graph_overlays_nodes_without_mutating_base():
    over = {"mint:x": {"name": "n", "kind": "misc", "form": "", "from": ["стрела"],
                       "process": "привязать"}}
    g = merged_graph(GRAPH, over)
    assert "mint:x" in g["nodes"] and "mint:x" not in GRAPH["nodes"]      # base untouched
```

- [ ] **Step 2: Run, confirm fail** — `uv run pytest tests/items/test_mint.py -q` → FAIL (module missing).

- [ ] **Step 3: Implement `src/aidnd/items/mint.py`**
```python
"""Per-world novel-node minting: content-addressed ids, overlay merge, node lint.
Pure — no server/store deps. Owns its own structural constants (convo.py exception)."""
import hashlib
from .graph import node_attrs, node_form, item_graph

_PREFIX = "mint:"
_HASHLEN = 12
_NAME_MAX = 40  # structural ceiling; the play layer's PB may narrow it

def mint_key(inputs, process, treatments=None):
    parts = sorted(inputs) + [process] + sorted(treatments or [])
    return _PREFIX + hashlib.sha1("//".join(parts).encode("utf-8")).hexdigest()[:_HASHLEN]

def merged_graph(base, overlay):
    return {**base, "nodes": {**base["nodes"], **overlay}}

def novel_node(spec, graph):
    src = graph["nodes"].get(spec["from"]) or graph["materials"].get(spec["from"]) or {}
    return {"name": spec["name"], "kind": src.get("kind", "misc"),
            "form": node_form(spec["from"], graph), "from": [spec["from"]],
            "process": spec["process"], "treatments": list(spec.get("treatments", []))}

def lint_node(spec, graph):
    nodes, mats, procs = graph["nodes"], graph["materials"], graph["processes"]
    def _real(nid): return nid in nodes or nid in mats
    if not (spec.get("name") or "").strip():             return (False, "пустое имя")
    if len(spec["name"]) > _NAME_MAX:                    return (False, "имя слишком длинное")
    if not _real(spec.get("from", "")):                  return (False, f"нет узла: {spec.get('from')}")
    if spec.get("process") not in procs:                 return (False, f"нет процесса: {spec.get('process')}")
    for t in spec.get("treatments", []):
        if not _real(t):                                 return (False, f"нет узла: {t}")
    node = novel_node(spec, graph)
    g = merged_graph(graph, {"__lint__": node})
    try:
        node_attrs("__lint__", g)                        # must compute (cycle-/ref-safe)
    except (ValueError, KeyError) as e:
        return (False, f"атрибуты не вычислимы: {e}")
    return (True, "")
```

- [ ] **Step 4: Run tests** — `uv run pytest tests/items/test_mint.py -q` → PASS.

- [ ] **Step 5: Commit** — `git add src/aidnd/items/mint.py tests/items/test_mint.py && git commit -m "feat(items): pure mint helpers — content-addressed id, overlay merge, node lint"`

---

## Task 3: Thread `graph=` through `_put_graph_item`

**Files:**
- Modify: `src/aidnd/server/play/mechanics/items.py:183` (`_put_graph_item`)
- Test: `tests/play/test_craft.py` (add one case)

**Interfaces:**
- Produces: `_put_graph_item(node_id, quality="plain", *, flaw=False, masterwork=False, holder="pc", seed=None, graph=None) -> str` — materialises a node from the given (merged) graph, so overlay-minted nodes can be forged.

- [ ] **Step 1: Write the failing test** (append to `tests/play/test_craft.py`)
```python
def test_put_graph_item_materializes_from_overlay(world):
    from aidnd.items import derive_effects
    from aidnd.items.mint import merged_graph, novel_node
    from aidnd.items.graph import item_graph
    from aidnd.server.play.engine.session.persist import _store
    from aidnd.server.play.mechanics.items import _put_graph_item

    spec = {"from": "стрела", "treatments": ["пороховой заряд"],
            "process": "привязать", "name": "пороховая стрела"}
    g = merged_graph(item_graph(), {"mint:test": novel_node(spec, item_graph())})
    it = _store().get_item(_put_graph_item("mint:test", "plain", graph=g))
    assert it["attrs"] and it["form"] == "стрела"                 # forged from the overlay node
    assert it["worth"] == derive_effects(it)["worth"]
```

- [ ] **Step 2: Run, confirm fail** — `uv run pytest tests/play/test_craft.py::test_put_graph_item_materializes_from_overlay -q` → FAIL (`graph=` unexpected).

- [ ] **Step 3: Implement.** Add `graph=None` to the signature; pass it to `node_item`:
```python
def _put_graph_item(node_id, quality="plain", *, flaw=False, masterwork=False,
                    holder="pc", seed=None, graph=None):
    it = item_normalize(node_item(node_id, quality, graph))   # was node_item(node_id, quality)
    ...  # rest unchanged
```

- [ ] **Step 4: Run tests** — full craft suite `uv run pytest tests/play/test_craft.py -q` → PASS (existing cases pass `graph=None`).

- [ ] **Step 5: Commit** — `git add src/aidnd/server/play/mechanics/items.py tests/play/test_craft.py && git commit -m "feat(items): _put_graph_item accepts an injected graph (overlay materialisation)"`

---

## Task 4: The constrained craft-parser

**Files:**
- Create: `src/aidnd/server/play/mechanics/craft_parser.py`, `tests/play/test_craft_parser.py`

**Interfaces:**
- Consumes: `_model()` (`engine/core.py:205`) → `ModelManager.call(role, messages, options=)`.
- Produces:
  - `parse_craft(text, bag_names, processes, station, *, call=None) -> dict | None` — returns a normalized plan or `None` (unparseable = graceful non-understanding). `call` is injectable for tests; defaults to `_model().call`.
  - `_craft_sys_prompt(bag_names, processes, station) -> str`

**Design notes:** Copy `arbiter.resolve`'s shape (`arbiter.py:135`): system prompt + user text → `call("narrator", …, options={"temperature":0.2})` → slice `content` on the first/last brace → `json.loads` → normalize. The schema is **shallow** (names + short strings) and the prompt tells the model to *reason briefly first, then emit one JSON object* — avoiding the format-forces-early-commit reasoning collapse. `LLMUnavailable` is NOT caught (propagates to the 503 handler).

- [ ] **Step 1: Write the failing tests**
```python
# tests/play/test_craft_parser.py
from aidnd.server.play.mechanics.craft_parser import parse_craft, _craft_sys_prompt

def test_prompt_grounds_in_bag_and_processes():
    p = _craft_sys_prompt(["стрела", "пороховой заряд"], ["привязать", "ковка"], "anvil")
    assert "стрела" in p and "пороховой заряд" in p       # grounded vocabulary
    assert "привязать" in p                               # allowed processes
    assert "JSON" in p or "json" in p                     # instructed to emit one object

def test_parse_normalizes_a_novel_plan():
    canned = {"content": '''thinking... then:
      {"inputs":["стрела","пороховой заряд"],"process":"привязать","target":"NOVEL",
       "novel":{"from":"стрела","treatments":["пороховой заряд"],
                "name":"пороховая стрела","blurb":"с зарядом"}}''', "tool_calls": []}
    plan = parse_craft("привяжи заряд к стреле", ["стрела", "пороховой заряд"],
                       ["привязать"], "anvil", call=lambda *a, **k: canned)
    assert plan["target"] == "NOVEL"
    assert plan["inputs"] == ["стрела", "пороховой заряд"]
    assert plan["novel"]["from"] == "стрела"

def test_parse_returns_none_on_garbage():
    plan = parse_craft("x", [], [], None, call=lambda *a, **k: {"content": "нет.", "tool_calls": []})
    assert plan is None                                   # graceful non-understanding, not a stub
```

- [ ] **Step 2: Run, confirm fail** — `uv run pytest tests/play/test_craft_parser.py -q` → FAIL (module missing).

- [ ] **Step 3: Implement `craft_parser.py`**
```python
"""Freeform craft intent → structured plan, grounded in the bag + the graph's processes.
Copies arbiter.resolve's shape. LLM parses/names only; code owns every number downstream."""
import json

def _craft_sys_prompt(bag_names, processes, station):
    bag = ", ".join(f"«{n}»" for n in bag_names) or "(пусто)"
    procs = ", ".join(processes)
    here = f"Ты у станции: {station}." if station else "Станции рядом нет."
    return (
        "Ты — мастеровой разум. Игрок описывает, что хочет смастерить из вещей в сумке.\n"
        f"ВЕЩИ В СУМКЕ (используй ТОЛЬКО их как входы): {bag}\n"
        f"ДОСТУПНЫЕ ПРОЦЕССЫ (выбери один): {procs}\n"
        f"{here}\n"
        "Сначала коротко подумай словами, ЗАТЕМ выведи РОВНО ОДИН JSON-объект:\n"
        '{"inputs":[имена вещей], "process":имя, "target":имя-известной-вещи-или-\"NOVEL\", '
        '"novel":{"from":главная-вещь, "treatments":[остальные], "name":краткое-имя, "blurb":описание}}\n'
        "Если получается известная вещь — target=её имя, novel опусти. "
        "Если получается НЕЧТО НОВОЕ — target=\"NOVEL\" и заполни novel. "
        "Не придумывай вещи, которых нет в сумке."
    )

def _normalize_plan(raw):
    if not isinstance(raw, dict) or not raw.get("inputs") or not raw.get("process"):
        return None
    plan = {"inputs": [str(x) for x in raw["inputs"]],
            "process": str(raw["process"]),
            "target": str(raw.get("target") or "NOVEL")}
    nv = raw.get("novel") or {}
    if plan["target"] == "NOVEL" or nv:
        plan["novel"] = {"from": str(nv.get("from", "")),
                         "treatments": [str(x) for x in nv.get("treatments", [])],
                         "process": plan["process"],
                         "name": str(nv.get("name", "")).strip(),
                         "blurb": str(nv.get("blurb", "")).strip()}
    return plan

def parse_craft(text, bag_names, processes, station, *, call=None):
    if call is None:
        from aidnd.server.play.engine.core import _model
        call = _model().call
    resp = call("narrator",
                [{"role": "system", "content": _craft_sys_prompt(bag_names, processes, station)},
                 {"role": "user", "content": f"ЗАМЫСЕЛ ИГРОКА: «{text}»"}],
                options={"temperature": 0.2})
    t = (resp.get("content") or "").strip()
    try:
        raw = json.loads(t[t.find("{"): t.rfind("}") + 1])
    except (json.JSONDecodeError, ValueError):
        return None
    return _normalize_plan(raw)
```

- [ ] **Step 4: Run tests** — `uv run pytest tests/play/test_craft_parser.py -q` → PASS.

- [ ] **Step 5: Commit** — `git add src/aidnd/server/play/mechanics/craft_parser.py tests/play/test_craft_parser.py && git commit -m "feat(craft): constrained craft-parser — freeform intent → grounded structured plan"`

---

## Task 5: Rewrite `_do_craft` as the unified pipeline; delete the regex-combine

**Files:**
- Modify: `src/aidnd/server/play/mechanics/items.py` — rewrite `_do_craft` (~278); add `_overlay`/`_craft_graph`; **delete** `_COMBINE_KW` (207), `_put_combine_item` (215), `_do_combine` (236).
- Modify: `tests/play/test_craft.py` — rewrite `test_novel_combine_forges_an_exploding_arrow`.

**Interfaces:**
- Consumes: Task 1 store methods, Task 2 `mint.*`, Task 3 `_put_graph_item(graph=)`, Task 4 `parse_craft`.
- Produces: `_do_craft(detail, out)` unchanged signature (still called from `freeform.py:324`).

**Pipeline (inside `_do_craft`):**
1. `g = _craft_graph()` = `merged_graph(item_graph(), _store().minted_nodes(_wid()))`.
2. **Fast-path (no LLM):** `want = node_lookup(detail, g)`; if it resolves to a craftable node (`g["nodes"][want]` with a `from`) → run the **known-target craft** (the current committed body, threading `g` into `node_attrs`/`_put_graph_item`). Return.
3. **Propose:** `bag = _store().inventory(_wid(), "pc")`; `plan = parse_craft(detail, [names], list(g["processes"]), _S.get("inside") and station)`. If `None` → narrate `"Не пойму, что смастерить — назови вещь или что с чем соединить."`, return.
4. **Ground/lint** (bounded reask ≤ `PB["craft_reask"]`): resolve each `plan["inputs"]` name via `node_lookup(name, g)` and confirm it is held (count/dup-gated — reuse the matched-list logic from the committed body). Resolve `plan["process"]` (must be in `g["processes"]`). If `target != "NOVEL"` → treat as known-target with `want = node_lookup(target, g)`. If `NOVEL` → build `spec` (resolve `from`/`treatments` to ids), `ok, why = lint_node(spec, g)`. On any failure, reask once with `why` appended to the text; then narrate non-understanding.
5. **Compute + Freeze (NOVEL):** `node_id = mint_key(input_ids, process, treatment_ids)`; `_store().mint_node(_wid(), node_id, novel_node(spec, g))`; `g2 = merged_graph(g, {node_id: node})`; spark ladder over `input_ids` with `node_attrs(i, g2)`; band → `waste`: drop inputs + narrate loss; else `_put_graph_item(node_id, band, flaw=(band=="crude"), masterwork=(band=="exquisite"), graph=g2)`, consume inputs, `_pool_add_new`, narrate `f"Ты соединяешь: {name} — вышло нечто новое."`.

Reuse verbatim: `_craft_band`, `_flaw_attrs`/`_mw_attrs` (inside `_put_graph_item`), the spark formula, `_gt_add(PB["craft_time"])`, `_PROC_STATION` station gate, input consumption "only after the item exists" (no robbery).

- [ ] **Step 1: Rewrite the exploding-arrow test to drive the parser path**
```python
def test_novel_combine_forges_an_exploding_arrow(world, monkeypatch):
    from aidnd.items import derive_effects
    from aidnd.server.play.engine.session.persist import _store
    from aidnd.server.play.engine.session.state import _wid
    from aidnd.server.play.mechanics import items as I
    from aidnd.server.play.mechanics.items import _do_craft, _put_graph_item

    _put_graph_item("стрела", "plain"); _put_graph_item("пороховой заряд", "plain")
    monkeypatch.setattr(I, "parse_craft", lambda *a, **k: {          # canned parser plan
        "inputs": ["стрела", "пороховой заряд"], "process": "привязать", "target": "NOVEL",
        "novel": {"from": "стрела", "treatments": ["пороховой заряд"], "process": "привязать",
                  "name": "пороховая стрела", "blurb": "с зарядом"}})
    monkeypatch.setattr(I, "_craft_band", lambda s: "plain")         # deterministic band
    out = {"narr": []}
    _do_craft("привяжи пороховой заряд к стреле", out)
    after = [_store().get_item(r["item_id"]) for r in _store().inventory(_wid(), "pc")]
    names = [it["name"] for it in after if it]
    assert "стрела" not in names and "пороховой заряд" not in names   # inputs consumed
    made = next(it for it in after if it and it.get("form") == "стрела" and it.get("attrs"))
    assert [m for m in derive_effects(made)["mods"] if m["target"] == "special:взрыв"]  # explodes
    assert any(k.startswith("mint:") for k in _store().minted_nodes(_wid()))            # node frozen

def test_second_identical_craft_reuses_the_frozen_node(world, monkeypatch):
    # same combine twice → same mint_key, overlay does not grow
    ...  # (assert len(minted_nodes) stays 1 after two crafts)

def test_fast_path_skips_the_parser(world, monkeypatch):
    from aidnd.server.play.mechanics import items as I
    from aidnd.server.play.mechanics.items import _do_craft, _put_item
    called = {"n": 0}
    monkeypatch.setattr(I, "parse_craft", lambda *a, **k: called.__setitem__("n", called["n"] + 1))
    _put_item("t|масло", "масло", "material", holder="pc"); I._S["inside"] = "b0"
    _do_craft("склянка масла", {"narr": []})
    assert called["n"] == 0                                          # known node → no LLM
```

- [ ] **Step 2: Run, confirm fail** — `uv run pytest tests/play/test_craft.py -q` → FAIL (`parse_craft`/mint not wired; `_do_combine` gone).

- [ ] **Step 3: Implement** — rewrite `_do_craft` per the pipeline above; add `from aidnd.items.mint import mint_key, merged_graph, novel_node, lint_node` and `from aidnd.server.play.mechanics.craft_parser import parse_craft`; add `_overlay`/`_craft_graph`; delete `_COMBINE_KW`, `_put_combine_item`, `_do_combine`. (Import `parse_craft` at module scope so the monkeypatch target `items.parse_craft` exists.)

- [ ] **Step 4: Run tests** — `uv run pytest tests/play/test_craft.py tests/combat/test_npc_gear.py -q` → PASS. Then full suite `uv run pytest tests -q`.

- [ ] **Step 5: Commit** — `git add -A src/aidnd/server/play/mechanics/ tests/play/test_craft.py && git commit -m "feat(craft): unified Propose·Ground·Compute·Freeze pipeline; retire regex-combine"`

---

## Task 6: PB tunables, live verify, deploy

**Files:**
- Modify: `src/aidnd/server/play/engine/session/config.py` (PB, ~174-185)

**Interfaces:**
- Produces: `PB["craft_reask"] = 1`, `PB["craft_novel_name_max"] = 40`.

- [ ] **Step 1: Add tunables** to `PB` with a comment; wire `craft_reask` into `_do_craft`'s reask loop and `craft_novel_name_max` into the lint call (pass it to `lint_node` or clamp in `_do_craft`).

- [ ] **Step 2: Run the full suite** — `uv run pytest /Users/nik/Desktop/dnd-ai/tests -q` → all green (target ≥ 344: prior 342 + new cases, minus removed combine test replaced).

- [ ] **Step 3: Live LLM verify** (per the "verify with a live LLM" rule for craft): start the app, log in to a world, hold two items, `/act` a freeform combine ("привяжи пороховой заряд к стреле") and a fuzzy single craft ("сделай нож из железа"); confirm a node mints, the item forges with computed attrs, and a repeat reuses the frozen node. Capture the `/api/play/act` response.

- [ ] **Step 4: Deploy** — invoke the `/deploy` skill (commit without Claude co-author, push origin main, git-reset + restart `aidnd` on the VPS, verify active; `/play`→303, `/`→200).

- [ ] **Step 5: Commit** (folded into deploy) — `git commit -m "feat(craft): PB tunables for freeform craft (reask, novel name cap)"`

---

## Self-Review

- **Spec coverage:** fast-path (T5.2), Propose (T4), Ground/lint (T2+T5.4), Compute (T5.5 via `node_attrs`), Freeze (T1+T5.5), unify single+combine (T5.2/T5.4), retire regex (T5.3). ✔
- **Constraints:** LLM never writes a number (T5 computes via `node_attrs`); no fallback (`parse_craft` returns None→narration, `LLMUnavailable` propagates); no gates (waste band); tunables in PB (T6). ✔
- **Type consistency:** `parse_craft` returns names; ids resolved in Ground via `node_lookup(…, g)`. `_put_graph_item`/`node_item`/`node_attrs`/`node_lookup` all take `graph=` — merged graph threaded consistently. `mint_key` inputs are resolved node **ids**, not raw names (resolve before hashing, so the key is stable across phrasings). ✔
- **Open risk (flag for task reviewer):** the fast-path uses `node_lookup(detail, g)` — if a player's freeform combine phrase happens to token-match a known node name, it could wrongly take the known-target path instead of the parser. Mitigation: only take the fast-path when the resolved node needs inputs the player actually holds; otherwise fall to the parser. Reviewer should confirm this guard.

## Execution Handoff

**Two options:**
1. **Subagent-Driven (recommended)** — fresh implementer subagent per task, task review (spec + quality) between tasks, broad review at the end. Tasks are cleanly independent (store → pure helpers → thread param → parser → wire → tunables).
2. **Inline Execution** — batch with checkpoints in this session.
