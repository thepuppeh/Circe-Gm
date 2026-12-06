# Rules retrieval and adjudication

Circe can look up rules from the PDFs you already own. Ask about a rule in chat, or use (rules QUESTION) to explicitly request a read-only lookup. A rules question does not request a roll or commit an action. Circe can still narrate routine roleplay without a rules lookup.

## Local references

- Put your own rulebooks under the configured PDF folder. Use a Rules subfolder for books with ambiguous names. Rules/Remastered and Rules/Legacy label editions for books Circe cannot identify by title. Keep private adventures under GM Adventures. The rules path searches public rules only.
- Circe retrieves focused topics as separate searches so an action's requirements and a related DC rule can both make it into context. Where matches are similarly relevant, she prefers Remastered sources. She labels unknown editions and uses the physical PDF page number.
- The bridge renders book titles and page numbers from the index. Treat these as leads for checking the rule. I’ve kept automatic official-rule summaries out of this build because they were still getting rules wrong even when they cited a real passage.
- Set public table rulings under **Player-visible house rules** in the Circe Foundry settings. Enter one complete rule per line and keep private rulings out of that setting. This is a reference for rules explanations. Setting a mechanical DC uses the separate challenge configuration.
- Circe reports when she has no verified explanation. Scanned pages without extracted text, unusual formatting and incomplete libraries can make a rule hard to find. No PDFs or indexed passages are included in Circe's distribution.

## Where the check DC comes from

The planner proposes the action and skill. The bridge can use a Foundry target's live defense for supported opposed checks, use a GM-authored challenge, or label a simple DC as a discretionary ruling. Challenge-level calculations use the challenge's level rather than the player's level. Foundry supplies the native modifier and outcome in the existing Automatic, Confirm and Manual modes.

For scene objects or hazards with a known DC, the **Established check challenges (JSON)** Foundry world setting accepts records like this:

```json
[
  {
    "scene": "your-foundry-scene-id",
    "name": "west sluice lock",
    "rule": "disable-a-device",
    "statistic": "thievery",
    "minimumRank": "expert",
    "dc": 24
  },
  {
    "scene": "your-foundry-scene-id",
    "name": "swaying footbridge",
    "rule": "balance",
    "statistic": "acrobatics",
    "level": 4,
    "adjustment": "hard"
  }
]
```

Choose either a fixed DC or a challenge level with a named PF2e adjustment. An optional true secret field keeps an applicable check private. Circe requires an unambiguous target and will not search NPCs from other scenes for a convenient DC. Use native Foundry controls to resolve encounter actions, handle hidden hazards and targets, or apply any secondary effects the bridge cannot verify.

## GM intervention

A blocked attempt can ask the GM to Take Over, Resume or Skip. Circe leaves resources and results alone. Resume rereads the bound Foundry sheet and waits for a new action without replaying the unresolved attempt. Use the native sheet or tracker if an activity has rules Circe cannot reconcile, such as multi-step hazards, combat maneuvers, travel restrictions or special item and feat effects.

## Phase 4F.3 pilot

I compared the published dev.29 bridge with dev.30 using Qwen3 8B, the existing narrator, the live Foundry test sheet and the local PDF collection. The planner benchmark did not submit any roll results or execute mechanical handoffs. The matched set had 12 action cases and seven rules queries. Three of the four expected checks also had a designated reference DC for scoring.

| Matched case metric | dev.29 | dev.30 |
| --- | ---: | ---: |
| Expected checks offered with the right statistic | 0/4 | 3/4 |
| Designated reference DC matched | 0/3 | 1/3 |
| Checks incorrectly offered on held or unsupported actions | 2 | 0 |
| Rules queries retrieving every expected term, excluding the unavailable-rule control | 2/6 | 3/6 |
| Median action response time | 13.82 s | 15.24 s |

The dev.30 planner picked Athletics, Acrobatics and Diplomacy in the matched cases. It picked a lower discretionary DC than expected for Climb and deferred the Lie when it could not verify the opponent. It also deferred to a GM on hidden detection and the unspecified hazard DC. In a separate fresh set, it still missed a social check, interpreted a hazard attempt as an inventory read, and offered a Climb check for an impossible vault. Those offers didn't execute any rolls. Use the native controls or make a GM ruling when the intended activity, target or requirement is unclear.

I tried both an exact-excerpt check and an extra model review for automatic official-rule explanations. Both still let through an incorrect answer supported only by an unrelated passage. The retained build returns verifiable page references and can repeat a configured house rule verbatim. It does not generate an official-rule summary for those lookups.

In native Foundry with PF2e 8.7.2, live Ollama planned a Climb and Foundry rolled it against DC 20. A live local lookup displayed PDF page leads. Fixed test proposals separately verified a native Diplomacy check against the actual target’s Will DC 13, a Confirm-mode Balance against a configured DC 17, a Manual-mode secret Recall Knowledge check, and Skip on a missing hazard ruling. The native Manual roll used the bridge’s degree calculation because the sheet roll did not carry a native DC. Full secondary effects, hidden target discovery, and all four outcomes across every roll mode were outside this pilot.
