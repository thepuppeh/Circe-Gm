# Changelog

Versions identify Circe repository releases. Foundry module and bridge runtime versions can differ from the repository tag.

## Unreleased

- Extracted the PF2e Foundry adapter into `Python/pf2e_foundry.py`, retaining support for the legacy and current character payloads and the existing action responses.
- Added portable Obsidian path configuration through the environment or an ignored local JSON file, with a fallback for existing installations at the original default path. Blank section overrides use the vault's Player and GM folders.
- Enabled the existing PDF-folder setting for the running bridge.
- Added local setup, release, compatibility, and rollback instructions.

## v10.0.0

- Made Obsidian an export-only view of SQLite campaign memory and skipped unchanged generated note writes.
- Added selective name and alias routing, explicit recall, and memory diagnostics.
- Added daily backups of existing SQLite databases on startup before migration and synthetic memory tests.

## v9.5.0

- Recorded the baseline Circe bridge, campaign memory, artwork integration, and Foundry module.
