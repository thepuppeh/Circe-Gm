# Smoke test combat and initiative

The dev.11 candidate uses bridge `10.1.0-dev.11` and Foundry module `9.8.0`. Use a disposable PF2e world or a copy of the Smoke-test world. Circe Combat Actions requires Foundry 14. Foundry owns each encounter, the initiative rolls, and turn permissions.

## Install into Smoke-test

1. Use the rebuilt Control Panel with startup verification. Close the **Smoke-test** Foundry client and stop its bridge in Circe Control Panel. Keep the **Live** profile closed. Back up the Smoke-test Foundry world through Foundry and use **Back up campaign** in the panel for the SQLite database.
2. Extract the Smoke-test update into its own folder. In the Control Panel, select **Smoke-test → Backups & updates → Choose update source**. Select the extracted folder containing `Python` and `Foundry`. Run **Update Test Installation**. Save the code backup location shown by the panel.
3. Start the bridge and click **Check Health**. Check for bridge `10.1.0-dev.11`. Restart the isolated Foundry server or reload the joined world after the update. Check that the **Circe PF2e GM** module is enabled and reports `9.8.0` in Manage Modules.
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

## Track actions and conditions

1. On the active GM client, open **Token Controls → Circe Combat Actions** (hourglass). Start the encounter in the native tracker if needed. Click **Enable for this encounter** before spending any actions. Select the current combatant from the panel's dropdown.
2. On the first turn with an unmodified budget, click **Free**, **2 actions**, and **1 action**. Expect 3, 1, and 0 actions left. A further paid activity should be unavailable. On the next full turn, click **3 actions** and expect 0 left. Try a quick double click while the panel is saving and confirm it records one spend.
3. Switch the dropdown to the other combatant. Their ordinary action controls should be unavailable until their turn. Advance via the native tracker. Check that the old combatant's unused actions expire and the new combatant starts with three. Use the GM's **Previous Turn** button and check that going back does not refill an already started turn. On the player client, open the panel to view the owned PC's budget and use the native **End Turn** button.
4. Before a fresh turn, give the selected actor **Slowed 2** and **Stunned 1** using its PF2e sheet or token HUD. Expect one remaining action. Clear the conditions, then test **Stunned 4** on a fresh turn. Expect zero with one owed, followed by two remaining on the next turn if the condition source was unchanged. For a mid-turn check, apply **Stunned 1** after the combatant has spent an action and expect one remaining. Circe tracks the spent Stunned value in its encounter journal. Clear the native condition badge when the debt is paid if PF2e has left it on the sheet.
5. Apply **Quickened** before a new turn. Under **GM overrides**, pick **Stride only** under Quickened eligibility and click **Set Quickened eligibility**. Spend the three ordinary actions together, then use **Stride** for the extra action. Try **Step** with only the restricted action left and confirm it is rejected. Match the panel setting to the actual effect at your table.

## Stride, Step and reposition

1. Use a scene with a 5-foot grid and a creature with 25-foot land Speed. On its turn, click **Stride** and drag the token 10 feet along clear terrain. Wait for the panel to show 15 feet left and two actions left. Drag another 10 feet, then try a 10-foot drag with only 5 feet left. Confirm the last drag is blocked and two actions remain. Use **End movement** to forfeit unused movement.
2. On a square grid with alternating diagonal measurement, drag two single-square diagonals in successive drags during one Stride. Compare Circe's debits with Foundry's ruler and expect a total of 15 feet for those diagonals. In a scene with Foundry-configured difficult terrain, try a 5-foot segment that Foundry prices at 10 feet. Confirm Stride uses 10 feet and **Step** rejects that terrain without spending more actions.
3. Click **Step** with a combatant whose land Speed is at least 10 feet. A 10-foot drag should fail. A legal 5-foot drag should close the activity and create no movement trigger. Changing the actor's effective land Speed using a PF2e effect should change subsequent Stride allowances.
4. Out of turn, try moving an enrolled token without an override. Then open **GM overrides**, enter a reason, click **Allow next reposition**, and drag the selected token. Expect no debit. Repeat without arming another override and check that combat movement restrictions return. Drag a token outside the encounter and check that ordinary exploration still works.

## Reactions and recovery

1. Use an NPC with a reaction actually present as an action or feat on its PF2e sheet, and let it start a turn to refresh its reaction. On the PC's turn, use **Stride** to create a movement event, or describe an eligible nonmovement event in **GM-verified trigger** and click **Record trigger**. Enter only table-visible details because the trigger is stored with the encounter.
2. Select the NPC in the panel. Pick the trigger and the owned reaction, verify the ability's range and other requirements at the table, and click **Confirm reaction**. Check that the reaction is spent off-turn and cannot be spent a second time. Select an NPC with no owned reaction and check that there is no reaction to confirm. Try again after the first NPC's next turn begins. A fresh trigger is required.
3. During a Stride, stop and restart the Smoke-test bridge, then reload the browser and restart the Smoke-test Foundry server. Reopen the panel after each restart. Check the same remaining actions, movement and spent reaction against your written notes. Resume with one legal drag and confirm it debits only the actual segment.
4. End combat in the tracker. Drag the same token freely and start a fresh encounter. Check that the new encounter has no previous action or reaction expenditure.

The active GM enters actions and moves enrolled tokens. Players can view their own budgets and use Foundry's native turn controls. The panel tracks ground movement using Foundry's configured grid and terrain costs. It does not interpret combat prose, apply reaction effects, automate triggered free actions or reaction spells, or police unrelated actor sheet rolls. Use the panel's **Free** button for untriggered free actions. The GM adjudicates reaction eligibility, any special bonus reactions, and effects beyond the panel's listed Quickened restrictions. If an interrupted move leaves the position out of sync, end the activity and review the position before continuing.

[Foundry combat controls](https://foundryvtt.com/article/combat/) · [Foundry token movement hooks](https://foundryvtt.com/api/v14/functions/hookEvents.preMoveToken.html) · [Paizo's PF2e rules errata](https://paizo.com/pathfinder/faq)
