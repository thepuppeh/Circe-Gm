# Circe GM

Circe is a local AI gamemaster prototype for Pathfinder 2e. Foundry VTT supplies the character sheet and applies supported mechanical actions. The Python bridge coordinates narration through Ollama, stores campaign memory in SQLite, exports notes to Obsidian, and can retrieve passages from local PDFs or request illustrations from ComfyUI.

Use [INSTALL.txt](INSTALL.txt) to set up a separate test installation, configure local paths, and check the bridge and Foundry connection. The project is still in development.

## Source layout

| Path | Responsibility |
| --- | --- |
| `Python/circe_bridge.py` | Loopback HTTP server, turn orchestration, narration, and dispatch |
| `Python/pf2e_foundry.py` | PF2e prompt guidance, Foundry payloads, character commands, and routing for HP and potion actions |
| `Python/campaign_memory.py` | SQLite campaign memory, selective recall, backups, and Obsidian exports |
| `Python/memory_evidence.py` | Source validation, extraction JSON recovery, and SQLite evidence records |
| `Python/lore_library.py` | Local Pathfinder PDF indexing and retrieval |
| `Python/circe_art.py` | ComfyUI jobs and cached campaign artwork |
| `Foundry/circe-pf2e-gm/` | Foundry module for PF2e chat, actor data, and supported potion changes |
| `tests/` | Synthetic memory and adapter tests |

The bridge selects `PF2eFoundryAdapter` in Python. Its contract covers adapter identity and guidance, payload validation, character context and commands, mechanical replies, direct actions, and logging. Keep ruleset-specific behavior there so narration, campaign memory, PDF retrieval, and art can stay independent of the adapter.

SQLite holds authoritative campaign memory. Obsidian is an export view. Recent dialogue supplies scene context, exact names and aliases select relevant entities, and explicit recall searches bounded historical summaries. Foundry remains authoritative for actor state. PF2e prompt guidance does not implement deterministic rules validation.

## Memory retrieval

The bridge uses the current utterance and recent scene to choose sources without a generative routing call. Ordinary turns use scene dialogue, relevant campaign facts, and a compact live Foundry snapshot. Recollection can also search past event summaries. Explicit rules and published-lore requests can search the local PDF index, as can travel to a new named destination. Published PDF results stay separate from campaign events.

| Command | Source |
| --- | --- |
| `(character)`, `(character Glass Fox)` | Campaign NPCs from the current scene or a supplied name, alias, or description. With no scene NPC, the bare command can display the live sheet. |
| `(location)`, `(location Silver Gate)` | Known scene locations or a requested location. |
| `(history)`, `(history siege)`, `(history) siege` | Recent developments or a focused recollection with relevant campaign facts. |
| `(pdf)`, `(pdf saving throws)` | Published PDF passages. The bare command can reuse a recent published-reference topic or display PDF status. |
| `(sheet)`, `(character sheet)` | Live Foundry sheet summary. |

`(recall NAME)`, `(memory status)`, `(memory route)`, `(pdf status)`, and `(pdf search TOPIC)` remain available. Retrieval commands return results directly. `(memory route)` reports selected sources, scores, elapsed milliseconds, context characters, and the embedding request status when applicable. Scores are comparable only within their source.

Recollection groups relevant campaign facts and distinct developments and suppresses repetitive greetings when more substantive memories are available. New memories distinguish witnessed developments from attributed NPC claims. Older summaries remain readable with their original wording and may lack provenance.

For pronouns and references such as “there,” the bridge prefers an explicit name or a uniquely supported recent antecedent. Recorded pronouns or gender can disambiguate NPCs. When several candidates remain plausible, the bridge leaves the reference unresolved. An explicit naming link can consolidate a short name and a full name in the same campaign. Prefix similarity alone is insufficient, and conflicting identity facts block automatic consolidation. The original record is retained in SQLite's merge audit. For a known duplicate lacking naming evidence, use `(merge npc OLD into CANONICAL)` after checking both records.

History search uses a campaign-scoped SQLite keyword index and can match established profiles as well as event summaries. To enable hybrid search, set `CIRCE_EMBED_MODEL` to a model already installed in local Ollama. The bridge caches event and profile vectors in SQLite by model and refreshes a vector when its source changes. Keyword search continues if embeddings are unavailable. Semantic coverage is bounded to selected profiles and recent, keyword-matched, or previously cached events, so the first lookup in a large campaign may have limited coverage. [Ollama embedding API](https://docs.ollama.com/api/embed)

PDF searches prioritize passage coverage, exact phrases, and nearby query terms. Set `CIRCE_PDF_EXCERPT_WORDS` to control the excerpts in manual PDF replies and reference logs. See [INSTALL.txt](INSTALL.txt) for retrieval settings.

## Evidence and extraction in the proposed v10.1.0-dev.3 checkpoint

SQLite stores stable identity, ancestry, appearance, and background separately from changing circumstances such as location, occupation, relationships, health, and intentions. Changing facts update from supported newer observations and retain their earlier sources. A conflicting stable value is recorded with its turn and source. To replace it deliberately, name the character, property, and new value in an explicit command such as `(correct Alden: hair is auburn)`. Use `(memory conflicts)` to review competing values and ambiguous identities.

Observed facts and witnessed developments have separate evidence records. NPC claims, rumours, and assumptions stay attributed or labeled in recollection. New NPC records require evidence of direct interaction with the player or party. A shared name can leave identity unresolved until the scene supplies a clear link or you disambiguate the record with a confirmed full name.

The bridge saves both messages before extraction. It requests compact, schema-constrained JSON from local Ollama and can retry with JSON mode. If extraction still fails, the intact exchange stays pending. Use `(memory retry)` to queue pending exchanges in the current campaign without restarting. Repeating the command while an exchange is queued or running does not start another extraction. `(memory status)` shows pending work. [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs)

The bridge log includes Ollama's embedding HTTP error body. If Ollama rejects an input for exceeding its context length, the bridge retries once with shorter text. Keyword fallback requires relevant topic coverage in the event summary or established profile facts.

## Automatic artwork

Foundry can show one new portrait on a first meaningful encounter. The portrait renders in the background while play continues. The bridge keys individual portraits by campaign and SQLite NPC ID, so a rename or alias can reuse the same artwork. Generic creatures share species artwork. Existing artwork stays available through `(render NAME)`, and `(render again NAME)` saves a separate version.

Use **Automatic artwork** in the Circe Foundry module settings to control automatic illustrations for that world. The bridge's `(auto art on)`, `(auto art off)`, and `(auto art status)` commands control its local setting across worlds.

## Development

From the repository root, run:

```powershell
python -m unittest discover -s tests -v
python -m compileall -q Python
node --check Foundry/circe-pf2e-gm/circe-gm.mjs
node --test tests/test_foundry_art.mjs
```

The Python tests use synthetic data and temporary databases. See [CONTRIBUTING.md](CONTRIBUTING.md) for compatibility checks, versioning, development snapshots, releases, and rollback. See [CHANGELOG.md](CHANGELOG.md) for the changes associated with each tag.

## Roadmap

- Persistent structured scene state, semantic retrieval, and full-scale memory load testing and consolidation
- Illustration quality and character identity consistency
- Deterministic PF2e action validation with Foundry
- World clock and simulation for NPCs, settlements, factions, economies, and events
- Public release preparation, licensing review, and an installer
