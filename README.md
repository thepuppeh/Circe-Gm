# Circe GM

Circe is a little project I’ve been working on to make a proper local AI gamemaster for Pathfinder 2e. I wanted something that could remember my campaign, follow the rules, and eventually simulate a living world. Circe runs locally and uses Foundry VTT for the actual game mechanics.

## What she can do so far

- Remember characters, conversations, and campaign events.
- Look things up in your own rulebook PDFs.
- Run Pathfinder 2e checks, set up encounters in Foundry, and manage inventories, equipment, and merchants.
- Generate character portraits and scenery with ComfyUI.
- Export campaign notes to Obsidian.

There’s also a desktop control panel so you don’t have to mess around with command prompts every time you want to play. Buying and selling through chat is still experimental. Use the merchant window when you want to make a trade.

## What’s next?

Foundry handles initiative and turns, and I’ve added a panel for actions, Stride, Step and reactions. There’s still a lot of combat to build before I get to a proper world simulation with independent NPCs, settlements, factions, economies, and all that fun stuff.

![Circe GM roadmap for dev.11. Initiative, actions, movement and reactions are in. More combat mechanics and the world simulation are still ahead.](docs/roadmap.png)

## Want to try it?

It’s still very much in development, so expect bugs and things that don’t quite work yet. Grab a build from [Releases](https://github.com/thepuppeh/Circe-Gm/releases) and follow the [installation guide](INSTALL.txt).

[Control Panel](CONTROL-PANEL.md) · [Playing with Circe](docs/GAMEPLAY.md) · [Technical notes](docs/TECHNICAL.md) · [Changelog](CHANGELOG.md)

If you’re interested in the project or just want to hang around and see where it goes, [I’ve got a Discord too](https://discord.gg/JpqAFunSU6).

[AGPL-3.0 licence](LICENSE) · [Third-party notices](THIRD-PARTY-NOTICES.md)
