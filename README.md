# Circe GM

Circe is a little project I started because I wanted a proper local AI gamemaster for Pathfinder 2e. I wanted her to remember who I'd met, follow the rules when they mattered, and let me see what happened if I went somewhere I wasn't expected. Eventually I'd like her to run a living world where things happen even when the party is somewhere else. For now, **Foundry VTT handles the Pathfinder 2e mechanics**, and Circe runs the story and can take over supported enemy turns.

[Download the Windows ZIP](https://github.com/thepuppeh/Circe-Gm/releases/download/v10.1.0-dev.22/Circe-GM-v10.1.0-dev.22-windows-x64.zip) · [Browse releases](https://github.com/thepuppeh/Circe-Gm/releases) · [Installation guide](INSTALL.txt)

## What she can do now

**Remember the campaign.** Circe keeps track of scenes, conversations, and past events across sessions. She can recall what happened earlier, tie a nickname back to a known NPC, and use your own rulebook PDFs to look up relevant passages. If you like keeping a campaign wiki, she can export notes to Obsidian.

**Handle checks, gear, and shopping.** Foundry supplies the numbers for PF2e checks and keeps track of your inventory, equipped gear, and coins. Merchants keep their stock between visits. Open the shop window to browse, compare prices, set a quantity, and buy or sell using your actual Foundry inventory and funds.

**Give the campaign a face.** ComfyUI can make portraits and scenery. You can keep a favourite portrait, regenerate it, or go back to an older version. The Windows Control Panel starts and stops the bridge, shows service health, and keeps test and live profiles separate. In Foundry you can choose different installed AI models for narration, planning, and memory.

### Combat

Circe can run a fight from initiative through the aftermath using Pathfinder 2e’s mechanics in Foundry. Enemies can take their own turns, move around the battlefield, attack, cast spells, heal allies, and manage their resources. She uses creature lore to give them different tactics. Goblins might gang up on you and start backing off when things go badly, while a mindless undead creature might keep fighting.

Foundry handles initiative, movement, and the rolls. Circe tracks the three-action economy, reactions, and multiple attack penalties. The combat panels cover spell targeting and saves, conditions, Dying and recovery, and Medicine. When the fight ends, I can record a retreat or surrender, award XP, and transfer items from an NPC’s inventory.

I can let Circe run supported enemy turns, approve actions one at a time, or take over. **Pause for Reaction** gives me a chance to use an available Reactive Strike before the NPC moves on. If an effect needs a ruling, Circe hands it back to me so I can resolve it and resume. [Combat and calendar walkthrough](docs/COMBAT-SMOKE-TEST.md)

### Time and calendar

Circe keeps track of campaign time using Golarion’s calendar or a custom one. Combat and timed activities advance the same clock, so Foundry knows when effects expire. I can log a wait or a stretch of travel, and set deadlines that can stop a long advance. The clock and scheduled events carry over between sessions, and I choose which events the players can see.

This is the foundation for the living world I’m planning, where things will eventually happen even when the party is somewhere else.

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

The core combat, spellcasting, and campaign clock milestones are in place. Phase 4E.2 is next. Longer term, I want to see what happens when NPCs, settlements, factions, and economies start influencing each other.

![Dark pink roadmap showing Phases 4C and 4D and the campaign calendar milestone complete](docs/roadmap.png)

[Download the full-size roadmap PNG](https://github.com/thepuppeh/Circe-Gm/releases/download/v10.1.0-dev.22/Circe-Living-World-Roadmap-dev.22.png)

If you want to try Circe, share how she gets on in your campaign, or just see where this goes, [come hang out on Discord](https://discord.gg/JpqAFunSU6).

[Gameplay guide](docs/GAMEPLAY.md) · [Control Panel](CONTROL-PANEL.md) · [Technical notes](docs/TECHNICAL.md) · [Changelog](CHANGELOG.md)

[AGPL-3.0 licence](LICENSE) · [Third-party notices](THIRD-PARTY-NOTICES.md)
