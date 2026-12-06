# Circe GM

I started Circe because I wanted a proper local AI gamemaster for Pathfinder 2e. I wanted her to remember who I'd met, follow the rules, and let me wander off the obvious path. Eventually I'd like her to run a living world that keeps going when the party is somewhere else. Right now, **Foundry VTT handles the Pathfinder 2e mechanics**, and Circe runs the story.

[Download the Windows ZIP](https://github.com/thepuppeh/Circe-Gm/releases/download/v10.1.0-dev.29/Circe-GM-v10.1.0-dev.29-windows-x64.zip) · [Browse releases](https://github.com/thepuppeh/Circe-Gm/releases) · [Installation guide](INSTALL.txt)

## What she can do now

**Remember the campaign.** She keeps track of NPCs, conversations, and past events. I can ask how a fight ended and what time it is in the same message. If the record is missing, she can still answer the clock question. I can look up a rule in my own PDFs or export notes to Obsidian. Private GM notes stay out of player-facing replies.

**Make it my own.** I can use ComfyUI for portraits and scenery, keep favourites, or restore earlier versions. The Windows Control Panel runs the bridge, checks services, and keeps test and live profiles separate. I can pick local models for narration, planning, and memory.

### A trip with Circe

**Stock up and pick a road.** I can buy rations and equipment from a merchant who remembers what’s in stock. I bring my own map data, pick a destination in the World Map, and approve estimated stretches where the roads run out. The route and the campaign clock keep their place between sessions. I can use Golarion’s calendar or make my own. [World Map and import guide](docs/WORLD-MAP.md)

**See what happens on the way.** One character can Scout while another Searches, with secret checks in Foundry and discoveries Circe can remember. A traveller, hazard, or deadline can stop the trip. If I turn on survival, she uses the party’s actual rations and water and warns me when we’re running low. [Exploration guide](docs/EXPLORATION.md) · [Survival guide](docs/SURVIVAL.md)

**Fight, recover, and carry on.** Circe can run supported enemy turns in Foundry. Enemies move, attack, reload, and cast spells from their sheets. Creature lore helps shape their tactics and morale. I can pause for a reaction or take over when a ruling is needed. After the fight I can award XP, claim loot, and spend time treating wounds before heading back to the road. [Combat walkthrough](docs/COMBAT-SMOKE-TEST.md)

**Stop for the night.** I can camp alone, assign rotating watches, or rest in a room we’ve found. If something wakes us up, Circe saves the sleep we’ve already had. Recovery and daily preparations happen separately, and I still choose my spells on the Foundry sheet. We can pick up the same route in the morning. [Rest and Camp guide](docs/REST-CAMP.md) · [Integrated adventure test notes](docs/INTEGRATED-EXPLORATION.md)

## A look at Circe

![Circe Control Panel showing its services](docs/screenshots/control-panel.png)

![A Foundry merchant window with demo stock and prices](docs/screenshots/merchant.png)

![Circe Combat Actions showing a targeted Strike in Foundry](docs/screenshots/combat.png)

## How it fits together

**Ollama** runs the AI locally and **Python** connects it to Foundry. **SQLite** saves the campaign, optional **LanceDB** helps find older memories by meaning, **Obsidian** shows exported notes, and **ComfyUI** makes artwork. You bring your own models, rulebooks, and Foundry licence.

## Want to try it?

The Windows ZIP is for 64-bit Windows. You’ll need Python 3.10+, Ollama, and Foundry VTT with PF2e. I tested this release in Foundry 14. I’d start with a small model and **16 GB of RAM**, or aim for **32 GB** for larger models and artwork. A compatible GPU helps. [Installation guide](INSTALL.txt)

## What’s next?

All six core exploration milestones are in place. In dev.29 I worked on getting Circe to handle several questions in a turn and let quiet moments play out. She can still miss a price, give current HP when I ask about healing from last night, or need an NPC’s name again. Some emotes still get a status reply, and freeform narration can invent details about my character. I still use the panels for shopping and travel. Crash recovery partway through a native write needs more testing. [Combined-query notes](docs/COMBINED-QUERIES.md)

Longer term, I’d like the wilderness to have its own creature populations and see how that changes the stories we find on the road.

![Circe’s twelve-section roadmap, including exploration, survival, camping, and future wilderness simulation](docs/roadmap.png)

[Download the full-size roadmap PNG](https://github.com/thepuppeh/Circe-Gm/releases/download/v10.1.0-dev.29/Circe-Living-World-Roadmap-dev.29.png)

If you want to try Circe, share how she gets on in your campaign, or just see where this goes, [come hang out on Discord](https://discord.gg/JpqAFunSU6).

[Gameplay guide](docs/GAMEPLAY.md) · [Control Panel](CONTROL-PANEL.md) · [Technical notes](docs/TECHNICAL.md) · [Changelog](CHANGELOG.md)

[AGPL-3.0 licence](LICENSE) · [Third-party notices](THIRD-PARTY-NOTICES.md)
