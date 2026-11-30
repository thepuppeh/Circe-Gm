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

## Ruleset adapter

The Python bridge selects PF2eFoundryAdapter in circe_bridge.py. The bridge
owns HTTP, turn orchestration, narration, campaign context, PDF evidence
retrieval, and art dispatch. CampaignMemory owns persistent campaign facts
and Obsidian exports. circe_art owns image jobs and image files. These services
do not import or call the ruleset adapter.

pf2e_foundry.py owns PF2e guidance, the legacy and current Foundry character
payload, sheet and inventory commands, and routing of existing HP and potion
actions. The existing Foundry module reads PF2e actor data and applies supported
potion changes. The request fields, response actions, and Foundry module files
are unchanged. The PDF index still uses its existing PF2e/Golarion catalog.

The adapter contract is the interface used by the bridge and exercised in
tests/test_pf2e_foundry.py:

- identity, setting_guidance and rules_guidance provide prompt fragments.
- accepts_payload checks the required fields in the incoming Foundry packet.
- character_command returns text for a handled command or None to continue.
- character_context builds prompt context from the current character payload.
- mechanical_reply returns a Foundry action response or None for narration.
  It receives the bridge's chat function for the existing action classifier.
- direct_action handles a direct ruleset request or returns None.
- log_payload and log_character report adapter-specific request details.

Keep character creation and advancement, checks, combat, spells, equipment,
and progression inside ruleset code as those features grow. The current bridge
supplies prompt guidance and sheet data for those mechanics. Foundry remains
authoritative for the sheet and supported state changes. A second adapter can
reuse the campaign, narration, and art services when needed. Adapter selection
is a single Python assignment today.

### Testing and deployment

This adapter change is in the development checkout. Run the tests above and
check the Foundry client syntax with
`node --check Foundry/circe-pf2e-gm/circe-gm.mjs`.
The historical INSTALL.txt describes the older v10.0.0 ZIP.
For a future in-place adapter deployment, close the bridge, save a rollback
copy of the live circe_bridge.py, then deploy the new circe_bridge.py and
pf2e_foundry.py together in the existing Python directory. Restart with the
existing launcher, refresh Foundry, and try (character sheet), (my inventory),
(memory status), and an ordinary narrated turn. Test potion consumption on a
disposable actor because it can change Foundry state.
