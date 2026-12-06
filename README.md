# Circe GM

I started Circe because I wanted a proper local AI gamemaster for Pathfinder 2e. I wanted her to remember who I'd met, follow the rules, and let me wander off the obvious path. Eventually I'd like her to run a living world that keeps going when the party is somewhere else. Right now, **Foundry VTT handles the Pathfinder 2e mechanics**, and Circe runs the story.

[Download the Windows ZIP](https://github.com/thepuppeh/Circe-Gm/releases/download/v10.1.0-dev.26/Circe-GM-v10.1.0-dev.26-windows-x64.zip) · [Browse releases](https://github.com/thepuppeh/Circe-Gm/releases) · [Installation guide](INSTALL.txt)

## What she can do now

**Remember the campaign.** She keeps track of NPCs, conversations, and past events. I can ask what happened last session, look up a rule in my own PDFs, or export notes to Obsidian.

**Handle checks, gear, and shopping.** Foundry supplies the numbers for checks, inventory, equipment, and coins. Merchants keep their stock between visits. I can browse, set a quantity, and buy or sell from the shop window.

**Make it my own.** I can use ComfyUI for portraits and scenery, keep favourites, or restore earlier versions. The Windows Control Panel runs the bridge, checks services, and keeps test and live profiles separate. I can pick local models for narration, planning, and memory.

### Combat

Circe can take supported enemy turns in Foundry. Enemies move into reach, strike, reload, and cast spells from their sheets. A spellcaster might save a slot, heal an ally, or wait for a clear shot. Creature lore shapes tactics and morale. Goblins might gang up and scatter when the fight turns. Mindless undead might keep coming.

Foundry handles the rolls, from initiative to saves. Circe tracks actions, movement, reactions, and multiple attack penalties. The panels cover spells, conditions, Dying, recovery, and Medicine. After a fight I can record retreat or surrender, award XP, and transfer loot.

I can let Circe run enemies, approve each action, or play the turns myself. **Pause for Reaction** lets me take an available Reactive Strike or pass. For anything that needs a ruling, I can take over in Foundry, then resume or skip the action. [Combat and calendar walkthrough](docs/COMBAT-SMOKE-TEST.md)

### Time and calendar

I can use Golarion’s calendar or bring my own. Combat, timed activities, and travel use the same persistent clock. I can schedule a deadline that interrupts travel and choose which events players see.

### World map and travel

I can bring in PathfinderWiki layers or my own maps and use them offline. In chat I can ask where we are, what’s nearby, or how long a trip might take. The World Map uses connected roads where available and offers wilderness estimates for gaps.

The party’s position and journey carry over between sessions. Natural-language travel is still experimental, so I confirm and advance trips in the World Map. Bring your own geography files. [World Map and import guide](docs/WORLD-MAP.md)

### Exploration

I can have one character Scout while another Searches. Those choices can change the party's pace or how we roll initiative. Searches can use secret Foundry rolls, and Circe can remember what we actually found.

A traveller, hazard or hostile encounter can interrupt a trip. I can play it out or start combat in Foundry, then carry on from the same spot. For now, I choose which creatures belong in the regional encounter roster. [Exploration guide](docs/EXPLORATION.md)

If I want food and water to matter, I can turn on supplies in the World Map. It shows what we’re carrying, how far it’ll stretch, and who’s getting hungry, thirsty or fatigued. I can buy rations, refill waterskins or spend time foraging. There’s also a more detailed mode for tracking exertion and Hustle. [Supplies and survival guide](docs/SURVIVAL.md)

### Rest and camp

I can camp alone, put the party on rotating watches, or settle into a room we’ve secured. If something wakes us up, Circe remembers how much sleep we got. Recovery and daily preparations are separate, and I still choose my prepared spells on the Foundry sheet. [Rest and Camp guide](docs/REST-CAMP.md)

## A look at Circe

![Circe Control Panel showing its services](docs/screenshots/control-panel.png)

![A Foundry merchant window with demo stock and prices](docs/screenshots/merchant.png)

![Circe Combat Actions showing a targeted Strike in Foundry](docs/screenshots/combat.png)

## How it fits together

**Ollama** runs the AI locally and **Python** connects it to Foundry. **SQLite** saves the campaign, optional **LanceDB** helps find older memories by meaning, **Obsidian** shows exported notes, and **ComfyUI** makes artwork. You bring your own models, rulebooks, and Foundry licence.

## Want to try it?

The Windows ZIP is for 64-bit Windows. You’ll need Python 3.10+, Ollama, and Foundry VTT with PF2e. I tested this release in Foundry 14. I’d start with a small model and **16 GB of RAM**, or aim for **32 GB** for larger models and artwork. A compatible GPU helps. [Installation guide](INSTALL.txt)

## What’s next?

Longer term, I’d like the wilderness to have its own creature populations. In Phase 4F, I want Circe to keep narration grounded and handle questions that ask for several things at once. For now, the Rest and Camp panel is the reliable way to check recovery and preparations together.

![Circe’s twelve-section roadmap, including exploration, survival, camping, and future wilderness simulation](docs/roadmap.png)

[Download the full-size roadmap PNG](https://github.com/thepuppeh/Circe-Gm/releases/download/v10.1.0-dev.26/Circe-Living-World-Roadmap-dev.26.png)

If you want to try Circe, share how she gets on in your campaign, or just see where this goes, [come hang out on Discord](https://discord.gg/JpqAFunSU6).

[Gameplay guide](docs/GAMEPLAY.md) · [Control Panel](CONTROL-PANEL.md) · [Technical notes](docs/TECHNICAL.md) · [Changelog](CHANGELOG.md)

[AGPL-3.0 licence](LICENSE) · [Third-party notices](THIRD-PARTY-NOTICES.md)
