# Circe GM

Circe is a local AI gamemaster prototype for Pathfinder 2e. Foundry VTT supplies the character sheet and applies supported mechanical actions. The Python bridge coordinates narration through Ollama, stores campaign memory in SQLite, exports notes to Obsidian, and can retrieve passages from local PDFs or request illustrations from ComfyUI.

Use [INSTALL.txt](INSTALL.txt) to set up a separate test installation, configure local paths, and check the bridge and Foundry connection. The project is still in development.

## Source layout

| Path | Responsibility |
| --- | --- |
| `Python/circe_bridge.py` | Loopback HTTP server, turn orchestration, narration, and dispatch |
| `Python/pf2e_foundry.py` | PF2e prompt guidance, Foundry payloads, character commands, and routing for HP and potion actions |
| `Python/campaign_memory.py` | SQLite campaign memory, selective recall, backups, and Obsidian exports |
| `Python/lore_library.py` | Local Pathfinder PDF indexing and retrieval |
| `Python/circe_art.py` | ComfyUI jobs and cached campaign artwork |
| `Foundry/circe-pf2e-gm/` | Foundry module for PF2e chat, actor data, and supported potion changes |
| `tests/` | Synthetic memory and adapter tests |

The bridge selects `PF2eFoundryAdapter` in Python. Its contract covers adapter identity and guidance, payload validation, character context and commands, mechanical replies, direct actions, and logging. Keep ruleset-specific behavior there so narration, campaign memory, PDF retrieval, and art can stay independent of the adapter.

SQLite holds authoritative campaign memory. Obsidian is an export view. Recent dialogue supplies scene context, exact names and aliases select relevant entities, and explicit recall searches bounded historical summaries. Foundry remains authoritative for actor state. PF2e prompt guidance does not implement deterministic rules validation.

## Development

From the repository root, run:

```powershell
python -m unittest discover -s tests -v
python -m compileall -q Python
node --check Foundry/circe-pf2e-gm/circe-gm.mjs
```

The Python tests use synthetic data and temporary databases. See [CONTRIBUTING.md](CONTRIBUTING.md) for compatibility checks, versioning, development snapshots, releases, and rollback. See [CHANGELOG.md](CHANGELOG.md) for the changes associated with each tag.

## Roadmap

- Persistent structured scene state, semantic retrieval, and full-scale memory load testing and consolidation
- Illustration quality and character identity consistency
- Deterministic PF2e action validation with Foundry
- World clock and simulation for NPCs, settlements, factions, economies, and events
- Public release preparation, licensing review, and an installer
