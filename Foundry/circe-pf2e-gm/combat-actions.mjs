import { activeCondition, activityRestriction, conditionActive } from "./conditions.mjs";
import { encounterState } from "./combat.mjs";
import { tacticalModes, tacticalProfiles } from "./tactical-npc.mjs";
import { changeIntervention } from "./gm-intervention.mjs";
import { applyReactionWindow } from "./reaction-window.mjs";

export const ACTION_FLAG = "encounterActions";
const costs = new Set([0, 1, 2, 3]);
const quickenedOptions = new Set(["stride", "step", "move", "strike", "any"]);

function requireRule(condition, message) {
  if (!condition) throw new Error(message);
}

export function remaining(entry) {
  return entry ? entry.normal + entry.extra : 0;
}

export function encounterTurn(combat) {
  const id = combat?.combatant?.id;
  const round = combat?.round;
  return encounterState(combat) === "active" && id && Number.isInteger(round) && round > 0
    ? { id, round, key: `${round}:${id}` }
    : null;
}

export function newLedger() {
  return { version: 1, sequence: 0, turn: null, newestRound: 0, entries: {}, quickened: {}, events: [], lastOverride: null };
}

export function readLedger(flag) {
  if (!flag) return null;
  try {
    const ledger = JSON.parse(flag);
    return ledger?.version === 1 && ledger.entries && ledger.quickened && Array.isArray(ledger.events) ? ledger : null;
  } catch {
    return null;
  }
}

function rememberEncounterAction(ledger,actor,kind) {
  ledger.encounterActions = [...(ledger.encounterActions ?? []),{actor,kind}].slice(-30);
}

function blankEntry() {
  return { round: 0, attacks: 0, normal: 0, extra: 0, budget: 0, spent: 0, lost: 0,
    reaction: false, expired: 0, movement: null, stun: null, receipts: [] };
}

function stunDebt(entry, conditions) {
  const stun = conditions.stunned;
  if (!stun) return null;
  if (stun.duration) return { ...stun };
  return entry.stun?.id === stun.id && entry.stun.value === stun.value ? entry.stun : { ...stun, owed: stun.value };
}

export function mayAct(entry, conditions) {
  const stun = stunDebt(entry ?? blankEntry(), conditions);
  return !conditions.incapacitated && !stun?.duration && !(stun?.owed > 0);
}

function lose(entry, count) {
  const extraLost = Math.min(count, entry.extra);
  entry.extra -= extraLost;
  entry.normal -= count - extraLost;
  entry.lost += count;
}

export function syncStun(entry, conditions) {
  entry.stun = stunDebt(entry, conditions);
  if (!entry.stun || entry.movement) return;
  const lost = entry.stun.duration ? remaining(entry) : Math.min(entry.stun.owed, remaining(entry));
  lose(entry, lost);
  if (!entry.stun.duration) entry.stun.owed -= lost;
}

export function observeTurn(previous, turn, conditions = {}, previousConditions) {
  if (previous.turn?.key === turn?.key) return previous;
  const ledger = structuredClone(previous);
  if (ledger.turn && ledger.entries[ledger.turn.id]) {
    const ending = ledger.entries[ledger.turn.id];
    ending.movement = null;
    if (previousConditions) syncStun(ending, previousConditions);
    ending.expired += remaining(ending);
    ending.normal = ending.extra = 0;
  }
  ledger.turn = turn;
  delete ledger.reactionWindow;
  delete ledger.intervention;
  ledger.sequence += 1;
  if (!turn || turn.round < ledger.newestRound) return ledger;
  ledger.newestRound = Math.max(ledger.newestRound, turn.round);
  const old = ledger.entries[turn.id] ?? blankEntry();
  if (old.round >= turn.round) return ledger;
  const extra = conditions.quickened ? 1 : 0;
  const entry = { ...blankEntry(), round: turn.round, normal: 3, extra, budget: 3 + extra, reaction: true };
  entry.stun = stunDebt(old, conditions);
  const available = remaining(entry);
  const stunned = entry.stun?.duration ? available : Math.min(available, entry.stun?.owed ?? 0);
  if (entry.stun && !entry.stun.duration) entry.stun.owed -= stunned;
  lose(entry, Math.max(stunned, Math.min(available, conditions.slowed ?? 0)));
  ledger.entries[turn.id] = entry;
  return ledger;
}

function extraMatches(policy, kind) {
  return policy === "any" || policy === kind || (policy === "move" && ["stride", "step"].includes(kind));
}

export function landSpeed(actor) {
  const current = actor?.system?.movement?.speeds?.land;
  const speed = current?.total ?? current?.value ?? actor?.system?.attributes?.speed?.total;
  return Number.isFinite(speed) && speed >= 0 ? speed : null;
}

export function tokenAnchor(token) {
  // Foundry animates the prepared document's coordinates. Its source holds
  // the saved position even while the rendered token is still in transit.
  const saved = token?.toObject?.(true) ?? token;
  const position = [saved?.x, saved?.y, saved?.elevation ?? 0];
  return token?.id && position.every(Number.isFinite) ? [token.id, ...position].join(":") : null;
}

export function actorConditions(actor) {
  const get = slug => activeCondition(actor,slug);
  const has = slug => conditionActive(actor,slug);
  const stunned = get("stunned");
  const value = stunned?.value ?? stunned?.system?.value?.value;
  const conditionValue = condition => Math.max(0, Math.trunc(condition?.value ?? condition?.system?.value?.value ?? 0)) || 0;
  let slowed = conditionValue(get("slowed"));
  if (stunned?.id) {
    // PF2e hides Slowed behind Stunned. Action loss still uses the higher
    // value because actions lost to Stunned count toward those lost to Slowed.
    for (const condition of actor.conditions?.bySlug?.("slowed", { active: false }) ?? []) {
      const reasons = condition.system?.references?.overriddenBy;
      if (reasons?.length && reasons.every(reason => reason.id === stunned.id)) {
        slowed = Math.max(slowed, conditionValue(condition));
      }
    }
  }
  return {
    slowed,
    quickened: has("quickened"),
    stunned: stunned ? { id: stunned.id, value, duration: !Number.isInteger(value) || value <= 0 } : null,
    incapacitated: actor?.statuses?.has?.("dead") || ["unconscious", "paralyzed", "petrified", "dead"].some(has),
    immobilized: ["immobilized","grabbed","restrained"].some(has),
    prone: has("prone"),
    grabbed: has("grabbed"),
    restrained: has("restrained"),
    blinded: has("blinded"),
    confused: has("confused"),
    sickened: has("sickened"),
    frightened: conditionValue(get("frightened")),
  };
}

export function reactionItems(actor) {
  return Array.from(actor?.items ?? []).filter(item =>
    ["action", "feat"].includes(item.type) && item.system?.actionType?.value === "reaction"
      && item.active !== false && !item.suppressed && !item.system?.suppressed);
}

function addEvent(ledger, event) {
  ledger.events = [...ledger.events.slice(-19), { ...event, sequence: ledger.sequence, usedBy: [] }];
}

export function applyCommand(previous, command, context) {
  const { turn, conditions, speed, anchor, reactionIds = [], observation } = context;
  requireRule(turn && previous.turn?.key === turn.key && command.turn === turn.key && command.sequence === previous.sequence, "The native turn changed. Try again on the current turn.");
  const ledger = structuredClone(previous);
  const entry = ledger.entries[command.actor] ?? blankEntry();
  if (entry.receipts.includes(command.id)) return previous;
  const current = command.actor === turn.id;
  const isCurrent = current && entry.round === turn.round && turn.round >= ledger.newestRound;
  const kind = command.kind;
  const operation = ["strike","reload","stand","medicine","healing-consumable","spell","sustain"].includes(kind);
  if (operation) requireRule(previous.operation?.status !== "pending",
    "Review the interrupted combat operation before starting another.");
  const payment = operation ? {
    normal: entry.normal, extra: entry.extra, spent: entry.spent, attacks: entry.attacks ?? 0,
    movement: entry.movement, reaction: entry.reaction,
  } : null;

  if (kind.startsWith("intervention-")) {
    requireRule(current, "Only the current automation can be reconciled.");
    const pending = ledger.operation?.status === "pending";
    const manualMove = ledger.intervention?.current?.key === "manual-movement" && entry.movement;
    if (manualMove && kind === "intervention-resume") return previous;
    const updated = changeIntervention(ledger.intervention,{...command,pending});
    if (updated === ledger.intervention) return previous;
    if (!updated.current) {
      // The GM has reconciled the native position. Keep the reservation and
      // any confirmed segment, and close only the abandoned tactical route.
      if (entry.movement?.tactical || manualMove) entry.movement=null;
      const window=ledger.reactionWindow;
      if (window?.status==="resolving" || (window?.disrupted && window.action==="spell" &&
          updated.skipped.includes(window.tacticKey))) {
        ledger.events=ledger.events.filter(event=>event.id!==window.id);
        ledger.reactionWindow=null;
      }
    }
    ledger.intervention=updated;
  } else if (kind.startsWith("reaction-window-")) {
    applyReactionWindow(ledger,command,isCurrent);
    if (kind === "reaction-window-open") addEvent(ledger,{id:command.id,kind:"interrupt",actor:command.actor});
  } else if (kind === "tactics") {
    const tactics = ledger.tactics ??= {mode:"manual", paused:false, profiles:{}};
    if (command.mode !== undefined) {
      requireRule(tacticalModes.includes(command.mode), "Unknown NPC automation mode.");
      tactics.mode = command.mode;
    }
    if (command.paused !== undefined) tactics.paused = Boolean(command.paused);
    if (command.profile !== undefined) {
      requireRule(command.profile === "" || tacticalProfiles.includes(command.profile), "Unknown tactical profile.");
      if (command.profile) tactics.profiles[command.actor] = command.profile;
      else delete tactics.profiles[command.actor];
    }
  } else if (kind === "tactics-end") {
    requireRule(isCurrent, "The NPC’s turn changed.");
    entry.tacticalNarrated = true;
  } else if (kind === "override") {
    requireRule(command.reason?.trim(), "Enter a reason for the override.");
    requireRule((command.actions === undefined || (current && costs.has(command.actions))) &&
      (command.reaction === undefined || typeof command.reaction === "boolean") &&
      (command.attacks === undefined || (isCurrent && Number.isSafeInteger(command.attacks) && command.attacks >= 0)),
      "Invalid override.");
    if (command.actions !== undefined) {
      entry.movement = null;
      entry.round = turn.round;
      entry.normal = command.actions;
      entry.extra = 0;
      entry.budget = entry.spent + entry.lost + entry.expired + entry.normal;
    }
    if (command.reaction !== undefined) entry.reaction = command.reaction;
    if (command.attacks !== undefined) entry.attacks = command.attacks;
    ledger.lastOverride = { actor: command.actor, turn: turn.key, id: command.id, reason: command.reason };
  } else if (kind === "quickened") {
    requireRule(quickenedOptions.has(command.policy), "Choose a supported Quickened restriction.");
    ledger.quickened[command.actor] = command.policy;
  } else if (kind === "trigger") {
    requireRule(command.description?.trim(), "Describe the trigger you verified.");
    addEvent(ledger, { id: command.id, kind: "gm", description: command.description.trim() });
  } else if (kind === "reaction" || (kind === "strike" && command.reactionItem)) {
    const event = ledger.events.find(event => event.id === command.event && event.sequence === ledger.sequence);
    requireRule(event && !event.usedBy.includes(command.actor), "This trigger is stale or already used by this combatant.");
    requireRule(reactionIds.includes(command.reactionItem ?? command.item), "This combatant does not have the selected reaction.");
    if (kind === "strike") requireRule(!current, "Use a regular Strike on this combatant’s own turn.");
    requireRule(!activityRestriction(conditions,"reaction"), activityRestriction(conditions,"reaction"));
    requireRule(entry.reaction && mayAct(entry, conditions), "This combatant cannot react right now.");
    entry.reaction = false;
    event.usedBy.push(command.actor);
  } else if (kind === "reposition") {
    requireRule(command.reason?.trim(), "Enter a reason for the override.");
    entry.movement = null;
    ledger.lastOverride = { actor: command.actor, turn: turn.key, id: command.id, reason: command.reason };
  } else {
    requireRule(isCurrent, "Only the current combatant can use actions on this turn.");
    if (kind === "end-movement") {
      entry.movement = null;
      syncStun(entry, conditions);
    } else if (kind === "move") {
      requireRule(observation && entry.movement?.id === command.activity, "That movement activity has closed.");
      const movement = entry.movement;
      validateMovement(entry, { ...context, anchor: observation.before }, observation);
      if (movement.tactical) {
        const location = observation.after.split(":").slice(1,3).join(":");
        entry.tacticalVisited = [...(entry.tacticalVisited ?? []),location];
        (entry.tacticalLog ??= []).push({kind:movement.kind,distance:observation.distance});
      }
      rememberEncounterAction(ledger,command.actor,movement.kind);
      movement.used += observation.cost;
      movement.anchor = observation.after;
      if (movement.kind === "stride") {
        addEvent(ledger, { id: command.id, kind: "movement", actor: command.actor, distance: observation.distance });
      }
      if (movement.tactical || movement.kind === "step" || movement.used >= Math.min(movement.limit, speed)) {
        entry.movement = null;
        syncStun(entry, conditions);
      }
    } else {
      requireRule(["activity", "stride", "step", "strike", "attack-activity", "reload","stand","medicine","healing-consumable","spell","sustain"].includes(kind), "Unknown action.");
      entry.movement = null;
      syncStun(entry, conditions);
      requireRule(mayAct(entry, conditions), "This combatant cannot act right now.");
      const restriction = activityRestriction(conditions,kind);
      requireRule(!restriction,restriction);
      if (kind === "stand") requireRule(conditions.prone,"The combatant is not Prone.");
      const cost = ["activity", "attack-activity", "reload","medicine","healing-consumable","spell"].includes(kind) ? command.cost : 1;
      requireRule(costs.has(cost) && (kind !== "reload" || cost > 0), "Choose a free action or an activity costing one to three actions.");
      if (kind==="medicine" || kind==="healing-consumable") requireRule([1,2].includes(cost),"Invalid healing activity cost.");
      if (kind==="spell") requireRule([1,2,3].includes(cost) && typeof command.spellAttack==="boolean","Invalid spellcasting activity.");
      if (kind === "stride" || kind === "step") {
        requireRule(anchor && speed !== null && speed >= (kind === "step" ? 10 : 1) && !conditions.immobilized,
          "The combatant needs a token, a verified land Speed, and the ability to move.");
        entry.movement = { id: command.id, kind, anchor, used: 0, limit: kind === "step" ? 5 : speed };
        if (command.tactical) {
          entry.movement.tactical = true;
          entry.movement.tacticKey = command.tacticKey;
          entry.tacticalVisited ??= [anchor.split(":").slice(1,3).join(":")];
        }
      }
      if (cost === 1 && entry.extra && extraMatches(ledger.quickened[command.actor], kind)) entry.extra -= 1;
      else {
        requireRule(entry.normal >= cost, "Not enough eligible actions remaining.");
        entry.normal -= cost;
      }
      entry.spent += cost;
      if (command.disruptedWindow) {
        const window = ledger.reactionWindow;
        requireRule(window?.id === command.disruptedWindow && window.status === "ready" && window.disrupted &&
          window.actor === command.actor, "The disrupted NPC activity changed.");
        ledger.reactionWindow = null;
      }
      if (kind === "strike" || kind === "attack-activity" || (kind==="spell" && command.spellAttack))
        entry.attacks = (entry.attacks ?? 0) + 1;
    }
  }

  if (operation) ledger.operation = {
    id: command.id, kind, actor: command.actor, sequence: ledger.sequence, status: "pending",
    label: command.label, target: command.target, targetName: command.targetName, payment, trigger: command.event,
    tactical: command.tactical, tacticKey:command.tacticKey,
  };
  entry.receipts.push(command.id);
  ledger.entries[command.actor] = entry;
  return ledger;
}

export function finishOperation(previous, id, status, result = {}) {
  const operation = previous.operation;
  if (operation?.id !== id || operation.status !== "pending") return previous;
  const ledger = structuredClone(previous);
  // Only a definitive cancellation on the original turn can refund the
  // reservation. An interrupted or uncertain native write stays charged.
  if (status === "cancelled" && operation.sequence === ledger.sequence) {
    Object.assign(ledger.entries[operation.actor], operation.payment);
    const trigger = ledger.events.find(event => event.id === operation.trigger);
    if (trigger) trigger.usedBy = trigger.usedBy.filter(actor => actor !== operation.actor);
  }
  if (status === "complete" && operation.tactical && operation.sequence === ledger.sequence && !result.private) {
    (ledger.entries[operation.actor].tacticalLog ??= []).push({
      kind:operation.kind, label:operation.label, target:operation.targetName,
      degree:result.degree, hpLost:result.hpLost,
    });
  }
  if (status === "complete" && !result.private) rememberEncounterAction(ledger,operation.actor,operation.kind);
  delete ledger.operation.payment;
  ledger.operation = { ...ledger.operation, ...result, status };
  return ledger;
}

export function validateMovement(entry, { speed, anchor, conditions }, { cost, distance }) {
  const movement = entry?.movement;
  requireRule(movement && movement.anchor === anchor,
    "No matching movement activity. If the token changed unexpectedly, close the activity and check its position.");
  requireRule(!activityRestriction(conditions,movement.kind) && !conditions.incapacitated && speed !== null &&
    speed >= (movement.kind === "step" ? 10 : 1), "This combatant cannot complete that movement.");
  requireRule(Number.isFinite(distance) && distance > 0 && Number.isFinite(cost) && cost > 0,
    "Foundry did not return a usable movement distance and cost.");
  requireRule(movement.kind !== "step" || (distance <= 5 && cost <= distance),
    "Step allows up to 5 feet and cannot enter difficult terrain.");
  const limit = movement.kind === "step" ? movement.limit : Math.min(speed, movement.limit);
  requireRule(movement.used + cost <= limit + 1e-6, "That path exceeds the movement remaining.");
}
