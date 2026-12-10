# AI-DnD

[![CI](https://github.com/illaitar/ai-dnd/actions/workflows/ci.yml/badge.svg)](https://github.com/illaitar/ai-dnd/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776ab.svg)](https://www.python.org/)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Live Demo](https://img.shields.io/badge/demo-kleit.pserver.space-c9a24e.svg)](https://kleit.pserver.space)
[![License: MIT](https://img.shields.io/badge/license-MIT-6f9e72.svg)](LICENSE)

Russian-language AI-D&D game set in a living frontier town (**1,354 autonomous NPCs** with utility minds, affect loops, long-term memory, needs, and agendas). Each player gets an isolated world assembled from pre-generated pools; time is turn-based (**player action = world tick**).

- **Live demo:** [kleit.pserver.space](https://kleit.pserver.space)
- **Design contract:** The LLM parses freeform intent, speaks in character voices, and frames emergent stories. Deterministic Python code owns dice, budgets, inventories, world simulation, and grid combat, clamping every model proposal.
- **No offline fallbacks:** Missing or failing models surface honest errors (`503`/`502`), never fabricated content. Stubs exist only in `tests/`.

![Generated town maps](docs/assets/city_maps.png)

## Key Systems

- **Autonomous NPC Minds (`src/aidnd/mind/`, `src/aidnd/society/`):** utility-driven actions over 7 primitives, closed affect/appraisal loop, worldview-lensed event bus, two-speed relationship decay, proxemics, gossip propagation, and daily city routines.
- **Emergent Quests & Chronicle (`src/aidnd/server/play/engine/quests/`):** sifting lived world deeds into contracts, guild board & city incidents, first-person quest chronicle («Хроника»).
- **Procedural Town & Interiors (`src/aidnd/citygraph/`, `src/aidnd/worldgen/`):** Watabou-style town graph, baked day-cycle map palettes, interactive parchment building floorplans, and cyclic multi-room dungeons.
- **Tactical Combat & Drawn-Circle Magic (`src/aidnd/combat/`, `src/aidnd/magic/`):** BG-lite grid encounters, freeform glyph-circle spellcraft with real-time mana candle burn, grimoire mastery, and enchanting.
- **Items & Economy (`src/aidnd/items/`):** attribute derivation graph, inspection gates, spark-ladder crafting, durability, and affinity-aware NPC haggling.

## Quickstart

```bash
uv sync --dev
AIDND_OPEN_PLAY=1 uv run aidnd serve   # Web UI at http://127.0.0.1:8000
```

Configure an LLM profile via `AIDND_PROFILE`:
- `deepseek` — cloud OpenAI-compatible profile (reads key from `.secrets/deepseek.key` or `DEEPSEEK_API_KEY`)
- `local` — local Ollama instance
- `hybrid` — mixed cloud/local routing

## Testing & Linting

```bash
uv run ruff check src tests
uv run pytest -q
```

## Repository Layout

```text
src/aidnd/
  mind/        NPC utility core, affect/appraisal loop, memory, agendas, hybrid LLM agent
  society/     Needs, places, and daily city routines
  citygraph/   Procedural frontier town graph and SVG renderer
  worldgen/    Pools, population, enrichment, floorplans, and dungeon generation
  items/       Attribute derivation graph, crafting, inspection, durability
  combat/      BG-lite grid tactical combat and auto-resolve
  magic/       Drawn-circle spell grammar, budgets, and enchanting
  inference/   LLM client, profiles, structured outputs, and retry handling
  server/      FastAPI app, auth/sessions, game loop, handlers, and web UI
tests/         Unit and integration test suite (830+ tests)
scripts/       Offline pool generation, enrichment, benchmarking, and ops scripts
docs/          Canonical design documentation and specs
data/          Pre-generated world pools (worlds.db); runtime state (live.db) is gitignored
```

## Documentation

Start with **[docs/README.md](docs/README.md)** for cross-cutting principles and the full map:

- **Core:** [entities](docs/entities.md) · [game loop](docs/loop.md) · [locations](docs/locations.md) · [code structure](docs/structure.md)
- **NPCs & Simulation:** [NPC minds](docs/mind.md) · [affective brain](docs/brain.md) · [entity model](docs/npc-brain.md) · [sound & attention](docs/sound-attention.md) · [city simulation](docs/citysim.md) · [sim stitching](docs/sim-stitching.md) · [NPC geography](docs/geo.md)
- **Gameplay:** [combat](docs/combat.md) · [dungeons](docs/dungeons.md) · [magic](docs/magic.md) · [items & trade](docs/items.md) · [quests](docs/quests.md) · [journal](docs/journal.md)
- **World & Ops:** [world generation](docs/worldgen.md) · [service & replay](docs/service.md)
