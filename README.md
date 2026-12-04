# Circe GM

I’m building Circe as a local AI gamemaster prototype for Pathfinder 2e. Foundry handles character sheets and the rules I’ve wired up so far. The Python bridge handles Ollama narration, SQLite campaign memory, Obsidian exports, and optional PDF lookups and ComfyUI art. I’m still figuring out where a local model can help at the table and where it needs the GM’s judgment.

Use [INSTALL.txt](INSTALL.txt) to set up a separate test installation, configure local paths, and check the bridge and Foundry connection. The project is still in development.

Want to follow along or try a test build? [Join the Discord](https://discord.gg/JpqAFunSU6).

On Windows, open **Circe Control Panel.exe** for bridge controls, live logs, service checks, and backups. The panel keeps separate Smoke-test and Live profiles and can create a desktop shortcut. The BAT launcher remains available for development. [Control panel setup and build instructions](CONTROL-PANEL.md)

## v10.1.0-dev.9

This development checkpoint pairs bridge `10.1.0-dev.9` (reported by `/health`) with Foundry module `9.6.0`. I’ve added a Windows Control Panel, optional LanceDB memory, and a Foundry shopping window. The shop’s Buy and Sell tabs are the path I’ve verified. Natural-language trading is still experimental. Back up the campaign database before upgrading and test the bridge and module together in a disposable world. [Setup](INSTALL.txt) · [Changelog](CHANGELOG.md)

## Memory retrieval

SQLite stores transcripts, evidence, identities, scene state, and corrections. In Foundry, **Memory retrieval backend** defaults to **SQLite**. To try semantic retrieval, install LanceDB in the bridge’s Python interpreter and select an installed Ollama embedding model such as **EmbeddingGemma** in the Control Panel profile. Manual launches can set `CIRCE_EMBED_MODEL`. Restart the bridge and select **LanceDB semantic index** in the Foundry world. The bridge rebuilds the derived index in the background and uses SQLite while it catches up. **Check Health** and `(memory route)` show which backend the bridge actually used.

Every LanceDB hit is checked against the current SQLite campaign and event fingerprint. Corrected or deleted evidence cannot be returned by an outdated index. The sidecar holds vectors and fingerprints. Rebuild it by stopping the bridge and moving `semantic-index` out of the memory directory. The first LanceDB request recreates it. Back up the SQLite database for recovery.

Increase `CIRCE_NARRATION_CONTEXT_TOKENS` together with the existing memory and history character budgets when established facts are missing from the prompt. `CIRCE_NARRATION_REVIEW=1` enables an optional structured continuity check and a revision when the reviewer detects a concrete conflict. Both settings are independent of the retrieval backend.

In Foundry, **Review narration for continuity** controls review for that world. The environment flag remains available to clients that do not send a world preference. `(retrieval status)` reports the selected backend, the backend last used, dependency or embedding availability, and the LanceDB catch-up state.

## Inventory and economy

Natural turns use ordered action plans. Explicit inventory commands remain available. Confirmed transactions are stored internally, and ordinary success messages omit receipt IDs.

**Chat Interpretation Mode** is a persistent Foundry world setting. **Automatic** keeps the existing behavior. **Structured RP** sends native `/me`, `/emote`, and `/ic` messages and dialogue in single or double quotes to the roleplay planner. Unquoted text is OOC, with an exception for answers to a pending clarification. Parenthesized commands remain separate, and optional inline tags guide roleplay actions. Foundry still displays native emotes once.

Use `/circe appearance DESCRIPTION` to save a stable description on the bound character, `/circe appearance` to view it, or `/circe appearance clear` to fall back to the sheet. Circe takes ancestry, heritage, gender, pronouns and public biography from Foundry when available. It reads equipped clothing and active conditions separately. It uses only available character details and treats private biography as out of scope.

Ask an established merchant to browse their stock to open the **Merchant** window. Reopen it with the storefront button in **Token Controls**. Use **Buy** and **Sell** to compare stock, quantities, and prices in PF2e coin denominations. Each submission trades one kind of item in the chosen quantity. Foundry still verifies stock, affordability, and the final transfer, and the active GM confirms it through the current local session. Shop terms and refusals come from the campaign.

I’m keeping natural-language buying and selling experimental. The planner can still miss a commitment or fail to resolve multiple operations. The shop window handles ordinary trading when that happens. Explicit commands remain available for testing and advanced use. Native verification status and the walkthrough are in the [merchant smoke test](MERCHANT-SMOKE-TEST.md).

The [isolated Foundry merchant smoke test](MERCHANT-SMOKE-TEST.md) covers a complete encounter, native emotes, quoted chat, appearance, and both sides of each transfer.

Optional inline hints include `(buy)`, `(sell)`, `(equip)`, `(unequip)`, `(use)`, `(roll)`, `(travel)`, `(inspect)`, and `(recall)`. Use natural roleplay before the tag. `(attack)` and `(cast)` identify actions that still need the native sheet. Tags leave ownership, dice, prices, and NPC resistance subject to validation.

`(elaborate)` and `(shorter)` show an alternate reading without advancing the campaign. `(cancel that)` withdraws the latest tracked story-only exchange for the bound character and rebuilds the scene. `(retry)` withdraws it and runs the previous action again. Circe keeps withdrawn text in the GM correction audit. Exchanges with verified or possible mechanical changes require Foundry reconciliation first.

### Settlement markets

Use `(market)` to see discovered establishments and types of shops you can look for. Use `(market smithy)`, `(market outfitter)`, or `(market apothecary)` to find an available shop. `(market smith)` also works. Natural requests to find a shop use the same registry. SQLite records the establishment's identity, name, category, location, and associated NPCs. Existing merchants keep their inventories. New Foundry stock is created on the first commercial encounter.

Entering a known establishment supplies its merchant context even before a conversation begins. Stock and price inquiries read live inventory and can be answered without an executable plan. Purchases and sales still require agreement, direction and quantity validation, and native Foundry confirmation.

Circe assigns each roleplay message an ordered set of narrative actions, information requests or proposed operations. Only proposed operations need source spans. A verification pass can reject a read or operation and ask the same interpreter to reconsider it. Trades verify the direction of goods and payment, and checks verify the statistic against a concrete obstacle. An unresolved operation stops dependent steps. Natural roleplay, Structured RP and optional action tags use the same interpretation contract.

The bridge sequences operations using verified Foundry receipts, check results, and arrivals. The planner supplies order without a dependency graph. When an operation is malformed, declined or unconfirmed, independently verified dialogue and reads can proceed against the current state. Dialogue or information that would assume the attempt succeeded stays unresolved.

The first commercial interaction with an eligible, established merchant asks the active Foundry GM client to prepare its native PF2e Merchant actor. An inquiry quotes the resulting live stock and does not transfer goods or coins. The GM can also use `(market TYPE)` to discover and prepare a shop explicitly. A reservation, an interrupted Foundry creation, and a successfully linked actor have separate recovery paths.

Confirmed arrivals initialize settlement markets. `(scene status)` shows the known region, settlement, district, building, and room. Moving into an established local place keeps the enclosing settlement. An unresolved journey has no active settlement market. The active Foundry GM can use `(set settlement NAME)` to initialize or correct the settlement without moving the character or resolving travel.

Scene state keeps a canonical establishment and speaker when supported by campaign evidence. Incidental traversal descriptions are recorded separately from the location. Repair on opening a campaign can recover a confirmed shop visit and associated speaker from its saved exchange. It keeps the original transcript and leaves genuinely ambiguous identities unresolved.

Pending clarifications retain the original action and its scene and speaker context. Separate requests can continue without supplying an answer. Use `(cancel action)` to abandon the previous action explicitly.

Circe includes a small original example setting. Established locations in your own campaign take priority, and you can supply your own legally obtained reference PDFs.

Circe uses established campaign location facts for population, settlement level, prosperity, culture, geography, trade connections, and available professions. A shop or room can refer to its enclosing settlement through a `settlement` fact. Explicit `merchant_professions` and `rarity_access` facts constrain the market. Capacity is saved on first use. Unidentified places share a small campaign-wide capacity until a settlement is established. Existing manually linked Foundry merchants retain their inventories.

Generated merchants store a deterministic seed and initial stock policy. The installed PF2e equipment compendium supplies eligible items and base prices. Foundry owns current stock, price data and funds. SQLite links the canonical NPC to the confirmed Actor ID. Generated actors use region, settlement, and category folders and can use an existing public portrait. Revisiting a shop reuses its actor and never tops up depleted stock. A GM can explicitly restock the existing actor in Foundry. Automatic restocking, changes to settlement capacity, and supply-chain simulation remain future work.

The active GM confirms inventory actions from the bound PF2e character. Populate a Foundry **Merchant** actor with actual stock, preferably equipment dragged from the PF2e compendium. Give merchants coin for purchases from players. Use **Loot** actors for caches and ground piles. Use an existing actor for gifts. Exact item and actor names or their Foundry IDs select the documents. Quote quantities as positive integers. The GM can decline a proposed exchange and negotiate in character before confirming it.

| Command | Foundry outcome |
|---|---|
| `(buy Dagger \| Smith \| 2)` | Buy existing merchant stock at its live PF2e price |
| `(sell Dagger \| Smith)` | Sell one owned dagger at half its PF2e price, using the merchant’s available coins |
| `(loot Rope \| Camp Cache)`, `(drop Rope \| Ground Pile)` | Move an item from or to an existing loot actor |
| `(gift Rope \| Scout)` | Transfer an owned item to an existing character or NPC |
| `(equip Dagger)`, `(unequip Dagger)`, `(switch Dagger \| Shortsword)` | Change native PF2e carry state |
| `(use Antidote (Lesser))` | Use an owned consumable through its native PF2e action |
| `(ammo Arrows \| Shortbow \| 2)` | Spend ammunition compatible with the equipped weapon, without rolling a Strike |

Send each transaction as its own message. Direct statements such as `I buy 2 Dagger from Smith.` and `I equip Dagger.` also open confirmation. A negotiated purchase or sale can include an agreed total, for example `(buy Dagger | Smith | 2 | 35 cp)`. The active GM must confirm that price. Negotiation leaves item quantities and money unchanged until confirmation. For more complex gear such as installed items, filled containers, equipment requiring investment, or unusual ammunition interactions, use the native sheet.

Natural inventory questions, such as `I check what equipment and money I currently possess.`, read the bound Foundry character directly. `I attempt to drink a minor healing potion.` opens a confirmation for the owned consumable. Outside combat, Circe retrieves accessible held-use items when sufficient hands are free. It leaves weapons and shields in place. Retrieve items from nested, locked, or extradimensional storage on the native sheet. In combat, activate items from the PF2e sheet so the table can account for actions.

For supported self-healing consumables, PF2e rolls the healing and Circe applies it to the bound character up to their live maximum HP. The native roll card remains visible with manual application disabled. The receipt records the roll, actual HP restored, and verified consumption. At full HP, confirmation still spends the item and restores zero HP. Other supported consumables use their native activation without Circe adding effects. Use the native sheet for targeted or damage consumables. Inventory queries and activations leave unrelated pending clarifications available. Treat Wounds and Battle Medicine still follow mechanical planning.

Circe records a unique receipt after it verifies the change in Foundry. If the bridge misses a successful receipt, `(receipt ID)` resends it without moving goods or coins again. If Foundry partially applies a multi-actor operation or the request is interrupted, the world ledger blocks another Circe transaction until the GM checks and reconciles the sheets and uses `(inventory-resolve ID)`. Foundry's native inventory remains available for reconciliation.

## Ollama models

Open **Configure Ollama models** in the Circe GM world settings. The Narration, Action planning, and Memory extraction dropdowns list installed models with text completion support. Use **Refresh models** after installing or removing a model. Circe validates all choices when saving, and changes take effect on the next request without downloading anything. A removed selection is marked unavailable and gameplay falls back to the role default. The defaults are `circe-rp` for narration and `qwen3:8b` for planning and extraction.

Use `(models)` to inspect installed models and loading status. Completion support alone does not establish that a model reliably follows the action planning or extraction schemas.

The bridge uses the installed Ollama chat template for general models, with explicit roleplay profiles for the Rocinante and FormatC imports covered by the [narration benchmark](NARRATION-BENCHMARK.md). Test custom planner and memory models for structured JSON compatibility before using them in a campaign.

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

## PF2e skill checks

Bind a PF2e player character in Foundry. `(character sheet)` reports the live level, attributes, HP, AC, skills with proficiency ranks, Perception, and saving throws where Foundry supplies them.

For uncertain unopposed actions, Circe can request skill or Perception checks using a PF2e simple DC. Set **Roll Handling** under Foundry's Circe GM module settings. The choice is saved per world.

- **Automatic** rolls the requested native statistic immediately.
- **Confirm** (default) waits for you to approve the roll in a dialog. Cancel closes the request.
- **Manual** waits for the matching native roll from the bound character sheet on the active GM's client. Use `/circe cancel-check` to cancel. A sheet roll without a DC is graded against Circe's pending DC using the rolled total and natural die. Use Automatic or Confirm when you want Circe to pass action-specific roll options to PF2e.

All four degrees of success are supported, including natural 1 and natural 20 adjustments. Circe narrates the immediate verified consequence and leaves dialogue, decisions, feelings, and follow-up actions to the player. Cancelled or unavailable checks leave the scene unchanged.

Describe the action in ordinary language. Climb uses Athletics and a simple DC based on the described surface. An unspecified wall uses DC 15 as a default adjudication, while a rough stone wall with limited holds uses DC 20. Walking up ordinary stairs and asking for ordinary public information, such as where to obtain a permit, usually need no roll. When a check cannot proceed, the bridge asks about the specific obstacle or reports which Foundry statistic or client capability is missing. The bridge console records separate decisions for missing statistics, invalid DCs, and unsupported actions.

The narrator receives the verified public degree as a binding consequence. NPC dialogue and gestures can express it while preserving established facts and player agency. If the generated prose fails the outcome, agency, or world-state review, Circe retries with a shorter response and falls back to safe wording when needed. Secret outcomes stay out of public narration.

Clarifications ask about your character's goal, approach, or words. The GM supplies world rules, NPC duties, and check mechanics. For permit requests, Circe checks established facts and recent scene narration first. When a known checkpoint has no recorded procedure, Circe records a conservative local procedure in SQLite as a GM fact. This leaves the player's unresolved attempt out of the campaign journal and keeps the NPC's decision separate from the procedure.

Visible checks show the skill, die, modifier, total, DC, and degree in chat. Secret check results and matching Manual rolls go to GMs only. Routine actions and OOC questions do not need a skill check. Circe uses player intent to distinguish sincere persuasion, deliberate deception, and threats. Opposed DCs and unsupported mechanics require clarification or manual resolution in Foundry. This checkpoint does not automate combat or a full PF2e action engine.

Optional inline `(roll)` or `(roll Athletics)` requests go through the same action, retry, and Foundry roll-mode checks. State the attempted action in the same message. A requested skill must match the one Circe adjudicates, and ordinary roleplay does not become a check just because it has a roll marker. If Circe asks a question, answer directly or in parentheses. Use `(answer TEXT)` if a short answer could be mistaken for OOC, or `(cancel action)` to clear the original action and its answers. Commands such as `(scene status)` still work during clarification. Unresolved attempts stay out of the campaign journal. Making an Impression can influence an NPC's inclination toward the actor. Duties, motives, and personal boundaries still constrain what the NPC can offer.

### Campaign corrections

- `(delete TEXT | REASON)` removes one literal occurrence from a saved exchange.
- `(correct OLD TEXT | NEW TEXT)` replaces one literal occurrence. Multiple matching turns show a preview with turn IDs before any change.
- `(delete #42 | REASON)` suppresses the entire turn. `(correct #42 | NEW TEXT)` replaces the GM narration. Add text after the ID to edit only that span.
- `(undo correction 7)` restores correction #7. Undo newer revisions of the same turn first.

Corrections are OOC. SQLite keeps a private audit of the original text, and Circe rebuilds affected scene state and generated Obsidian notes from effective transcripts. The selected turn's extracted facts, summaries, and links are invalidated conservatively. Independent evidence and other turns remain available. Edit separately supported repetitions individually if they are also incorrect. Correction commands do not update hand-written Obsidian notes or rewrite prior backups.

Circe also checks generated narration for literal repeats of corrected multiword passages before recording another turn. This guard catches repeated wording, with or without punctuation. Paraphrases and independently sourced claims may still need review.

Circe records resolved checks in the campaign's SQLite database. A new action, target, or scene location can warrant a fresh check. Restating a failed climb against the same obstacle keeps the prior DC. Another Climb attempt spends an action and advances Foundry world time by six seconds in exploration as a Circe table convention. A different approach with suitable gear on the bound sheet can warrant reassessing the DC. Handle encounter action costs, falls and resulting conditions in Foundry. Once the latest public climb's fall has been adjudicated, the active GM can enter `(fall resolved)` to allow a new attempt. For other failed checks with the same action and target, Circe asks what changed and leaves uncertain retry rules to the GM. Secret checks get the same follow-up regardless of degree.

## Memory retrieval

Put table talk or commands in parentheses. Circe answers ordinary parenthesized questions out of character and suggests likely corrections for command typos. In a mixed message such as `I inspect the lock. (What skill applies?)`, Circe handles the question separately and saves only the in-character action and its narration. Explicit maintenance commands such as `(correct NAME: PROPERTY is VALUE)` still update the selected record with an audit entry and leave the scene untouched.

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

When a conversation has one confirmed partner, a short follow-up question or quoted reply can address them without repeating their name. Circe carries forward the recent attributed subject and shows it in `(scene status)` when available. Explicitly addressing another present NPC changes the target. A farewell or new scene clears the previous conversation, and coercion or other consequential actions still go through check planning.

History search uses a campaign-scoped SQLite keyword index and can match established profiles as well as event summaries. To enable hybrid search, set `CIRCE_EMBED_MODEL` to a model already installed in local Ollama. The bridge caches event and profile vectors in SQLite by model and refreshes a vector when its source changes. Keyword search continues if embeddings are unavailable. Semantic coverage is bounded to selected profiles and recent, keyword-matched, or previously cached events, so the first lookup in a large campaign may have limited coverage. [Ollama embedding API](https://docs.ollama.com/api/embed)

The [retrieval audit and benchmark](RETRIEVAL-AUDIT.md) covers SQLite indexes, rulebook retrieval, correction safety, and the LanceDB evaluation. Dev.8 continues to use SQLite for authoritative storage and semantic caching.

PDF searches prioritize passage coverage, exact phrases, and nearby query terms. Set `CIRCE_PDF_EXCERPT_WORDS` to control the excerpts in manual PDF replies and reference logs. See [INSTALL.txt](INSTALL.txt) for retrieval settings.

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

## Known limitations

- **NPC recognition.** Indirect introductions, unclear speakers, and multiple plausible identities can leave a character unnamed, absent from the roster, or represented by separate records. A shared name alone is insufficient to merge records. Check `(scene status)` and `(character NAME)`. Use `(scene repair TURN)` for a missed introduction in the most recent saved exchange, or `(merge npc OLD into CANONICAL)` once you have confirmed both records describe the same person.
- **Narrative hallucination.** The narration model can invent details, contradict established facts, or repeat a reply even after a retry. Scene validation checks whether the selected excerpt supports the state change in the completed narration. It cannot establish that the narration is accurate about campaign history, official Pathfinder lore, or PF2e rules. Use the Foundry sheet for actor state and explicit memory corrections for campaign facts.

## Artwork and portraits

Foundry can show one new portrait on a first meaningful encounter. The portrait renders in the background while play continues. The bridge keys individual portraits by campaign and SQLite NPC ID, so a rename or alias can reuse the same artwork. Generic creatures share species artwork. Existing artwork stays available through `(render NAME)`, and `(render again NAME)` saves a separate version.

Use **Automatic artwork** in the Circe Foundry module settings to control automatic illustrations for that world. The bridge's `(auto art on)`, `(auto art off)`, and `(auto art status)` commands control its local setting across worlds.

Foundry world settings also control coverage, pose, realism, detail, character consistency, and positive and negative prompt guidance. These settings are independent of narration tone. Only a confirmed adult age fact in SQLite enables artistic adult nudity for an NPC. An ambiguous age or conflicting appearance keeps the prompt clothed. Suggestive poses are clothed and adult-only. Custom prompts and appearance overrides are bounded visual guidance.

Use the following commands in Foundry. Names and aliases resolve to the same NPC ID.

| Command | Result |
| --- | --- |
| `(portrait profile NAME)` | Show established visual facts and overrides. |
| `(portrait profile NAME \| {"appearance":{"hair":"silver"},"settings":{"detail":"high"}})` | Replace the supplied override maps. Use an empty object to clear a map. Appearance overrides affect artwork and leave campaign facts intact. |
| `(render again NAME \| blue scarf, soft side lighting)` | Queue a new seed with one-time prompt guidance. Remove the pipe and guidance for an ordinary regeneration. |
| `(portrait versions NAME)` | List version IDs, current and lock status, checkpoints, LoRAs and strengths, and seeds. |
| `(portrait details NAME \| ID)` | Show the version's prompts, checkpoint, LoRAs, seed, sampler, steps, CFG, resolution, and reference image. |
| `(portrait prompt NAME)`, `(portrait prompt NAME \| ID)` | Show the recorded positive and negative prompts for the preferred or specified version. |
| `(portrait restore NAME \| ID)` | Select a previous image without rendering again, including while locked. |
| `(portrait lock NAME)`, `(portrait unlock NAME)` | Freeze or release the preferred image. A render while locked adds a version without replacing the preferred one. |

NPC portraits, species art, and environments use distinct prompt profiles. Regenerations keep established visual facts where available. Character consistency also reuses previously recorded visual fields that no longer appear in memory. Different seeds can still produce different faces and details. ComfyUI outputs are model-dependent and are not reviewed automatically. Older Foundry clients retain the original synchronous manual render path.

New portrait versions store the workflow settings used at render time. Later changes to model defaults, LoRA strengths, or NPC settings leave that snapshot intact. Older versions can recover recorded fields from their PNG or illustration note. Missing fields are shown as `unknown`.

For older NPC records with sparse facts, regeneration can recover attributed physical details from saved narration and prior portrait metadata. Recovered details stay in the artwork profile. If no supported appearance is available, the bridge asks for an appearance override or an indexed description before rendering.

### ComfyUI workflow selection

| Foundry chat command | Result |
| --- | --- |
| `(list checkpoints)`, `(list loras)` | Read the installed inventory from ComfyUI. |
| `(load checkpoint NAME \| SCOPE)` | Select a compatible installed checkpoint. |
| `(load lora NAME \| MODEL \| CLIP \| SCOPE)` | Add or update a LoRA in the ordered stack. One strength sets both inputs. Omit both strengths to use 0.60 and 0.65. |
| `(unload lora NAME \| SCOPE)` | Remove a LoRA. Use `all` to disable the stack. |
| `(artwork reference IMAGE \| DENOISE \| SCOPE)` | Guide generation using an existing ComfyUI input image and img2img. Use `off` as the image to disable it. Denoise defaults to 0.60 and lower values retain more of the reference. |
| `(artwork status)`, `(artwork status npc:NAME)` | Show SQLite model selections, scheduler priority, and bridge and ComfyUI queue counts. |
| `(artwork priority gameplay)` | Set the idle delay before artwork submits. `gameplay` waits three seconds, `balanced` waits one second, and `artwork` submits as soon as Ollama is idle. |

Omit the scope to update the NPC defaults, or use `npc`, `creature`, `environment`, or `npc:NAME`. Supply an empty field when skipping a positional argument, as in `(artwork reference off \| \| npc:Varek)`. Names are matched case-insensitively. A partial name with several matches returns the choices. Choices are saved in SQLite and apply to subsequent renders. Foundry's optional model and CLIP sliders override the default stack strengths for that world. An explicitly configured NPC stack keeps its own strengths.

The bridge checks installed files and architecture metadata for new combinations. ComfyUI can return HTTP 404 from its metadata endpoint for an installed file. When metadata is unavailable, the bridge runs a small compatibility render before saving the selection. A failed or busy probe leaves the previous selection active. A successful probe confirms execution, while artistic compatibility remains model-dependent. Keep compatible checkpoints and LoRAs in ComfyUI's model directories. The bridge supports up to four LoRAs and leaves model installation to the operator. Reference guidance needs a compatible workflow and an image already in ComfyUI's input inventory.

Established clothing and equipment take priority. When unspecified, the portrait prompt uses practical fantasy clothing and gear appropriate to the recorded occupation and culture. Inferred wardrobe details are prompt guidance only.

One bridge render runs at a time, with queued manual renders ahead of automatic work. Artwork waits for active Ollama requests before submitting and defers while ComfyUI already has work. Narration can continue after a render starts. The bridge cannot preempt GPU work already running or control VRAM allocation by either service.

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

The Python tests use synthetic data and temporary databases. See [CONTRIBUTING.md](CONTRIBUTING.md) for compatibility checks, versioning, development snapshots, releases, and rollback. See [CHANGELOG.md](CHANGELOG.md) for the changes associated with each tag.

Run `python tests/benchmark_action_planning.py qwen3:8b --unseen` to measure the current interpreter. Repeat with `--previous-planner` for the preceding dev.9 pipeline. The reports include incorrect executable proposals, invalid plans, clarifications and timing. These benchmarks exercise classification with controlled context. [Foundry merchant smoke test](MERCHANT-SMOKE-TEST.md)

The local bridge writes a private request trace in `diagnostics/requests.jsonl` under the campaign database directory. It links player input, model proposals, validation, native Foundry results and narration by request ID. Request IDs stay out of gameplay chat. Treat the trace as private campaign data. Set `CIRCE_REQUEST_TRACE_FILE` to a separate path or to `off`. The bridge retains the current file and one rotated copy.

## Roadmap

![Circe dev.9 roadmap. Memory, scenes, artwork and PF2e checks have shipped in development checkpoints. The core inventory, equipment and commerce milestone is complete. Natural-language commerce is experimental. Combat and initiative are next, with living-world simulation planned.](docs/roadmap.png)

**Complete** · Phase 4B core inventory, equipment and commerce. The dedicated merchant window is the verified path. Natural-language trading is experimental.

**Planned** · Phase 4C combat and initiative. Later work covers the world clock, NPCs, settlements, factions, and economies. Circe's code uses the [GNU Affero General Public License v3](LICENSE). Foundry, Pathfinder compendiums, rulebooks and AI models are separate resources you install or supply yourself. [Third-party notices](THIRD-PARTY-NOTICES.md)
