# Contributing to Circe GM

Develop in a source checkout and validate integrations with a separate bridge installation, vault, and Foundry test world. Keep campaign databases, local settings, PDFs, generated artwork, credentials, model weights, and personal deployment scripts out of changes. Use synthetic fixtures for tests and review the full diff before submitting a change.

Run the Python tests and syntax checks in [README.md](README.md). For integration changes, follow the test-world checks in [INSTALL.txt](INSTALL.txt) and record what you exercised.

## Semantic Versioning

Repository releases use `vMAJOR.MINOR.PATCH`. Choose the bump by the effect on the documented user-facing contract, including configuration, the Foundry bridge protocol and supported actions, and campaign data interoperability.

- **MAJOR** for incompatible changes, such as a removed protocol field or a required configuration change without a compatible default.
- **MINOR** for backward-compatible functionality.
- **PATCH** for backward-compatible bug fixes.

Pre-releases use a suffix such as `vX.Y.Z-rc.1`. Record the bridge version reported by `/health` and the Foundry manifest version separately. Update each component's version when the release changes that component. When updating the Foundry module version, keep the manifest and client startup message in sync. The manifest currently identifies Foundry 13, while PF2e system compatibility must be established through testing.

For the current vault configuration change, `10.1.0-dev.1` is a candidate pre-release version because the original default still works and portable configuration is additive. Include the documented migration step for hand-edited launchers when packaging an update. Making a previously optional setting mandatory without a compatible fallback would require a major bump, including for a pre-release targeting that major version.

Current development builds are prereleases. The project’s 1.0 milestone opens the public beta. Beta updates will address gameplay feedback, bugs, balance, reliability, and performance. Completing the initial roadmap is the point at which public beta testing can begin.

## Development snapshots and tags

A commit ID identifies any development snapshot. To give a chosen snapshot a durable name, use an annotated tag such as `snapshot-YYYYMMDD-N`, where `N` distinguishes snapshots on the same date. Snapshot tags are outside the SemVer release sequence. Include the commit, test coverage, known gaps, and component versions in the annotation or accompanying notes.

```sh
git tag -a snapshot-YYYYMMDD-N <tested-commit> -m "Circe development snapshot with test and compatibility notes"
git show snapshot-YYYYMMDD-N
```

The existing `v9.5.0` and `v10.0.0` tags are lightweight historical tags. Preserve their original targets. Use annotated tags for future releases and named development snapshots, and keep each tag fixed to its original target. Issue a new version or snapshot name when corrections are needed.

## Release workflow

1. Choose the next version. Move shipped changes from **Unreleased** into a dated changelog entry and record any setup or migration steps.
2. Update the affected component version strings and install instructions. Run the tests and smoke-test the intended bridge and module pairing with disposable campaign and Foundry data.
3. Record the exact Git revision, component versions, Python version, Foundry and PF2e versions, local service and model versions tested, and any unverified combinations. Record database migration behavior and the last known compatible rollback revision.
4. On the final tested commit, create and review an annotated release tag. Substitute the actual version and tested commit in these examples.

   ```sh
   git tag -a vX.Y.Z <tested-commit> -m "Circe GM vX.Y.Z"
   git show vX.Y.Z
   ```

5. Build any distribution files from the tagged revision. Check their contents for local data, credentials, and deployment scripts. Include setup instructions, compatibility notes, and rollback instructions. Verify that the public Windows ZIP contains PLAYER-GUIDE.md and COMMANDS.md at its root. Review redistribution rights before any public release. Publish the release and its tag only when publication is approved.

## Compatibility and rollback

Check the Foundry payload and action contract, persisted campaign data, and configuration separately. A healthy bridge can still be paired with an incompatible client. Verify the full test-world flow for a supported pairing and test upgrades against a disposable copy of representative older data. Record any newly required setting, data migration, and whether an older version can read data written by the newer version.

Use a separate checkout or source export at the previous verified tag or commit to obtain rollback files. Restore the matching Python and Foundry components and follow [INSTALL.txt](INSTALL.txt) for database, export, and world-state recovery. Rehearse rollback before releasing a migration. Source rollback and data recovery are separate operations, and neither requires moving a Git tag.
