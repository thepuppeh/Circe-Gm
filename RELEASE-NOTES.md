# Circe GM v10.1.0-dev.31

This update is about picking up where Circe left off if Foundry stops halfway through an action. Circe now keeps better track of which steps were sent to Foundry and which ones came back confirmed. If she can’t tell whether a change went through, the GM can take over, resume, or skip it.

XP awards now run in order for each actor in the GM’s client. Supply days also stay open until Foundry confirms any fatigue changes, so recovery doesn’t charge for rations or water a second time.

In testing, the disposable Foundry server was stopped after a hit landed and before Circe got the receipt. The HP change survived the restart, and retrying the request didn’t deal damage again. Separate tests injected failures in Foundry during spellcasting, XP, loot, travel, supplies, rest, and daily preparations. There are still gaps around crashes during a native write, multi-target spells, and simultaneous XP awards from different GM clients. [Crash-recovery notes](docs/CRASH-RECOVERY.md)

The Windows ZIP is ready to try. The standalone Control Panel, full-size roadmap, and checksums are in the downloads too. Dev.31 is a prerelease. Version 1.0 will open the public beta. [Windows setup](INSTALL.txt) · [Changelog](CHANGELOG.md)
