# Circe Control Panel

On Windows, double-click **Circe Control Panel.exe**. The executable includes the panel’s Python and Tk runtime and opens without a console. Each profile still needs the Python executable for its bridge installation. Start Ollama and ComfyUI as usual when you need them.

To keep the panel on your desktop, first move the executable to its permanent folder, then click **Create desktop shortcut**. You can also right-click the executable and use **Send to → Desktop (create shortcut)** in Windows.

For development, **Start-Circe-Control-Panel.bat** opens the same interface from source. It uses Python 3.10 or later with Tcl/Tk support.

## Configure profiles

1. Select **Smoke-test** or **Live**, then open **Profiles**.
2. Select the Python executable and the folder containing that installation’s `circe_bridge.py`. Select its installed `circe-pf2e-gm` module folder, PDF directory, vault with separate `Player` and `GM` folders, and campaign data folder. The last folder holds `circe-campaign.sqlite3`. Select the existing installation’s actual data directory when reconnecting it.
3. Give Smoke-test its own dedicated root. Code updates require the Smoke-test bridge, module, vault, and campaign data folders to be inside it. The source checkout and the Live installation must be separate.
4. Save the profile. Both launchers use `%LOCALAPPDATA%\CirceControlPanel\profiles.json`. Rebuilding, moving or replacing the executable keeps those profiles. The theme and optional update source are stored alongside them in `preferences.json`. The panel opens on Smoke-test.
5. In **Profiles**, choose a local **Embedding model** for each installation. **Refresh models** reads installed Ollama models and lists those that advertise embedding support. **Use environment** preserves an existing `CIRCE_EMBED_MODEL` setting and **Disabled** turns embeddings off for this profile. A saved selection takes effect when the bridge next starts. For LanceDB retrieval, also select **LanceDB semantic index** in the Foundry world.

## Run and diagnose

- **Start**, **Stop**, and **Restart** manage the selected script using that profile’s Python executable and bridge folder. The installed older dev.9 bridge can use the panel’s shutdown adapter without replacing any files. With that bridge, select its Python folder as the campaign data folder.
- The panel checks whether the port can be bound before starting. It shows readiness only after the new process reports its own PID over the health endpoint. If startup takes more than 30 seconds, the panel keeps checking and **Stop** remains available. Read the preceding console messages for startup failures.
- During normal operation the panel watches the managed process and reports unexpected exits. **Stop** lets the bridge finish its current request and save pending memory. Wait for the exit status before switching profiles or updating files.
- Click **Check Health** to check the bridge, Ollama, ComfyUI, SQLite and LanceDB. **Services** shows the last result and its timestamp for each service, including connection errors. A manually started bridge is reported as external when checked. Stop it using its own controls before starting the panel’s bridge.
- **Check health every 30 seconds** in **Services** is optional and off by default. Startup and restart still verify the managed bridge automatically. Successful bridge health requests are hidden from the panel console. LanceDB reports what the bridge knows about its index, which depends on campaign activity and embedding configuration.
- **Memory retrieval** reports the backend used by the most recent lookup in the current campaign and the embedding model loaded into the bridge configuration. If no lookup has run, the backend is shown as unverified. If embeddings or the derived index fail, SQLite remains available.
- The live console supports search, copy, clearing the display, and local log export. Diagnostics can include private campaign text and local paths. Review the export before sharing it.

## Backups and updates

- **Update Test Installation** verifies the configured Smoke-test paths, validates the runtime manifest, backs up code and the existing campaign database, and checks the installed files. It then boots those files with disposable data and verifies the bridge version and process ID. A failed copy or startup restores the previous code. Close the isolated Foundry world and stop the bridge first. The console reports the backup location and the startup error if verification fails.
- For a standalone executable kept outside a Circe source checkout, use **Backups & updates → Choose update source** and select the checkout containing the `Python` and `Foundry` directories. The build in the checkout’s `dist` folder finds that checkout automatically. Use a current checkout or an extracted update ZIP that contains `circe-update.json`. Restoring a code backup works with the executable alone.
- **Restore Smoke-test code backup** accepts a backup for the same installation. Settings, vault files, campaign data, and existing Foundry world data are outside the code restore.
- **Back up campaign** creates and verifies a standalone SQLite snapshot. **Recover campaign to a new file** verifies the snapshot and refuses to overwrite an existing database or sidecar. Follow the offline recovery procedure before switching an installation to the recovered database.
- Code updates apply only to Smoke-test. Command-line startup remains available through the existing bridge launcher. [Installation and recovery guide](INSTALL.txt)

## Build a Smoke-test update ZIP

Run `python ControlPanel/build_smoke_update.py path/to/smoke-update.zip` from the source checkout. Add new runtime files to `circe-update.json` when you add a dependency. The packager and updater use that same manifest, including Python data files, Foundry scripts, styles, translations, and assets. The ZIP includes checksums for its runtime files. Campaign databases, installed rules PDFs, and local configuration stay with the installation.

## Build a Windows release

From the CirceSource root on Windows, use a 64-bit Python installation with Tcl/Tk. The following PowerShell commands create an isolated build environment and run the checked-in build recipe.

```powershell
python -m venv build\panel-venv
.\build\panel-venv\Scripts\Activate.ps1
python -m pip install -r ControlPanel\build-requirements.txt
.\Build-Circe-Control-Panel.bat
```

Re-run the BAT build command after updating the source. It produces `dist\Circe Control Panel.exe`. The spec includes the icon, Tcl/Tk, and the compatibility adapter for older bridges. It uses PyInstaller’s windowed mode. Windows supplies its system libraries. If the Visual C++ runtime is missing, install the current Microsoft x64 redistributable separately. [Microsoft supported downloads](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist) [PyInstaller spec documentation](https://pyinstaller.org/en/stable/spec-files.html)

Before distributing a release, build with a supported Windows Python whose SSL uses OpenSSL 3 or later. Inspect the frozen archive for the exact runtime files and verify redistribution terms for Microsoft libraries. Ship this guide, [third-party notices](THIRD-PARTY-NOTICES.md), and the applicable upstream texts with the executable. The prepared x64 build uses the Python 3.13.18 Windows runtime and PyInstaller 6.22.3. See the [runtime archive and checksum](docs/panel-runtime.json) and use that runtime to reproduce its dependency set.

Launch the release executable from a folder outside the checkout, verify both profiles load and that the shortcut opens it, and test Start, Stop, and Restart with an isolated bridge. Profiles, campaigns, model files and installations stay local. An unsigned build may show a Windows reputation warning. Sign the release executable before generating its SHA-256 checksum if you have a code-signing certificate.

The icon assets are included in source. To regenerate them after editing the drawing, install Pillow in the build environment and run `python ControlPanel/make_icon.py` before rebuilding.


## Separate New Campaign workspace

A separate local instance can use a different loopback pair. For example, set
`CIRCE_FOUNDRY_PORT=30001` and `CIRCE_BRIDGE_PORT=38767` in the launcher before
starting its Control Panel and bridge. Configure the Foundry app to use port
30001 and set the matching module copy's `bridgeBase` in
`Foundry/circe-pf2e-gm/bridge-endpoint.mjs` to `http://127.0.0.1:38767`.
The original defaults are 30000 and 38765. Keep the two Foundry data paths,
campaign databases, and Obsidian exports separate.

On the first active GM login in a fresh PF2e world, Circe offers the
New Campaign panel if the bridge is available. If you skip it or start the
bridge later, open **Circe Gameplay Hub → New Campaign**. After you approve an
opening, you can import a level 1 character from one of the supported enabled
starter compendiums. The picker reports which classes have available sheets.
