# Playing Circe

This guide is for **v10.1.0-dev.32**. Start here if you're setting up your first game or wondering which buttons to use. The [command reference](COMMANDS.md) covers exact syntax, aliases and what each command can change.

## Set up your first game

1. Download the [Windows ZIP](https://github.com/thepuppeh/Circe-Gm/releases/download/v10.1.0-dev.32/Circe-GM-v10.1.0-dev.32-windows-x64.zip), extract it somewhere you'll keep it, and follow the [installation guide](INSTALL.txt) to configure and start the bridge. You supply Foundry VTT with the PF2e system and your local Ollama models. PDFs, ComfyUI, Obsidian and LanceDB are optional.
2. Open or create a PF2e world in Foundry. Enable **Circe GM** in **Manage Modules**. If an older Circe tester module is enabled, turn it off. Keep separate campaigns and installation profiles in their own data directories.
3. In **Actors**, create a **Character**. Set up ancestry, heritage, background, class, skills, gear and any other choices on the native sheet. Give the player ownership and assign the character to their user if they use a separate login. Foundry supplies the stats and possessions Circe sees.
4. From the active GM session, type `/circe bind Rowan Vale` using the exact name of the character you made. Verify the binding with `/circe character`. Use `/circe appearance DESCRIPTION` if you want to add an appearance description the sheet doesn't have. The binding is shared by the world. Check the character and target before making a mechanical change.
5. Open **Circe Gameplay Hub** from the token controls. Pick somewhere to start, then play. If your campaign already starts in an established town, the GM can set the settlement with `(set settlement NAME)`. The party's mapped position and the named settlement are separate pieces of state.

In dev.32, Circe chat is handled by the active Foundry GM session. A separate player login can use supported owner-facing controls, such as their native sheet, turn and reaction controls. Some other windows require a GM. The guide calls those out below.

## Talk and take actions

The Foundry **Chat Interpretation Mode** setting changes how you send roleplay.

| What you want to do | Automatic | Structured RP |
| --- | --- | --- |
| Speak to an NPC | `I ask the innkeeper if there are any rooms left.` | `"Any rooms left for tonight?"` |
| Act or describe a gesture | `I move over to the empty bench and sit.` | `/me moves to the empty bench and sits.` |
| Combine an action and dialogue | `I put the map on the counter. "Have you been there?"` | `/me puts the map on the counter. "Have you been there?"` |
| Speak out of character | `(Can you explain how secret checks work?)` | `Can you explain how secret checks work?` |

Structured RP also handles native `/ic` and `/emote`. Straight and curly quotes work, including single quotes. Contractions are fine. You can put an OOC note after your roleplay, as in `"Could I see that dagger?" (What's the listed price?)`. Parentheses route the note separately. They don't make it private.

Ask plain questions about what you have, what happened, where you are or who an NPC knows. You can combine questions, such as “How hurt am I, and do I have anything that could help?” When Circe can't resolve a reference like “that one,” give her the item name or the NPC you're talking about. Current things like HP or coin come from Foundry. Past events come from campaign memory.

For an uncertain action, describe what you try and how. If you ask for a rules explanation, put it in parentheses, or use a direct lookup like `(rules When can I Treat Wounds again?)`. Circe can propose a check, and `(roll Athletics)` at the end of the action can indicate which skill you meant. A tag is a hint. Foundry still needs the actual statistic, and the circumstances still have to allow the action. In **Automatic** roll mode Circe requests the native roll, in **Confirm** you click to roll, and in **Manual** you make the matching native sheet roll with the correct actor. Secret checks retain their visibility. After a clarification, answer in chat or use `(answer TEXT)` if Structured RP would treat your reply as OOC. Use `(cancel action)` to abandon the pending action.

Natural-language execution is experimental. Ordinary dialogue, scene descriptions and read-only questions are good places to start. Circe can miss a quiet emote, misread a price or past-recovery question, choose an inappropriate DC, or lose track of an ambiguous NPC reference. She can also occasionally add an unsupported detail to the story. Use the dedicated windows for purchases, travel, combat and other changes you want confirmed. Check the native sheet or receipt before trying a mechanical action again.

## Use the Gameplay Hub

The hub shows the current location, time, combat and journey status where available. It also brings camp and pending GM decisions into view when relevant. **Refresh Status** rereads the current state. Opening a tool takes you to its existing window, so there's only one place that performs each operation.

| Hub control | Where it takes you |
| --- | --- |
| **Combat Actions** | The current encounter panel for action and reaction budgets, movement, attacks and turn controls. |
| **Spellcasting** | The GM's spellcasting window for the selected caster outside combat, or Combat Actions during an encounter. |
| **Inventory** | The native Inventory tab for the selected owned actor or assigned character. The GM can fall back to the bound character. |
| **Current Shop** | The GM's merchant window for the current conversation or shop. |
| **World Map & Travel** | The GM's atlas, route planning and active journey window. |
| **Exploration** | Pick activities and review discoveries or encounters. The GM resolves them. Separate-player activity requests still need more native testing. |
| **Supplies & Survival** | The survival section of the GM's map and travel window, with provisions and resupply information. |
| **Rest & Camp** | See the current rest and camp status. The GM runs the rest controls. Players can use the public summary and their own sheet shortcut. |
| **Campaign Clock** | Campaign date, time and player-visible deadlines. The GM handles clock changes and scheduling. |
| **Conditions & Effects** | Owners can inspect their actor's conditions and durations. The GM handles changes. |
| **Pause for Reaction** and **Review Reaction** | Set your own prompt preference or open an eligible reaction that's waiting for you. |
| **Campaign Memory** | Reveals **Recent Events**, **Known NPCs** and **Recall**. Run a lookup without posting a command to chat. |
| **GM Intervention & Recovery** | Pending decisions and recovery shortcuts. Depending on the issue, the GM can review the inventory ledger, campaign clock or interrupted combat operation. |

## Remember people, look up rules and make art

- **Campaign memory.** Ask what happened last time or open **Recent Events** and **Known NPCs**. `(history Rowan)` looks for relevant past events. `(character Rowan)` looks up the person. An NPC's claim is still a claim until there is evidence for it. Circe stores campaign history in SQLite. LanceDB can help find relevant memories, and Obsidian is an export for reading and browsing.
- **Rules.** Add your own rulebook PDFs through the installation settings. Use `(pdf Treat Wounds)` to look for source excerpts. Citations, page references and coverage depend on what's in your library. Circe prefers applicable Remastered material where available. If a lookup comes up short, check the source or ask the GM to rule.
- **Corrections.** If the story picked up a detail that shouldn't be canon, the GM can use the [correction controls](COMMANDS.md#revising-the-last-exchange) to correct or undo an exchange and retain an audit record. Treat a Foundry change separately. Review the authoritative state before changing HP, items or currency to reconcile a correction.
- **Artwork.** Configure your local ComfyUI and artwork settings to make portraits, creature art and scenes. NPC portrait versions are tied to the same identity across aliases. `(portrait prompt Rowan)` lets you inspect the prompt, `(render again Rowan)` requests a new version, and `(portrait versions Rowan)` lists past ones. The [artwork commands](COMMANDS.md#artwork) cover restoration, locking and model selection.

## Buy, sell and use gear

In an established shop, browse and ask about items normally. “What do you have for sale?” is a question, not a purchase. The GM can open **Current Shop** when you need the exact catalogue. It shows verified items, quantities and unit prices. Open the compendium links for item details. Pick **Buy** or **Sell**, enter a quantity, and review the confirmation before committing.

Merchant stock and prices persist. A merchant can lack an item, run out, or refuse to trade. Selling requires an owned item the merchant will accept. A purchase needs both stock and enough coin. After confirmation, check the sheet for the items and currency. If a natural request gets stuck, open the window and check whether it went through before submitting another order. Outside combat, use the native sheet for equipment or consumables when a natural request is unclear. During combat, use the available action controls and respect costs and requirements.

## Fight, cast spells and recover

1. **Start or join a fight.** The GM selects the participating tokens and uses **Prepare or join encounter with selected tokens** in the token controls. Roll native initiative in the Foundry tracker using Perception or another relevant statistic, then start the encounter. Use native turn controls or the owner-facing **End Turn** button.
2. **Take a turn.** Open **Combat Actions**. The GM can enable action tracking for the encounter. Read the available actions and separate reaction resource. Start a **Stride** to move across several drags using one tracked movement allowance, or **Step** for short movement where legal. Conditions and terrain can limit either. For a Strike, target the actual token and choose a listed attack. Circe uses the native roll, reach or range, ammunition and multiple attack penalty. Use the damage controls on verified hits and the supplied reload controls when required.
3. **Cast.** The GM opens **Spellcasting** for the selected caster outside combat. In a fight, open the spell controls in **Combat Actions**. Pick a spell and available rank from the actor's entry. Select legal targets or place the relevant area, then confirm the cast. Use **Review or resolve in Circe** on supported native spell cards to handle saves and supported effects. The panel also offers **Sustain** when appropriate. Have the GM handle unsupported targeting or spell-specific outcomes from the native card.
4. **React.** **Pause for Reaction** asks NPC automation to wait when you have an eligible supported reaction. You can react or pass. Turning the prompt off leaves the resource available and doesn't spend it for you. Some reactions still need manual timing or resolution.
5. **Run enemies.** The GM can choose Automatic, Confirm or Manual NPC automation. Supported NPCs can move, attack, cast, heal allies or retreat according to their tactics and the fight. Confirm mode lets the GM approve proposals. Your character stays under your control.
6. **Check injuries and end the fight.** **Conditions & Effects** shows what is active and when timed effects expire. In **Combat Actions**, the vitality controls show HP, temporary HP, persistent damage and Dying, with applicable recovery, stabilization and Heroic Recovery options. Use **Circe Medicine** from the token controls for supported treatment. For Treat Wounds, choose a qualified healer, an eligible patient and the required tools. Battle Medicine has its own feat and use limits. The GM can review encounter outcomes, XP and available loot in **Circe Encounter Resolution**. A retreat, surrender or unconscious combatant still needs the appropriate outcome. Circe leaves unsupported or ambiguous cases for the GM.

See [gameplay mechanics](docs/GAMEPLAY.md) and [rules adjudication](docs/RULES-ADJUDICATION.md) for details.

## Travel, explore and rest

1. **Set the clock and map position.** The GM sets a Golarion or custom starting date in **Campaign Clock** and uses **World Map & Travel** to establish the party's map position. The clock moves with verified activities, combat and intentional GM changes. Chat by itself doesn't advance time. Player-facing deadline views omit hidden GM events.
2. **Plan a journey.** Choose a destination and review the route, speed, estimated time and crossing warnings. A mapped route uses the imported network; an estimate fills in incomplete coverage and may need GM approval. Start and advance the journey in the travel window. If a crossing, encounter or deadline interrupts it, review the decision before resuming.
3. **Pick exploration activities.** Set what each character is doing, such as Scouting, Searching or Avoiding Notice. Relevant secret checks can reveal discoveries. Contextual encounters use GM-curated rosters and can pause the journey. The GM reviews the encounter before starting native combat.
4. **Check provisions.** In **Supplies & Survival**, compare the trip's projected needs with the food and water you actually have. The GM can choose Disabled, Standard or Detailed tracking and configure what happens when supplies run low. Use a merchant to buy supplies or an eligible Subsist activity to try to find them. Long travel and strenuous activities can cause fatigue. The module doesn't buy supplies for you.
5. **Make camp.** Open **Rest & Camp** to review the location, shelter, equipment, supplies and proposed rest time. Assign watches if the party has people to take them. Solo characters can camp too. Encounters or deadlines may interrupt rest. Resume the saved session when it's safe and use the panel to review eligible recovery.
6. **Prepare for the day.** Complete daily preparations separately. Review the native spell sheet and select your prepared spells yourself. Check the time, remaining supplies, conditions and refreshed resources before resuming the journey.

See the [world map](docs/WORLD-MAP.md), [exploration](docs/EXPLORATION.md), [survival](docs/SURVIVAL.md) and [rest and camp](docs/REST-CAMP.md) guides for setup and exceptions.

## When Circe needs the GM

The hub can show an interrupted operation or a decision Circe couldn't make safely. Open it and read what she tried, what was confirmed and what still needs attention.

- **Take Over** hands the affected work to the GM. Check the actor, clock, encounter or receipt in Foundry before making changes.
- **Resume** reads the current authoritative state again. Use it after reviewing or resolving the issue.
- **Skip** drops the unresolved action. It doesn't undo a completed result.

After a disconnect, check whether coin, items, HP, spell slots or time have already changed before retrying. Some interrupted writes require manual review even after restarting. See [crash recovery](docs/CRASH-RECOVERY.md).

If something goes wrong, note what you typed or clicked, what you expected and what actually happened. **Check Health** in the Control Panel can help you tell whether the bridge and optional services are reachable. The GM can review request traces locally. Keep campaign data, prompts with private facts and GM-only notes out of public bug reports. [Report an issue](https://github.com/thepuppeh/Circe-Gm/issues) or [ask on Discord](https://discord.gg/JpqAFunSU6).
