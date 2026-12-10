# AI-DnD

Russian-language AI-D&D game set in a living frontier town (**~1,354 NPCs** with minds, affect loops, memory, needs, and long-term agendas). Each user gets an isolated world assembled from pre-generated pools; time is turn-based (**player action = world tick**).

The LLM parses intent, resolves ambiguity, speaks in character voices, and arbitrates freeform play. Deterministic code owns dice, budgets, inventories, world simulation, and tactical combat, clamping every model proposal.

> **LLM-required architecture.** There are no offline fallbacks: missing or failing models surface honest errors (`503`/`502`), never fabricated content. Stubs exist only in `tests/`.

![Generated town maps](docs/assets/city_maps.png)

## Quickstart

```bash
uv sync
AIDND_OPEN_PLAY=1 uv run aidnd serve   # Web UI at http://127.0.0.1:8000
```

Configure an LLM profile via `AIDND_PROFILE`:
- `deepseek` (default cloud profile; reads key from `.secrets/deepseek.key` or `DEEPSEEK_API_KEY`)
- `local` (local Ollama instance)
- `hybrid` (mixed cloud/local routing)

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
tests/         Unit and integration test suite (800+ tests)
scripts/       Offline pool generation, enrichment, benchmarking, and ops scripts
docs/          Canonical design documentation and specs
data/          Pre-generated world pools (worlds.db); runtime state (live.db) is gitignored
```

## Documentation

Start with **[docs/README.md](docs/README.md)** for core principles and the full map:

- **Core:** [entities](docs/entities.md) · [game loop](docs/loop.md) · [locations](docs/locations.md) · [code structure](docs/structure.md)
- **NPCs & Simulation:** [NPC minds](docs/mind.md) · [affective brain](docs/brain.md) · [entity model](docs/npc-brain.md) · [sound & attention](docs/sound-attention.md) · [city simulation](docs/citysim.md) · [sim stitching](docs/sim-stitching.md) · [NPC geography](docs/geo.md)
- **Gameplay:** [combat](docs/combat.md) · [dungeons](docs/dungeons.md) · [magic](docs/magic.md) · [items & trade](docs/items.md) · [quests](docs/quests.md) · [journal](docs/journal.md)
- **World & Ops:** [world generation](docs/worldgen.md) · [service & replay](docs/service.md)
