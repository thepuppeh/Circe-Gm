# Circe command reference

Covers **Circe GM v10.1.0-dev.32**, Foundry module **9.29.0**. Start with the [player handbook](PLAYER-GUIDE.md) if you want to get into a game first.

## How to enter a command

- **Player** means something a player can ask for or do at the table. In this build, Circe chat goes through the **active Foundry GM client**. If you play from a separate client, ask the active GM to send the request. Your native Foundry chat, sheet, and owned-token controls still have their usual permissions.
- **GM** means a setting, campaign edit, or native action the active GM should manage. **Debug** means a repair, diagnostic, or old test entry point. Some commands are categorized by purpose even when the bridge itself does not check the role again.
- Type the parentheses in a parenthetical command. Commands are generally case-insensitive. Replace uppercase placeholders with actual names, text, or IDs. Square brackets here mean optional material and are omitted when typing a command. A vertical bar is a literal separator.
- Send explicit inventory commands and the last-exchange controls as their own messages. Use plain text names. For an ambiguous item or actor, the Foundry document ID is useful where supported. For a memory lookup, supply a name, alias, or subject.
- With **Direct Circe chat** on, enter parenthetical commands straight into chat. With it off, use `/circe (history the ferry)` or turn direct chat back on. Parenthetical text inside quoted dialogue is part of the speech. OOC replies are not automatically whispered. [Chat examples and setup](PLAYER-GUIDE.md#talk-and-take-actions)

## Foundry slash commands

| Form | Who | What it does |
| --- | --- | --- |
| `/circe` | Player via GM | Shows a hint about using Circe chat. |
| `/circe TEXT` | Player via GM | Sends a turn or parenthetical request directly to Circe. Example `/circe (inventory)`. In Structured RP mode, quoting still matters. |
| `/circe chat on` or `/circe chat off` | GM | Enables or disables intercepting ordinary typed chat in the active GM client. |
| `/circe sources on` or `/circe sources off` | GM | Toggles the **Show PDF evidence** world setting for Circe replies. Explicit rules and PDF lookups remain available. |
| `/circe bind NAME` | GM | Binds one exact-name PF2e character, ignoring case. Example `/circe bind Rowan Vale`. |
| `/circe character`, `/circe sheet` | Player via GM | Displays the bound Foundry character summary. |
| `/circe status` | Player via GM / debug | Displays the character summary, or status for the old potion tester when that is the active actor. |
| `/circe appearance` | Player via GM | Shows the optional saved appearance description. |
| `/circe appearance DESCRIPTION`, `/circe appearance clear` | GM | Sets the description, up to 1,200 characters, or clears it to rely on the sheet. Example `/circe appearance Copper spectacles and a short black braid.` |
| `/circe cancel-check` | GM | Cancels a pending **Manual** Circe check. The separate `(cancel action)` clears a pending clarification. |
| `/circe setup` | Debug | Creates or reports the legacy **Circe Potion Tester** NPC. A new tester gets one held minor healing potion. Create a normal character on the native Actors tab for play. |
| `/circe python drink` | Debug | Calls the old direct drink action. It can actually consume a minor healing potion for the active actor, subject to mechanics. Prefer native inventory or Medicine controls. |
| `/circe python`, `/circe python status` | Debug | Old bridge calls, still registered. Dev.32's direct bridge action implements `drink` only. Use `/circe status` for the sheet and **Check Health** for the bridge. |

Foundry owns commands like `/me`, `/emote`, `/ic`, whispers, and native rolls. In **Structured RP** with direct chat on, the active GM's `/me`, `/emote`, and `/ic` text is also sent to Circe as roleplay. Example `/me studies the broken hinge and asks, "Who closed this gate?"` In **Automatic** these slash forms stay native. Use plain prose to address Circe in that mode. With `/circe TEXT`, send the prose or dialogue itself. Nesting a Foundry slash command inside it is not the native emote path.

## Play, ask, and clarify

| Form | Who | Result |
| --- | --- | --- |
| `(Can we pause here for a minute?)` | Player via GM | Out-of-character discussion. In Structured RP, ordinary unquoted text also goes to OOC. OOC questions do not advance the story. Explicit commands may change settings or state. |
| `I check the wall for a way up. (Is it raining?)` | Player via GM | Automatic mode example with roleplay and a separate OOC question. |
| `(answer TEXT)` | Player via GM | Marks a reply to an open clarification. Example `(answer I use the rope already tied to the ledge.)`. Simple standalone answers can also work in or out of parentheses. |
| `(cancel action)` | Player via GM | Abandons the bound character's pending clarification. |
| `I try to climb the rough wall. (roll)` | Player via GM | Suggests a skill check for the attempted action. Use one roll hint per message. |
| `I try to climb the rough wall. (roll Athletics)` | Player via GM | Requests a specific eligible Foundry statistic. The planner and Foundry still validate it. A bare roll hint asks for an action description. |
| `(fall resolved)` | GM | Records that you have adjudicated the latest eligible public Climb fall in this context. Apply the actual outcome in Foundry first. A new attempt still has its own cost. |
| `(combat status)` | Player via GM | Shows the viewed native encounter state, round, and current combatant when supplied. |

Use the full skill name or a live Foundry statistic slug. Built-in short aliases are `acr` Acrobatics, `arc` Arcana, `ath` Athletics, `cra` Crafting, `dec` Deception, `dip` Diplomacy, `itm` Intimidation, `med` Medicine, `nat` Nature, `occ` Occultism, `prf` Performance, `rel` Religion, `soc` Society, `ste` Stealth, `sur` Survival, `thi` Thievery, and `prc` or `per` Perception. The current actor and action still have to support the requested statistic.

### Inline action hints

Put these after actual roleplay. In Structured RP, make the message in-character first. Example `/me asks to buy two daggers at the listed price. (buy)` These are hints, so a price question remains a question and a hypothetical does not authorize spending.

| Hints | Example or use |
| --- | --- |
| `(buy)`, `(sell)` | `I offer my spare dagger for sale to Nessa. (sell)` Use **Current Shop** if the intent, items, or price are unclear. |
| `(equip)`, `(unequip)`, `(use)` | `I draw my shortsword from its sheath. (equip)`. `(use)` points to owned consumable activation. |
| `(roll)`, `(roll SKILL)` | Attach one to a concrete attempted check. |
| `(travel)`, `(inspect)`, `(recall)` | Hint at travel, inspection, or a recollection. Confirm mapped travel in the World Map. Use `(recall TOPIC)` for a direct memory search. |
| `(attack)`, `(cast)` | Recognized as handoffs to Combat Actions, Spellcasting, or the native sheet. They apply no attack or spell effects. |

### Revising the last exchange

| Form | Who | Result |
| --- | --- | --- |
| `(elaborate)`, `(shorter)` | Player via GM | Asks the model for an alternate reading. The stored exchange, scene, and mechanics stay as they were. |
| `(cancel that)` | GM / player request | Withdraws the latest eligible story-only exchange for the bound character and rebuilds scene state. |
| `(retry)` | GM / player request | Withdraws an eligible latest story-only exchange and reruns the previous player action. If replacement fails, Circe attempts to restore the previous exchange. It is not a mechanical reroll. |

These forms are standalone. Pending rolls or action sequences block withdrawal. Verified or uncertain mechanical changes need native reconciliation before a story correction.

## Read the sheet, campaign, or a rulebook

| Form | Who | Result |
| --- | --- | --- |
| `(sheet)`, `(character sheet)`, `(character status)`, `(my character)`, `(my character sheet)`, `(my character status)` | Player via GM | Live Foundry character summary. |
| `(inventory)`, `(my inventory)` | Player via GM | Reads inventory and currency. |
| `(character)`, `(character NAME)` | Player via GM | Reads current-scene NPC facts or a named NPC, alias, or description. Bare `(character)` can fall back to the live sheet. Example `(character Nessa)`. |
| `(location)`, `(location NAME)` | Player via GM | Searches scene or known location memory. Example `(location Old Ferry)`. Ask in plain language for atlas directions or route information. |
| `(history)`, `(history TOPIC)`, `(history) TOPIC` | Player via GM | Reads recent campaign developments or a focused recollection. Example `(history ferry crossing)`. Use the trailing-topic alias as a standalone message. |
| `(recall TOPIC)` | Player via GM | Searches established memory. Example `(recall the river watch)`. |
| `(recap)`, `(recap the campaign)`, `(campaign recap)` | Player via GM | Recent campaign events. |
| `(known npcs)`, `(show known npcs)`, `(show my known npcs)` | Player via GM | Lists known visible NPCs in this campaign. |
| `(scene)`, `(scene status)` | GM / debug | Reads the scene ID and start turn, location hierarchy, active NPCs, conversation and unresolved events. |
| `(pdf TOPIC)` | Player via GM | Shows public PDF matches with book names, PDF pages and excerpts. Example `(pdf Treat Wounds)`. |
| `(pdf)` | Player via GM | Reuses a recent published-reference topic if one is available. Otherwise shows PDF library status. |
| `(rules QUESTION)` | Player via GM | Looks for applicable references and can show configured player-visible house rules. Example `(rules When can I Treat Wounds again?)`. Check the pages and make a ruling if needed. |
| `(pdf status)`, `(lore)`, `(lore status)` | Debug | Shows the local PDF indexing status. |
| `(pdf search TOPIC)`, `(lore search TOPIC)` | GM / debug | Searches public PDF passages and logs matches in Obsidian’s player PDF Reference Log. Example `(lore search aid)`. Use `(pdf TOPIC)` to read excerpts in chat. |
| `(index pdfs)`, `(reindex pdfs)`, `(scan pdfs)`, `(index lore)`, `(reindex lore)`, `(scan lore)` | Debug | Starts or requests the local incremental PDF scan and clears the bridge’s lookup cache. |

## Market and explicit transactions

`(market)` shows discovered shops and business types available in the current established settlement. `(market TYPE)` requests a shop of that type. In the active GM session it can discover and provision a merchant. It does not purchase anything. `(set settlement NAME)` initializes or corrects settlement context without moving the party or finishing a journey. Example `(set settlement Rosegate)`. Resolve active travel first if settlement changes are blocked.

| Market type | Accepted labels for `TYPE` |
| --- | --- |
| Smithy | `smithy`, `smith`, `blacksmith`, `armorer`, `armourer`, `weaponsmith` |
| Apothecary | `apothecary`, `herbalist`, `alchemist` |
| Outfitter | `outfitter`, `merchant`, `shopkeeper`, `trader`, `peddler`, `chandler` |

For ordinary shopping, ask about stock and open **Current Shop**. The following explicit forms are active-GM fallbacks. Send each as its own message, with an owned PF2e character bound. A stock or currency check and confirmation still apply. During combat use the native sheet or supported controls in Combat Actions. Quantities default to one. For a negotiated buy or sell, the last field is the agreed **total**, not the unit price. Use denominations such as `2 gp 5 sp` or `35 cp`, with each denomination at most once.

| Syntax | Example and result |
| --- | --- |
| `(buy ITEM \| MERCHANT [\| QTY [\| TOTAL]])` | `(buy Dagger \| Nessa's Shop \| 2 \| 35 cp)` buys two existing items at the reviewed total. |
| `(sell ITEM \| MERCHANT [\| QTY [\| TOTAL]])` | `(sell Dagger \| Nessa's Shop)` sells one owned item. The explicit sale defaults to half its native PF2e price. The live shop can show different terms. |
| `(loot ITEM \| LOOT ACTOR [\| QTY])` | `(loot Rope \| Camp Cache)` takes an item from a managed loot pile. Use **Encounter Resolution** for eligible defeated NPCs. |
| `(gift ITEM \| RECIPIENT [\| QTY])` | `(gift Rope \| Nessa)` moves an owned item to an existing character or NPC. |
| `(drop ITEM \| LOOT ACTOR [\| QTY])` | `(drop Rope \| Ground Pile)` moves an item to an existing loot pile. |
| `(equip ITEM)`, `(unequip ITEM)` | `(equip Shortsword)` or `(unequip Shortsword)` changes an owned item’s native carry state where supported. |
| `(switch OLD \| NEW)` | `(switch Shortsword \| Dagger)` puts away one item and readies another, if the sheet permits it. |
| `(use ITEM)` | `(use Antidote (Lesser))` attempts native activation of the owned consumable. The exact item name can include its printed parentheses. |
| `(ammo AMMUNITION \| WEAPON [\| USES])` | `(ammo Arrows \| Shortbow \| 2)` spends compatible ammunition uses. It does not roll a Strike. |
| `(receipt ID)` | Debug. Resends a completed native transaction receipt. It does not move items or currency again. |
| `(inventory-resolve ID)` | GM/debug. Review native sheets and reconcile an interrupted request, then confirm closing it. The hub’s **Review Inventory Ledger** can find the open request for you. |

## Campaign maintenance and diagnostics

These are GM or debug tools. Run them on the intended world and check the response before trying again.

| Syntax | Example and result |
| --- | --- |
| `(delete TEXT \| REASON)` | `(delete the blue lantern \| The lantern was never there)` removes one literal occurrence from saved text. |
| `(correct OLD \| NEW)` | `(correct blue lantern \| brass lantern)` replaces a single literal occurrence. |
| `(delete #TURN \| REASON)`, `(correct #TURN \| NEW)` | `(delete #42 \| Duplicate turn)` suppresses the turn. `(correct #42 \| Nessa closed the shop.)` replaces its GM narration. |
| `(delete #TURN TEXT \| REASON)`, `(correct #TURN OLD \| NEW)` | `(correct #42 blue lantern \| brass lantern)` confines the edit to that text in turn 42. Matching several turns gives a preview. Multiple occurrences within a turn need a longer excerpt. |
| `(undo correction ID)`, `(undo correction #ID)` | `(undo correction 7)` undoes a correction. Undo newer revisions of that turn first. |
| `(correct NAME: PROPERTY is VALUE)`, `(retcon NAME: PROPERTY is VALUE)` | `(retcon Nessa: hair is silver)` corrects an exact fact on a uniquely known record. |
| `(rename npc OLD to NEW)` | `(rename npc River Guide to Nessa Vale)` renames an NPC and retains facts and aliases. If the destination already exists, the code can merge the records. Check identities first. |
| `(merge npc OLD into CANONICAL)` | `(merge npc Nessa into Nessa Vale)` consolidates verified duplicates. |
| `(hide npc NAME)`, `(restore npc NAME)` | Removes or returns the record in visible retrieval and exports, retaining it in SQLite. |
| `(hide npc NAME from WORLD)`, `(restore npc NAME from WORLD)` | `(hide npc Nessa from demo-world)` targets a particular campaign ID. Omit `from WORLD` for the active world. |
| `(scene repair TURN)` | `(scene repair 42)` reassesses the latest eligible saved turn for supported scene updates. Use the turn number without a hash. |
| `(memory)`, `(memory status)` | Counts saved and indexed exchanges, pending work, and other memory details. |
| `(memory retry)` | Queues pending memory extraction again. It does not replay the player action. |
| `(memory backups)` | Lists local daily SQLite snapshot status and retention. |
| `(memory conflicts)` | Shows recorded fact conflicts and ambiguous identities with their sources. |
| `(memory route)` | Shows the last retrieval sources, scores, duration, and context size. |
| `(retrieval status)` | Shows selected backend, last backend used, and index health. |
| `(models)`, `(model status)` | Reports selected and loaded Ollama models. The ordinary Foundry entry point works without a bound actor when direct chat is enabled. Choose models in **Circe AI Models** settings. |

Corrections change effective campaign memory and generated exports. They do not undo a Foundry roll, move an item, alter hand-written notes, or rewrite old backups.

## Artwork

### Rendering and saved portraits

| Form | Who | Result or example |
| --- | --- | --- |
| `(render NAME)` | Player via GM | Reuses saved art where available or queues a render for a known subject. Example `(render Nessa)` or `(render Old Ferry)`. |
| `(render species NAME)` | Player via GM | Requests generic species art. Example `(render species wolf)`. |
| `(render NPC in LOCATION)`, `(render NPC at LOCATION)` | Player via GM | Requests a known NPC in a scene. Example `(render Nessa at Old Ferry)`. |
| `(render again NAME)`, `(render NAME again)` | Player via GM | Regenerates using a new seed. |
| `(render NAME \| GUIDANCE)`, `(render again NAME \| GUIDANCE)` | Player via GM | Nonempty guidance requests a new version with one-time art guidance. Example `(render again Nessa \| blue scarf, soft side lighting)`. |
| `(render status)` | Debug | Shows render support and configuration, including the reporting Foundry module version. |
| `(auto art on)`, `(auto art off)`, `(auto art status)` | GM | Controls or reads the bridge's local automatic artwork setting. Foundry has a separate world setting. |
| `(portrait profile NAME)` | Player via GM | Shows established visual facts and artwork overrides for a known NPC. |
| `(portrait profile NAME \| JSON)` | GM | `(portrait profile Nessa \| {"appearance":{"hair":"silver"},"settings":{"detail":"high"}})`. Replaces only the supplied maps. Example `{"appearance":{}}` clears that map. |
| `(portrait versions NAME)` | Player via GM | Lists version IDs with current or locked status, checkpoint, LoRAs and strengths, and seed. |
| `(portrait details NAME \| ID)` | Player via GM | Shows recorded metadata, including positive and negative prompts, sampler, steps, CFG, resolution, and reference image where available. |
| `(portrait prompt NAME)`, `(portrait prompt NAME \| ID)` | Player via GM | Shows saved prompts for the preferred or requested version. |
| `(portrait restore NAME \| ID)` | GM | Selects a saved portrait even while locked. Example `(portrait restore Nessa \| 12)`. |
| `(portrait lock NAME)`, `(portrait unlock NAME)` | GM | Keeps a preferred portrait or releases that preference. Regeneration while locked can save a new version without changing the displayed preference. |

Profile settings include `coverage`, `pose`, `realism`, `detail`, Boolean `consistency`, and text fields `positive` and `negative`. For example, `coverage: "modest"`, `pose: "dynamic"`, `realism: "painted"`, and `detail: "high"` are valid values in JSON. Appearance override keys include `hair`, `eyes`, `face`, `clothing`, and `equipment`. Overrides apply to art. Established world facts stay in memory. Adult-only choices require confirmed age and obey the built-in restrictions. Missing legacy render metadata is shown as unknown.

### ComfyUI model and queue controls

These commands are for the GM or host. Illustrative model names below must match something already installed. No command downloads a model. Case-insensitive partial matches work when unique. Scope defaults to `npc`. Use `npc`, `creature`, `environment`, or `npc:NAME`. Keep the separators when skipping middle fields.

| Syntax | Example and result |
| --- | --- |
| `(list checkpoints)`, `(list loras)` | Lists installed ComfyUI models. |
| `(load checkpoint NAME [\| SCOPE])` | `(load checkpoint fantasy-xl \| environment)` selects an installed checkpoint after compatibility checks. |
| `(load lora NAME [\| MODEL [\| CLIP [\| SCOPE]]])` | `(load lora brushwork \| 0.6 \| 0.7 \| npc:Nessa)`. Adds or updates a slot in the ordered stack. One strength sets both values. Defaults are 0.60 and 0.65. The numerical range is −2 to 2, with up to four LoRAs in a stack. |
| `(unload lora NAME [\| SCOPE])` | `(unload lora all \| creature)` clears the scoped stack. A name removes that entry. |
| `(artwork reference IMAGE [\| DENOISE [\| SCOPE]])` | `(artwork reference ferry.png \| 0.55 \| environment)`. Uses an existing relative ComfyUI input filename and a compatible workflow. Denoise defaults to 0.60, allowed from 0.30 to 0.95. |
| `(artwork reference off [\| \| SCOPE])` | `(artwork reference off \| \| npc:Nessa)` disables a reference. |
| `(artwork status [SCOPE])` | `(artwork status npc:Nessa)` reports effective model settings and queue information. |
| `(artwork priority gameplay)`, `(artwork priority balanced)`, `(artwork priority artwork)` | Sets how soon artwork is submitted once Ollama is idle. Delays are three seconds, one second, and no added delay respectively. |

### Optional narration tone

These GM settings control the local bridge’s narration style, independently of artwork and mechanics. Read with `(tone status)` or `(tone?)`. The same forms accept `flirtation` and `lewd` in place of `tone`, with optional `level`. Set with `(tone 20)`, `(tone to 20%)`, `(tone at 20)`, or `(tone = 20)`. An optional `set` or `change` prefix accepts the same named forms, with optional `the`, as in `(set the tone level to 20%)`. The legacy prose form is `(make it 20% flirtatious)`. It also accepts `set`, `have`, or `keep` in place of `make`, optional `for now` before the verb, optional `it` and `at` or `to` before the number, and `lewd` in place of `flirtatious`. The value must be 0–100.

## Use the panels for these

Dev.32 registers no standalone Circe chat command to spend a combat action, start or advance combat, Strike, cast, Sustain, apply arbitrary conditions, advance the world clock, start a mapped journey, run a watch, or complete daily preparations. Use the native tracker, character sheet, and dedicated [gameplay windows](PLAYER-GUIDE.md#use-the-gameplay-hub). A recognized natural-language attempt can ask a question or point you to the right control. If Circe proposes a different action, cancel and use the panel.

[Player handbook](PLAYER-GUIDE.md) · [Installation](INSTALL.txt) · [Detailed gameplay and recovery notes](docs/GAMEPLAY.md)
