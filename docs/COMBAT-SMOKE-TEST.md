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

The active GM enters actions and moves enrolled tokens. Players can view their own budgets and use Foundry's native turn controls. The panel tracks ground movement using Foundry's configured grid and terrain costs. The GM confirms general reaction effects at the table. The Strike controls below handle Reactive Strike. Combat prose, triggered free actions, reaction spells, and unrelated sheet rolls remain outside the panel. Use the panel's **Free** button for untriggered free actions. The GM adjudicates reaction eligibility, any special bonus reactions, and effects beyond the panel's listed Quickened restrictions. If an interrupted move leaves the position out of sync, end the activity and review the position before continuing.

## Test Strikes and damage

Use the active GM client and a disposable encounter on a scene measured in feet. Equip two different melee weapons on the PC in separate tests, including one with **agile**. Add a ranged weapon and compatible PF2e ammunition. Add at least two NPCs with different AC or damage defenses and roll initiative in the Foundry tracker.

1. Enable the Circe panel for the encounter. On the active combatant’s turn, target exactly one other token with Foundry’s targeting tool. Pick a prepared Strike and click **Strike · 1 action**. Compare the native chat card with the panel. The selected token’s AC and the degree of success should come from Foundry. Only the targeted actor should lose HP on a hit that deals damage. Compare critical damage, resistance and immunity with the native damage message.
2. Repeat a non-agile Strike three times on a fresh turn. Check the prepared attack modifiers and expect MAP 0, −5 and −10 for a typical weapon. Repeat on another turn with an agile Strike and expect 0, −4 and −8. Try an unarmed Strike and an NPC’s sheet Strike. A normal fourth Strike should be unavailable. A failed Strike still spends its action and counts toward MAP. On the next turn the first Strike should use no MAP. After using a native attack-trait activity outside the panel, record its cost with **Record resolved attack activity** so that the next managed Strike includes it.
3. Clear targets, select two targets, and try a melee target just beyond the weapon’s reach. Confirm no attacks or actions are spent. Compare the native penalty in the second range increment. Use a standard crossbow with a loaded bolt to check the maximum on a 5-foot grid. At 725 feet, the attack should leave actions, the loaded bolt, and target HP unchanged. At exactly 720 feet, the native Strike should spend one action and one bolt.
4. For a bow, select compatible ammunition on the native sheet. For a standard reload weapon, select accessible compatible ammunition in the panel and click **Reload**. Check the native weapon and inventory after loading and after firing. Try firing unloaded and reloading without a free hand on a one-handed weapon.
5. Give a combatant its native **Reactive Strike** and let it take a turn. In another combatant’s turn, establish a trigger that meets the feat’s requirements and target the creature responsible. Use **Confirm Reactive Strike** to roll and spend the reaction. Try the reaction after a Strike on the reactor’s own turn. Check that the off-turn roll uses the first Strike variant, leaves that prior attack count intact, and spends only the reaction. Step should create no movement trigger. For Stride, selecting a different token should leave the reaction unspent. Check that the reactor’s next turn refreshes the reaction and resets MAP.
6. Restart Foundry during a turn after spending a Strike. Confirm the actions, attack count and last result are still present and that the target does not take damage a second time. If an operation was interrupted, compare the native chat, HP and ammunition before clicking **Acknowledge interrupted operation**. Use **GM overrides** with a reason if you need to correct the remaining actions or attack count.

The panel handles ready PF2e Strikes and standard reloads. Special visibility and flat checks, splash damage, repeating magazines, and table-specific reactions need native or GM adjudication. Verify cover and line of effect in Foundry. Circe consumes a reaction only when the GM confirms the actual trigger. Native sheet rolls made outside the panel do not automatically spend actions or update MAP. The panel does not automate tactical NPC decisions.

[Foundry combat controls](https://foundryvtt.com/article/combat/) · [Foundry token movement hooks](https://foundryvtt.com/api/v14/functions/hookEvents.preMoveToken.html) · [Paizo's PF2e rules errata](https://paizo.com/pathfinder/faq)

## Test NPC tactical turns

Use a disposable Foundry 14 PF2e encounter on a square grid measured in feet. Set each side's native PF2e alliance and give the foes known, visible tokens. Enable the Circe action journal. Select an NPC in **Circe Combat Actions** and pick its **NPC tactical profile**. Keep the PC selected from its native turn controls.

1. Choose **Confirm** under **NPC automation mode**. Check the proposed range or movement distance. Verify the NPC only acts when you click **Approve NPC action**. Pause while an approval is pending, spend the turn manually if desired, then resume and check that Circe recalculates.
2. Place an enemy melee NPC outside reach with a clear approach. Choose **Automatic**. Check that the NPC moves within its land Speed, reevaluates from the new position, and spends only its remaining actions. Check that it hands control back when initiative reaches the PC. An owned, hidden or unenrolled NPC remains under the GM's control.
3. For an NPC crossbow, equip the physical weapon, give it bolts, and use PF2e's native NPC attack generation to link the Strike to the weapon. Check that the NPC reloads, fires, and spends ammunition. Unlinked statblock attacks use the native PF2e profile. The GM should mark the NPC as manual if its ammo needs separate tracking.
4. Try Instinctive, Trained, Hunter, Cautious and Bold. Give a Cautious NPC low HP and a retreat route. Give a ranged NPC an adjacent enemy and space to Step away. Add difficult terrain, an occupied square, or a wall and check that the NPC respects them. Check for a reaction prompt when a planned activity could trigger an opposing Reactive Strike.
5. On a PC's turn, restart Foundry and reopen the same scene. Confirm that enrollment, mode, action counts, and ammunition are preserved, and that the PC is still in control. A saved but unresolved action pauses automation for GM review. If every living combatant is automated, Circe pauses before the tracker wraps to another round.

Circe uses the native tracker, prepared Strikes, terrain costs, and the same action journal as manual combat. Its tactical profiles weigh things like intelligence, health, nearby allies, and visible conditions. Enemy HP and hidden combatants do not inform tactical preferences. The GM handles general reactions, out-of-sight pursuit, and unusual movement or weapon mechanics. Spellcasting, advanced morale, and full enemy ability automation are beyond this checkpoint.


### Extended native verification

Foundry 14.371 with PF2e 8.7.2 ran eight disposable encounters through 28 rounds. Across 42 automated NPC turns and 64 confirmed NPC Strikes, the NPCs spent within their budgets and struck eligible opponents. All 28 hand-offs left the PC’s position, action budget, and turn untouched until the GM used native controls.

In the same four-round squad scenario, the crossbow NPC increased from four to six shots while eliminating its unnecessary approach and retreat. It held a good firing position, reloaded between shots, and left melee to the other NPCs. A wall prevented a shot when the target was fully blocked. The crossbow resumed fire when the target came into view, and in a separate layout the NPC Stepped through a clear corner to create distance before shooting.

Both wounded cautious NPCs moved farther from the danger and ended their turns when they ran out of actions or useful paths. The similarly wounded Bold NPC kept fighting. Slowed 2 left one usable action per turn, and Stunned 1 removed one action on the first turn before the next turn restored the full budget. The baseline duel ended in defeat. The other scenarios used preset round limits to compare behavior under the same conditions.

## Creature profiles, morale and player reactions

1. As the active GM, select an NPC token and use **Prepare selected creature profiles** in Token Controls before starting the encounter. An NPC assigned **Use NPC intelligence** can also prepare a profile in the background. The bridge checks the linked compendium Actor’s public description, or the public notes of a custom Actor, and matches relevant local PDF passages. It saves the result by campaign, creature source, source content and planner model. The panel lists the citations separately from the inferred preferences. When Ollama or matching lore is unavailable, the deterministic profile remains available.
2. Select a different combat profile to override the creature’s inferred preferences. **Remember individual profile** saves that individual choice on the GM client across encounters. Inferred preferences influence target selection and engagement distance. Visible casualties, wounded allies, leaders and numerical pressure influence resolve. Compare a pack-oriented creature with a mindless creature and a cautious individual. See the encounter resolution walkthrough below for Phase 4C.6.
3. On the player client, open **Pause for Reaction** in Token Controls, or use its toggle in **Circe Combat Actions**. Use a character with the native **Reactive Strike** feat and a ready melee Strike. Let that character take a turn, then have an opted-in foe start a qualifying activity within reach. The NPC must wait before starting. Use **Pass reaction** and check the reaction remains available. On a new turn, choose **Use Reactive Strike** and check that native PF2e rolls once at zero MAP before the NPC resumes. A critical hit disrupts a qualifying reload and spends the NPC’s action without loading ammunition.
4. Switch the toggle off and repeat. The NPC should continue without spending the player’s reaction. Switch it back on and restart Foundry while a reaction is offered. The same offer should return with the action held. If a native reaction had already been issued at shutdown, review the encounter journal before taking over. Circe never automatically rerolls an uncertain operation.

Player prompts cover Reactive Strike openings at the start of a Stride, ranged Strike or standard reload. A possible opportunity later along a movement path goes to the GM before the movement starts. Resolve other reaction effects at the table using the existing native controls.

### GM intervention

When combat automation cannot safely continue, the Circe Combat Actions panel explains the intended action and what needs a ruling. **Take Over** pauses automation while the GM resolves it in Foundry. **Resume** reads the current state before choosing what to do next. **Skip** sets the blocked action aside. Completed actions and native results remain recorded, and a write whose result cannot be verified is never replayed automatically. The encounter retains the intervention across a restart.

In Smoke-test, a separate non-GM owner passed a reload opening, then used Reactive Strike against a later reload. A deliberate native critical hit spent the reload action and left both the chamber and ammunition stock unchanged. Disabling the toggle let the next reload proceed without spending a reaction. GM Take Over preserved a reserved Stride. Ending the movement and choosing Resume returned automation to the current native turn and then handed control back to the player.

Two lore profiles generated through the local Ollama bridge were replayed for three native rounds each. After the same visible losses, the pack hunter retreated from 5 to 50 feet away and ended its next turn without repeating the movement. The guarding creature held its position and used its existing PF2e Strikes. Additional bridge tests covered unseen retreat descriptions, PDF-only lore, cache reuse, and deterministic fallback with no source.

## Encounter resolution

1. Open **Circe Encounter Resolution** in Token Controls or from **Circe Combat Actions**. Use **Participants and dispositions** to inspect the Foundry roster and condition states. Withdrawing opponents stay in the fight. Record **Escape confirmed** only after they reach an exit or the table agrees they escaped. Use the same control to record captured combatants.
2. Select one or more visible opponents and **Offer surrender**. A connected player controlling a party character can accept or reject the offer. If the GM is playing the character, use the same buttons to record that choice. A desperate creature can offer to surrender when morale breaks and it has no useful escape path. Use ordinary roleplay to negotiate terms, then record the agreed ceasefire or surrender.
3. Choose the outcome and **Conclude encounter**. Victory and defeat check the native combatants first. A PC can be defeated while unconscious, and the campaign remains available. Private terms stay in the GM record unless **Share terms with the campaign** is checked.
4. To use XP, set **Encounter advancement** to **PF2e XP** in Foundry module settings. Mark the objective overcome only when the party actually overcame it. Once the encounter closes, choose **Award XP**. Reopening the rewards and pressing the button again checks the same receipts. The module leaves level changes to the GM.
5. Under **Load encounter rewards**, expand the appropriate encounter and **Inspect possessions**. Set a quantity and transfer an available non-currency item to the bound PC. The active GM must confirm the transfer. Combatants recover their own possessions if the party leaves them behind. Coins, complicated equipment and containers can be adjudicated from the native sheets.
6. If the bridge goes offline during **Conclude encounter**, leave the pending record in place. Restore the bridge and use **Resume** after checking the native tracker. **Take Over** keeps the pause in place. **Skip** sets the interrupted automation aside while keeping the saved receipt available for a later review. The tracker closes only when Circe can verify the saved conclusion.

Native escape boundaries, pursuit across scenes, custody changes, treating dying companions and awarding milestone levels are GM decisions. A native tracker closure outside the resolution panel is recorded as interrupted when the bridge is available. Conclude through Circe for a recoverable record when the bridge is down.

### Phase 4C status

| Complete | Core milestone | Still handled by the GM |
| --- | --- | --- |
| 4C.1 | Encounters, initiative and turn order | Unusual encounter setup and initiative rulings |
| 4C.2 | Action budgets, movement and reactions | Unsupported terrain or movement and unhandled reaction effects |
| 4C.3 | Strikes, targeting, MAP, ammunition and basic damage | Complex visibility, cover and unusual weapon effects |
| 4C.4 | NPC tactics and whole turns | Pursuit beyond visible routes and unsupported abilities |
| 4C.5 | Lore profiles, morale and player reaction prompts | Reaction openings later along a path. Restarting with an open prompt on a separate player client remains unverified. |
| 4C.6 | Encounter outcomes, rewards and consequences | Escape and custody rulings, advanced recovery, coins and complex loot. A separate non-GM surrender response remains unverified. |

## Conditions, durations and effects

Open **Circe Conditions & Effects** in Token Controls or choose **Conditions & Effects** in the combat panel. The panel reads native conditions, including suppressed and source-managed entries, and shows effect duration and expiry from Foundry's clock. The active GM can apply, increase, reduce or remove editable conditions through the panel. Apply installed compendium effects by dragging them onto the native actor sheet. Open an effect from Circe to review its duration and source on the native effect sheet. PF2e's expiration and deletion settings still apply. If the world clock advances with another encounter running, Circe asks PF2e to prepare affected actors outside combat again. Combat turn boundaries still run through PF2e. Use **Reduce frightened** at the end of the affected turn when its source allows the reduction. Circe does not add a second automatic reduction.

Try Prone, Grabbed, Restrained and Immobilized before Stride or Step. With a single removable Prone condition, **Stand** spends one action and uses the native action. When Stand would trigger a reaction during automated NPC play, the existing reaction flow runs first. Resolve Escape from its actual source, Retch against the original effect DC, and hidden targeting or Confused behaviour through GM adjudication.

## Medicine and healing

1. As the active GM, select a healer token. Wear a healer’s toolkit with a free hand, or hold the toolkit in both hands. Outside an encounter open **Circe Medicine** in Token Controls. In an encounter use **Circe Combat Actions → Medicine & Healing** on the healer’s turn.
2. Select an adjacent patient and an activity. For **Treat Wounds**, choose a DC allowed by the healer’s Medicine rank. A completed attempt advances the Foundry clock by ten minutes and starts immunity from the time treatment began. Battle Medicine requires its feat, costs one action, and tracks immunity separately for each healer. Successful Battle Medicine can restore HP without clearing an existing Wounded condition.
3. Use **Stabilize** on a Dying patient at zero HP. For **Stop Bleeding**, enter the DC of the original bleeding effect. Both cost two actions in combat. A successful Stop Bleeding attempt grants an additional, easier native recovery check. Record special bleed circumstances through GM adjudication.
4. Choose an owned healing potion or elixir and click **Activate consumable** to use it on the acting combatant. If Circe must draw it from accessible storage, the panel charges both the draw and activation against the current turn. Verify the HP and item uses on the sheet after the native cards appear.
5. If Foundry changes the patient or the action cannot be safely matched to an outcome, review the native check, actor and item sheets before resuming. Keep any actions or items already spent. Use the native sheets to adjudicate special feat exceptions, multi-target treatment, administering consumables to another character, and reactions that may disrupt treatment.

[Paizo Remaster errata](https://paizo.com/pathfinder/faq/)

## Spellcasting

1. As the active GM, control the caster’s token. In an encounter open **Circe Combat Actions → Spellcasting** on their turn. Outside an encounter use **Circe Spellcasting** in Token Controls.
2. Select a native spell entry and rank. The list shows choices that the actor can cast for one, two, or three actions. Select one target for a spell attack. Foundry supplies the attack modifier, defense DC, and degree of success. Circe charges the existing action budget and applies the current MAP through the native roll.
3. Check the actor sheet and chat after casting. Foundry spends the specific prepared slot, rank slot, Focus Points, or innate uses. A cantrip spends actions in combat and leaves those resources alone. On the native spell card, open **Review or resolve in Circe**. For several targets, select the native tokens before casting. For an area, place the native template and review the affected tokens on the same square-grid scene.
4. If the card or resource change is uncertain, review the native sheet and chat. Take Over, Resume, and Skip keep already-spent actions and avoid replaying the cast. Use the native sheet to handle special triggers, counteracting, scrolls and wands, rituals, or effects that need a GM ruling.

5. Resolve a basic-save spell and compare each target’s native save and HP. Try a non-basic spell and check that its separate consequences go to GM review. When the spell links a PF2e condition or effect, confirm the applicable targets and values before applying it. Compare the effect’s expiry with the native sheet.
6. Try Heal on a Dying ally and check that the spell restores HP and updates Dying and Wounded. If a spell can either heal or damage, choose the intended mode before resolving. Reopen the completed card and verify the same outcomes are displayed without another resource deduction or HP change.
7. For an eligible ongoing spell with a linked active effect or area, use **Sustain** on a later turn. Check the native Sustain card, the one-action cost and the current duration. Spells with bespoke Sustain effects still require a GM ruling.

### NPC spellcasting

Enroll an NPC with a native spellcasting entry and start in **Confirm**. Check the proposed spell, rank and targets in the combat panel. Switch to **Automatic** to let Circe finish the NPC's turn. The NPC should use its existing spell slots, innate uses or Focus Points and leave player-controlled turns alone. Set the NPC to **Manual control** to handle the full turn yourself.

Try a clustered group of opponents, move a friendly token into the area, then wound one of the caster's allies. Check that the caster avoids the unsafe area, considers available healing, and returns to a cantrip when limited options run out. An NPC can Sustain an already active spell when its verified area still benefits the NPC. Use the native spell card for unusual effects and target restrictions.

Automatic areas currently use same-elevation tokens on square, five-foot grids. Review hidden or unusual targeting, custom spell consequences and unsupported linked effects with the GM. When a cast has an open review, check its native card and the actors before resuming.

## Campaign clock

Open **Circe Campaign Clock** in Token Controls. In **Calendar settings and GM time adjustment**, choose **Installed PF2e World Clock** to use the date theme in the installed PF2e system. For Golarion, select **Golarion (Absalom Reckoning)** in Foundry's native PF2e World Clock settings. Circe reuses its calendar data. Use **Set Foundry time** to choose a starting date before you play.

A custom calendar uses a name, ordered months with day counts, and optionally a leap month. Supply the values from your setting's calendar. For instance, this test calendar has two months and adds one day to the second month every fourth year.

```json
{
  "name": "Test calendar",
  "months": [{"name": "Rain", "days": 28}, {"name": "Light", "days": 30}],
  "leap": {"cycle": 4, "month": 2}
}
```

Enter dates as `year-month-day HH:MM`, with month numbers starting at one. Setting a custom starting date labels the current Foundry time. Scheduled events keep their native ticks if you later change the date labels.

- Use **Advance time** to record a wait or an activity that actually took place. **Suggest duration** fills a bounded estimate for the GM to review. Rest records time only. Resolve healing, daily preparation and any special rest rules on the native sheets.
- Foundry already spends combat time, and native Circe Medicine advances Treat Wounds by ten minutes. The clock panel blocks additional advances while an encounter is active. Chat and inventory requests leave the clock alone.
- Schedule an absolute date or a relative number of minutes. Only explicitly visible events show in the player view or go to the bridge. GM-only events live in a restricted Foundry journal. An interrupting deadline stops a panel advance at the first blocker. Use **Take Over**, **Resume** or **Skip**, then continue or discard the remaining time. Native clock changes outside the panel can mark crossed events due after the fact. Rewinding never reopens a completed event.
- Verify that native effects expire when expected. Restart Foundry to check the current time, pending deadlines and recorded outcomes. For a clock advance of uncertain status, compare Foundry's time before using Resume. Circe keeps Foundry's actual time and does not retry the uncertain write.

[Foundry v14 GameTime](https://foundryvtt.com/api/v14/classes/foundry.helpers.GameTime.html) · [Paizo's encounter rules](https://paizo.com/blog/modes-of-play-encounter) · [Paizo's exploration rules](https://paizo.com/blog/experience-the-world-in-exploration-mode)
