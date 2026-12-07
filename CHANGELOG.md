# Changelog

Versions identify Circe repository releases. Foundry module and bridge runtime versions can differ from the repository tag.

## Unreleased

- **New Campaign** in the Gameplay Hub offers ten campaign openings with a starting town and region. Random Origin picks from those openings. Choose Custom Opening to set your own town. In a fresh campaign, an approved opening is saved with the starting scene. The optional character picker can import and bind complete level 1 sheets from supported PF2e compendiums.

## v10.1.0-dev.32 · 2026-12-07

- Bridge `10.1.0-dev.32`, Foundry module `9.29.0`.
- Added a Foundry Gameplay Hub with shortcuts to the existing combat, spellcasting, inventory, merchant, exploration, journey, supplies, resting, and calendar controls.
- The hub highlights relevant controls and shows native campaign status, the player's reaction preference, and pending GM recovery. Players can browse public campaign memory without posting to chat.
- The hub reuses the native PF2e inventory tab and existing GM review controls. World Map journey and supplies status load before the bridge returns map layers.
- Verified navigation and a confirmed shop purchase on Foundry 14.371 with PF2e 8.7.2. The reaction toggle and its saved preference passed. A live reaction and a separate player client still need testing with the hub. [Gameplay guide](docs/GAMEPLAY.md)

## v10.1.0-dev.31 · 2026-12-06

- Bridge `10.1.0-dev.31`, Foundry module `9.28.0`.
- Inventory records which native write was issued and which earlier steps Foundry confirmed. An interrupted write goes to GM review without replaying the transaction or undoing uncertain payments.
- Circe resends saved Foundry receipts when the inventory ledger reconnects. A reviewed and closed request cannot be reopened by a delayed message.
- Supply days stay open if Foundry cannot finish a required fatigue change. Reconciliation checks the food and water already consumed before retrying the remaining condition work.
- XP awards to the same actor run in order. A lost acknowledgement pauses queued awards, while a saved Foundry receipt protects XP that was already applied.
- Tested a Foundry server crash after a confirmed HP write, plus interrupted spells, rewards, travel, supplies, rest, and preparations. Uncertain results still go through GM review.
- See the [crash recovery audit](docs/CRASH-RECOVERY.md) for what still needs manual review.

## v10.1.0-dev.30

- Bridge `10.1.0-dev.30`, Foundry module `9.27.0`.
- Rules questions can look up several related topics across local PDFs. Circe prefers similarly relevant Remastered references and reports retrieved book titles and PDF pages for the GM to check. Automatic official-rule summaries are deferred after live tests still produced incorrect rulings.
- Added a player-visible house rules setting and a separate GM configuration for scene-specific challenge DCs.
- Supported skill checks can use a live Foundry target's defense or an established challenge DC. Discretionary simple and level-based DCs are labeled. Native modifiers, secret checks and the three roll modes still apply.
- An unclear target can still block an opposed check, and the planner can miss a required check or offer one for an impossible action. PDF lookups can miss the relevant page. Use the native controls or make a GM ruling when needed.
- When a rule or requirement needs GM adjudication, Circe can hand over the unresolved attempt without replaying it. Combat maneuvers and secondary effects still use native or manual controls. [Rules lookup and adjudication](docs/RULES-ADJUDICATION.md)

## v10.1.0-dev.29

- Bridge `10.1.0-dev.29`, Foundry module `9.26.0`.
- Independent information requests can return together. A missing encounter outcome no longer has to block a confirmed answer about the clock or a character's HP.
- Added reads for live HP, conditions and public deadlines, plus short-lived references for follow-up questions about recorded NPC facts.
- A read about the result of a mechanical operation waits for that operation. Independent questions can still be answered when a native action fails.
- A known map position no longer turns an emote into a map request. If a local roleplay draft introduces an unverified map detail, Circe gets one chance to describe the immediate scene again.
- Equipment requests must independently confirm an actual carry-state change and match an item on the Foundry sheet before they can open a native handoff.
- Natural commerce can still miss a committed trade or a price question. Questions about past recovery sometimes return current HP, and ambiguous NPC references or quiet emotes can still be misrouted.
- Live Ollama benchmarks measured interpretation. Native Foundry checks used fixed planner proposals to verify a purchase, a sale, and a failed purchase that skipped its dependent read but kept an independent clock answer. [Combined query testing](docs/COMBINED-QUERIES.md)

## v10.1.0-dev.28

- Bridge `10.1.0-dev.28`, Foundry module `9.25.0`.
- Clock and finished-encounter questions can read the live calendar and the public encounter archive directly. Recorded outcomes retain the difference between defeat, death, capture, surrender, and escape.
- Clocked narration uses the live Foundry snapshot and keeps earlier camp scenes and dialogue in their historical context. The existing continuity review can repair a specific unsupported passage.
- Player-facing replies use public campaign memory and public rulebook passages. Private hooks and adventure passages stay out of those model requests until a GM establishes a public discovery.
- Kept Rocinante 12B for narration and Qwen3 8B for planning and memory. The passage-level review trial did not improve freeform reliability in Foundry and was dropped from the release.
- Freeform narration can still invent player actions, injuries, or world details. Concurrent narration and embedding requests can also trigger a keyword fallback. [Narrative grounding and test notes](docs/NARRATIVE-GROUNDING.md)

## v10.1.0-dev.27

- Bridge `10.1.0-dev.27`, Foundry module `9.24.0`.
- All six core Phase 4E milestones are complete. That covers the campaign clock and calendar, geography and travel, exploration and encounters, supplies and survival, camping and daily preparations, and integrated adventures.
- Treat Wounds uses the campaign clock when configured. Supply boundaries and interrupting events are checked before the Medicine roll's effects are applied. If treatment stops, the GM reviews the saved roll and time without repeating the check.
- Public journey context keeps the confirmed departure while travelling and after arrival. Earlier saves without a recorded departure continue to work.
- Foundry inventory claims and receipts remain available while Circe is generating narration. SQLite still rejects overlapping claims and duplicate transfers.
- Verified two native adventures and a separate return route, covering solo and small-party play, autonomous spellcasting, rewards, a supply shortage, and rest and journey recovery after restarts.
- Combined questions, unsupported narration details, and some date and encounter-history queries still need work in Phase 4F. Crash recovery during native writes and non-GM automation requests remain unverified. [Integrated adventure checks](docs/INTEGRATED-EXPLORATION.md)

## v10.1.0-dev.26

- Bridge `10.1.0-dev.26`, Foundry module `9.23.0`.
- Added Rest and Camp for confirmed shelter, actual equipment, watch rotations and solo rest. Optional nighttime disturbances use the exploration encounter roster, with secret Perception checks and saved sleep progress.
- Added verified physical recovery separately from the native daily recharge, with persistent 24-hour receipts and support for player-selected prepared spells.
- Added a public camp context for narration. Uncertain condition changes, recovery, watch checks and daily resources use the shared GM handoff.
- Verified interrupted rest across a Foundry restart, along with supply use, physical recovery, native recharge and duplicate prevention. A crash during a native recovery or recharge write still needs testing. Ambiguous deprivation, unusual sleep needs and special recharge rules need a GM ruling.
- Phase 4F will cover compound natural-language queries, including messages that ask about both past healing and daily preparations.

## v10.1.0-dev.25

- Bridge `10.1.0-dev.25`, Foundry module `9.22.0`.
- The World Map shows personal and shared provisions, trip estimates and shortage warnings. Survival is off by default. Standard tracks provisions and fatigue, and Detailed adds exertion and Hustle tracking.
- Foundry ration uses and confirmed waterskin contents are spent as campaign time advances. The GM can pause for shortages. A purchased ration pack shows up in the supply count.
- Circe tracks separate food and water deprivation, applies native Fatigued, and uses confirmed wake times for sleep-related fatigue. The GM handles deprivation damage and its healing restriction.
- Subsist spends campaign time and rolls Survival or Society in Foundry. Water refills and unusual dietary needs still need GM confirmation.
- I checked two days of travel, a restart, merchant resupply, both Subsist skills and an interrupted debit. Resume verified the inventory before crediting the meal. Skip kept the earlier receipt. [Supplies and survival guide](docs/SURVIVAL.md)

## v10.1.0-dev.24

- Bridge `10.1.0-dev.24`, Foundry module `9.21.0`.
- Characters keep their exploration activities between sessions. Foundry supplies the stats for secret checks and initiative, and the party’s activities can change travel pace.
- The GM can set encounter frequency and difficulty, add creatures to a roster, and choose whether a hostile encounter becomes combat. An interrupted trip keeps its position and remaining distance.
- Shared discoveries can come up again in chat. Unrevealed evidence and GM-only discoveries stay in Foundry.
- I checked secret Search, half-pace travel, a noncombat interruption and a hostile encounter with Stealth initiative and Scout’s +1 in Foundry. Restarting kept the discovery and journey, and replaying the travel request left the clock alone.
- Terrain comes from the start of each travel segment. Unusual sense, feat and spell interactions still need a ruling, and activity requests from a separate non-GM client are unverified. [Exploration guide](docs/EXPLORATION.md)
- Future wilderness work includes autonomous regional creature populations and habitat-based encounters. Phase 4F will address unsupported narrative details that can slip into otherwise grounded scenes.

## v10.1.0-dev.23

- Bridge `10.1.0-dev.23`, Foundry module `9.20.0`.
- Import local PathfinderWiki and custom geographic layers with source versions, stable IDs, hierarchy and persistent campaign overrides.
- Use the GM’s World Map for location search, layer display, measured road routes and explicitly estimated wilderness travel.
- Track confirmed travel through Foundry's campaign clock. A deadline can stop the journey without marking the destination reached. Repeated or uncertain clock operations do not spend travel twice.
- I ran Arbo to Ferny and Thornkeep to Fort Riverwatch in Foundry. Both trips kept their position, elapsed time and remaining distance after restarting. Declining a crossing left the journal and clock alone, and replaying a travel receipt did not advance either trip.
- Live Ollama checks covered the party's current position, nearby places, directions, regional relationships, distances and travel times. The atlas computes measurements, and the campaign clock supplies the remaining time on an active trip.
- The road export covers parts of Golarion. Circe labels short estimated approaches and wilderness routes, and flags river intersections for GM review. Natural-language travel can hand off to the World Map, where the GM confirms and advances the journey. Bring your own map data using the [World Map import guide](docs/WORLD-MAP.md).

## v10.1.0-dev.22

- Bridge `10.1.0-dev.22`, Foundry module `9.19.0`.
- Added a Campaign Clock with the installed PF2e calendar or a custom calendar. Foundry's world time drives both displays, native combat rounds and timed effects.
- The GM can approve time for waiting, travel, exploration, rest and downtime, or adjust the native clock. Ordinary chat, OOC requests and inventory queries do not spend time.
- Scheduled events can stop an advance at the first blocker. Resolve, resume or skip from the GM panel. Turn timestamps and public deadlines are recorded in campaign memory.
- I checked Absalom Reckoning, a custom year rollover, a timed effect, a six-second combat round, a one-minute wait, and a ten-minute Treat Wounds advance in Foundry. An interrupted trip kept its remaining time, and neither a replay nor a rewind reopened the completed event. A restart preserved the clock and its records.
- Rest records elapsed time only. Events crossed using Foundry’s own clock are marked due afterward. The native OOC test used a stubbed bridge response, and the optional duration estimate has yet to be tested with live Ollama.

## v10.1.0-dev.21

- Bridge `10.1.0-dev.21`, Foundry module `9.18.0`.
- Enrolled NPCs consider the spells on their Foundry sheets alongside movement, Strikes and reloads. They compare visible targets, area coverage, wounds, morale and casting resources before choosing an action.
- Automatic and Confirm mode use the same cast, action and target receipts as player-facing spellcasting. Where Circe can verify the effects, she resolves damage and healing after the native cast. Manual mode leaves control with the GM.
- Circe can Sustain an eligible ongoing spell with a useful, safe measured area. Spell-specific effects, complex support spells, unusual targeting and the costs of a spell disrupted by Reactive Strike go to Take Over, Resume and Skip.
- I tested a prepared rank-4 Fireball against three targets, friendly-fire avoidance, movement into cantrip range after spending the slot, spontaneous Heal on an ally, a Focus spell with one action left, and an innate cast held for Reactive Strike. I also checked Sustain, retreat under pressure, GM takeover and resume, and a completed cast across a Foundry restart.
- That wraps up the six core Phase 4D milestones. I checked the dev.18 Medicine record for Treat Wounds, Battle Medicine, First Aid and native potion and elixir use before closing Phase 4D.
- Automatic areas still use same-elevation tokens on square five-foot grids. Critical spell disruption has automated coverage. The native reaction test covered passing, and the restart test covered a completed cast. A crash during a native write remains unverified.

## v10.1.0-dev.20

- Bridge `10.1.0-dev.20`, Foundry module `9.17.0`.
- **Review or resolve in Circe** opens the native cast’s target and outcome window. Use Foundry targets for individual creatures and place a native burst, cone, line or emanation to preview the affected tokens.
- Foundry supplies the spell DC and Fortitude, Reflex or Will results. Circe can apply typed damage for basic saves and spell attacks, and healing where the native spell supports it. The spell keeps its heightened rank and the original cast receipt.
- For spell-specific outcomes, the GM can review each native save and apply a condition or effect linked by the spell. Take Over, Resume and Skip keep already-spent resources and recorded outcomes.
- The combat panel offers Sustain for supported ongoing spells.
- I tested a heightened Fireball with all four basic Reflex outcomes, Electric Arc with two targets, Blindness with native incapacitation, Fear and Haste with linked effects, Heal on a Dying ally, and Sustain in Foundry. A completed cast survived a Foundry restart without another save or HP change.
- Automatic area targeting covers same-elevation tokens on square five-foot grids. Spell-specific outcomes and bespoke Sustain effects need a GM ruling. Recovery after a crash during a native write remains unverified.

## v10.1.0-dev.19

- Bridge `10.1.0-dev.19`, Foundry module `9.16.0`.
- Added **Spellcasting** to Circe Combat Actions and an exploration control for the active GM. Circe reads eligible spells and heightened ranks from the native PF2e sheet.
- Foundry posts the spell card and spends the prepared slot, spontaneous slot, innate use, or Focus Points. Circe checks that the expected resource changed once. Supported spell attacks use the caster’s native statistic and Circe’s existing MAP and action budget.
- I verified native attack cantrips, MAP, prepared slots, spontaneous heightening, Focus Points, innate uses, and the three-action Heal variant. An out-of-range target was rejected before casting. GM Resume kept an already-spent slot without replaying the cast.
- Includes the knockout immunity fix from dev.17.1. Circe keeps confirmed damage and requests GM review before applying a knockout condition the creature is immune to.
- Use the native spell cards for saves, areas, damage, healing, and effects. Rituals, reactions, item casting, and spells with casting times Circe can’t verify still use the native sheet.

## v10.1.0-dev.18

- Bridge `10.1.0-dev.18`, Foundry module `9.15.0`.
- Added **Circe Medicine** outside combat and **Medicine & Healing** in Combat Actions for PF2e Treat Wounds, Battle Medicine, First Aid and self-use of supported healing consumables.
- Circe uses native Medicine rolls, Foundry’s world clock, and the same action budget used by Strikes. She checks the patient, tools, proficiency, item uses and temporary immunity before acting.
- I verified Treat Wounds healing and critical-failure damage, Battle Medicine, stabilization, assisted bleed recovery, and combat use of a potion and an elixir in Foundry. A held consumable costs one action. Drawing one from accessible storage and using it costs two.
- The GM handles special feat exceptions, multi-target treatment, and administering a consumable to another character. Circe keeps completed action and HP records when a result needs review.

## v10.1.0-dev.17

- Bridge `10.1.0-dev.17`, Foundry module `9.14.0`.
- The combat panel shows HP, temporary HP, persistent damage and recovery DCs, Dying, Wounded, and Doomed. Foundry still handles typed damage, resistances, weaknesses, immunities, and the rolls themselves.
- Circe tracks knockouts and recovery, including nonlethal damage, critical hits, further damage while Dying, stabilization, waking up, and voluntary Heroic Recovery. Ordinary NPCs default to a knockout. The GM can apply the full Dying rules to an individual NPC.
- In Circe-managed encounters, she can apply Foundry’s end-of-turn persistent damage rolls and run their native recovery checks.
- I verified all four recovery outcomes, significant NPC recovery, and a full Foundry restart during GM takeover. Resume kept the GM’s HP edit and did not replay the damage.
- Death effects, massive damage, tied initiative placement, and untracked native damage can still require a GM ruling. Phase 4D.3 will cover Medicine and healing automation.

## v10.1.0-dev.16

- Bridge `10.1.0-dev.16`, Foundry module `9.13.0`.
- Added **Conditions & Effects** for reading and editing native PF2e conditions and opening native effect sheets. Foundry owns values, suppression, dependencies, effect durations and expiration.
- Circe checks active conditions before committing combat actions. She can use native Stand for a single removable Prone condition and pauses for the GM where timing or a condition’s source needs a ruling.
- An exploration effect now loses its modifier on the world clock even when an unrelated combat tracker is running.
- Quickened, Slowed and Stunned still use the existing action budget. Circe does not add numeric penalties on top of the ones PF2e already prepares.
- Verified native turn-start, turn-end and round-end expiration, plus an exploration timer that survived a full restart.
- Frightened reduction, Escape, Retch and tricky targeting or reaction timing still need the GM. Apply effects and configure their sources in the native Foundry sheet.

## v10.1.0-dev.15

- Bridge `10.1.0-dev.15`, Foundry module `9.12.0`. This wraps up all six core Phase 4C combat milestones.
- Open **Circe Encounter Resolution** to record victories, defeats, escapes, surrender, ceasefires, captures, and interrupted or abandoned fights. Defeated, unconscious, dying and dead combatants remain distinct.
- Withdrawal leaves the creature in the tracker until the GM confirms escape. Desperate opponents with no useful retreat may offer surrender. A player can accept or reject the offer.
- In PF2e XP mode, Circe checks the native encounter award against the participating levels and keeps an XP receipt on each recipient. Manual and milestone advancement leave sheet XP alone.
- Inspect and transfer supported item stacks from the original Foundry tokens after the fight. Confirmed loot transfers use the existing inventory ledger.
- Circe saves the conclusion before closing the tracker. I verified that a pending conclusion could survive a full Foundry and bridge restart and resume exactly once. Saved public consequences can come up in later narration and recall.
- Escape confirmation, capture and custody, advanced recovery, coins and complex loot still need the GM. Accepting surrender from a separate non-GM client remains unverified.

## v10.1.0-dev.14

- Bridge `10.1.0-dev.14`, Foundry module `9.11.0`.
- Circe can read public creature notes and your local PDFs to infer tactical preferences. She caches the profiles and keeps the citations beside them. Creatures without matching lore use the existing deterministic profiles.
- Added Take Over, Resume and Skip for blocked combat automation. Completed actions stay recorded, and interrupted native writes are never replayed on Resume. The shared controls also support inventory recovery.
- Let visible casualties, injuries, nearby leadership and numerical odds influence when individual creatures retreat. Surrender and encounter resolution are planned for Phase 4C.6.
- Offer owned Reactive Strikes before a qualifying NPC action when the player enables **Pause for Reaction**.
- Verified separate-player Pass, toggle-off and critical Reactive Strike stopping a native reload. Also verified GM takeover and resumption, contrasting retreat and hold-ground behaviour across six native rounds, and source-backed cache reuse through local Ollama.

## v10.1.0-dev.13

- Bridge `10.1.0-dev.13`, Foundry module `9.10.0`.
- Enroll specific NPCs in Automatic or Confirm combat mode from the combat panel. Manual stays the default.
- NPCs reassess movement, Strikes and reloads using Foundry's live state and the existing action budget. Configure individual behaviour and inspect tactical decisions in the panel. The GM can pause and take over at any time.
- Pause for GM approval before an automated action that could trigger an opposing Reactive Strike.
- Verified native melee and crossbow turns, pause and approval controls, player hand-off, terrain, cautious retreat, ranged Step, and full restart recovery across two disposable encounters.
- Ranged NPCs hold a clear firing position and use spare actions to reload instead of closing into melee and stepping back again.
- Tactical path previews use Foundry’s movement history so consecutive diagonal moves carry the right cost.
- Extended native verification covered eight disposable encounters and 28 rounds, with no automated player turns or friendly-target Strikes.

## v10.1.0-dev.12

- Bridge `10.1.0-dev.12`, Foundry module `9.9.0`.
- Use the combat panel to roll ready PF2e melee, ranged and unarmed Strikes against a targeted token. Foundry resolves AC, degree of success, range penalties and typed damage.
- Track multiple attack penalties with the existing action budget. Record already resolved attack-trait activities and confirm eligible off-turn Reactive Strikes.
- Handle compatible ammunition and standard reloads on the native weapon. Keep interrupted operations for GM review so they cannot replay after a restart.
- Verified off-turn Reactive Strike for a PC and an NPC, and the crossbow's exact maximum-range boundary, in Foundry.
- See the [Smoke-test walkthrough](docs/COMBAT-SMOKE-TEST.md#test-strikes-and-damage) for setup and current limits.

## v10.1.0-dev.11

- Bridge `10.1.0-dev.11`, Foundry module `9.8.0`.
- Added an opt-in combat panel for free actions, activities costing one to three actions, and reactions. Actions and reactions refresh on each combatant's own turn and survive reloads.
- Added Stride and Step using the PF2e sheet's land Speed and Foundry's movement measurements. One Stride can cover several token drags. The GM can reposition a token separately.
- Added Quickened restrictions and Slowed and Stunned budgets. The GM can confirm a reaction from an owned ability after verifying its trigger.
- Use the same tracker-selected encounter for combat status and the action panel, including started encounters whose native active flag is clear.
- Confirm token movement against Foundry's saved position so an in-progress canvas animation cannot close a legal Stride or Step.
- Count Slowed when PF2e suppresses its badge under Stunned, so both conditions share the correct action loss.
- Verified action costs and resets, modified budgets, off-turn reactions, diagonal and difficult-terrain movement, GM repositioning, and full restart recovery in Foundry. Separate-player permissions have automated coverage. See the [Smoke-test walkthrough](docs/COMBAT-SMOKE-TEST.md).

## v10.1.0-dev.10

- Bridge `10.1.0-dev.10`, Foundry module `9.7.0`.
- Prepare an encounter from existing scene tokens, or accept an active-GM suggestion grounded in a narrated clash with a known NPC.
- Use Foundry's native PF2e tracker for initiative, joining and leaving, round order, and permission-checked turn controls. Circe reads the current encounter after reconnecting and defers combat actions to Foundry.
- Keep a Circe-prepared encounter's campaign opening linked to its saved narration. Hide secret combatants from model context and discard stale mechanical replies when the tracker changes.
- Manually verified encounter creation, Perception and Stealth initiative, player and GM turn controls, round progression, persistence after restart, and ending combat in Foundry.
- Use one runtime manifest to build and install Smoke-test updates. Check Python data files, Foundry assets and checksums, and verify bridge startup with disposable data. Restore the previous code if the copy or startup check fails.
- See the [isolated combat smoke test](docs/COMBAT-SMOKE-TEST.md).

## v10.1.0-dev.9

- Core merchant purchases, sales, stock limits and insufficient-funds handling passed the owner's native Foundry check. Use the merchant window for the verified workflow. Natural-language commerce remains experimental.

- Add a native Foundry merchant window with Buy and Sell tabs, category filters, verified compendium links, quantity quotes and reauthorization before checkout.
- Display PF2e prices in pp, gp, sp and cp and restore verified coin movements when a quoted trade fails before items move. Retain reconciliation for ambiguous partial writes.
- Keep natural trade planning experimental. Independently verify the direction and commitment of a proposed sale or purchase and disregard a conflicting read only when verification rejects that read.
- Refine new smith stock to exclude alchemical bombs and limit advanced weapons to established specializations or trade. Preserve existing opening manifests and actor inventories.

- Provision established merchants on first commercial contact. Verify initial PF2e stock, recover interrupted creation safely, and persist the canonical Foundry actor link.
- Organize newly generated merchants in region, settlement, and category Actor folders, with available public profile details and portraits.
- Add the Windows Circe Control Panel with isolated profiles, bridge supervision, live logs, service checks, verified backups, and Smoke-test-only code updates.
- Package the panel as a windowed Windows executable with a pink theme, custom icon, optional desktop shortcut, and external profiles shared with the development launcher.
- Verify the bridge automatically on startup and restart, monitor process exits, and provide timestamped service checks on demand or on an opt-in schedule.
- Select local Ollama embedding models per installation profile and report the last backend used in Check Health. Initialize optional LanceDB native libraries before serving requests to prevent Windows startup stalls.
- Sequence mechanical attempts in the bridge and keep independent reads and dialogue when an operation cannot be verified. Price, stock and inventory reads never authorize transactions.
- Use one authoritative action interpreter with separate narration, authoritative reads and validated operations. Keep operation proposals grounded in numbered source spans and verify native execution before dependent actions.
- Record local request traces across interpretation, validation, narration and Foundry results.
- Scope clarifications to their original action and scene. Preserve confirmed shop and NPC identities, and repair supported saved projections without changing transcripts.
- Keep shop reads side-effect free. Prepare procedural stock through explicit market discovery or validated purchase handling.

- Persist establishments separately from merchant NPCs and resolve the linked shopkeeper from the scene location.
- Route shop dialogue, stock and price inquiries without executable-plan evidence. Validate repeated descriptions of a trade as one committed quantity before handing it to Foundry.

- Persist scene location hierarchies and initialize settlement markets on confirmed arrival. Recover known enclosing settlements from saved scenes and campaign location facts.
- Add the active GM's `(set settlement NAME)` command and show the hierarchy in `(scene status)`.
- Bind invalid references in standalone movement proposals to their only source clause while retaining movement review and literal arrival validation.

- Add persistent settlement market capacity, profession limits, and on-demand discovery of canonical shops through `(market)` and local merchant searches.
- Generate seeded first-contact merchant inventories from validated PF2e compendium stock, bounded by local wealth, item level and rarity access. Keep live stock and prices on the existing Foundry actor.
- Ground merchant narration in the local registry and live stock. Route availability and price claims through verified listings, and apply NPC attitude and recorded personality to trade terms.

- Route ordinary Structured RP dialogue and gestures through whole-turn narration. Use numbered clauses or token spans to ground mixed mechanical plans without copying player text.
- Remove the Foundry processing notification when the bridge response finishes or fails.

- Review an active merchant exchange as a whole turn. Check the physical item's direction separately from the payment, and require corroboration before correcting a disputed transfer.
- Show available heritage, pronouns, appearance, and worn equipment in the bound character report. Add an isolated Foundry merchant verification checklist.

- Add persistent Automatic and Structured RP chat interpretation. Forward native emotes once, support quoted dialogue, and keep OOC commands and clarification answers separate.
- Ground player identity and stable appearance in the bound Foundry sheet and an optional per-character description. Track worn equipment and conditions separately.
- Quote live merchant stock directly, remember the last displayed item in the active conversation, and verify trade direction independently. A generated merchant can hand a committed purchase to native confirmation after stocking.
- Preserve the original action and answers during clarification, and allow explicit abandonment without executing the pending action.

- Plan long turns as a whole before recovering individual clauses. The planner can specify dependencies on earlier verified outcomes. Recovery clauses cannot introduce rolls, transfers, or movement.
- Add optional inline action hints, a delayed Foundry processing notification, and distinct shop inquiries that leave player inventory unchanged.
- Add story-only cancellation and retry plus presentation-only elaboration and shortening. Withdrawn narration remains in the private SQLite audit, and scene and retrieval views use the corrected transcript.
- Provision persistent Foundry stock for established merchants in supported professions from installed PF2e compendium entries. Respect existing hostile attitudes and offer modest discounts to friendly characters.

- Add an optional LanceDB semantic index of public event summaries. Foundry can switch between SQLite and LanceDB per world. SQLite governs every returned event and remains the source for facts, transcripts, identities, and corrections.
- Backfill older events with local embeddings and refresh the disposable index after changes. Keep keyword and SQLite retrieval available during indexing or sidecar failures.
- Add opt-in continuity review for ordinary narration and a configurable Ollama narration context window.
- Add active-GM confirmation for native PF2e trade, loot, gifts, drops, equipment changes, consumables, and ammunition. Verify Foundry quantities and balances before recording a unique campaign receipt.
- Add a world checkbox for narration review and `(retrieval status)` for backend and index diagnostics.
- Route natural equipment and money questions to the live sheet. Activate owned, ready consumables through PF2e without a Medicine check or disturbing pending actions.
- Retrieve accessible consumables with free hands outside combat. Apply verified native self-healing within the live HP maximum, disable repeat application on the roll card, and record HP and inventory in the confirmed receipt.
- Interpret natural turns with a structured action catalogue. Validate ordered steps against campaign context and the live Foundry sheet, and continue only after supported outcomes. Keep explicit commands and internal receipts.

## v10.1.0-dev.8 checkpoint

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
