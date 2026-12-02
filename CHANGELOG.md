# Changelog

Versions identify Circe repository releases. Foundry module and bridge runtime versions can differ from the repository tag.

## Unreleased

### v10.1.0-dev.6 checkpoint

- Bridge `10.1.0-dev.6`, Foundry module `9.3.0`.
- Discover installed ComfyUI checkpoints and LoRAs. Persist per-kind model defaults and per-NPC overrides, with independent model and CLIP strengths and ordered LoRA stacks.
- Add opt-in img2img reference guidance and infer practical wardrobe and equipment when the NPC's recorded appearance leaves them unspecified.
- Defer artwork submission during Ollama activity, run bridge renders serially, prioritize queued manual artwork, and report queue status in chat.
- Probe installed workflows when ComfyUI supplies no checkpoint or LoRA metadata. Save the new selection only after validation succeeds.
- Route parenthesized questions and commands separately from roleplay. Suggest likely command spellings and keep OOC answers out of narrative transcripts and Foundry dialogue history.
- Store the generation settings for each new portrait version. List its checkpoint, LoRA strengths, and seed, and inspect its full metadata with `(portrait details NAME | ID)`. Recover legacy fields from PNG metadata and notes when available.

## v10.1.0-dev.5

- Bridge `10.1.0-dev.5`, Foundry module `9.2.0`.
- Persist visual profiles on canonical NPC identities and build distinct prompts for NPCs, species, and environments.
- Add Foundry world artwork defaults, per-NPC appearance overrides, and separate positive and negative prompt guidance. Restrict artistic adult nudity to confirmed adult NPCs.
- Save portrait versions with their seeds and prompts. Inspect, restore, or lock the preferred version without overwriting existing images.
- Queue manual renders in the updated Foundry client so narration can continue alongside automatic or manual artwork.
- Recover grounded appearance details for older NPCs from saved narration and earlier portrait metadata. Refuse regeneration when the NPC has no supported visual identity.

## v10.1.0-dev.4 — 2026-12-02

- Bridge `10.1.0-dev.4`, Foundry module `9.1.0`.
- Persist scene location, NPC presence, conversations, and unresolved events in SQLite. Scope routine retrieval to the current scene and keep cross-scene history available on request.
- Recognize confirmed arrivals described through entry and interior narration, and resolve quote-first introductions as conversations. Repair recently misclassified active scenes from their saved transcripts.
- Store travel intent separately from confirmed departure and arrival. Reuse the existing memory extraction request for evidence-backed scene observations and recover misclassified compound journeys.
- Commit validated scene changes with the narration before background indexing. Track conversation independently and add manual recovery for recent saved turns.
- Resolve attributed NPC self-introductions during the scene update. Keep a spoken title as a lookup alias, promote an active unnamed NPC in place, and refresh the roster and conversation before indexing finishes.
- Identify NPCs from unsolicited introductions, introductions by another participant, and confirmed direct contact. Use the in-scene identity for fact extraction and portrait lookup.
- Assess scene changes from the completed GM narration using numbered evidence excerpts. Trace scene proposals, validation, and committed SQLite state in the bridge console.
- Keep place names and their narrated parent locations intact. Reject order words as locations and use a described interior when it identifies the room entered.
- Retry narration once when it duplicates a recent response to a different player action. Keep supported scene changes when the scene assessor fails or times out.
- Group repetitive event summaries while retaining all transcripts, evidence, and source turn links.
- Add configurable daily backup retention, verified recovery into a new SQLite file, and scene and memory diagnostics.
- Add a reproducible 10,000-exchange stress test for database size, retrieval latency, context size, and accuracy.

### Upgrade and known limitations

- The bridge adds scene tracking tables and updates to existing SQLite databases. Take a consistent backup before upgrading and verify the upgrade on a campaign copy. See [INSTALL.txt](INSTALL.txt) for upgrade and recovery steps.
- Indirect or ambiguous introductions can leave an NPC unnamed, omit them from the roster, or leave separate records. Generated narration can repeat itself, invent details, or contradict established facts. Scene evidence validation checks what the completed narration supports. It cannot verify the narration against official lore or the wider campaign.

## v10.1.0-dev.3

- Protect stable facts from accidental overwrites and preserve the source history of changing circumstances. Record contradictions with the earlier and incoming turns, and accept explicit, sourced player corrections.
- Track observed facts, witnessed events, NPC claims, rumours, and assumptions separately. Use the same evidence in concise history and recap replies.
- Require direct interaction for new NPC records. Quarantine ambiguous same-name observations and prevent unrelated aliases from absorbing facts.
- Recover common JSON formatting errors, retry invalid extractions from the intact transcript, and expose pending work and conflicts through memory commands.
- Add evidence and failure tables without rewriting earlier facts, events, or transcripts.
- Bound structured Ollama extraction output and accept literal evidence from the configured model's alternate claim and rumour fields.
- Add campaign-scoped (memory retry), with duplicate queue requests ignored.
- Log embedding error bodies, retry oversized inputs once, and filter transcript-only and partial matches from keyword fallback.

## v10.1.0-dev.2

- Route campaign facts, scene context, history, published PDFs, and live Foundry data by the player's request.
- Resolve exact NPC names and aliases, unambiguous pronouns, and recent location references.
- Add manual `(character)`, `(location)`, `(history)`, `(pdf)`, and `(sheet)` retrieval commands with optional topics where applicable. Keep existing recall and status commands.
- Rank historical events with campaign-scoped SQLite full-text search and optional local Ollama embeddings. Cache unchanged vectors and fall back to keywords if embeddings are unavailable.
- Bound retrieved context with configurable budgets and report sources, relevance, timing, and context size with `(memory route)`.
- Allow separate cold and warm embedding timeouts, retain the model between lookups, and reduce batch size after timeouts. Cache profile vectors alongside event vectors.
- Search established profiles for semantic history topics and consolidate short and full NPC names when the scene supplies naming evidence. Preserve the original records in the merge audit.
- Summarize distinct developments, label witnessed events and NPC claims, and accept both `(history TOPIC)` and `(history) TOPIC`.
- Rank PDF passages by topic coverage and proximity, and make displayed excerpt length configurable.
- Generate automatic portraits at first meaningful encounters and deliver them in the background. Use SQLite NPC IDs for individual portraits, share generic species artwork, and keep existing images available across aliases and regenerations.
- Add a Foundry world setting for automatic artwork and display portrait progress. Retain the bridge artwork switch and manual rendering commands.
- Resolve explicit full-name introductions when extraction keeps the short label, and migrate portrait links when confirmed duplicate records merge.

## v10.1.0-dev.1

- Extracted the PF2e Foundry adapter into `Python/pf2e_foundry.py`, retaining support for the legacy and current character payloads and the existing action responses.
- Added portable Obsidian path configuration through the environment or an ignored local JSON file, with a fallback for existing installations at the original default path. Blank section overrides use the vault's Player and GM folders.
- Enabled the existing PDF-folder setting for the running bridge.
- Added local setup, release, compatibility, and rollback instructions.

## v10.0.0

- Made Obsidian an export-only view of SQLite campaign memory and skipped unchanged generated note writes.
- Added selective name and alias routing, explicit recall, and memory diagnostics.
- Added daily backups of existing SQLite databases on startup before migration and synthetic memory tests.

## v9.5.0

- Recorded the baseline Circe bridge, campaign memory, artwork integration, and Foundry module.
