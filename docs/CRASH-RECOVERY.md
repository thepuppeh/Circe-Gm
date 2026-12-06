# Mechanical crash recovery

Foundry owns mechanical state. SQLite records confirmed campaign events. A missing reply from either service leaves the result uncertain, so Circe can resend a saved receipt without rerunning the native action.

## Inventory and commerce

Circe saves a pending reservation before issuing a write. She records the step about to run, then keeps the names of earlier verified steps. A completed Foundry receipt can be delivered again after restarting the bridge or reconnecting through the inventory controls. The campaign ledger accepts the same receipt once and rejects reuse of a closed transaction ID.

If Foundry was interrupted during a write, review both actors' stocks, purses, and affected HP or equipment. A journal entry can show that the payer was debited and the payee credited while the item transfer remains uncertain. Circe leaves these changes in place for review. Take Over hands control to the GM. Resume asks the GM to confirm reconciliation before closing the ledger entry. Skip dismisses the prompt for the session and leaves the write on hold. Use the transaction ID in the notification with (inventory-resolve ID) to return to the review.

Pending entries created by older builds can lack stage evidence. Missing local journal entries, mismatched receipts and interrupted restores require review. Resolve them against Foundry before closing anything. Campaign snapshots preserve the SQLite ledger. You'll also need the corresponding Foundry world backup to restore mechanical state.

## Transaction audit

| Area | Existing protection | Remaining interruption risk |
| --- | --- | --- |
| Commerce, currency, loot, equipment, consumables | Actor journal, campaign claim and idempotent receipt. Confirmed and issued steps survive reload. | Native built-in inventory operations can change several documents. A lost result can require manual reconciliation of stock, coins or healing. |
| Combat actions and movement | Encounter flags preserve action budgets, action receipts and movement anchors. An unexpected anchor blocks continued tracked movement. | A token can move before its per-segment history is saved. Check its position and remaining distance with the GM. |
| Strikes, damage, conditions and recovery | Combat action reservations, native results and vitality receipts protect supported paths. Condition edits use the live document revision. | A roll, HP change or condition update may land before a later result or receipt. Confirm the sheet and chat card before retrying. |
| Spellcasting and resources | A cast reserves its resources and spell resolution records native outcomes. | Slot expenditure, chat creation, and per-target effects use separate writes. An interrupted or unsupported effect needs GM review. |
| Encounter outcomes, XP and loot | Encounter receipts and actor XP flags identify prior awards. Loot uses the inventory ledger. | A party award or encounter close can be partial across several actors. Reconcile each recipient and confirm any campaign mirror update. |
| Campaign time, travel and exploration | Stored advances record start and target ticks with route, camp or exploration context. Foundry owns the clock. | An independent GM adjustment to the same target tick can look like the interrupted advance. Compare journey progress, events and time if the clock was manually changed. |
| Supplies, rest and daily preparations | Daily supplies and camp tasks persist a pending stage before native writes. Recorded receipts prevent a second rest or preparation. | Multi-actor and multi-item work can stop partway through. Use the shared GM review and read actual quantities and daily resources. |

## Services and backups

The inventory ledger operates independently of narration and artwork. If the bridge is offline, a new Circe-managed inventory transaction pauses at its reservation. An interruption after a successful Foundry write leaves the local receipt available for delivery. Native Foundry remains available for manual decisions. Preserve any open journal when resolving those decisions.

SQLite writes use transactions. Keep the database and any active WAL together. Use the SQLite backup command to create verified standalone snapshots, and restore to a fresh destination first. The backup tool refuses to overwrite an existing database or use a snapshot with pending sidecars. Search indexes and exports are derived from campaign memory. Keep the database and snapshots when investigating a search-index failure. [Technical notes](TECHNICAL.md)

A small local Ollama check measured three warm embeddings alone at 9–17 ms and three overlapping narration at 10–17 ms, with a 2.91 s initial model load. It did not reproduce the earlier timeout. Larger context, model swapping and sustained concurrent requests remain unmeasured, so this build keeps the existing scheduling and keyword fallback.

## Dev.31 verification

I used a disposable native Foundry world to check both actors' balances, item quantities and HP. An injected rejection before the first mechanical write left the counts unchanged. A real purchase then debited 20 copper, credited 20 copper, and moved one item. I terminated the separate bridge before delivering the receipt, started it again, and used the normal Foundry inventory route to sync it. Retrying the same receipt created no extra purchase or campaign turn.

In a separate quoted purchase I injected failure at the item-transfer call after Foundry had written both coin changes. The partial result survived a Foundry client reload. The open claim blocked a replacement request. Retiring it preserved both balances and the original item stock, and a delayed retry could not reopen the ID. The native run retired the claim via the bridge; the GM confirmation and Skip controls were exercised in the JavaScript suite.

I separately terminated a disposable process inside a SQLite receipt transaction after it had inserted a turn but before commit. Neither the turn nor the receipt survived; the original claim did. A real temporary SQLite write lock also kept the claim open. Delivery after releasing the lock produced one receipt and one turn. SQLite passed its integrity check, and the backup tool verified a new snapshot and rejected an overwrite.

Controlled loopback connection refusals covered the Ollama and ComfyUI adapters. A delayed local HTTP response triggered the actual embedding timeout while the inventory ledger continued accepting verified writes. The regression suite also covers the existing keyword fallback and derived index recovery. This test did not interrupt the user's installed model or artwork services.

## Final native crash pass

| Operation and interrupted boundary | What survived and what happened on retry |
| --- | --- |
| Damage rejected before a native write | HP stayed at 12. GM Skip retired the operation, and its ID could not be replayed. |
| Foundry server forcibly terminated after acknowledged native HP write and before receipt confirmation | HP fell from 17 to 13. Both 13 HP and the issued operation survived server restart. GM Take Over and Resume retired the ID, and replay did not deal more damage. |
| Spell slot and chat card written before acknowledgement | One slot was spent. GM review blocked replay of that cast ID. |
| Spell damage written before the public card recorded the target row | HP fell from 13 to 9. The actor receipt let the same card finish recording the target. Neither HP nor slots changed again. |
| XP actor document written before acknowledgement | Replaying that actor's award used its existing receipt, and the second recipient got its award once. Two independent concurrent XP awards to the first actor were both retained. |
| Native loot transferred before its receipt | The stack remained transferred. The issued loot operation blocked a second transfer. |
| Native clock advanced before the travel receipt | Recovery recorded 30 minutes and 3 km on a synthetic 6 km route. Replaying the same request added neither time nor distance. |
| Ration written before water, followed by a separate interrupted fatigue write | Resume refused the incomplete supply changes. After the GM completed the missing water write, Resume accepted the day without charging again. Interruption before Fatigued left the second supply day open, which then reconciled once. |
| Rest HP and daily spell resources written before separate camp receipts | Rest added 1 HP once. Daily preparations restored two slots once. After spending a slot, replay of the same preparation left the remaining slot count at one. |

The audit found two issues. A supply day could advance before its fatigue updates finished. The day now stays open until those updates are verified. Distinct XP requests could read the same starting value. Circe now queues same-actor XP updates in the active GM client and stops a queued award when its predecessor loses acknowledgement.

This pass used a real Foundry server termination at an acknowledged-write boundary and injected failures at the other boundaries. A server dying inside its own document transaction, simultaneous XP writes from different GM clients, multiple interrupted spell targets, and a manual time adjustment landing on the exact pending target tick still need separate verification. The earlier concurrent embedding test was left as recorded.
