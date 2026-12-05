# Development instructions

These instructions apply throughout CirceSource.

## Fix the underlying failure

- Treat every reported bug as evidence of a potentially broader problem. Trace the behavior through the affected subsystem, including its inputs, decisions, validation, and outputs as applicable.
- Identify the failure mechanism and fix the general class of failures. Avoid sentence-specific exceptions, NPC-specific workarounds, and growing keyword lists that mask the underlying problem.
- When the architecture cannot express or enforce the behavior reliably, explain the design limitation and propose restructuring the affected subsystem.
- Prioritize reasoning quality, reliability, and maintainability over latency, RAM use, and implementation convenience.

## Verify that the fix generalizes

- Use the reported case to reproduce the bug and guard against recurrence. A passing reproduction alone is insufficient to resolve it.
- Test substantially different wording, contexts, characters, and circumstances. Include related behavior that should remain unaffected.
- Keep fresh cases separate from the examples used to design the fix. Run them after implementation. If a failure informs another change, reserve additional unseen cases for the next verification.
- Consider the issue resolved only when the evidence shows the fix generalizes. Report which cases were verified and any gaps that remain.

## Gameplay and verification

- Prefer chat for storytelling and dedicated Foundry windows for management. Support natural roleplay where it is reliable. Keep manual commands for debugging, advanced use and fallback.
- Preserve working execution and data-validation systems. A new interface should use the existing authority and verification for mechanical actions.
- Timebox unreliable features. After meaningful implementation and evaluation attempts, report limitations and use the reliable gameplay path. Prioritize accuracy and campaign integrity over execution speed.
- Distinguish fixtures, simulated integration and actual native Foundry verification. Report unverified behavior explicitly.

## Foundry integration and custom systems

- Prefer native Foundry functionality when it is reliable and suitable for Circe.
- Keep Circe's architecture independent of Foundry's limitations.
- Consider a custom implementation when native functionality is insufficient, restrictive, or unnecessarily complicated.
- Use custom windows, combat trackers, interfaces, automation, and mechanical systems where they provide a meaningful improvement.
- Preserve Pathfinder 2e rules accuracy regardless of implementation.
- Maintain one authoritative source of mechanical state for each subsystem.
- Prevent conflicts and synchronization issues between custom systems and Foundry.
- Keep custom systems modular to support future standalone operation and additional TTRPG rulesets.

Foundry is the current mechanical foundation. Choose the implementation that provides the best reliability, functionality, and player experience.

## GM intervention and recovery

- Use the shared GM intervention pattern for unsupported mechanics, consequential ambiguity and execution failures. Pause only the affected automation and explain the intended action, the blocking reason and what the GM needs to resolve.
- Offer Take Over, Resume and Skip. On Resume, read authoritative state again. Preserve verified effects and budgets, and never replay a write whose result is already complete or uncertain.
- Keep a durable hand-off and idempotent operation receipts wherever the subsystem has persistent execution. Stop repeating the same failed operation after a bounded retry. Separate temporary failures from unsupported mechanics and unresolved native outcomes.
- Leave routine narration and minor uncertainty in the normal flow. Put technical details in diagnostics. Apply this pattern to combat, spellcasting, exploration, crafting, world simulation and future automation.
