# Changelog

Versions identify Circe repository releases. Foundry module and bridge runtime versions can differ from the repository tag.

## Unreleased

### v10.1.0-dev.8 checkpoint

- Bridge `10.1.0-dev.8`, Foundry module `9.5.0`.
- Discover installed Ollama models and report loading and residency. Select narration, planning, and extraction per Foundry world. Retain the dev.7 defaults.
- Choose models from refreshable Foundry dropdowns. Validate selections at save time and use role defaults when a saved model is removed.
- Keep routine roleplay out of skill rolls. Persist clarifications separately and resume or cancel the original action. Validate optional inline roll requests through the existing Foundry check handoff.
- Track actor-specific NPC inclinations and use established duties, authority, and personality when adjudicating social requests.
- Add reversible OOC transcript corrections with turn previews, private audit history, and scene, retrieval, and export invalidation.
- Accept natural clarification answers in or out of parentheses. Preserve the accumulated details, avoid duplicate questions, and keep unresolved obstacles and OOC commands separate.
- Require complete structured check offers from the action planner. Distinguish invalid planner output from missing live Foundry statistics.
- Route ordinary permit questions without a skill check. Give the narrator verified outcomes as binding constraints, and use safe fallback text when the generated consequence fails review.
- Keep clarifications about player intent and approach. Reuse established permit procedures or record a missing local procedure as a canonical GM fact without recording the unresolved action.
- Carry the active speaker and recent subject into ordinary dialogue. Route grounded follow-up questions and quoted replies directly to narration, and clear the focus on farewell or scene change.
- Require a player movement attempt and evidence of completed travel before changing location. Keep directions, plans, obstructions, and failed Climb checks from turning into arrivals during play or memory indexing.
- Ground NPC resistance in established duties and boundaries. Guard against invented player feelings and repetition of corrected narration. Prevent repeated successful impression checks from accumulating extra attitude changes.
- Benchmark Rocinante 12B and FormatC Qwen3 4B DND on the same seven narration scenarios.
- Scope cached profile vector reads to the candidate IDs, share a label snapshot per retrieval, and index unresolved events for bounded scene lookups. Revalidate semantic candidates against SQLite after embedding calls. Record before-and-after benchmarks and the LanceDB evaluation.
- Benchmark LanceDB in isolation at 10,000 and 100,000 exchanges, including stale-candidate validation and index catch-up. Keep production retrieval on SQLite.

## v10.1.0-dev.7

- Bridge `10.1.0-dev.7`, Foundry module `9.4.0`.
- Use live Foundry skill and Perception statistics for structured PF2e checks. Require confirmation and a verified native result before narrating the attempted action.
- Report the die, modifier, total, DC, and four degrees of success. Send secret check mechanics to GMs by whisper.
- Show live skills, proficiency, Perception, and saves in the character-sheet summary. Keep combat and opposed checks outside Phase 4A.
- Save Automatic, Confirm, or Manual roll handling per Foundry world. Match native Manual rolls to the pending statistic and bound actor, allow cancellation, and keep secret rolls GM-only.
- Distinguish sincere persuasion from deliberate deception and intimidation. Narrate verified consequences without supplying player dialogue, decisions, feelings, or follow-up actions.
- Release the Foundry chat editor before processing a Circe command so a pending check cannot clear a destroyed editor.
- Persist resolved PF2e checks and enforce repeat-attempt costs, preserved DCs, and fall adjudication for Climb. Scope retry decisions to the campaign, actor, action, and target.
- Require explicit potion-use intent before changing inventory. Treat polite requests as Diplomacy when a social check is warranted.
- Resolve natural-language Climb attempts with live Athletics and simple DCs. Normalize legacy Foundry statistic identifiers and distinguish missing statistics, invalid DCs, and unsupported actions in diagnostics.

## v10.1.0-dev.6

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
