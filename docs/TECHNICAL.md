# How Circe works

Use the [Windows setup guide](../INSTALL.txt) to install and configure Circe. See [Playing with Circe](GAMEPLAY.md) for the controls and commands.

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

SQLite holds authoritative campaign memory. Obsidian is an export view. Recent dialogue supplies scene context, exact names and aliases select relevant entities, and explicit recall searches bounded historical summaries. Foundry remains authoritative for actor state.

## Ollama models

Open **Configure Ollama models** in the Circe GM world settings. The Narration, Action planning, and Memory extraction dropdowns list installed models with text completion support. Use **Refresh models** after installing or removing a model. Circe validates all choices when saving, and changes take effect on the next request without downloading anything. A removed selection is marked unavailable and gameplay falls back to the role default. The defaults are `circe-rp` for narration and `qwen3:8b` for planning and extraction.

Use `(models)` to inspect installed models and loading status. Completion support alone does not establish that a model reliably follows the action planning or extraction schemas.

The bridge uses the installed Ollama chat template for general models, with explicit roleplay profiles for the Rocinante and FormatC imports covered by the [narration benchmark](../NARRATION-BENCHMARK.md). Test custom planner and memory models for structured JSON compatibility before using them in a campaign.

## Memory retrieval

SQLite stores transcripts, evidence, identities, scene state, and corrections. In Foundry, **Memory retrieval backend** defaults to **SQLite**. To try semantic retrieval, install LanceDB in the bridge’s Python interpreter and select an installed Ollama embedding model such as **EmbeddingGemma** in the Control Panel profile. Manual launches can set `CIRCE_EMBED_MODEL`. Restart the bridge and select **LanceDB semantic index** in the Foundry world. The bridge rebuilds the derived index in the background and uses SQLite while it catches up. **Check Health** and `(memory route)` show which backend the bridge actually used.

Every LanceDB hit is checked against the current SQLite campaign and event fingerprint. Corrected or deleted evidence cannot be returned by an outdated index. The sidecar holds vectors and fingerprints. Rebuild it by stopping the bridge and moving `semantic-index` out of the memory directory. The first LanceDB request recreates it. Back up the SQLite database for recovery.

Increase `CIRCE_NARRATION_CONTEXT_TOKENS` together with the existing memory and history character budgets when established facts are missing from the prompt. `CIRCE_NARRATION_REVIEW=1` enables an optional structured continuity check and a revision when the reviewer detects a concrete conflict. Both settings are independent of the retrieval backend.

In Foundry, **Review narration for continuity** controls review for that world. The environment flag remains available to clients that do not send a world preference. `(retrieval status)` reports the selected backend, the backend last used, dependency or embedding availability, and the LanceDB catch-up state.

## Evidence and extraction

SQLite stores stable identity, ancestry, appearance, and background separately from changing circumstances such as location, occupation, relationships, health, and intentions. Changing facts update from supported newer observations and retain their earlier sources. A conflicting stable value is recorded with its turn and source. To replace it deliberately, name the character, property, and new value in an explicit command such as `(correct Alden: hair is auburn)`. Use `(memory conflicts)` to review competing values and ambiguous identities.

Observed facts and witnessed developments have separate evidence records. NPC claims, rumours, and assumptions stay attributed or labeled in recollection. New NPC records require evidence of direct interaction with the player or party. A shared name can leave identity unresolved until the scene supplies a clear link or you disambiguate the record with a confirmed full name.

The bridge saves both messages before extraction. It requests compact, schema-constrained JSON from local Ollama and can retry with JSON mode. If extraction still fails, the intact exchange stays pending. Use `(memory retry)` to queue pending exchanges in the current campaign without restarting. Repeating the command while an exchange is queued or running does not start another extraction. `(memory status)` shows pending work. [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs)

The bridge log includes Ollama's embedding HTTP error body. If Ollama rejects an input for exceeding its context length, the bridge retries once with shorter text. Keyword fallback requires relevant topic coverage in the event summary or established profile facts.

## Persistent scenes and campaign state

SQLite tracks the current location, confirmed NPC presence, ongoing conversations, and unresolved events for each campaign. An observed arrival starts a new scene. An attempted move can narrow retrieval for the next turn while the recorded location stays at the last confirmed arrival. Recent dialogue and private hooks follow scene boundaries. Confirmed departures remove NPCs from the active roster, and conversations become inactive after idle exchanges. Explicit historical recall can still retrieve characters and events from earlier scenes.

Scene labels keep room, floor, building, street, district, and settlement qualifiers when the narration establishes them. The order in which the party enters a place does not become a location label.

Each tracked exchange stores travel intent separately from the confirmed outcome. The bridge sends the completed narration to a separate local scene assessment before memory indexing starts. The assessor selects numbered excerpts from the narration. The bridge resolves those IDs to literal evidence, validates them, and saves accepted changes with the transcript. A confirmed departure without an arrival leaves the campaign in transit.

Use `(scene repair TURN)` to review one of the last four exchanges in the current scene when a legacy transcript missed a transition. Repair uses the same local assessment on the original narration and preserves the original transcript and indexing status. If the scene model times out, play continues using scene changes that the bridge can corroborate locally.

The bridge console logs the model completion status, parsed scene fields, validation decisions and committed SQLite projection. Set `CIRCE_SCENE_TRACE=1` before starting the bridge to include the raw Ollama narration response. That trace includes campaign dialogue and should be treated as private.

Clearly attributed introductions and direct, narrated contact with a named NPC can update the roster and conversation immediately, even on a first encounter. Use the personal name, spoken title and name, or an explicitly stated alias in `(character NAME)`. Ambiguous speakers and people mentioned in passing do not establish an identity. Use `(scene repair TURN)` to recover a missed introduction in the most recent saved exchange.

`(scene status)` lists the active roster, conversation partners, and unresolved campaign events. Routine narration gets only unresolved events belonging to the current scene. Scene rules recognise explicit arrival, interaction, departure, and outcome wording. They leave ambiguous changes unconfirmed. Older campaigns start tracking on their next narrated exchange, with a bounded look back at their latest exchanges.

Repeated summaries share a retrieval group. Each original transcript, source turn, and evidence record stays in SQLite. Confirmed events and uncertain accounts remain distinct. `(memory status)` shows group and exchange counts, `(memory route)` reports the selected scene, and `(memory backups)` shows daily snapshots and retention.

## Development

From the repository root, run:

```powershell
python -m unittest discover -s tests -v
python -m compileall -q Python
node --check Foundry/circe-pf2e-gm/circe-gm.mjs
node --test tests/test_foundry_art.mjs
```

Run the optional 10,000-exchange stress test without installed models:

```powershell
python -B tests/stress_memory.py --work-dir outputs --report outputs/CirceSource-scene-stress-10000.json
```

The Python tests use synthetic data and temporary databases. See [CONTRIBUTING.md](../CONTRIBUTING.md) for compatibility checks, versioning, development snapshots, releases, and rollback. See [CHANGELOG.md](../CHANGELOG.md) for the changes associated with each tag.

Run `python tests/benchmark_action_planning.py qwen3:8b --unseen` to measure the current interpreter. Repeat with `--previous-planner` for the preceding dev.9 pipeline. The reports include incorrect executable proposals, invalid plans, clarifications and timing. These benchmarks exercise classification with controlled context. [Foundry merchant smoke test](../MERCHANT-SMOKE-TEST.md)

The local bridge writes a private request trace in `diagnostics/requests.jsonl` under the campaign database directory. It links player input, model proposals, validation, native Foundry results and narration by request ID. Request IDs stay out of gameplay chat. Treat the trace as private campaign data. Set `CIRCE_REQUEST_TRACE_FILE` to a separate path or to `off`. The bridge retains the current file and one rotated copy.
