# Smoke test combat and initiative

Test candidate: bridge `10.1.0-dev.10`, Foundry module `9.7.0`. Use a disposable PF2e world or a copy of the Smoke-test world. Foundry owns each encounter, the initiative rolls, and turn permissions.

## Install into Smoke-test

1. Use the rebuilt Control Panel with startup verification. Close the **Smoke-test** Foundry client and stop its bridge in Circe Control Panel. Keep the **Live** profile closed. Back up the Smoke-test Foundry world through Foundry and use **Back up campaign** in the panel for the SQLite database.
2. Extract the Smoke-test update into its own folder. In the Control Panel, select **Smoke-test → Backups & updates → Choose update source**. Select the extracted folder containing `Python` and `Foundry`. Run **Update Test Installation**. Save the code backup location shown by the panel.
3. Start the bridge and click **Check Health**. Check for bridge `10.1.0-dev.10`. Restart the isolated Foundry server or reload the joined world after the update. Check that the **Circe PF2e GM** module is enabled and reports `9.7.0` in Manage Modules.
4. Sign in as the active GM. Open a scene with one existing PC token and at least two existing NPC tokens. Give a separate non-GM test user ownership of the PC only. In the GM chat, run `/circe bind YOUR PC NAME`, substituting the PC sheet's name.

## Create and populate an encounter

1. With an empty Combat Encounters sidebar, greet an NPC or ask about a threat. Check that dialogue alone does not create an encounter. To exercise a Circe suggestion, enable **Suggest encounters from narration**, establish a named NPC in campaign memory with an exact matching actor or token name on the scene, and play a scene where that NPC actually begins a fight. When the narrated clash clearly involves the bound PC and the named opponent, Circe may offer **Prepare a Foundry encounter**. Decline once and confirm that the tracker stays empty. An uncertain or unnamed opponent may need manual setup.
2. For the dependable setup path, select **Token Controls → Select Tokens**. Drag a selection box over the PC and one NPC, or use **Shift + click** to select each. Click **Prepare or join encounter with selected tokens**. Open the **Combat Encounters** sidebar. Expect one prepared encounter with two combatants and empty initiative. Click the Circe tool again with those tokens. The encounter and combatant counts should stay the same.
3. Select the third NPC token and click the same tool. Expect one new combatant in the same encounter. Right-click that combatant's tracker row and choose **Remove Combatant**, or right-click only that token on the canvas and use **Exit Combat**. The actor and token should still exist. You can rejoin it with the Circe tool or Foundry's native **Enter Combat**.

## Roll initiative and advance

1. On the bound PC sheet, leave its PF2e initiative statistic set to **Perception**. Click its **Roll Initiative** control on the native tracker and compare the chat roll and tracker value. Repeat with a different statistic, such as **Stealth** for Avoid Notice. On the PC's PF2e sheet, choose **Stealth** in its **Initiative** statistic selector. If initiative was already rolled, clear it from the tracker row as GM, then roll from the tracker again. Confirm the PF2e chat roll uses the selected statistic and its real modifier.
2. As GM, use **Roll NPCs** and then **Start Combat** in the tracker. Use `(combat status)` from the Circe GM session and compare the round and current visible combatant to the tracker. When the bound PC is up, Circe should report that it is your character's turn.
3. In the non-GM client, click **End Turn** when the owned PC is up. Confirm it advances once. When an NPC is up, verify that the non-GM client cannot advance that turn. Use **Next Turn** from the GM tracker. Advance through the end of the round and check the new round in both the tracker and `(combat status)`. Ordinary Circe chat should never advance the tracker.

## Restart and resume

1. Write down the round, active combatant, participants, and initiative values. Stop and restart only the Smoke-test bridge. Run `(combat status)` and compare against the unchanged tracker.
2. Restart only the Smoke-test Foundry server. Join the same world, return to the same scene, and compare the tracker and Circe status again. Add one brief in-character line. Existing scene context should still be available. A Circe-prepared encounter can also refer to its original exchange while that exchange remains in campaign memory.
3. Use **End Combat** in Foundry. Confirm that `(combat status)` clears, token and actor counts are unchanged, and ordinary roleplay works again. Enter a second scene during another encounter to check that Circe ignores a tracker linked to the first scene.

Circe proposes setup and reads the native tracker. Roll initiative, start combat, end turns, and handle combat moves and actions through Foundry. At this checkpoint, the active encounter defers mechanical player actions to the native sheet or tracker. Three-action enforcement, reactions, attacks, multiple attack penalties, tactical enemy AI, conditions, and spells are future work.

[Foundry combat controls](https://foundryvtt.com/article/combat/) · [PF2e initiative implementation](https://github.com/foundryvtt/pf2e/blob/master/src/module/encounter/document.ts)
