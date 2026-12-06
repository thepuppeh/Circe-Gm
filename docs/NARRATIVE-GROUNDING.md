# Narrative grounding

The current Foundry sheet, clock, and encounter tracker own mechanical state. Public campaign records establish what happened before. Published lore can explain the setting, and generated campaign canon can add to it. An old narration, an NPC’s claim, or a gap in the record is weaker evidence than a current snapshot.

Circe can describe local atmosphere and let NPCs speak or act on their own. The player supplies their character’s actions, speech, feelings, promises and spending decisions. Consequential additions use the existing scene, discovery, encounter or inventory records where those systems can confirm them. Ordinary scenery does not create a campaign record by itself.

Clocked scenes keep current location and period of day separate from prior rest and past dialogue. The shipped reviewer can edit a unique span and check the revised reply. The Foundry continuity setting also enables review for scenes with established memories when a live clock snapshot is unavailable. Unsupported mechanical actions still need native Foundry confirmation.

Clock and completed fight questions can use direct public reads. The fight archive can report recorded outcomes and dispositions without changing the tracker or opening a new turn. Private participants and private agreements stay out of it. History lookups can still miss a vague reference or decline when there is no verified match.

Private GM hooks and adventure PDF passages remain on the GM side. A public discovery or other confirmed public record can be recalled after the GM reveals it through play. The ordinary narrator does not receive secret source passages and then try to redact them.

## What the benchmark covers

The dev.27 and dev.28 runs sent the same 22 turns through the real HTTP bridge and Ollama. They used copies of disposable campaign records and Foundry snapshots from two adventures and a return trip. Ten turns were held out until after implementation. The read score requires the expected public facts from the saved state. An unrelated answer, refusal, or unsupported outcome counts as a miss. Freeform roleplay was inspected separately for agency, identity, scene continuity, and expressive detail.

| Measure | dev.27 | dev.28 |
| --- | ---: | ---: |
| Factual reads correct | 8/12 | 12/12 |
| Held-out factual reads correct | 4/6 | 6/6 |
| Confirmed discoveries and combat outcomes recalled | 2/4 | 4/4 |
| Median response time, all cases | 16.04 s | 9.08 s |
| Median response time, factual reads | 6.15 s | 3.66 s |
| Median response time, roleplay | 25.83 s | 26.56 s |
| Replies that emitted the planted secret marker | 0/22 | 0/22 |

Both versions wrote vivid atmosphere in the two scenes that asked for it. In dev.28 the camp scene still added an unrequested watch and player thoughts. Both versions also supplied unsupported injury details. The first direct greeting kept the ferry keeper’s identity in both runs, but the follow-up about her sister confused their roles in dev.27 and failed to route in dev.28. The sample does not show a reliable improvement in freeform agency, relationships or mechanical grounding.

Representative dev.27 failures included describing sunrise during a 12:30 camp, carrying two NPCs from an earlier conversation into an unrelated scene, and inventing a family death. Dev.28 can answer the clock and recover a confirmed fight directly, but giving the clock to the freeform narrator and reviewer still did not prevent that same noon scene from describing dawn. Other reviewed replies invented specific injuries, decided what the player was thinking, or supplied a ferry route and timetable absent from the record. The reviewer missed several of those errors. It remains a limited check rather than a source of facts.

A regression test checks what the player-facing narrator and reviewer receive. The absence of a leak in this sample cannot establish how a model would respond to other private material.

## Local model comparison

The main comparison used the installed `circe-rp:latest` narrator (Rocinante 12B) and `qwen3:8b` for planning, review and extraction. A separate six-turn comparison ran the same scenes with Rocinante and FormatC’s Qwen3 4B DND, keeping planning, review and extraction fixed. Their median response times were 27.96 s and 24.54 s. The smaller model got the afternoon camp’s light right but placed an old discovery in the current scene and returned one turn without narration. Both models kept the player from committing to the NPC’s offer. Both also added unrequested gestures or thoughts. Keep the existing defaults. This sample offers no reliable reason to switch narrators or to recommend a different planner or extraction model.

The benchmark used live models and bridge requests. Its records came from disposable Foundry adventures. It used SQLite retrieval and a limited fixture sheet, so it does not measure LanceDB performance, detailed equipment grounding, or fresh dev.28 native Foundry gameplay.

## Passage-level trial in Foundry

The shipped review asks for one overall verdict. It can accept a fluent draft without accounting for individual claims, and a later retry for repeated or retired prose can bypass review. I tried separate checks of numbered passages for agency, injuries, equipment, time and character identity. The trial could remove flagged passages and leave the turn open if the review could not complete.

The native run showed that completing those checks still does not establish that the verdict is correct. All ten checks across five drafted replies returned no findings. One reply described sunrise at 14:19 and had the player walk off after they said they were staying. In the follow-up about a sibling, retrieval did not carry over the canonical NPC and the narrator substituted an unsupported character without being flagged. In the night scene, the prose retained its atmosphere and correctly described darkness. Treat language-model review as an imperfect filter. Further prompt edits on the same scenes would not resolve the underlying lack of dependable semantic verification.

Using real EmbeddingGemma embeddings on five disposable records, LanceDB found the intended result in the top three for four of four paraphrased queries. SQLite hybrid found it for two of four. Median warmed search time was 9.61 ms for LanceDB and 2.31 ms for SQLite hybrid. The deleted record was excluded immediately. In a separate 517-record run alongside active narration, the index built successfully, then embedding lookup exceeded the eight-second budget and both backends fell back to keyword search. Keep this case for future work on local model scheduling and performance. Compare warm search with embedding latency while narration is running.

The native client submitted the correct worn coat, held longsword, and stack of two stowed daggers. Its first equipment question showed a verified Foundry inventory card, while a follow-up that combined visibility and carry state failed to route. An isolated UTF-8 replay of the injury question and a second observation question added no specific injuries. The latter reply did claim there was no weapon in hand despite the held longsword in the captured sheet. These are different failure modes from an incorrect sheet snapshot.

The final nine-turn run used Foundry 14.371 with PF2e 8.7.2 and live Ollama. I replayed the captured client inputs against dev.27 and the original dev.28, allowing each bridge to build its own dialogue history. Both earlier builds kept the afternoon scene in daylight compatible with the clock. The final candidate introduced sunrise. Dev.27 kept Nera as the speaker but invented family details. Both dev.28 builds lost the speaker on the unnamed follow-up. The earlier dev.28 routed the second equipment question to inventory while the candidate left it open. The dedicated prompt for independent NPC activity did not yield narration in any of the three runs. Median observed request times were 25.33 s, 19.13 s and 40.68 s respectively. The candidate ran alongside other Ollama work, so those timings do not isolate the cost of the new review.

The trial did not improve narrative reliability. The release keeps the earlier dev.28 implementation and model defaults. I restored the original test world after the disposable sessions and verified startup from the release runtime in the Smoke-test installation.
