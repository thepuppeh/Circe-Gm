# Changelog

Versions identify Circe repository releases. Foundry module and bridge runtime versions can differ from the repository tag.

## Unreleased

### Proposed v10.1.0-dev.3 checkpoint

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
