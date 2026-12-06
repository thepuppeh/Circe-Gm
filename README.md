# Circe GM

Circe is a local AI gamemaster for Pathfinder 2e. I started her because I wanted a GM that could remember a campaign from one session to the next and run it using the actual game rules. The bigger idea is a world where people and places keep changing even when the party is somewhere else. For now, Circe narrates the game and Foundry VTT handles the mechanics.

[Download the Windows ZIP](https://github.com/thepuppeh/Circe-Gm/releases/download/v10.1.0-dev.30/Circe-GM-v10.1.0-dev.30-windows-x64.zip) · [Browse releases](https://github.com/thepuppeh/Circe-Gm/releases) · [Installation guide](INSTALL.txt)

## What Circe does

### Campaign memory and rules

Circe remembers NPCs, conversations, discoveries, and past encounters. She can answer several questions in one turn, using the campaign record for what happened and Foundry for things like current HP and inventory. Private GM notes stay out of player replies. Campaign notes can be exported to Obsidian.

Rules lookup searches your local PDFs and shows the book and page when it finds a possible match. It can also show a house rule you've entered. [Rules lookup guide](docs/RULES-ADJUDICATION.md)

### Combat and magic

Circe runs supported enemy turns in Foundry. Enemies move, attack, reload, and cast spells from their sheets. Creature lore can influence their tactics and when they retreat. Players can pause for reactions, and the GM can take over when a rule needs a decision. Foundry handles initiative, movement, conditions, damage, dying, and recovery.

Spellcasting supports targeting, saves, damage, healing, and some ongoing effects. After a fight, Circe can track the outcome and help manage XP and loot. Medicine actions use Foundry. [Combat guide](docs/COMBAT-SMOKE-TEST.md)

### Travel, supplies, and rest

The World Map plans routes from imported geography. Where the road data runs out, Circe marks the estimated stretches. Journeys and the campaign clock keep their place between sessions. The clock uses Golarion’s calendar or a custom one and can track deadlines.

Circe handles exploration activities such as scouting and searching, including secret checks and persistent discoveries. With survival enabled, she tracks actual food and water, warns the party when supplies are low, and can pause travel. Shops keep their stock between visits.

The Rest and Camp panel supports solo camps, group watches, and interrupted rest. Recovery and daily preparations are separate, so players still choose their prepared spells on the Foundry sheet. [World Map](docs/WORLD-MAP.md) · [Exploration](docs/EXPLORATION.md) · [Survival](docs/SURVIVAL.md) · [Rest and Camp](docs/REST-CAMP.md)

### Artwork and setup

Circe can make portraits and scenery through ComfyUI, with saved versions for artwork you want to keep. The Windows Control Panel starts the bridge, checks services, and keeps test and live profiles separate. Narration, planning, and memory can use different local models.

## A look at Circe

![Circe Control Panel showing its services](docs/screenshots/control-panel.png)

![A Foundry merchant window with demo stock and prices](docs/screenshots/merchant.png)

![Circe Combat Actions showing a targeted Strike in Foundry](docs/screenshots/combat.png)

## Getting started

You’ll need 64-bit Windows for the packaged Control Panel, Python 3.10+, Ollama, and Foundry VTT with PF2e. I’d start with a small model on 16 GB of RAM. Larger models and artwork are more comfortable with 32 GB and a compatible GPU. [Installation guide](INSTALL.txt)

Ollama runs the models locally, and a Python bridge connects them to Foundry. SQLite stores the campaign, with optional LanceDB for semantic memory search. Obsidian and ComfyUI are optional. Bring your own models, rulebooks, and Foundry licence. There’s no paid cloud AI subscription to set up.

## Where it stands

This is still a prerelease. Circe can misread unusual actions, choose a poor discretionary DC, or miss the right rulebook page. In dev.30, the public rules lookup shows pages to check while the GM makes the ruling. Shopping and travel panels are the paths I’d use when a chat request needs to work reliably. [Combined-query notes](docs/COMBINED-QUERIES.md) · [Rules test notes](docs/RULES-ADJUDICATION.md)

Longer term, I’d like the wilderness to have its own creature populations and see how that changes the stories that come out of it.

![Circe’s twelve-section development roadmap](docs/roadmap.png)

[Download the full-size roadmap PNG](https://github.com/thepuppeh/Circe-Gm/releases/download/v10.1.0-dev.30/Circe-Living-World-Roadmap-dev.30.png)

If you’d like to try Circe, talk about the project, or see where it goes, [come hang out on Discord](https://discord.gg/JpqAFunSU6).

[Gameplay guide](docs/GAMEPLAY.md) · [Control Panel](CONTROL-PANEL.md) · [Technical notes](docs/TECHNICAL.md) · [Changelog](CHANGELOG.md)

[AGPL-3.0 licence](LICENSE) · [Third-party notices](THIRD-PARTY-NOTICES.md)
