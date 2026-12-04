# Circe GM

Circe is a little project I started because I wanted a proper local AI gamemaster for Pathfinder 2e. I wanted her to remember who I'd met, follow the rules when they mattered, and let me see what happened if I went somewhere I wasn't expected. Eventually I'd like her to run a living world where things happen even when the party is somewhere else. For now, **Foundry VTT handles the Pathfinder 2e mechanics**, and Circe runs the conversation around them.

[Download the Windows ZIP](https://github.com/thepuppeh/Circe-Gm/releases/download/v10.1.0-dev.13/Circe-GM-v10.1.0-dev.13-windows-x64.zip) · [Browse releases](https://github.com/thepuppeh/Circe-Gm/releases) · [Installation guide](INSTALL.txt)

## What she can do now

**Remember the campaign.** Circe keeps track of scenes, conversations, and past events across sessions. She can recall what happened earlier, tie a nickname back to a known NPC, and use your own rulebook PDFs to look up relevant passages. If you like keeping a campaign wiki, she can export notes to Obsidian.

**Handle checks, gear, and shopping.** Foundry supplies the numbers for PF2e checks and keeps track of your inventory, equipped gear, and coins. Merchants keep their stock between visits. Open the shop window to browse, compare prices, set a quantity, and buy or sell using your actual Foundry inventory and funds.

**Run a fight with Foundry.** Use the native combat tracker for initiative and turn order. The Circe panel tracks the three-action budget, Stride, Step, and reactions. Target a token to roll a melee, ranged, or unarmed Strike. Foundry supplies the attack modifier, AC, and damage roll. Circe tracks multiple attack penalties and handles ammunition and standard reloads alongside the action budget.

**Give the campaign a face.** ComfyUI can make portraits and scenery. You can keep a favourite portrait, regenerate it, or go back to an older version. The Windows Control Panel starts and stops the bridge, shows service health, and keeps test and live profiles separate. In Foundry you can choose different installed AI models for narration, planning, and memory.

**Let NPCs take their turns.** I can hand individual NPCs over to Circe or approve their actions one at a time. They can close into melee, keep a good firing position, reload, or retreat. Foundry still runs the tracker, and the player keeps control of their own turn.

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

Phase 4C.5 is next. For now I still step in for things like pursuit behind walls, tricky reaction timing, and more involved combat effects. Natural-language mechanical actions are still experimental. After combat, I’d like to tackle independent NPCs, settlements, factions, and economies.

![Dark pink roadmap showing Phase 4C.4 and future plans for Circe](docs/roadmap.png)

If you want to try Circe, share how she gets on in your campaign, or just see where this goes, [come hang out on Discord](https://discord.gg/JpqAFunSU6).

[Gameplay guide](docs/GAMEPLAY.md) · [Control Panel](CONTROL-PANEL.md) · [Technical notes](docs/TECHNICAL.md) · [Changelog](CHANGELOG.md)

[AGPL-3.0 licence](LICENSE) · [Third-party notices](THIRD-PARTY-NOTICES.md)
