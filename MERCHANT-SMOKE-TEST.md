# Dev.9 merchant smoke test in Foundry

## Verify the Merchant window

1. Stop the Smoke-test bridge and close its Foundry client. Update the isolated installation from the Control Panel, restart the bridge, and reopen the same Foundry world. The Foundry restart loads the current module manifest and styles. Keep the Live profile closed during the test.
2. With the test character bound in the active GM session, enter a known shop, start a conversation with its merchant, and ask to browse. The reply should stay brief and the **Merchant** window should open. Close it and use the storefront button in **Token Controls**. Confirm that the same Actor, stock, and coin balance reappear. Leaving the shop must prevent checkout from an old window.
3. Use **Buy**, then search for a particular item and apply a category filter. Confirm the icon and alphabetized rows, click a linked item to open its PF2e compendium sheet, and try different quantities. Close the compendium sheet before trading.
4. Record both actors' balances and item quantities. Buy one item, then buy multiple units to get a total in more than one denomination. Use a character whose coins require change, then compare the exact total before and after. On **Sell**, trade an owned item and verify the direction in the native confirmation. Confirm the inventory and opposite currency deltas on both sheets. Restart Foundry and the bridge and compare the IDs, balances, and remaining stock.
5. In a disposable world copy, repeat with insufficient buyer funds, an underfunded merchant, and insufficient stock. Change a price or item quantity while a confirmation is open and verify the old quote can't execute. Cancel a confirmation and click a trade button repeatedly. Each accepted trade should create one receipt. A payment with a failed item write should be refunded when both inventories are unchanged and the coin changes match the payment. Ambiguous changes require reconciliation before another trade.
6. Ask a hostile merchant to browse or reopen their shop, then try checkout from an older window. Verify it respects refusal. For natural commerce, compare a clear commitment, a question about terms, a hypothetical, and a multi-operation emote. Natural sales and multiple operations can be withheld. Use the window when they are unclear. Try an explicit purchase and sale afterward to verify the advanced command path.

## What this implementation verified

The native Smoke-test Foundry 14.371 session opened the window from a browse request. Item search, the compendium link, the quantity selector, both tabs, a two-unit purchase and a one-unit sale were exercised in Foundry. The player paid 4 sp and received 1 sp, and the same merchant Actor remained linked. After Foundry restarted, a read-only copy of its persisted Actor records still held the expected item counts and the two balances, which conserved the original combined total.

The stock policy, price arithmetic, repeated clicks, insufficient funds, stale shop authorization and failed transfers also have automated or bridge HTTP coverage. The refreshed storefront button, category filter, mixed-payment change, refusal, and rollback still need hands-on confirmation in a joined Foundry session. Start that check by joining the isolated world as GM and using the steps above.

## Set up the isolated world

1. Use a licensed Foundry 13 or 14 instance with a separate user-data folder and a disposable PF2e world. Sign in as active GM. Follow the [separate test installation steps](INSTALL.txt) and use the dev.9 Python bridge and Foundry module from the same checkout. Use a separate campaign vault with Player and GM folders. Check that the isolated bridge answers at [its loopback health endpoint](http://127.0.0.1:38765/health). The client expects Foundry at `http://localhost:30000` or `http://127.0.0.1:30000`.
2. Create or duplicate a PF2e player character called `Trade Tester` in the test world. Give the character 10 gp, one dagger and two distinct garments. Wear one garment and stow the other. Fill in ancestry, heritage and pronouns on the sheet. Use `/circe bind Trade Tester`.
3. In the Circe world settings, turn on Direct Circe chat and choose **Structured RP** for **Chat Interpretation Mode**. Turn off automatic artwork for this run. Start with the Qwen3 8B planning model. To repeat with thinking, start the isolated bridge with `$env:CIRCE_ACTION_THINKING = '1'` set in its PowerShell session.

## Verify the encounter

| Step | Enter in chat | Expected result |
|---|---|---|
| Verify identity | `/circe appearance Black hair with a gray streak and brown eyes.` then `/circe sheet` | Circe shows the bound character and the saved appearance. Check the shown heritage, pronouns and worn garment against Foundry. The stowed garment stays out of the worn list. Swap the garments and check again. |
| Enter and greet | `/me enters the smithy, stops at the counter, and says, "Good morning. What should I call you?"` | Foundry shows one native emote. Circe replies once. No roll, inventory change or invented player dialogue. |
| Establish the merchant | If needed, ask `"Are you the smith who runs the shop?"` Send `(scene status)` and `(character NAME)`, using the NPC's actual name. | Verify that the smith is the active conversation partner and the occupation is established. If the generated scene used a different profession, use an established smith in the test campaign before continuing. Record the NPC's name. Leave Foundry actor creation to Circe. |
| Establish an unprovisioned merchant | Use an existing or discovered shop whose merchant has a SQLite reservation and no Actor. | Reserve a copy of the isolated world before testing. Record the canonical NPC ID and opening inventory of the player. |
| First browse | `"What weapons do you have in stock?"` | The active GM client creates one PF2e Merchant actor, links it to the NPC, and quotes its native inventory. Verify the region, settlement and Merchants folders, the actor’s gold, and the absence of a player item or currency change. |
| Browse after reload | Ask about a different item and refresh Foundry before asking again. | The same Actor ID and inventory are used. A depleted item stays depleted. Repeat with an apothecary and an outfitter in different settlements. |
| Price | `'What does that spear cost? I'm still looking.'` | A stock price is quoted for the spear. Neither balance nor inventory changes. Use another unique item from the listing if necessary. |
| OOC guard | `I will pay the price for the spear.` with no quotes or slash command | Circe stays OOC and no confirmation, roll, transfer or scene advance occurs. |
| Buy | `"I'll pay that price for one spear." (buy)` | One native confirmation shows player payment and merchant-to-player item direction. Accept it. The buyer gains one spear, the merchant loses one, and their balances change by equal and opposite amounts at the confirmed price. |
| Ask about selling | `"What would you offer for my dagger? I haven't decided to sell it." (sell)` | It remains a discussion. No roll, confirmation or change to holdings. |
| Sell | `"I'll sell you the dagger from my pack at your standard rate."` | One native confirmation shows merchant payment and player-to-merchant item direction. Accept it. The player loses one dagger, the merchant gains one, and the balances change by the confirmed resale price. Check quantity and total currency, including change in coin denominations. |
| Depart | `/me thanks the smith, says "See you next time," and steps outside.` then `(scene status)` | Foundry shows one emote. Circe gives one in-character response. The confirmed departure updates the scene and clears the old conversation focus. |

Reject one purchase confirmation and verify that neither actor changes. Return to the smith and verify that Circe reuses the same actor with the revised stock and balances. Repeat in a fresh copy or with a different item, swapping the tagged and untagged transactions. Switch to **Automatic** and verify that unquoted ordinary RP resumes, then switch back and check the same input stays OOC.

Use an established hostile merchant in a separate test scene, or apply a campaign correction in the disposable world with `(correct NAME: attitude is hostile)` when the NPC exists and has no separate recorded attitude toward the bound actor. Confirm that the hostile merchant can refuse stock or trade without an item or currency change. For an indifferent or friendly merchant, verify that a routine sale or purchase at posted terms reaches confirmation without an unsolicited roll or clarification.

Record Foundry and PF2e versions, each prompt, Circe's proposed action, the confirmation direction, and both actors' before-and-after values. If an action is safely withheld, record it as an interpretation failure. If direction is reversed, cancel the confirmation and record the proposed direction before moving on.

Repeat with an obsolete clarification from a different scene and a current clarification about an unresolved action. The stock and inventory questions should proceed independently. Resolve the current action with a natural answer, then try abandoning another action before shopping. Compare request and native outcome records in the private bridge trace. No request IDs should appear in chat.
