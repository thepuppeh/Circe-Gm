import { encounterState, viewedEncounter } from "./combat.mjs";
import {
  ACTION_FLAG, actorConditions, applyCommand, encounterTurn, finishOperation, landSpeed, mayAct, newLedger,
  observeTurn, readLedger, reactionItems, remaining, syncStun, tokenAnchor, validateMovement,
} from "./combat-actions.mjs";
import { dealStrikeDamage, degrees, prepareStrike, preparedStrikes, reloadOptions, rollStrike, strikeVariant } from "./combat-strikes.mjs";

import { hasTacticalTarget, mayTriggerReactiveStrike, measureTacticalPath, tacticalOptions } from "./tactical-foundry.mjs";
import { canAdvanceAutomatically, mayAutomate, tacticalModes, tacticalProfiles } from "./tactical-npc.mjs";

const MODULE = "circe-pf2e-gm";
let panel;
let mechanics = Promise.resolve();
let queued = 0;
const pendingMoves = new Map();
let reposition = null;
let selection = "";
let status = "";
let tacticalTimer;
let tacticalBusy = false;
let tacticalHold = false;
let tacticalOffer = null;
let tacticalReasoning = [];
const selectedStrikes = new Map();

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
    scheduleTactics();
  });
  return mechanics;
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
  const pending = serialize(async () => {
    if (viewedEncounter(game) !== combat || !read(combat)) throw new Error("The encounter changed.");
    const context = getContext(combat, id);
    if (!context.combatant) throw new Error("That combatant is no longer in the encounter.");
    const ledger = read(combat);
    const next = applyCommand(ledger, request, { ...context, observation });
    if (next !== ledger) await update(combat, next);
    status = "";
  });
  render();
  return pending;
}

function currentTarget() {
  const targets = Array.from(game.user.targets ?? []);
  return targets.length === 1 ? targets[0].document : null;
}

function reactiveStrike(combatant) {
  return reactionItems(combatant.actor).find(item =>
    ["reactive-strike", "attack-of-opportunity"].includes(item.slug));
}

function combatOperation(id, kind, key, details = {}) {
  const combat = viewedEncounter(game);
  const initial = read(combat);
  const stampedTurn = encounterTurn(combat);
  const automatic = details.tactical;
  const target = kind === "strike" ? (automatic ? details.target : currentTarget()) : null;
  const targetMatches = () => automatic ? target?.parent?.tokens.get(target.id) === target : currentTarget()?.uuid === target?.uuid;
  if (!writer() || queued || pendingMoves.size || !stampedTurn || !initial) return;
  const request = {
    kind, actor: id, id: foundry.utils.randomID(), turn: stampedTurn.key, sequence: initial.sequence,
    reactionItem: details.reactionItem, event: details.event, tactical: Boolean(automatic),
  };
  const pending = serialize(async () => {
    const isCurrent = () => viewedEncounter(game) === combat && encounterTurn(combat)?.key === request.turn &&
      read(combat)?.sequence === request.sequence;
    if (!isCurrent() || (automatic && !tacticalContext())) throw new Error("The encounter changed. Choose the attack again.");
    const context = getContext(combat, id);
    const combatant = context.combatant;
    if (!combatant?.actor) throw new Error("The attacking combatant is no longer available.");
    const previous = read(combat);
    const isReaction = Boolean(request.reactionItem);
    const count = isReaction ? 0 : previous.entries[id]?.attacks ?? 0;
    if (kind === "strike" && !measuredScene(canvas.scene)) {
      throw new Error("Strikes require a PF2e scene measured in feet.");
    }
    const plan = () => {
      if (automatic && !hasTacticalTarget(combat,combatant,target,canvas)) {
        throw new Error("The intended opponent is no longer a visible foe.");
      }
      return prepareStrike({ combat, combatant, target, key, count, scene: canvas.scene });
    };
    let strike, reload, supply;
    if (kind === "strike") {
      if (!target || !targetMatches()) throw new Error("Target exactly one token in Foundry.");
      strike = plan();
      if (isReaction) {
        const trigger = previous.events.find(event => event.id === request.event && event.sequence === previous.sequence);
        if (reactiveStrike(combatant)?.id !== request.reactionItem || strike.ranged || !trigger ||
            (trigger.actor && combat.combatants.get(trigger.actor)?.token?.uuid !== target.uuid)) {
          throw new Error("Reactive Strike requires an owned reaction, a verified trigger and the triggering target within melee reach.");
        }
      }
      request.label = strike.action.label;
      request.target = target.uuid;
      request.targetName = target.name;
    } else {
      const prepared = preparedStrikes(combatant.actor).find(candidate => candidate.key === key);
      reload = reloadOptions(prepared, combatant.actor);
      supply = reload?.choices.find(ammo => ammo.id === details.ammo);
      if (!reload?.hands || !supply || reload.loaded >= reload.capacity) {
        throw new Error("Reload needs a ready weapon, room in the weapon, an available hand and compatible accessible ammunition.");
      }
      request.cost = reload.cost;
      request.label = reload.item.name;
    }

    await update(combat, applyCommand(previous, request, context));
    const finish = async (result, fields) => {
      const latest = read(combat);
      if (latest?.operation?.id === request.id) await update(combat, finishOperation(latest, request.id, result, fields));
    };
    let issued = false;
    try {
      if (!isCurrent() || (automatic && !tacticalContext())) throw new Error("The turn or automation mode changed before execution.");
      if (kind === "reload") {
        const fresh = reloadOptions(preparedStrikes(combatant.actor).find(candidate => candidate.key === key), combatant.actor);
        const ammo = fresh?.choices.find(item => item.id === supply.id);
        if (!fresh?.hands || !ammo || fresh.loaded >= fresh.capacity || fresh.cost !== reload.cost) {
          throw new Error("The weapon or ammunition changed before reloading.");
        }
        issued = true;
        await fresh.item.attach(ammo, { quantity: 1, stack: true });
        const updated = reloadOptions(preparedStrikes(combatant.actor).find(candidate => candidate.key === key), combatant.actor);
        if (updated?.loaded !== fresh.loaded + 1) throw new Error("Foundry did not verify the reload. Check the actor’s inventory.");
        await finish("complete", { summary: "Reloaded", cost: request.cost });
      } else {
        const checked = plan();
        if (!targetMatches() || checked.originPosition !== strike.originPosition ||
            checked.targetPosition !== strike.targetPosition || checked.targetActor !== strike.targetActor) {
          throw new Error("Targeting or token position changed before the Strike.");
        }
        issued = true;
        const attack = await rollStrike(checked, request.id);
        if (!attack) {
          await finish("cancelled", { summary: "Strike cancelled by Foundry" });
          return;
        }
        const result = {
          degree: attack.degree, total: attack.roll.total, dc: attack.dc, message: attack.message.id, distance: checked.distance,
          private: attack.message.blind || Boolean(attack.message.whisper?.length),
        };
        if (attack.degree < 2 || checked.item.dealsDamage === false) {
          await finish("complete", result);
        } else {
          try {
            const targetStillValid = () => isCurrent() && targetMatches() &&
              tokenAnchor(checked.origin) === checked.originPosition && tokenAnchor(target) === checked.targetPosition &&
              target.parent.tokens.get(target.id) === target && target.actor?.uuid === checked.targetActor;
            await finish("complete", { ...result, ...await dealStrikeDamage(checked, attack, targetStillValid) });
          } catch (error) {
            await finish("review", { ...result, summary: error.message });
            throw error;
          }
        }
      }
      status = "";
    } catch (error) {
      await finish(issued ? "review" : "cancelled", { summary: error.message });
      throw error;
    }
  });
  render();
  return pending;
}

function acknowledgeInterrupted(combat) {
  if (!writer() || queued) return;
  serialize(async () => {
    const ledger = read(combat);
    if (viewedEncounter(game) === combat && ledger?.operation?.status === "pending") {
      await update(combat, finishOperation(ledger, ledger.operation.id, "review",
        { summary: "Interrupted operation retained for GM reconciliation" }));
    }
  });
}

function strikeControls(combat, ledger, context, id, editable, active, canAct) {
  if (game.system.id !== "pf2e" || game.release.generation < 14 || !context.combatant?.actor) return;
  const attacks = ledger.entries[id]?.attacks ?? 0;
  const strikeList = preparedStrikes(context.combatant.actor);
  const operation = ledger.operation;
  const controls = row();
  node("strong", `Strikes · ${attacks} attack${attacks === 1 ? "" : "s"} this turn`, controls);
  const target = currentTarget();
  node("p", target ? `Target · ${target.name}` : "Target one token on the canvas.", panel);
  if (operation) {
    const result = degrees[operation.degree];
    const damage = Number.isFinite(operation.rolled)
      ? ` · ${operation.rolled} damage rolled · ${operation.hpLost} HP lost${operation.tempLost ? ` · ${operation.tempLost} temporary HP lost` : ""}` : "";
    node("p", [operation.label, operation.targetName, result && `${result} · ${operation.total} vs AC ${operation.dc}${damage}`,
      operation.summary].filter(Boolean).join(" · "), panel);
    if (operation.status === "pending" && !queued) {
      node("p", "An interrupted Strike or reload may already have taken effect. Review Foundry before continuing.", panel);
      button(panel, "Acknowledge interrupted operation", () => acknowledgeInterrupted(combat), editable);
    }
  }
  if (!strikeList.length) {
    node("p", "No ready PF2e Strikes for this combatant.", panel);
    return;
  }
  const picked = select(controls, "Prepared Strike", strikeList.map(strike => {
    const variant = strikeVariant(strike, active ? attacks : 0).variant;
    const penalty = variant?.penalty;
    return [strike.key, `${strike.action.label} · ${variant?.label ?? "unavailable"}${penalty ? ` · MAP ${penalty}` : ""}`];
  }), selectedStrikes.get(id));
  if (!picked.value) picked.value = strikeList[0].key;
  picked.addEventListener("change", () => { selectedStrikes.set(id, picked.value); render(); });
  const selected = strikeList.find(strike => strike.key === picked.value);
  const available = editable && operation?.status !== "pending";
  const entry = ledger.entries[id];
  const quickened = entry?.extra && ["any", "strike"].includes(ledger.quickened[id]);
  button(controls, "Strike · 1 action", () => combatOperation(id, "strike", picked.value),
    available && canAct && Boolean(target) && (entry.normal > 0 || quickened));
  if (canAct) {
    const line = row();
    const cost = select(line, "Already resolved attack activity cost", [[1, "1 action"], [2, "2 actions"], [3, "3 actions"], [0, "Free"]]);
    button(line, "Record resolved attack activity", () => command("attack-activity", id, { cost: Number(cost.value) }),
      available);
  }
  const reload = reloadOptions(selected, context.combatant.actor);
  if (reload && canAct && reload.loaded < reload.capacity) {
    const line = row();
    const ammo = select(line, "Reload ammunition", reload.choices.map(item => [item.id, `${item.name} (${item.quantity})`]));
    button(line, `Reload · ${reload.cost} action${reload.cost === 1 ? "" : "s"}`,
      () => combatOperation(id, "reload", picked.value, { ammo: ammo.value }),
      available && reload.hands && Boolean(ammo.value) && entry.normal >= reload.cost);
  }
  const reaction = !active && reactiveStrike(context.combatant);
  const triggers = ledger.events.filter(event => event.sequence === ledger.sequence && !event.usedBy.includes(id));
  if (reaction && target && !selected?.item.isRanged && triggers.length) {
    const line = row();
    const trigger = select(line, "Reactive Strike trigger", triggers.map(event => [event.id,
      event.description ?? `${combat.combatants.get(event.actor)?.name ?? "Combatant"} moved ${event.distance} ft`]));
    node("span", "Confirm only if this target triggered the reaction at the position shown.", line);
    button(line, "Confirm Reactive Strike",
      () => combatOperation(id, "strike", picked.value, { event: trigger.value, reactionItem: reaction.id }),
      available && Boolean(entry?.reaction) && mayAct(entry, context.conditions));
  }
}

function npcEligible(combatant, enrolled) {
  return mayAutomate(combatant,enrolled,game.settings.get(MODULE,"playerActorId"),Array.from(game.users),
    CONST.DOCUMENT_OWNERSHIP_LEVELS.OWNER);
}

function tacticalContext() {
  const combat = viewedEncounter(game);
  const ledger = read(combat);
  const turn = encounterTurn(combat);
  const profile = ledger?.tactics?.profiles[turn?.id];
  const combatant = turn && combat.combatants.get(turn.id);
  if (!writer() || tacticalHold || game.paused || !measuredScene(canvas.scene) || !canvas.ready ||
      !turn || ledger?.turn?.key !== turn.key || turn.round < ledger.newestRound ||
      !ledger.tactics || ledger.tactics.mode === "manual" || ledger.tactics.paused ||
      combatant?.token?.parent !== canvas.scene || !npcEligible(combatant,profile)) return null;
  return {combat, ledger, turn, profile, context:getContext(combat,turn.id)};
}

function tacticalStamp({combat,turn,ledger}) {
  return [combat.id,turn.key,ledger.sequence].join(":");
}

function scheduleTactics() {
  if (tacticalTimer || tacticalBusy || queued || pendingMoves.size || !game.ready) return;
  if (!tacticalContext()) {
    tacticalOffer = null;
    return;
  }
  tacticalTimer = setTimeout(() => {
    tacticalTimer = null;
    void considerTactics();
  },50);
}

function describeOption(option) {
  if (option.kind === "strike") return option.label + " against " + option.target.name;
  if (option.kind === "reload") return "Reload " + option.label;
  if (option.kind === "end") return "End turn";
  return (option.kind === "step" ? "Step" : "Stride") + " · " + option.distance + " ft";
}

function chooseTactic(state) {
  const options = availableTactics(state);
  tacticalReasoning = options.slice(0,5).map(option=>describeOption(option) + " · " + option.score.toFixed(1));
  return options[0] ?? {id:"end",kind:"end"};
}

function availableTactics({combat,context,ledger,profile}) {
  return tacticalOptions(combat,context,ledger,canvas,profile);
}

async function stopTactics(message, id) {
  tacticalHold = true;
  tacticalOffer = null;
  if (id) await command("tactics",id,{paused:true});
  if (message) notify(message);
}

async function considerTactics() {
  const state = tacticalContext();
  if (!state || tacticalBusy || queued || pendingMoves.size) return;
  try {
    const {turn, ledger, context} = state;
    if (ledger.operation?.status === "pending" || ledger.entries[turn.id]?.movement?.tactical) {
      await stopTactics("Review the interrupted NPC action before resuming automation.",turn.id);
      return;
    }
    if (ledger.entries[turn.id]?.movement) {
      await stopTactics("The NPC has a manual movement activity open. Finish it before resuming automation.",turn.id);
      return;
    }
    const option = chooseTactic(state);
    if (context.token.object?.isAnimating) return scheduleTactics();
    const reaction = mayTriggerReactiveStrike(state.combat,context,ledger,canvas,option);
    if (ledger.tactics.mode === "confirm" || reaction) {
      tacticalOffer = {stamp:tacticalStamp(state), option, reaction};
      render();
    } else await executeTactic(state,option);
  } catch (error) {
    await stopTactics(error.message,state.turn.id);
  }
}

async function finishTacticalTurn(state) {
  const {combat,turn,context,ledger} = state;
  const entry = ledger.entries[turn.id];
  if (!entry?.tacticalNarrated) {
    await command("tactics-end",turn.id);
    const notes = entry?.tacticalLog ?? [];
    const moves = notes.filter(note=>["step","stride"].includes(note.kind));
    const attacks = notes.filter(note=>note.kind==="strike");
    const reload = notes.some(note=>note.kind==="reload");
    const summary = [
      moves.length && (moves.length===1 && moves[0].kind==="step" ? "steps into a new position" : "moves across the field"),
      reload && "reloads",
      attacks.length && (attacks.every(note=>note.target===attacks[0].target)
        ? "strikes at " + attacks[0].target : "turns their attacks on several foes"),
    ].filter(Boolean);
    if (summary.length && !context.combatant.hidden && !context.token.hidden &&
        tacticalContext()?.combat === combat && encounterTurn(combat)?.key === turn.key) {
      const line = document.createElement("p");
      line.textContent = context.combatant.name + " " + game.i18n.getListFormatter({type:"conjunction"}).format(summary) + ".";
      await ChatMessage.create({speaker:ChatMessage.getSpeaker({token:context.token}),content:line.outerHTML});
    }
  }
  const current = tacticalContext();
  if (current && tacticalStamp(current) === tacticalStamp(state) && read(combat).entries[turn.id]?.tacticalNarrated) {
    if (current.ledger.tactics.mode === "automatic" && !canAdvanceAutomatically(combat.turns,turn.id,
      member=>npcEligible(member,current.ledger.tactics.profiles[member.id]))) {
      await stopTactics("This round has no manually controlled combatant left. Use the tracker to advance before resuming automation.",turn.id);
      return;
    }
    await combat.nextTurn();
  }
}

async function executeTactic(state, option, approved = false) {
  if (tacticalBusy || queued || pendingMoves.size) return;
  tacticalBusy = true;
  tacticalOffer = null;
  const {combat,turn,context} = state;
  const isCurrent = () => {
    const now = tacticalContext();
    return now && tacticalStamp(now) === tacticalStamp(state);
  };
  try {
    if (!isCurrent()) return;
    if (!approved && mayTriggerReactiveStrike(combat,context,read(combat),canvas,option)) return;
    if (option.kind === "end") {
      await finishTacticalTurn(state);
    } else if (option.kind === "strike" || option.kind === "reload") {
      const before = read(combat).operation?.id;
      await combatOperation(turn.id,option.kind,option.key,{tactical:true,target:option.target,ammo:option.ammo});
      const operation = read(combat)?.operation;
      if (isCurrent() && (operation?.id === before || operation?.status !== "complete")) {
        throw new Error("NPC operation needs GM review. Automation is paused.");
      }
    } else {
      const {token} = context;
      const requestId = foundry.utils.randomID();
      if (!measureTacticalPath(token,option.path,context,read(combat).entries[turn.id],option.kind,canvas)) {
        throw new Error("The NPC’s path changed before movement.");
      }
      const last = option.path.at(-1);
      const visits = read(combat).entries[turn.id].tacticalLog?.length ?? 0;
      await command(option.kind,turn.id,{id:requestId,tactical:true});
      if (!isCurrent() || read(combat).entries[turn.id].movement?.id !== requestId) {
        if (read(combat)?.entries[turn.id]?.movement?.id === requestId && encounterTurn(combat)?.key === turn.key) {
          await command("end-movement",turn.id);
        }
        return;
      }
      const moved = await token.move(option.path,{method:"dragging",animate:false});
      await mechanics;
      const result = token.toObject();
      if (moved !== true || result.x !== last.x || result.y !== last.y ||
          read(combat)?.entries[turn.id]?.tacticalLog?.length !== visits+1) {
        throw new Error("Foundry did not verify the NPC’s planned movement. Review its position before resuming.");
      }
    }
  } catch (error) {
    await stopTactics(error.message,viewedEncounter(game)===combat ? turn.id : null);
  } finally {
    tacticalBusy = false;
    render();
    scheduleTactics();
  }
}

function confirmTactic() {
  const state = tacticalContext();
  const offer = tacticalOffer;
  if (!offer || !state || tacticalStamp(state)!==offer.stamp ||
      (state.ledger.tactics.mode!=="confirm" && !offer.reaction)) return;
  const current = chooseTactic(state);
  const reaction = mayTriggerReactiveStrike(state.combat,state.context,state.ledger,canvas,current);
  if (current.id !== offer.option.id || reaction !== offer.reaction ||
      JSON.stringify(current.path) !== JSON.stringify(offer.option.path)) {
    tacticalOffer = {stamp:tacticalStamp(state),option:current,reaction};
    render();
    scheduleTactics();
    return;
  }
  void executeTactic(state,current,true);
}

function tacticalControls(ledger, id, context) {
  const line = row();
  const config = ledger.tactics;
  const mode = select(line,"NPC automation mode",tacticalModes.map(value=>[value,value[0].toUpperCase()+value.slice(1)]),
    config?.mode ?? "manual");
  mode.addEventListener("change",()=>{
    tacticalHold = false;
    tacticalOffer = null;
    void command("tactics",id,{mode:mode.value,paused:false});
  });
  const held = tacticalHold || config?.paused;
  button(line,held ? "Resume NPC automation" : "Pause NPC automation",()=>{
    if (!held) { tacticalHold=true; tacticalOffer=null; }
    else tacticalHold=false;
    void command("tactics",id,{paused:!held});
  },config?.mode!=="manual" && Boolean(config));
  if (npcEligible(context.combatant,true)) {
    const profile = select(line,"NPC tactical profile",[["","Manual control"],...tacticalProfiles.map(value=>[value,
      value==="native" ? "Use NPC intelligence" : value[0].toUpperCase()+value.slice(1)])],config?.profiles[id]);
    profile.addEventListener("change",()=>{ void command("tactics",id,{profile:profile.value}); });
  }
  if (tacticalOffer && (config?.mode === "confirm" || tacticalOffer.reaction) && !held) {
    const proposal = row();
    node("span",describeOption(tacticalOffer.option),proposal);
    if (tacticalOffer.reaction) node("span","Possible Reactive Strike. Check reactions before approving.",proposal);
    button(proposal,"Approve NPC action",confirmTactic,!queued && !tacticalBusy);
  }
  if (config?.mode && config.mode!=="manual") {
    const debug = node("details","",panel);
    node("summary","NPC tactical diagnostics",debug);
    const details = tacticalReasoning.length ? tacticalReasoning.join(" | ") : "No available tactical action.";
    node("p",details,debug);
  }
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
  tacticalControls(ledger,id,context);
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

  strikeControls(combat, ledger, context, id, editable, active, canAct);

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
  const mapOverride = select(overrides, "Attacks this turn", [[0, "0"], [1, "1"], [2, "2 or more"]]);
  button(overrides, "Set attack count", withReason(reason => command("override", id, {
    attacks: Number(mapOverride.value), reason,
  })), active);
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
    [["stride", "Stride only"], ["step", "Step only"], ["move", "Stride or Step"], ["strike", "Strike only"], ["any", "Any single action"]],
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
    tacticalHold = false;
    tacticalOffer = null;
  }
  if (combat) reconcile(combat);
  render();
  scheduleTactics();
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
  scheduleTactics();
}

for (const hook of ["createItem", "updateItem", "deleteItem"]) {
  Hooks.on(hook, item => {
    if (["condition", "effect"].includes(item.type)) actorUpdated(item.actor);
    else if (panel && item.actor) render();
  });
}
Hooks.on("updateActor", actorUpdated);
Hooks.on("updateUser", refreshEncounter);
Hooks.on("pauseGame", () => { render(); scheduleTactics(); });
Hooks.once("ready", refreshEncounter);


// A managed hit applies damage to its bound target. Keep the native attack
// card and its check details without also offering an independent damage roll.
Hooks.on("renderChatMessageHTML", (message, html) => {
  const options = message.flags?.pf2e?.context?.options;
  if (message.flags?.pf2e?.context?.action !== "strike" ||
      !options?.some(option => option.startsWith("circe:strike:"))) return;
  for (const button of html.querySelectorAll?.('button[data-action="strike-damage"], button[data-action="strike-critical"]') ?? []) {
    button.remove();
  }
});
Hooks.on("targetToken", user => { if (user.id === game.user.id) render(); });
