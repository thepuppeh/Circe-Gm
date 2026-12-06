# Integrated exploration

The [World Map](WORLD-MAP.md) plans and advances the journey. Use [Exploration](EXPLORATION.md) for party activities, discoveries and encounter decisions, and [Rest and Camp](REST-CAMP.md) when stopping for the night. The clock, journey and rest progress persist in Foundry. Foundry sheets remain authoritative for inventory, HP, conditions and spells. The bridge keeps campaign discoveries and encounter records in SQLite.

When an interrupting event occurs during Treat Wounds, check the Campaign Clock and the patient’s Medicine panel. The recorded roll can be reviewed in Foundry, and the clock can continue or discard the interrupted time. Apply the mechanical outcome only after confirming what happened. When Circe is uncertain whether a native write succeeded, use Take Over and reconcile the sheet before resuming.

Circe can report the last confirmed public departure during the journey and at its destination. Older journeys only have a departure if it was recorded. Estimated road approaches and crossings retain their approval requirements. Hidden departures stay private.

## Native Smoke-test coverage

| Route | Party | Campaign time | Checked in Foundry |
| --- | ---: | ---: | --- |
| Arbo to Ferny | 1 | 38 h 32 min | Purchased supplies and equipment, secret Search, traveller encounter, interrupting deadline, two camps, restart and arrival. |
| Thornkeep to Fort Riverwatch | 2 | 27 h 35 min | Hostile encounter, two combat rounds, NPC Fireball, player turn restored, 40 XP per participant, loot during narration, Medicine, rotating watches, a nighttime disturbance, restart and arrival. |
| Fort Riverwatch to Thornkeep | 2 | 5 h 50 min | Separate return leg with secret Search, saved discovery, and the original departure still shown after arrival. |

The two adventures covered 66 h 7 min of campaign time. A separate native shortage check consumed two ration uses and the one remaining water portion, then paused for review. A controlled native Treat Wounds check restored 8 HP, advanced ten minutes, and rejected a second application. Calendar and rest replay checks preserved the saved clock and inventory after a restart.

The GM directed fixture setup and confirmed the encounter and rewards. Unsupported spell effects still require adjudication. This pass did not exercise a crash during a native write, non-GM automation requests, or all possible combinations of deadlines, injuries, and supply shortages.

## Phase 4F follow-up

- Route compound questions so asking about the destination, previous discoveries, time and supplies in one message preserves each answer.
- Give the narrator access to verified injuries, recent encounter outcomes, spending and preparations without inventing consequential details.
- Check ordinary questions about dates and past events against the same authoritative context that the management panels show. Live narration inserted unverified sunrise, paths, and campfire details, and some date and encounter-history questions failed to route.
