import { encounterState, viewedEncounter } from "./combat.mjs";
import {
  ACTION_FLAG, actorConditions, applyCommand, encounterTurn, landSpeed, mayAct, newLedger,
  observeTurn, readLedger, reactionItems, remaining, syncStun, tokenAnchor, validateMovement,
} from "./combat-actions.mjs";

const MODULE = "circe-pf2e-gm";
let panel;
let mechanics = Promise.resolve();
let queued = 0;
const pendingMoves = new Map();
let reposition = null;
let selection = "";
let status = "";

function writer() {
  return game.user?.isGM && game.users.activeGM?.id === game.user.id;
}

function read(combat) {
  return readLedger(combat?.getFlag(MODULE, ACTION_FLAG));
}

function notify(error) {
  status = error instanceof Error ? error.message : String(error);
  ui.notifications.warn(status);
  render();
}

function serialize(fn) {
  queued += 1;
  mechanics = mechanics.then(async () => {
    if (writer()) await fn();
  }).catch(notify).finally(() => {
    queued -= 1;
    render();
  });
}

function update(combat, ledger) {
  // A scalar replaces the whole journal, including fields cleared in this transition.
  return combat.setFlag(MODULE, ACTION_FLAG, JSON.stringify(ledger));
}

function getContext(combat, id) {
  const combatant = combat.combatants.get(id);
  const token = combatant?.token;
  return {
    turn: encounterTurn(combat), combatant, token, anchor: tokenAnchor(token),
    conditions: actorConditions(combatant?.actor), speed: landSpeed(combatant?.actor),
    reactionIds: reactionItems(combatant?.actor).map(item => item.id),
  };
}

function reconcile(combat) {
  if (!writer() || !read(combat)) return;
  const turn = encounterTurn(combat);
  const conditions = actorConditions(combat.combatant?.actor);
  serialize(async () => {
    const ledger = read(combat);
    if (!ledger || viewedEncounter(game) !== combat) return;
    const previousActor = combat.combatants.get(ledger.turn?.id)?.actor;
    let next = observeTurn(ledger, turn, conditions, previousActor && actorConditions(previousActor));
    const entry = next.entries[turn?.id];
    if (next === ledger && entry?.round === turn?.round && turn) {
      next = structuredClone(ledger);
      syncStun(next.entries[turn.id], conditions);
    }
    if (JSON.stringify(next) !== JSON.stringify(ledger)) await update(combat, next);
  });
}

function command(kind, id, fields = {}, observation) {
  const combat = viewedEncounter(game);
  const turn = encounterTurn(combat);
  if (!writer() || !turn) return;
  const sequence = read(combat)?.sequence;
  const request = { ...fields, kind, actor: id, turn: turn.key, sequence,
    id: fields.id ?? foundry.utils.randomID() };
  serialize(async () => {
    if (viewedEncounter(game) !== combat || !read(combat)) throw new Error("The encounter changed.");
    const context = getContext(combat, id);
    if (!context.combatant) throw new Error("That combatant is no longer in the encounter.");
    const ledger = read(combat);
    const next = applyCommand(ledger, request, { ...context, observation });
    if (next !== ledger) await update(combat, next);
    status = "";
  });
  render();
}

function forToken(document) {
  const combat = viewedEncounter(game);
  const ledger = read(combat);
  if (!ledger || encounterState(combat) !== "active") return {};
  const combatant = Array.from(combat.combatants).find(entry => entry.token?.uuid === document.uuid);
  return { combat, ledger, combatant };
}

function measuredScene(scene) {
  return game.release.generation >= 14 && Number(scene?.grid?.distance) > 0 &&
    /^(?:ft\.?|feet|foot)$/i.test(String(scene.grid.units).trim());
}

function blocking(message) {
  notify(message);
  return false;
}

function beforeMove(document, movement) {
  const { combat, ledger, combatant } = forToken(document);
  if (!combatant) return;
  if (!writer()) return blocking("Ask the active GM to move this combat token in Circe's combat panel.");
  if (pendingMoves.has(document.uuid) || queued) return blocking("A combat update is pending. Try again in a moment.");
  try {
    const context = getContext(combat, combatant.id);
    const isOverride = reposition?.combat === combat && reposition.token === document.uuid;
    // Foundry has already constrained the segment about to be written. "Pending"
    // describes remaining preview legs beyond this update, often an empty path.
    const distance = movement.passed?.distance;
    const cost = movement.passed?.cost;
    if (!isOverride) {
      if (!["dragging", "keyboard"].includes(movement.method)) {
        throw new Error("Use a token drag or arrow keys for Stride and Step. Other position changes require GM reposition.");
      }
      if (!measuredScene(document.parent)) throw new Error("Tracked movement requires a Foundry 14 scene measured in feet.");
      if (ledger.turn?.key !== context.turn?.key || context.turn?.id !== combatant.id) {
        throw new Error("Start movement during this combatant's own turn.");
      }
      validateMovement(ledger.entries[combatant.id], context, { distance, cost });
    }
    if (!movement.id) throw new Error("Foundry did not identify this movement.");
    const id = "move:" + movement.id + ":" + (movement.history?.recorded?.waypoints?.length ?? 0);
    if (ledger.entries[combatant.id]?.receipts.includes(id)) {
      throw new Error("This segment has already been recorded.");
    }
    const destination = movement.destination && tokenAnchor({ ...movement.destination, id: document.id });
    const receipt = { id, movementId: movement.id, combat, actor: combatant.id, before: context.anchor, destination,
      reason: isOverride ? reposition.reason : null, sequence: ledger.sequence,
      activity: ledger.entries[combatant.id]?.movement?.id, turn: context.turn?.key, cost, distance, isOverride };
    pendingMoves.set(document.uuid, receipt);
    setTimeout(() => {
      if (pendingMoves.get(document.uuid) === receipt) {
        pendingMoves.delete(document.uuid);
        notify("Foundry did not confirm the token move. Check the token position before continuing.");
      }
    }, 5000);
    if (isOverride) reposition = null;
    return undefined;
  } catch (error) {
    return blocking(error);
  }
}

function afterMove(document, movement, _operation, user) {
  if (!writer() || user?.id !== game.user.id) return;
  const receipt = pendingMoves.get(document.uuid);
  if (!receipt || receipt.movementId !== movement.id) return;
  pendingMoves.delete(document.uuid);
  const { id, combat, actor, activity, before, destination, distance, cost, turn, isOverride, reason, sequence } = receipt;
  if (viewedEncounter(game) !== combat || encounterTurn(combat)?.key !== turn || read(combat)?.sequence !== sequence) {
    notify("The turn changed during the token update. Check its position in the tracker.");
    return;
  }
  const after = tokenAnchor(document);
  if (isOverride) command("reposition", actor, { id, reason });
  else if (!after || (destination && after !== destination) || movement.passed?.distance !== distance ||
    movement.passed?.cost !== cost || (after === before && !destination)) {
    command("end-movement", actor, { id });
    notify("Foundry applied a different path. The movement activity was closed for GM review.");
  } else command("move", actor, { activity, id }, { before, after, distance, cost });
}

function node(tag, label, parent) {
  const element = document.createElement(tag);
  element.textContent = label;
  parent.append(element);
  return element;
}

function button(parent, label, fn, enabled = true) {
  const element = node("button", label, parent);
  element.type = "button";
  element.disabled = !enabled;
  element.addEventListener("click", fn);
  return element;
}

function select(parent, label, options, value) {
  const el = node("select", "", parent);
  el.setAttribute("aria-label", label);
  for (const [id, name] of options) {
    const option = node("option", name, el);
    option.value = id;
  }
  if (value) el.value = value;
  return el;
}

function textInput(parent, label) {
  const element = node("input", "", parent);
  element.type = "text";
  element.maxLength = 200;
  element.placeholder = label;
  element.setAttribute("aria-label", label);
  return element;
}

function row() {
  const element = node("div", "", panel);
  element.className = "circe-combat-row";
  return element;
}

function render() {
  if (!panel) return;
  panel.replaceChildren();
  const header = row();
  node("strong", "Circe Combat Actions", header);
  button(header, "Close", () => { panel.remove(); panel = null; });
  const combat = viewedEncounter(game);
  const turn = encounterTurn(combat);
  if (!turn) {
    const message = encounterState(combat) === "active"
      ? "This encounter has started, but Foundry has no current combatant. Check initiative and the current turn."
      : "Start an encounter in the Foundry combat tracker.";
    node("p", message, panel);
    return;
  }
  if (game.release.generation < 14) {
    node("p", "Circe combat actions require Foundry 14. Use the native tracker in this version.", panel);
    return;
  }
  const ledger = read(combat);
  if (!ledger) {
    if (combat.getFlag(MODULE, ACTION_FLAG)) node("p", "This encounter's action journal could not be read.", panel);
    else if (writer()) button(panel, "Enable for this encounter", () => {
      const first = getContext(combat, turn.id);
      if (encounterTurn(combat)?.key !== turn.key) return render();
      serialize(async () => {
        if (viewedEncounter(game) === combat && encounterTurn(combat)?.key === turn.key && !read(combat)) {
          await update(combat, observeTurn(newLedger(), turn, first.conditions));
        }
      });
      render();
    }, !queued);
    else node("p", "The active GM can enable action tracking.", panel);
    return;
  }

  const editable = writer() && !queued && !pendingMoves.size && ledger.turn?.key === turn.key;
  const visible = Array.from(combat.combatants).filter(actor => writer() || actor.actor?.isOwner);
  if (!visible.length) {
    node("p", "You have no controlled combatant in this encounter.", panel);
    return;
  }
  if (!visible.some(actor => actor.id === selection)) selection = visible.some(actor => actor.id === turn.id)
    ? turn.id : visible[0].id;
  const chosen = select(row(), "Combatant", visible.map(actor => [actor.id, actor.name]), selection);
  chosen.addEventListener("change", () => { selection = chosen.value; render(); });
  const id = selection;
  const entry = ledger.entries[id];
  const context = getContext(combat, id);
  const active = editable && id === turn.id && entry?.round === turn.round && turn.round >= ledger.newestRound;
  const canAct = active && mayAct(entry, context.conditions);
  const reaction = entry?.reaction ? (mayAct(entry, context.conditions) ? "available" : "blocked by condition") : "unavailable";
  node("p", `Round ${turn.round} \u00b7 ${turn.id === id ? "Current turn" : "Off turn"} \u00b7 Reaction ${reaction}`, panel);
  node("p", entry ? `Actions ${remaining(entry)} left of ${entry.budget} \u00b7 ${entry.spent} spent \u00b7 ${entry.lost} lost \u00b7 ${entry.expired} expired` :
    "This combatant has yet to start a turn.", panel);
  if (entry?.extra) node("p", `Quickened action \u00b7 ${ledger.quickened[id] ?? "GM must set eligible activities"}`, panel);
  if (entry?.stun?.owed > 0) node("p", `Stunned actions still owed · ${entry.stun.owed}`, panel);
  if (entry?.movement) {
    const { kind, limit, used, anchor } = entry.movement;
    if (anchor !== context.anchor) node("p", "The token changed outside this activity. End movement and review its position.", panel);
    node("p", `${kind === "stride" ? "Stride" : "Step"} \u00b7 ${Math.max(0, limit - used)} ft of movement budget left`, panel);
  }
  if (status) node("p", status, panel);
  if (!writer()) {
    node("p", "Ask the active GM to spend actions and move combat tokens. End your turn in Foundry's tracker.", panel);
    return;
  }
  const actions = row();
  for (const [cost, label] of [[0, "Free"], [1, "1 action"], [2, "2 actions"], [3, "3 actions"]]) {
    button(actions, label, () => command("activity", id, { cost }), canAct && (cost <= entry.normal || (cost === 1 && entry.extra && ledger.quickened[id] === "any")));
  }
  const movement = row();
  const trustedGrid = measuredScene(context.token?.parent);
  for (const [kind, label] of [["stride", "Stride"], ["step", "Step"]]) {
    button(movement, label, () => command(kind, id), canAct && trustedGrid);
  }
  button(movement, "End movement", () => command("end-movement", id), active && Boolean(entry?.movement));
  if (!trustedGrid) node("p", "Stride and Step require a combat token on a scene measured in feet.", panel);

  const triggers = row();
  const evidence = textInput(triggers, "GM-verified trigger");
  button(triggers, "Record trigger", () => command("trigger", id, { description: evidence.value }), editable);
  const reactions = reactionItems(context.combatant.actor);
  const events = ledger.events.filter(event => event.sequence === ledger.sequence && !event.usedBy.includes(id));
  if (reactions.length && events.length) {
    const controls = row();
    const picked = select(controls, "Trigger", events.map(event => [event.id, event.description ??
      `${combat.combatants.get(event.actor)?.name ?? "Combatant"} moved ${event.distance} ft`]));
    const item = select(controls, "Reaction", reactions.map(item => [item.id, item.name]));
    button(controls, "Confirm reaction", () => command("reaction", id, { event: picked.value, item: item.value }),
      editable && reaction === "available");
    node("p", "Confirm only if the selected reaction's trigger and requirements were met.", panel);
  }

  const overrides = node("details", "", panel);
  node("summary", "GM overrides", overrides);
  const reason = textInput(overrides, "Reason for override");
  const withReason = fn => () => {
    if (!reason.value.trim()) return notify("Enter a reason for the override.");
    fn(reason.value.trim());
  };
  const actionOverride = select(overrides, "Actions left", [0, 1, 2, 3].map(n => [String(n), String(n)]));
  button(overrides, "Set actions left", withReason(reason => command("override", id, {
    actions: Number(actionOverride.value), reason,
  })), editable && turn.id === id);
  button(overrides, entry?.reaction ? "Remove reaction" : "Grant reaction",
    withReason(reason => command("override", id, { reaction: !entry?.reaction, reason })), editable);
  if (reposition?.combat === combat) button(overrides, "Cancel reposition", () => {
    reposition = null;
    status = "";
    render();
  });
  else button(overrides, "Allow next reposition", withReason(reason => {
    reposition = { combat, token: context.token.uuid, reason };
    status = "GM reposition armed for the selected token's next move.";
    render();
  }), editable && Boolean(context.token));
  const quickened = select(overrides, "Quickened eligibility",
    [["stride", "Stride only"], ["step", "Step only"], ["move", "Stride or Step"], ["any", "Any single action"]],
    ledger.quickened[id]);
  button(overrides, "Set Quickened eligibility", () => command("quickened", id, { policy: quickened.value }), editable);
}

Hooks.on("getSceneControlButtons", controls => {
  const tools = controls.tokens?.tools;
  if (!tools || game.system.id !== "pf2e") return;
  tools.circeCombatActions = {
    name: "circeCombatActions", title: "Circe Combat Actions", icon: "fa-solid fa-hourglass-half",
    order: 99, button: true, onChange: () => {
      if (!panel) {
        panel = node("section", "", document.body);
        panel.className = "circe-combat-actions";
        panel.setAttribute("aria-label", "Circe Combat Actions");
      }
      render();
    },
  };
});

Hooks.on("preMoveToken", beforeMove);
Hooks.on("moveToken", afterMove);
let panelEncounter;
function refreshEncounter() {
  const combat = viewedEncounter(game);
  if (combat !== panelEncounter) {
    panelEncounter = combat;
    selection = "";
    reposition = null;
  }
  if (combat) reconcile(combat);
  render();
}

for (const hook of ["createCombat", "deleteCombat", "canvasReady"]) Hooks.on(hook, refreshEncounter);
Hooks.on("updateCombat", (combat, changes) => {
  if ("active" in changes || "scene" in changes || "round" in changes || "turn" in changes) {
    if (combat === viewedEncounter(game)) reposition = null;
    refreshEncounter();
  } else if (combat === viewedEncounter(game)) render();
});
Hooks.on("combatTurnChange", combat => {
  if (combat === viewedEncounter(game)) refreshEncounter();
});
Hooks.on("renderCombatTracker", () => {
  if (viewedEncounter(game) !== panelEncounter) refreshEncounter();
});
for (const hook of ["createCombatant", "updateCombatant", "deleteCombatant"]) {
  Hooks.on(hook, combatant => {
    if (combatant.parent === viewedEncounter(game)) refreshEncounter();
  });
}
function actorUpdated(actor) {
  const combat = viewedEncounter(game);
  if (actor === combat?.combatant?.actor && combat) reconcile(combat);
  if (panel) render();
}

for (const hook of ["createItem", "updateItem", "deleteItem"]) {
  Hooks.on(hook, item => {
    if (["condition", "effect"].includes(item.type)) actorUpdated(item.actor);
    else if (panel && item.actor) render();
  });
}
Hooks.on("updateActor", actorUpdated);
Hooks.on("updateUser", refreshEncounter);
Hooks.once("ready", refreshEncounter);
