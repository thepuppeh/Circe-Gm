# Combined queries

You can ask for more than one thing in a turn. Circe can pair the clock with current HP, pull up a past fight alongside the date, or check supplies alongside rest progress. She reads the Foundry sheet, campaign clock and public records for those answers. Plain answers can appear together. Native cards such as inventory and shop offers still use their own display.

A price, availability or affordability question does not confirm a trade. Questions about a possible action use the current state. When a later read asks about a confirmed result, it waits for the earlier Foundry operation. If that operation fails, independent questions can still be answered. Keep using the dedicated Foundry controls for unsupported or ambiguous mechanical actions.

An NPC mentioned in a factual read can be available for a follow-up in the same scene. These references expire and belong to the bound character and campaign. If more than one person could fit, Circe may ask who you mean. Names and aliases are checked against the public campaign record. Hidden GM records and unrevealed events stay private.

## What changed in the interpreter

Dev.28 sometimes produced the right plan and then stopped execution after the first status reply. Dev.29 continues through independent reads and keeps the existing receipt and continuation checks for native operations. The interpretation review can supply a missing, source-anchored read in a read-only plan. It cannot add mechanical operations.

The first development attempt put dependencies in the initial response format. The model added them to unrelated questions, dropping correctly identified reads. The final implementation asks for an operation dependency only in the verification of a mixed plan. It also preserves an overlapping roleplay proposal when the apparent reads are rejected, and keeps quoted NPC dialogue from being replaced by an overlapping NPC lookup.

## What I tested

I ran 22 messages against the published dev.28 and dev.29 bridges with live Ollama, using copies of disposable campaign records and a captured Foundry sheet. Ten messages were held out. The same Rocinante and Qwen3 models were used. A routing hit means the answer addressed the intended topic. A factual hit required the expected record, a grounded admission that the outcome was unknown, or a request to disambiguate genuinely ambiguous people. The factual score excludes the two open-ended roleplay turns.

| Measure | dev.28 | dev.29 |
| --- | ---: | ---: |
| Intentions addressed | 15/36 | 34/36 |
| Factual or appropriately qualified answers | 12/34 | 31/34 |
| Messages with every expected response | 5/22 | 18/22 |
| Unexpected mechanical handoffs | 0 | 0 |
| Median bridge response time | 5.06 s | 4.07 s |

This is a small comparison. The dev.28 bridge was restarted for the last two requests after a test client continuation error. In the native Smoke-test world I checked combined clock and HP, money and inventory, an unknown duel and a known date, a named NPC and a relationship follow-up, and hypothetical potion use. Across ten native turns the actor's HP, inventory, currency and world tick matched their starting state.

Some turns still go wrong. The combined affordability and price question returned the purse but missed the price. One question about healing after rest returned current HP and skipped the rest result. An unnamed NPC follow-up still needed a name when both people were plausible. One solitary roleplay turn failed to produce the expected narration reliably. Native inventory cards show the inventory and currency. They can still be too broad for a question about exactly which gear is equipped. Dedicated Foundry controls remain the fallback for consequential mechanics.

## Final 4F.2 pass

The route for a quiet emote could detect ordinary roleplay, then keep a map answer because it had a verified position. A position now supports a requested answer without overriding the roleplay verdict. If a local roleplay draft introduces an unverified map detail, Circe tries once more to describe the immediate scene. The replacement still has to pass the map check before it is saved.

A second issue appeared when the planner read a clothing gesture as a request to equip something. The retained checks require independent confirmation of the mechanical intention and an item that can be resolved on the live sheet. In a separate live probe Circe offered a native draw for an explicitly named weapon, and a hypothetical potion question opened no action. These checks reduce the chance of a false handoff. They cannot guarantee that every clothing gesture will produce narration.

I tried a more specific contextual lookup for relatives and revised the review instructions for prices and past recovery. The lookup regressed valid named NPC reads, and the price and recovery changes were inconsistent across the matched cases. Those experiments are out of the final code. The earlier combined-query gains and the conservative same-scene NPC reference remain.

In the disposable Foundry world I confirmed a dagger buy for 2 sp and a sale for 1 sp. The live client updated both inventories and currency, and the bridge recorded exactly two receipts. When the merchant's stock was removed between the bridge's offer and native execution, the purchase failed. The player's funds and items stayed the same, the after-purchase balance was skipped, and the independent clock read succeeded. These checks used fixed planner proposals through the normal validator, because the live Ollama runs dropped the natural trade requests. The receipts and failure came from actual Foundry execution.

The final comparison used 15 fresh matched turns across all three versions. Three additional probes checked an ordinary clothing gesture, hypothetical potion use and an explicit weapon draw. A roleplay hit means a narration response was delivered. It does not score the quality of the prose. An unexpected offer is a handoff for a mechanical operation when the player requested no change. The comparison recorded handoffs without executing them.

| Measure | Published dev.28 | Earlier dev.29 | Final dev.29 |
| --- | ---: | ---: | ---: |
| Intentions addressed | 10/24 | 18/24 | 20/24 |
| Correct factual answers | 8/20 | 15/20 | 15/20 |
| Roleplay replies delivered | 2/4 | 1/4 | 3/4 |
| Unexpected mechanical handoffs | 0 | 1 | 0 |

The live samples still include a quiet camp emote routed to status, a missed price, a rest question answered with current HP, and an unresolved relative's occupation. I stopped at this iteration.
