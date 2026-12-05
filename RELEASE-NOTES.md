# Circe GM v10.1.0-dev.17.1

I fixed a knockout edge case in the Phase 4D.2 build. If a creature is immune to a condition the knockout would apply, Circe keeps the damage Foundry confirmed and asks me to rule before changing its conditions.

I tested the same Dying policy on an immune creature and a regular NPC. I also restarted Foundry with a Dying NPC, ongoing persistent damage, and a GM takeover in progress. Resume kept my HP edit, and persistent damage picked up on its next turn without repeating the previous tick.

I still handle death effects and massive damage at the table. A crash halfway through applying HP or conditions, or just before Circe saves its receipt, still needs a dedicated test.

Grab the Windows ZIP if you’re setting up Circe. The standalone Control Panel is unsigned. The full-size roadmap and checksums are in the downloads.

[Windows setup](INSTALL.txt) · [Combat walkthrough](docs/COMBAT-SMOKE-TEST.md) · [Changelog](CHANGELOG.md)
