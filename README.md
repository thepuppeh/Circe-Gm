# Circe GM

Circe is a local AI gamemaster for Pathfinder 2e. I started her because I wanted a GM that could remember a campaign from one session to the next and run it using the actual game rules. The bigger idea is a world where people and places keep changing even when the party is somewhere else. For now, Circe narrates the game and Foundry VTT handles the mechanics.

## Try Circe

**Dev.32 is out and you can play it now.** Phase 4F.6 is focused on playing real campaigns and seeing where Circe needs work. This is still an experimental development build, so expect some rough edges.

[Download the Windows ZIP](https://github.com/thepuppeh/Circe-Gm/releases/download/v10.1.0-dev.32/Circe-GM-v10.1.0-dev.32-windows-x64.zip) · [Control Panel EXE](https://github.com/thepuppeh/Circe-Gm/releases/download/v10.1.0-dev.32/Circe-Control-Panel.exe) · [Installation guide](INSTALL.txt)

[Player guide](PLAYER-GUIDE.md) · [Command reference](COMMANDS.md)

The ZIP includes the Control Panel. Bring your own copy of Foundry VTT with PF2e, local Ollama models, and any rulebook PDFs you want Circe to look up. Ollama runs the AI on your machine, so there’s no cloud AI subscription to set up.

If you give her a go, I’d love to hear what worked and where she got stuck. [Report a bug](https://github.com/thepuppeh/Circe-Gm/issues) or [come chat on Discord](https://discord.gg/JpqAFunSU6).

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

### Gameplay Hub

Open the hub from Foundry's Token Controls to get to the shop, map, combat, and other panels from one place. It shows what’s happening in the campaign and highlights the controls that fit. You can look up past events without filling chat, and the GM can get back to decisions that need a hand. [Gameplay Hub guide](docs/GAMEPLAY.md)

## A look at Circe

<img src="docs/screenshots/gameplay-hub.png" width="420" alt="Circe Gameplay Hub in Foundry during a demo journey to Willowford">

![Circe Control Panel showing its services](docs/screenshots/control-panel.png)

![A Foundry merchant window with demo stock and prices](docs/screenshots/merchant.png)

![Circe Combat Actions showing a targeted Strike in Foundry](docs/screenshots/combat.png)

## Setup and rough edges

You’ll need 64-bit Windows for the packaged Control Panel and Python 3.10+ for the bridge. I’d start with a small model on 16 GB of RAM. Larger models and artwork are more comfortable with 32 GB and a compatible GPU. Obsidian and ComfyUI are optional. [Installation guide](INSTALL.txt)

Circe can still misread an unusual action, pick a poor DC, or miss a rulebook page. I’d use the shop and travel panels when a chat request needs to work reliably. [Rules lookup guide](docs/RULES-ADJUDICATION.md) · [Crash-recovery notes](docs/CRASH-RECOVERY.md)

## Roadmap to public beta

Version 1.0 is where I plan to start public beta. Right now I want to see how Circe holds up in actual campaigns. I’d like to add more varied encounters with weighted tables, background stories that keep going, and story hooks that branch and leave lasting consequences. The bigger living-world simulation is still ahead.

![Circe’s twelve-section roadmap from dev.32 playtesting to public beta and the future living-world simulation](docs/roadmap.png)

[Download the updated roadmap PNG](https://github.com/thepuppeh/Circe-Gm/releases/download/v10.1.0-dev.32/Circe-Roadmap-to-Public-Beta-dev.32.png)

[Gameplay guide](docs/GAMEPLAY.md) · [Control Panel](CONTROL-PANEL.md) · [Technical notes](docs/TECHNICAL.md) · [Changelog](CHANGELOG.md)

[AGPL-3.0 licence](LICENSE) · [Third-party notices](THIRD-PARTY-NOTICES.md)
