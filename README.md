# CIRCE GM
Local-first AI gamemaster prototype for Pathfinder 2e, Foundry VTT, Ollama, ComfyUI and SQLite.

## v10.0.0: memory foundation (first stage)
- SQLite is the sole campaign-memory source; Obsidian is an export-only view.
- Exact names and aliases select relevant entities; recent dialogue supplies scene context.
- Recall keywords activate a bounded search of old event summaries. No vector/semantic search yet.
- Unchanged generated notes are not rewritten; in-memory projection fingerprints skip unchanged entity rendering. New names/aliases can invalidate links, and the journal is still regenerated when contents change.
- On startup an existing database receives a daily backup in backups/ before migration.
- Stronger rule-adherence instructions are not yet a mechanical rules validator.

The existing art, lore library, Foundry bridge protocol and campaign data formats remain compatible.
This branch is NOT ready for public release: machine-specific defaults, model configuration, licensing review and complete integration tests remain outstanding.
Do not commit campaign databases, Obsidian vaults, PDFs, generated artwork, credentials or model weights.

## Local installation update
See INSTALL.txt. Preserve all existing data. The included Foundry module and lore library are reference source; the existing installations need not be replaced.

## Tests
Run `python -m unittest discover -s tests -v` from the repository root.
Run `python -m compileall Python` for syntax checking.
The tests use temporary databases and files; no local model is required.

## Roadmap
- [x] Local source version control
- [x] Export-only Obsidian
- [x] Skip unchanged note writes
- [x] First-stage selective name and alias memory routing
- [x] Explicit recall commands and route diagnostics
- [x] Startup daily SQLite backup
- [x] Synthetic retrieval test with 10,005 turns
- [ ] Persistent structured scene state
- [ ] Semantic retrieval, full-scale load testing and consolidation
- [ ] Image aesthetic and identity refinement
- [ ] Deterministic PF2e action validation with Foundry
- [ ] World clock, NPC, settlement, faction, economy and event simulation
- [ ] Public-ready configuration, documentation, license review and installer
