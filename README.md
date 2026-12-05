# Circe GM

Circe is a little project I started because I wanted a proper local AI gamemaster for Pathfinder 2e. I wanted her to remember who I'd met, follow the rules when they mattered, and let me see what happened if I went somewhere I wasn't expected. Eventually I'd like her to run a living world where things happen even when the party is somewhere else. For now, **Foundry VTT handles the Pathfinder 2e mechanics**, and Circe runs the conversation around them.

[Download the Windows ZIP](https://github.com/thepuppeh/Circe-Gm/releases/download/v10.1.0-dev.22/Circe-GM-v10.1.0-dev.22-windows-x64.zip) · [Browse releases](https://github.com/thepuppeh/Circe-Gm/releases) · [Installation guide](INSTALL.txt)

## What she can do now

**Remember the campaign.** Circe keeps track of scenes, conversations, and past events across sessions. She can recall what happened earlier, tie a nickname back to a known NPC, and use your own rulebook PDFs to look up relevant passages. If you like keeping a campaign wiki, she can export notes to Obsidian.

**Handle checks, gear, and shopping.** Foundry supplies the numbers for PF2e checks and keeps track of your inventory, equipped gear, and coins. Merchants keep their stock between visits. Open the shop window to browse, compare prices, set a quantity, and buy or sell using your actual Foundry inventory and funds.

**Run a fight with Foundry.** Use the native combat tracker for initiative and turn order. The Circe panel tracks the three-action budget, Stride, Step, and reactions. Target a token to roll a melee, ranged, or unarmed Strike. Foundry supplies the attack modifier, AC, and damage roll. Circe tracks multiple attack penalties and handles ammunition and standard reloads alongside the action budget.

**Give the campaign a face.** ComfyUI can make portraits and scenery. You can keep a favourite portrait, regenerate it, or go back to an older version. The Windows Control Panel starts and stops the bridge, shows service health, and keeps test and live profiles separate. In Foundry you can choose different installed AI models for narration, planning, and memory.

**Let NPCs take their turns.** I can hand individual NPCs over to Circe or approve their actions one at a time. She can use your creature lore to give different opponents their own tactics. A pack might scatter after losing allies while a sentinel holds its post. Spellcasters use the spells they actually have in Foundry. They can look for a clear area, heal a wounded ally, or save a slot and use a cantrip. I can turn on **Pause for Reaction** to use an available Reactive Strike before the NPC moves on. If Circe gets stuck on a mechanical action, I can take over, resume from Foundry's current state, or skip it.

**Finish a fight and get back to the story.** In the encounter panel I can record who got away, accept a surrender, or agree to a ceasefire. Circe can award XP through Foundry and transfer actual items from an NPC’s inventory. She saves the outcome so it can come up again later in the campaign.

**Keep track of conditions and effects.** I can see what’s active, what PF2e has suppressed, and when an effect expires. Circe can use Stand and checks conditions before spending an action. I still step in for things like Escape or Retch when they depend on how the condition was applied.

**Handle knockouts and recovery.** I can see who’s Dying or taking persistent damage, roll recovery from the combat panel, or spend Hero Points to stabilize. I can give an important NPC the same Dying rules as a player character.

**Patch people up.** I can Treat Wounds between fights or use Battle Medicine and First Aid in combat. Circe can draw and use an owned healing potion or elixir and charge the actions it takes.

**Cast spells.** I can choose a prepared spell, a heightened spell, or a cantrip from Circe’s panel. Foundry spends the slot or Focus Points and supplies the spell card. I can preview who’s in a spell’s area, roll native saves, and apply supported damage, healing, and effects from the same card. The combat panel also lets me Sustain supported ongoing spells.

**Keep campaign time.** I can use Golarion’s calendar or set up my own, record time spent waiting or travelling, and set deadlines that can stop a long advance. Foundry keeps the clock in step with combat, Medicine, and timed effects. I decide which events the players can see.

## A look at Circe

![Circe Control Panel showing its services](docs/screenshots/control-panel.png)

![A Foundry merchant window with demo stock and prices](docs/screenshots/merchant.png)

![Circe Combat Actions showing a targeted Strike in Foundry](docs/screenshots/combat.png)

## How it fits together

**Ollama** runs the AI models on your machine, and **Python** connects them to Foundry. Circe saves campaign history in **SQLite**. If you set up an embedding model, optional **LanceDB** helps her find older memories by meaning. **Obsidian** can show the notes she exports, and **ComfyUI** handles the optional artwork.

There’s no paid cloud AI subscription to sign up for. You’ll need your own Foundry licence, local models, rulebooks, and any artwork models or other resources you want to use.

## Want to try it?

The packaged Control Panel is for 64-bit Windows. You’ll need Python 3.10 or later, Ollama, Foundry VTT with the PF2e system, and Foundry 14 for the combat panel. I’d start with a smaller model on a machine with **16 GB of RAM**, and aim for **32 GB** if you want to run larger models or use artwork as well. A compatible GPU helps with local models and is especially useful for ComfyUI. The [installation guide](INSTALL.txt) has the setup steps.

## What’s next?

I’ve finished the core combat and spellcasting milestones and given the campaign a clock. I still handle tricky spell effects and decide what happens when a deadline comes due. Phase 4E.2 is next. Longer term, I want a world with independent NPCs, settlements, factions, and economies.

![Dark pink roadmap showing Phases 4C and 4D and the campaign calendar milestone complete](docs/roadmap.png)

[Download the full-size roadmap PNG](https://github.com/thepuppeh/Circe-Gm/releases/download/v10.1.0-dev.22/Circe-Living-World-Roadmap-dev.22.png)

If you want to try Circe, share how she gets on in your campaign, or just see where this goes, [come hang out on Discord](https://discord.gg/JpqAFunSU6).

[Gameplay guide](docs/GAMEPLAY.md) · [Control Panel](CONTROL-PANEL.md) · [Technical notes](docs/TECHNICAL.md) · [Changelog](CHANGELOG.md)

[AGPL-3.0 licence](LICENSE) · [Third-party notices](THIRD-PARTY-NOTICES.md)
