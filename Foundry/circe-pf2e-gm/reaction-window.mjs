// SPDX-License-Identifier: AGPL-3.0-only
export function reactionFingerprint(option, context, entry) {
  const parts=[option.kind,option.key,option.target?.uuid,option.path,context.anchor,
    entry.normal,entry.extra,entry.attacks,entry.spent];
  if (option.aim) parts.push(option.aim);
  return JSON.stringify(parts);
}

export function reactionStillMatches(window, sequence, option, context, entry) {
  return window?.sequence === sequence && window.fingerprint === reactionFingerprint(option,context,entry);
}

export function remainingOffers(window) {
  return window?.offers.filter(offer=>!window.responded.includes(offer.actor)) ?? [];
}

export function applyReactionWindow(ledger, command, isCurrent) {
  const {kind} = command;
  const window = ledger.reactionWindow;
  if (kind === "reaction-window-open") {
    if (!isCurrent || window?.sequence === ledger.sequence || !command.fingerprint || !command.offers?.length) {
      throw new Error("The reaction opportunity changed.");
    }
    ledger.reactionWindow = {
      id:command.id, sequence:ledger.sequence, fingerprint:command.fingerprint, offers:command.offers,
      actor:command.actor, action:command.action, tacticKey:command.tacticKey, cost:command.cost,
      label:command.label, responded:[], status:"open",
    };
    return;
  }
  if (!window || window.sequence !== ledger.sequence || window.id !== command.window) {
    throw new Error("The reaction opportunity closed.");
  }
  if (kind === "reaction-window-dismiss") {
    if (ledger.operation?.status === "pending") throw new Error("Review the pending native operation before clearing the reaction.");
    ledger.events=ledger.events.filter(event=>event.id!==window.id);
    ledger.reactionWindow = null;
    return;
  }
  if (kind === "reaction-window-answer") {
    const offer = remainingOffers(window)[0];
    if (window.status !== "open" || offer?.actor !== command.actor || !offer.users.includes(command.user) ||
        (command.key !== "pass" && (!command.operation || !offer.strikes.some(strike=>strike.key===command.key)))) {
      throw new Error("This user cannot answer this reaction opportunity.");
    }
    if (command.key === "pass") window.responded.push(command.actor);
    else {
      window.status = "resolving";
      window.pending = {actor:command.actor, key:command.key, operation:command.operation};
    }
  } else if (kind === "reaction-window-result") {
    const operation = ledger.operation;
    if (window.status !== "resolving" || window.pending?.actor !== command.actor ||
        operation?.id !== window.pending.operation || operation.status !== "complete") {
      throw new Error("The native reaction needs GM review.");
    }
    window.responded.push(command.actor);
    window.status = "open";
    if (operation.degree === 3 && ["reload","spell"].includes(window.action)) {
      window.disrupted = true;
      window.status = "ready";
    }
    delete window.pending;
  }
  if (window.status === "open" && !remainingOffers(window).length) window.status = "ready";
}
